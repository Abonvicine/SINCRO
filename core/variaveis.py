"""Variáveis de decisão, defluências e produção hidrelétrica."""

from datetime import datetime

import pyomo.environ as pyo

from .fpha import criar_fpha, preparar_laterais
from .jusante import nivel_montante, preparar_jusante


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
                        bounds=lambda m, i, j, t: (0, m.cap_interc[i, j]))
    model.df = pyo.Var(model.real, model.T, domain=dominio)

    def limites_renovaveis(m, sub, fonte, hora):
        if sub not in m.real or not sist["config"]["HABILITA_UNSI"]:
            return pyo.Constraint.Skip
        oferta = m.gen_ren_max[sub, fonte, hora]
        return m.ren[sub, fonte, hora] <= oferta

    def limites_por_submercado(m, sub, fonte, t):
        pertence = sist["unsi"][fonte].get("SUB", sub) == sub
        return (0, None if pertence and sub in m.real and sist["config"]["HABILITA_UNSI"] else 0)

    model.ren = pyo.Var(model.sub, model.unsi, model.T, domain=dominio, bounds=limites_por_submercado)
    model.oferta_renovavel = pyo.Constraint(model.sub, model.unsi, model.T, rule=limites_renovaveis)
    model.minimo_renovavel = pyo.Constraint(model.real, model.unsi, model.T, rule=lambda m, sub, fonte, t:
        m.ren[sub, fonte, t] >= m.gen_ren_max[sub, fonte, t]
        if sist["config"]["HABILITA_UNSI"] and fonte not in m.unsi_cut else pyo.Constraint.Skip)
    # A variável usa a mesma unidade do objetivo; fcf preserva a consulta em reais.
    model.fcf_mil = pyo.Var(domain=dominio)
    model.fcf = pyo.Expression(expr=1_000 * model.fcf_mil)

    for uhe in model.conj_uhe_desv:
        for hora in model.T:
            model.dv[uhe, hora].setub(None)
    for uhe in sist["bomb"]:
        for hora in model.T:
            model.b[uhe, hora].setub(None)
    model.limites_bomba = pyo.Constraint(model.conj_uhe_bomb, model.T, rule=lambda m, u, t:
        m.b[u, t] <= sist["bomb"][u]["QMAX"])
    model.minimo_bomba = pyo.Constraint(model.conj_uhe_bomb, model.T, rule=lambda m, u, t:
        m.b[u, t] >= sist["bomb"][u]["QMIN"] if sist["bomb"][u]["QMIN"] > 0 else pyo.Constraint.Skip)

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
        grade = sist["dados_fpha"]["grade"] or {}
        model.uhe_fpha = pyo.Set(initialize=[
            u for u in model.uhe if u in grade and any(model.maq[u, i] for i in model.len_vec)
        ])
        model.grupos_fpha = pyo.Set(dimen=2, initialize=[
            (u, i) for u in model.uhe_fpha for i in model.len_vec if model.maq[u, i]
        ])
        model.geracao_fpha = pyo.Var(model.grupos_fpha, model.T, domain=dominio)
        preparar_laterais(model, sist)
    if sist["config"].get("HABILITA_POLI_JUSANTE", False):
        preparar_jusante(model, sist)
    _producao(model, sist)
    if fpha:
        criar_fpha(model, sist)
    return model


def queda_liquida(m, uhe, queda_bruta):
    if m.tipo_perdas[uhe] == 1:
        return queda_bruta * (1 - m.perdas[uhe] / 100)
    return queda_bruta - m.perdas[uhe]


def _producao(model, sist=None):
    def produtividade_inicial(m, uhe):
        volume = m.v_util[uhe] + m.volmin[uhe]
        jusante = m.hjus_ref[uhe] if hasattr(m, "hjus_ref") else m.jusmed[uhe]
        queda = nivel_montante(m, uhe, volume) - jusante
        return max(m.prod[uhe] * queda_liquida(m, uhe, queda), 0)

    selecionadas = getattr(model, "uhe_fpha", ())
    model.prod_const = pyo.Expression([u for u in model.uhe if u not in selecionadas], rule=produtividade_inicial)
    por_hora = {}
    for u in model.uhe:
        registros = (sist or {}).get("uhe", {}).get(u, {}).get("PROD_CONST_VIGENCIAS", ())
        if registros:
            mudancas = sorted((datetime.fromisoformat(data), valor) for data, valor in registros)
            for t in model.T:
                por_hora[u, t] = next(valor for data, valor in reversed(mudancas) if data <= t)

    def geracao_grupo(m, uhe, i, t):
        if not m.maq[uhe, i]:
            return 0.0
        if uhe in selecionadas:
            return m.geracao_fpha[uhe, i, t]
        produtividade = por_hora.get((uhe, t), m.prod_const[uhe])
        if limitar_potencia:
            valor = pyo.value(produtividade)
            if valor > 0:
                m.q_maq[uhe, i, t].setub(min(m.q_maq[uhe, i, t].ub, m.potef[uhe, i] / valor))
        return produtividade * m.q_maq[uhe, i, t] * m.maq[uhe, i]

    def geracao_total(m, uhe, t):
        return sum(m.gh_maq[uhe, i, t] for i in m.len_vec)

    limitar_potencia = (sist or {}).get("config", {}).get("LIMITAR_POTENCIA_NOMINAL_UHE", False)
    model.gh_maq = pyo.Expression(model.uhe, model.len_vec, model.T, rule=geracao_grupo)
    model.gh = pyo.Expression(model.uhe, model.T, rule=geracao_total)
