from sincro.dados.alteracoes import hidro, estados, vigente
"""Variáveis de decisão, defluências e produção hidrelétrica."""

from datetime import datetime

import pyomo.environ as pyo

from .fpha import criar_fpha, preparar_laterais
from .jusante import nivel_montante, preparar_jusante

def criar_renovaveis(model, habilita_unsi):

    def limites(m, sub, fonte, t):

        if not habilita_unsi:
            return (0, 0)

        oferta = pyo.value(
            m.gen_ren_max[sub, fonte, t]
        )

        if fonte in m.unsi_cut:
            return (0, oferta)

        return (oferta, oferta)

    model.ren = pyo.Var(
        model.pares_unsi,
        model.T,
        domain=pyo.NonNegativeReals,
        bounds=limites
    )

    indices_corte = [
        (s, f, t)
        for s, f, t in model.ren
        if habilita_unsi and f in model.unsi_cut
    ]

    model.corte_renovavel = pyo.Expression(
        indices_corte,
        rule=lambda m, s, f, t:
            m.gen_ren_max[s, f, t] - m.ren[s, f, t]
    )

def create_var(model, sist):
    dominio = pyo.NonNegativeReals
    model.v = pyo.Var(model.uhe, model.T, domain=dominio)
    # A construção das secantes laterais da FPHA usa os tetos finitos de q_maq e s.
    model.q_maq = pyo.Var(model.uhe, model.len_vec, model.T, domain=dominio,
                          bounds=(0, 99999), dense=False, initialize=0)
    model.s = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 99999))
    model.dv = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 0))
    model.b = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 0))
    model.gt = pyo.Var(model.ute, model.T, domain=dominio)
    model.itc = pyo.Var(model.flux, model.T, domain=dominio,
                        bounds=lambda m, i, j, t: (0, getattr(m, "limites_interc", {}).get((i,j,t), m.cap_interc[i,j])))
    model.df = pyo.Var(model.real, model.T, domain=dominio)

    criar_renovaveis(model,sist["config"]["HABILITA_UNSI"])
    
    # A variável usa a mesma unidade do objetivo; fcf preserva a consulta em reais.
    model.fcf_mil = pyo.Var(domain=dominio)
    model.fcf = pyo.Expression(expr=1_000 * model.fcf_mil)

    for uhe in model.conj_uhe_desv:
        for hora in model.T:
            dados = vigente(sist["uhe"], uhe, hora)
            model.dv[uhe, hora].setub(dados.get("QDESMAX") if dados["DESVIO"] else 0)
    for uhe in sist["bomb"]:
        for hora in model.T:
            model.b[uhe, hora].setub(None)
    model.limites_bomba = pyo.Constraint(model.conj_uhe_bomb, model.T, rule=lambda m, u, t:
        m.b[u, t] <= sist["bomb"][u]["QMAX"])
    model.minimo_bomba = pyo.Constraint(model.conj_uhe_bomb, model.T, rule=lambda m, u, t:
        m.b[u, t] >= sist["bomb"][u]["QMIN"] if sist["bomb"][u]["QMIN"] > 0 else pyo.Constraint.Skip)

    def turbinamento(m, uhe, t):
        return sum(m.q_maq[uhe,i,t] * hidro(m,f"MAQ{i}",uhe,t,m.maq[uhe,i]) for i in m.len_vec)

    def defluencia(m, uhe, t):
        if t < m.T.first():
            return m.qd_ant[uhe, t]
        return m.u[uhe, t] + m.s[uhe, t]

    model.u = pyo.Expression(model.uhe, model.T, rule=turbinamento)
    model.qd = pyo.Expression(model.uhe, model.T_ext, rule=defluencia)
    fpha = sist["config"]["PROD_HIDR"] == "FPHA"
    if fpha:
        grade = sist["dados_fpha"]["grade"] or {}
        model.uhe_fpha = pyo.Set(initialize=[
            u for u in model.uhe if u in grade and any(c[f"MAQ{i}"] for c in estados(sist["uhe"],u) for i in model.len_vec)
        ])
        model.grupos_fpha = pyo.Set(dimen=2, initialize=[
            (u, i) for u in model.uhe_fpha for i in model.len_vec if any(c[f"MAQ{i}"] for c in estados(sist["uhe"],u))
        ])
        model.geracao_fpha = pyo.Var(model.grupos_fpha, model.T, domain=dominio)
        preparar_laterais(model, sist)
    if sist["config"].get("HABILITA_POLI_JUSANTE", False):
        preparar_jusante(model, sist)
    _producao(model, sist)
    if fpha:
        criar_fpha(model, sist)
    return model


def queda_liquida(m, uhe, queda_bruta, t=None):
    if not getattr(m,"aplicar_perdas",True):
        return queda_bruta
    perda = hidro(m,"PERDAS",uhe,t,m.perdas[uhe])
    if hidro(m,"TIPO_PERDAS",uhe,t,m.tipo_perdas[uhe]) == 1:
        return queda_bruta * (1 - perda / 100)
    return queda_bruta - perda


def _producao(model, sist=None):
    def produtividade_inicial(m, uhe, t=None):
        volume = m.v_util[uhe] + m.volmin[uhe]
        jusante = (m.hjus_ref[uhe] if uhe in getattr(m,"curvas_jus",{})
                   else hidro(m,"CFUGAMED",uhe,t,m.jusmed[uhe]))
        queda = nivel_montante(m, uhe, volume,t) - jusante
        return max(hidro(m,"PROD_ESP",uhe,t,m.prod[uhe]) * queda_liquida(m,uhe,queda,t), 0)

    selecionadas = getattr(model, "uhe_fpha", ())
    model.prod_const = pyo.Expression([u for u in model.uhe if u not in selecionadas], rule=produtividade_inicial)
    por_hora = {}
    for u in model.uhe:
        registros = (sist or {}).get("uhe", {}).get(u, {}).get("PROD_CONST_VIGENCIAS", ())
        if registros:
            mudancas = sorted((datetime.fromisoformat(data), valor) for data, valor in registros)
            for t in model.T:
                por_hora[u, t] = next(valor for data, valor in reversed(mudancas) if data <= t)

    for u in getattr(model, "vigencias_uhe", {}):
        if u not in model.uhe or u in selecionadas:
            continue
        for t in model.T:
            por_hora[u,t] = produtividade_inicial(model,u,t)

    model.prod_const_horaria = pyo.Expression( [u for u in model.uhe if u not in selecionadas], model.T, rule=lambda m, u, t: por_hora.get((u, t), m.prod_const[u]))

    def geracao_grupo(m, uhe, i, t):
        quantidade = hidro(m,f"MAQ{i}",uhe,t,m.maq[uhe,i])
        if not quantidade:
            return 0.0
        if uhe in selecionadas:
            return m.geracao_fpha[uhe, i, t]
        produtividade =  m.prod_const_horaria[uhe, t]
        if limitar_potencia:
            valor = pyo.value(produtividade)
            if valor > 0:
                m.q_maq[uhe, i, t].setub(min(m.q_maq[uhe, i, t].ub, hidro(m,f"POTEF{i}",uhe,t,m.potef[uhe,i]) / valor))
        return produtividade * m.q_maq[uhe, i, t] * quantidade

    def geracao_total(m, uhe, t):
        return sum(m.gh_maq[uhe, i, t] for i in m.len_vec)

    limitar_potencia = (sist or {}).get("config", {}).get("LIMITAR_POTENCIA_NOMINAL_UHE", False)
    model.gh_maq = pyo.Expression(model.uhe, model.len_vec, model.T, rule=geracao_grupo)
    model.gh = pyo.Expression(model.uhe, model.T, rule=geracao_total)
