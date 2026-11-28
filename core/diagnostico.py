"""Relaxação de último recurso. Quantifica água e energia artificiais por hora."""

import pyomo.environ as pyo


def faltas_em_cabeceiras(m):
    """Limite inferior da água faltante, mesmo com descarga zero desde a primeira hora."""
    evaporacao = getattr(m, "qevap_min_mes", {})
    for u in m.uhe:
        if m.uhe_mont[u] or m.uhe_desv[u] or m.uhe_bomb[u]:
            continue
        reserva = float(m.v_util[u])
        menor_reserva = reserva
        primeira = None
        for t in m.T:
            evap = evaporacao.get((u, t.year, t.month), 0.0)
            reserva += 0.0036 * (m.afl[u, t] + m.quso[u, t] - evap)
            menor_reserva = min(menor_reserva, reserva)
            if primeira is None and reserva < -1e-6:
                primeira = t
        if primeira is not None:
            yield u, primeira, -menor_reserva


def abrir_folgas_balancos(m, penalidades):
    """Acrescenta folgas aos balanços e à meta final, mantendo os limites de volume."""
    m.agua_adicionada = pyo.Var(m.uhe, m.T, within=pyo.NonNegativeReals)
    m.agua_retirada = pyo.Var(m.uhe, m.T, within=pyo.NonNegativeReals)
    for k, r in m.hydro_bal.items():
        # hydro_bal.body = volume final - volume anterior - variação calculada, em hm³.
        r.set_value(r.body == 0.0036 * (m.agua_adicionada[k] - m.agua_retirada[k]))

    m.energia_adicionada = pyo.Var(m.sub, m.T, within=pyo.NonNegativeReals)
    m.energia_retirada = pyo.Var(m.sub, m.T, within=pyo.NonNegativeReals)
    for k, r in m.power_bal.items():
        r.set_value(r.body + m.energia_adicionada[k] - m.energia_retirada[k] == r.lower)

    total = (pyo.quicksum(m.agua_adicionada.values()) + pyo.quicksum(m.agua_retirada.values())
             + pyo.quicksum(m.energia_adicionada.values()) + pyo.quicksum(m.energia_retirada.values()))
    sinais = getattr(m, "sinal_evap_mes", {})
    periodos = [(u, t) for u in m.uhe for t in m.T if (u, t.year, t.month) in sinais]
    m.folga_evaporacao = pyo.Var(periodos, within=pyo.NonNegativeReals)
    m.qevap_calculada = pyo.Expression(periodos, rule=lambda m, u, t: m.qevap[u, t].expr)
    m.limite_folga_evap = pyo.ConstraintList()
    for u, t in periodos:
        sinal = sinais[u, t.year, t.month]
        calculada = m.qevap_calculada[u, t]
        folga = m.folga_evaporacao[u, t]
        m.limite_folga_evap.add(folga <= sinal * calculada)
        # O balanço referencia esta expressão. O ajuste só aproxima a vazão de zero.
        m.qevap[u, t].set_value(calculada - sinal * folga)
    total += pyo.quicksum(m.folga_evaporacao.values())
    if hasattr(m, "hydro_target"):
        m.meta_nao_atendida = pyo.Var(m.uhe, within=pyo.NonNegativeReals)
        for u, r in m.hydro_target.items():
            r.set_value(r.body + m.meta_nao_atendida[u] >= r.lower)
        total += pyo.quicksum(m.meta_nao_atendida.values()) / 0.0036
    referencia = max(1.0, penalidades["DEFICIT"], *m.custos_individuais_folga.values())
    m.custo_unitario_fisico = referencia * penalidades["FATOR_FOLGA_FISICA"]
    m.pen_fisica = pyo.Expression(expr=m.custo_unitario_fisico * total)
    m.obj.set_value(m.obj.expr + m.pen_fisica / 1000)
