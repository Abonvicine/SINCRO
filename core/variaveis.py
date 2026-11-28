"""Variáveis de decisão, defluências e produção hidrelétrica."""

import pyomo.environ as pyo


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
    _producao_hidreletrica(model, sist["config"]["PROD_HIDR"])
    return model


def _cota_montante(m, uhe, volume):
    return sum(coef * volume**grau for grau, coef in enumerate(m.pcv[uhe]))


def _producao_hidreletrica(model, modo):
    # Manual DESSEM 22, seções 9.15.8–9.15.9: a perda de carga reduz a queda disponível.
    def queda_liquida(m, uhe, queda_bruta):
        if m.tipo_perdas[uhe] == 1:
            return queda_bruta * (1 - m.perdas[uhe] / 100)
        return queda_bruta - m.perdas[uhe]

    if modo == "LINEARIZADA":
        def cota(m, uhe, t):
            return _cota_montante(m, uhe, m.v[uhe, t])

        def geracao_grupo(m, uhe, i, t):
            if not m.maq[uhe, i]:
                return 0.0
            queda = queda_liquida(m, uhe, m.hmont[uhe, t] - m.jusmed[uhe])
            return m.prod[uhe] * queda * m.q_maq[uhe, i, t] * m.maq[uhe, i]

        model.hmont = pyo.Expression(model.uhe, model.T, rule=cota)
    else:
        def produtividade(m, uhe):
            volume_inicial = m.v_util[uhe] + m.volmin[uhe]
            queda = _cota_montante(m, uhe, volume_inicial) - m.jusmed[uhe]
            return max(m.prod[uhe] * queda_liquida(m, uhe, queda), 0)

        model.prod_const = pyo.Expression(model.uhe, rule=produtividade)

        def geracao_grupo(m, uhe, i, t):
            if not m.maq[uhe, i]:
                return 0.0
            return m.prod_const[uhe] * m.q_maq[uhe, i, t] * m.maq[uhe, i]

    def geracao_total(m, uhe, t):
        return sum(m.gh_maq[uhe, i, t] for i in m.len_vec)

    model.gh_maq = pyo.Expression(model.uhe, model.len_vec, model.T, rule=geracao_grupo)
    model.gh = pyo.Expression(model.uhe, model.T, rule=geracao_total)
