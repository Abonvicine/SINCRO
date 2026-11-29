"""Folgas contínuas e transferência dos desvios para os limites do próximo PL."""
import pyomo.environ as pyo


# Multiplicadores convertem a unidade da linha para a unidade penalizada.
FISICAS = {
    "hydro_bal": 1 / 0.0036, "vol_limits": 1 / 0.0036, "hydro_target": 1 / 0.0036,
    "power_bal": 1, "equacao_evaporacao": 1, "potencia_fpha": 1,
    "limite_grupo_fpha": 1, "limites_fpha": 1,
    "q_limits": 1, "limite_ger_eng": 1,
}


def abrir_folgas(m, sistema):
    penalidades = sistema["penalidades"]
    padrao = penalidades.get("FOLGA_OPERATIVA", penalidades["DEFICIT"])
    custos = {}
    for prefixo, cadastro in (("RH", "hidr_res"), ("RE", "elec_res")):
        for codigo, dados in sistema.get(cadastro, {}).items():
            nome = f"{prefixo}_{codigo}"
            if m.component(nome) is not None:
                individual = dados.get("CUSTO_FOLGA")
                custos[nome] = padrao if individual is None else individual
    referencia = max(1, penalidades["DEFICIT"], padrao, *custos.values())
    fisica = referencia * penalidades["FATOR_FOLGA_FISICA"]
    m.folgas = pyo.VarList(domain=pyo.NonNegativeReals)
    m.linhas_com_folga = []
    parcelas = {True: [], False: []}
    for componente in m.component_objects(pyo.Constraint, active=True):
        nome = componente.local_name
        eh_fisica = nome in FISICAS
        custo = fisica * FISICAS[nome] if eh_fisica else custos.get(nome, padrao)
        for r in componente.values():
            if not r.active:
                continue
            inferior, corpo, superior = r.to_bounded_expression()
            # Guardar as expressões dos limites preserva os parâmetros mutáveis de engolimento.
            igualdade = r.equality
            positiva = m.folgas.add() if inferior is not None else 0
            negativa = m.folgas.add() if superior is not None else 0
            peso = custo
            if nome == "future_cost":
                # A FCF está em mil R$ e cada linha foi dividida por uma escala própria.
                peso = 1000 * penalidades["FATOR_FOLGA_FISICA"] * m.escalas_fcf[r.index()]
            parcelas[eh_fisica].append(peso * (positiva + negativa))
            m.linhas_com_folga.append((r, inferior, corpo, superior, igualdade, peso))
            ajustado = corpo + positiva - negativa
            r.set_value((inferior, ajustado, superior))
    m.pen_slack.set_value(pyo.quicksum(parcelas[False]))
    m.pen_fisica.set_value(pyo.quicksum(parcelas[True]))


def aplicar_relaxacoes(m, registrar_ajuste, tolerancia=1e-7):
    """Retira todas as folgas e incorpora o desvio adicional de cada linha."""
    if not hasattr(m, "ajustes_balancos"):
        m.ajustes_balancos = {}
    quantidade = 0
    for r, inf, corpo, sup, igualdade, custo in m.linhas_com_folga:
        # Um método de pontos interiores pode devolver folgas pequenas em ambos
        # os sentidos, inclusive em linhas satisfeitas. Medir a violação da linha original.
        realizado = pyo.value(corpo)
        excesso = max(0, realizado - pyo.value(sup)) if sup is not None else 0
        falta = max(0, pyo.value(inf) - realizado) if inf is not None else 0
        desvio = excesso - falta
        if abs(desvio) > tolerancia:
            quantidade += 1
            limite = pyo.value(sup if desvio > 0 else inf)
            registrar_ajuste(r, desvio, custo, limite)
            familia = r.parent_component().local_name
            if familia in ("hydro_bal", "power_bal"):
                chave = (familia, r.index())
                m.ajustes_balancos[chave] = m.ajustes_balancos.get(chave, 0) + desvio
            if igualdade:
                inf = sup = inf + desvio
            elif desvio > 0:
                sup = sup + desvio
            else:
                inf = inf + desvio
        r.set_value((inf, corpo, sup))
    m.pen_slack.set_value(0)
    m.pen_fisica.set_value(0)
    del m.linhas_com_folga
    m.del_component(m.folgas)
    return quantidade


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
