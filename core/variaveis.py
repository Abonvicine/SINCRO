"""Variáveis de decisão, defluências e produção hidrelétrica."""

import pyomo.environ as pyo

from .fpha import criar_fpha, preparar_laterais
from .jusante import cota_canal, nivel_montante, preparar_jusante, selecionar


def create_var(model, sist):
    dominio = pyo.NonNegativeReals
    model.v = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 99999))
    model.q_maq = pyo.Var(model.uhe, model.len_vec, model.T, domain=dominio,
                          bounds=(0, 99999), dense=False, initialize=0)
    model.s = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 99999))
    model.dv = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 0))
    model.b = pyo.Var(model.uhe, model.T, domain=dominio, bounds=(0, 0))
    model.gt = pyo.Var(model.ute, model.T, domain=dominio, bounds=(0, 99999))
    model.itc = pyo.Var(model.flux, model.T, domain=dominio, bounds=(0, 99999))
    model.df = pyo.Var(model.real, model.T, domain=dominio, bounds=(0, 99999))
    model.curtail = pyo.Var(model.sub, model.unsi_cut, model.T, domain=dominio, bounds=(0, 99999))

    def limites_renovaveis(m, sub, fonte, hora):
        if sub not in m.real:
            return 0, 0
        if not sist["config"]["HABILITA_UNSI"]:
            return 0.0, 0.0
        oferta = m.gen_ren_max[sub, fonte, hora]
        minimo = 0.0 if fonte in m.unsi_cut else oferta
        return minimo, oferta

    model.ren = pyo.Var(model.sub, model.unsi, model.T, domain=dominio, bounds=limites_renovaveis)
    # A variável usa a mesma unidade do objetivo; fcf preserva a consulta em reais.
    model.fcf_mil = pyo.Var(domain=dominio)
    model.fcf = pyo.Expression(expr=1_000 * model.fcf_mil)

    for uhe in model.conj_uhe_desv:
        for hora in model.T:
            model.dv[uhe, hora].setub(99999)
    for uhe, bomba in sist["bomb"].items():
        for hora in model.T:
            model.b[uhe, hora].setlb(bomba["QMIN"])
            model.b[uhe, hora].setub(bomba["QMAX"])

    def turbinamento(m, uhe, t):
        return sum(m.q_maq[uhe, i, t] * m.maq[uhe, i] for i in m.len_vec if m.maq[uhe, i])

    def defluencia(m, uhe, t):
        if t < m.T.first():
            return m.qd_ant[uhe, t]
        return m.u[uhe, t] + m.s[uhe, t]

    model.u = pyo.Expression(model.uhe, model.T, rule=turbinamento)
    model.qd = pyo.Expression(model.uhe, model.T_ext, rule=defluencia)
    fpha = sist["config"]["PROD_HIDR"] == "FPHA"
    if fpha:
        preparar_laterais(model, sist)
    if sist["config"].get("HABILITA_POLI_JUSANTE", False):
        preparar_jusante(model, sist)
    if fpha:
        criar_fpha(model, sist)
    else:
        _producao_hidreletrica(model, sist["config"]["PROD_HIDR"])
    return model


def queda_liquida(m, uhe, queda_bruta):
    if m.tipo_perdas[uhe] == 1:
        return queda_bruta * (1 - m.perdas[uhe] / 100)
    return queda_bruta - m.perdas[uhe]


def _producao_hidreletrica(model, modo):
    def produtividade_inicial(m, uhe):
        volume = m.v_util[uhe] + m.volmin[uhe]
        jusante = m.hjus_ref[uhe] if hasattr(m, "hjus_ref") else m.jusmed[uhe]
        queda = nivel_montante(m, uhe, volume) - jusante
        return max(m.prod[uhe] * queda_liquida(m, uhe, queda), 0)

    if modo == "LINEARIZADA":
        def cota(m, uhe, t):
            return nivel_montante(m, uhe, m.v[uhe, t])

        def canal(m, u, t):
            if not hasattr(m, "curvas_jus") or u not in m.curvas_jus:
                return m.jusmed[u]
            destino = m.destino_jus[u]
            nivel = m.hmont[destino, t] if destino in m.uhe else None
            vazao = m.qd[u, t] if m.vert_cfuga[u] else m.u[u, t]
            return cota_canal(m.curvas_jus[u], vazao, nivel)

        def geracao_grupo(m, uhe, i, t):
            if not m.maq[uhe, i]:
                return 0.0
            queda = queda_liquida(m, uhe, m.hmont[uhe, t] - m.hjus[uhe, t])
            if hasattr(m, "curvas_jus") and m.curvas_jus.get(uhe, {}).get("afogamento_explicito"):
                queda = selecionar(queda, 0, 0, queda)
            return m.prod[uhe] * queda * m.q_maq[uhe, i, t] * m.maq[uhe, i]

        model.hmont = pyo.Expression(model.uhe, model.T, rule=cota)
        model.hjus = pyo.Expression(model.uhe, model.T, rule=canal)
    else:
        model.prod_const = pyo.Expression(model.uhe, rule=produtividade_inicial)

        def geracao_grupo(m, uhe, i, t):
            if not m.maq[uhe, i]:
                return 0.0
            return m.prod_const[uhe] * m.q_maq[uhe, i, t] * m.maq[uhe, i]

    def geracao_total(m, uhe, t):
        return sum(m.gh_maq[uhe, i, t] for i in m.len_vec)

    model.gh_maq = pyo.Expression(model.uhe, model.len_vec, model.T, rule=geracao_grupo)
    model.gh = pyo.Expression(model.uhe, model.T, rule=geracao_total)
