"""Folgas contínuas e transferência dos desvios para os limites do próximo PL."""
from math import floor, log2

import pyomo.environ as pyo
from pyomo.repn import generate_standard_repn


# Multiplicadores convertem a unidade da linha para a unidade penalizada.
FISICAS = {
    "hydro_bal": 1 / 0.0036, "vol_limits": 1 / 0.0036, "hydro_target": 1 / 0.0036,
    "power_bal": 1, "equacao_evaporacao": 1, "potencia_fpha": 1,
    "limite_grupo_fpha": 1, "limites_fpha": 1,
    "gt_limits": 1, "oferta_renovavel": 1, "limites_bomba": 1,
    "q_limits": 1, "limite_ger_eng": 1,
}


def _fator_escala(corpo):
    # Equilibra linhas com coeficientes grandes por uma potência de dois.
    # Protege o menor coeficiente do limiar de descarte do HiGHS (1e-9).
    repn = generate_standard_repn(corpo, quadratic=False)
    magnitudes = [abs(c) for c in repn.linear_coefs if c]
    if not magnitudes:
        return 1
    divisor = min(max(magnitudes), min(magnitudes) / 1e-8)
    return 2 ** floor(log2(divisor)) if divisor >= 2 else 1


def _definir_linha(r, inf, corpo, sup, escala):
    if escala != 1:
        inf = None if inf is None else inf / escala
        sup = None if sup is None else sup / escala
        corpo = corpo / escala
    r.set_value((inf, corpo, sup))


def abrir_folgas(m, sistema, componentes=None):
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
    if not hasattr(m, "folgas"):
        m.folgas = pyo.VarList(domain=pyo.NonNegativeReals, initialize=0)
        m.linhas_com_folga = []
    if componentes is None:
        componentes = m.component_objects(pyo.Constraint, active=True)
    parcelas = {True: [], False: []}
    for componente in componentes:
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
            escala = (_fator_escala(corpo) if nome.startswith(("RE_", "RH_"))
                      or nome in ("limites_fpha", "limite_grupo_fpha") else 1)
            m.linhas_com_folga.append((r, inferior, corpo, superior, igualdade, peso, escala))
            ajustado = corpo + positiva - negativa
            _definir_linha(r, inferior, ajustado, superior, escala)
    m.pen_slack.set_value(m.pen_slack.expr + pyo.quicksum(parcelas[False]))
    m.pen_fisica.set_value(m.pen_fisica.expr + pyo.quicksum(parcelas[True]))


def aplicar_relaxacoes(m, registrar_ajuste, tolerancia=1e-7, manter_folgas=False):
    """Incorpora o desvio de cada linha e opcionalmente mantém as folgas penalizadas."""
    if not hasattr(m, "ajustes_balancos"):
        m.ajustes_balancos = {}
    quantidade = 0
    for i, (r, inf, corpo, sup, igualdade, custo, escala) in enumerate(m.linhas_com_folga):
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
            if manter_folgas:
                # O corpo da linha já contém as folgas e sua escala. Atualizar
                # apenas os limites conserva as unidades e os pesos das folgas.
                r.set_value((None if inf is None else inf / escala, r.body,
                             None if sup is None else sup / escala))
                m.linhas_com_folga[i] = (r, inf, corpo, sup, igualdade, custo, escala)
        if not manter_folgas:
            _definir_linha(r, inf, corpo, sup, escala)
    if manter_folgas:
        return quantidade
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
