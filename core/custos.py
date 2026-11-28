import pyomo.environ as pyo

"""Cortes de custo futuro, custos imediatos e penalidades do despacho."""

def create_future_cost_constraint(model, sist):
    usinas = sist["cortes"]["uhe"]
    ultima_hora = model.T.last()
    model.future_cost = pyo.ConstraintList()
    # Arquivo e variável em mil R$. Dividir a linha inteira mantém o peso da FCF
    # no objetivo e evita coeficientes e lados direitos excessivos no solver.
    for corte in sist["cortes"]["cuts"].values():
        termos = [(uhe, coef) for uhe, coef in zip(usinas, corte["coef"])
                  if coef and model.volmax[uhe] != model.volmin[uhe]]
        # Em outros decks, limitar a divisão para não tornar um termo pequeno
        # desprezível para o solver. O coeficiente da própria FCF é 1.
        menor_coef = min((abs(coef) for _, coef in termos), default=1.0)
        escala_corte = max(1.0, min(10_000.0, menor_coef / 1e-7))
        parcela_volume = sum(
            (coef / escala_corte) * (model.v[uhe, ultima_hora] - model.volmin[uhe])
            for uhe, coef in termos
        )
        model.future_cost.add(model.fcf_mil / escala_corte >= corte["rhs"] / escala_corte + parcela_volume)
    return model

def create_objective(model, add_slack, penalidades):
    m = model
    m.ct = pyo.Expression(expr=sum(m.gt[i, t] * m.cvu[i] for i in m.ute for t in m.T))
    m.cdef = pyo.Expression(expr=penalidades["DEFICIT"] * sum(m.df[s, t] for s in m.real for t in m.T))
    m.pen_vert = pyo.Expression(expr=penalidades["VERTIMENTO"] * sum(m.s[i, t] for i in m.uhe for t in m.T))
    folgas = 0.0
    if add_slack:
        folgas = sum(
            m.custos_individuais_folga[k[:2]] * (m.slack_pos[k] + m.slack_neg[k])
            for k in m.slack_index
        )
    m.pen_slack = pyo.Expression(expr=folgas)
    # A função objetivo é expressa em milhares de reais (1000 $).
    m.obj = pyo.Objective(expr=(m.ct + m.cdef + m.fcf + m.pen_vert + m.pen_slack) / 1000,
                          sense=pyo.minimize)
    return model
