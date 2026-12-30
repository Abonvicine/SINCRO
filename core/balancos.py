from sincro.dados.alteracoes import hidro, rede
import pyomo.environ as pyo
from datetime import timedelta
from .engolimento import criar_engolimento

"""Balanços horários de água e energia e limites operativos das usinas."""

def create_physical_constraints(model):
    def vazao_montante(m, uhe, t):
        if (uhe,t) in m.afluencias_regularizadas:
            return 0  # DADVAZ tipo 3 já inclui a defluência das usinas de montante.
        return sum(
            m.qd[origem, t - timedelta(hours=m.tviag[origem, uhe])]
            for origem in rede(m,"uhe_mont",uhe,t)
        )

    def vazao_adicional(m, uhe, t):
        desvios = sum(m.dv[origem, t] for origem in rede(m,"uhe_desv",uhe,t))
        bombas = sum(m.b[origem, t] for origem in m.uhe_bomb[uhe])
        return desvios + bombas

    def balanco_hidrico(m, uhe, t):
        # Em uma hora, 1 m³/s corresponde a 0,0036 hm³.
        delta = 0.0036 * (
            m.afl[uhe, t] - m.qd[uhe, t]
            - (m.dv[uhe, t] if uhe in m.conj_uhe_desv else 0)
            - (m.b[uhe, t] if uhe in m.conj_uhe_bomb else 0)
            + m.qmont[uhe, t] + m.qadic[uhe, t]
            + m.quso[uhe, t] - m.qevap[uhe, t]
        )
        if uhe in getattr(m, "volume_fixo", {}):
            # Manter o sinal e a escala em hm³ dos duais e das folgas.
            return -delta == 0
        anterior = m.v_util[uhe] + m.volmin[uhe] if t == m.T.first() else m.v[uhe, m.T.prev(t)]
        return m.v[uhe, t] == anterior + delta

    model.qmont = pyo.Expression(model.uhe, model.T, rule=vazao_montante)
    model.qadic = pyo.Expression(model.uhe, model.T, rule=vazao_adicional)
    model.hydro_bal = pyo.Constraint(model.uhe, model.T, rule=balanco_hidrico)
    _balanco_eletrico(model)
    return model


def _balanco_eletrico(m):
    def intercambio(m, sub, t):
        exportacao = sum(m.itc[i, j, t] for i, j in m.flux if i == sub)
        importacao = sum(m.itc[i, j, t] for i, j in m.flux if j == sub)
        return importacao - exportacao

    def geracao_hidro(m, sub, t):
        return sum(m.gh_maq[uhe, i, t] for uhe, i in rede(m,"maq_sub",sub,t))

    def geracao_termica(m, sub, t):
        return sum(m.gt[ute, t] for ute in rede(m,"ute_sub",sub,t))

    def renovavel(m, sub, t):
        return pyo.quicksum(m.ren[sub, fonte, t] for fonte in m.unsi_sub[sub])

    def oferta_renovavel(m, sub, t):
        return pyo.quicksum(m.gen_ren_max[sub, fonte, t] for fonte in m.unsi_sub[sub])
    
    def consumo_bombas(m, sub, t):
        return sum(m.b[i, t] * m.bomb_demand[i] for i in m.conj_uhe_bomb if m.bomb_sub[i] == sub)

    def balanco(m, sub, t):
        oferta = m.gh_sub[sub, t] + m.gt_sub[sub, t] + m.itc_net[sub, t]
        if hasattr(m, "saldo_contratos"):
            oferta += m.saldo_contratos[sub, t]
        if sub in m.real:
            return (oferta + m.ren_tot[sub, t] + m.df[sub, t] - m.demand_bomb_tot[sub, t]
                    + sum(m.sae_liquido[i, t] for i in m.sae_sub[sub]) == m.demanda[sub, t])
        return oferta == 0

    m.itc_net = pyo.Expression(m.sub, m.T, rule=intercambio)
    m.gh_sub = pyo.Expression(m.sub, m.T, rule=geracao_hidro)
    m.gt_sub = pyo.Expression(m.sub, m.T, rule=geracao_termica)
    m.ren_tot = pyo.Expression(m.real, m.T, rule=renovavel)
    m.ren_max_tot = pyo.Expression(m.real, m.T, rule=oferta_renovavel)
    m.demand_bomb_tot = pyo.Expression(m.sub, m.T, rule=consumo_bombas)
    m.power_bal = pyo.Constraint(m.sub, m.T, rule=balanco)


def create_operative_constraints(model, sist):
    dinamico = sist["config"].get("HABILITA_ENGOLIMENTO_MAXIMO", False) and not model.engolimento_por_cortes
    if dinamico:
        criar_engolimento(model, sist["uhe"])

    def volume(m, uhe, t):
        minimo = hidro(m,"VOLMIN",uhe,t,m.volmin[uhe])
        maximo = hidro(m,"VOLMAX",uhe,t,m.volmax[uhe])
        if maximo < minimo:
            raise ValueError(f"UHE {uhe}, {t}: volume máximo inferior ao mínimo")
        return pyo.inequality(minimo, m.v[uhe,t], maximo)

    def meta_final(m, uhe):
        t = m.T.last()
        minimo = hidro(m,"VOLMIN",uhe,t,m.volmin[uhe])
        maximo = hidro(m,"VOLMAX",uhe,t,m.volmax[uhe])
        return m.v[uhe,t] >= minimo + (maximo-minimo) * sist["uhe_init"][uhe]["VMETA"] / 100

    def turbinamento(m, uhe, i, t):
        if not hidro(m,f"MAQ{i}",uhe,t,m.maq[uhe,i]):
            return pyo.Constraint.Skip
        if m.engolimento_por_cortes and (uhe, i) in m.grupos_fpha:
            return pyo.Constraint.Skip
        if hasattr(m, "limite_eng_local") and (uhe, i) in m.grupos_fpha:
            return m.q_maq[uhe, i, t] <= m.limite_eng_local[uhe, i, t]
        limite = m.qmax_maq[uhe, i, t] if dinamico else hidro(m,f"QEF{i}",uhe,t,m.qef[uhe,i])
        return m.q_maq[uhe, i, t] <= limite

    estados = getattr(model, "uhe_estado", model.uhe)
    model.vol_limits = pyo.Constraint(estados, model.T, rule=volume)
    tetos = sist.get("volume_espera", {})
    if tetos:
        indices = [(u, t) for u, t in tetos if t in model.T]
        model.volume_espera = pyo.Constraint(indices, rule=lambda m, u, t: m.v[u, t] <= tetos[u, t])
        model.volume_espera.origem = "hidr_res"
    if sist["config"]["HABILITA_META_VARM"]:
        model.hydro_target = pyo.Constraint(estados, rule=meta_final)
    model.q_limits = pyo.Constraint(model.uhe, model.len_vec, model.T, rule=turbinamento)
    model.minimo_termico = pyo.Constraint(model.ute, model.T, rule=lambda m, u, t:
        m.gt[u, t] >= m.inflex_term[u, t] if m.inflex_term[u, t] > 0 else pyo.Constraint.Skip)
    
    return model
