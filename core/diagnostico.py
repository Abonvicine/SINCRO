"""Folgas contínuas e transferência dos desvios para os limites do próximo PL."""
from math import ceil, floor, log2
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

import pyomo.environ as pyo
from pyomo.repn import generate_standard_repn
from pyomo.core.expr.numeric_expr import LinearExpression


LIMIAR_COEFICIENTE = 1e-5
LIMIAR_LIMITE_HIGHS = 1e-4


def fator_limite_pequeno(limite):
    """Amplia limites pequenos por potência de dois, com multiplicador limitado."""
    magnitude = abs(limite)
    if 0 < magnitude < LIMIAR_LIMITE_HIGHS:
        return 2 ** min(16, ceil(log2(LIMIAR_LIMITE_HIGHS) - log2(magnitude)))
    return 1


def arredondar_linha(corpo, escala, repn=None):
    """Zera termos da mesma variável após agregação e divisão pela escala da linha."""
    if repn is None:
        repn = generate_standard_repn(corpo, compute_values=False, quadratic=False)
    if not repn.is_linear():
        raise ValueError("O arredondamento da matriz exige uma restrição linear")
    manter = [i for i, c in enumerate(repn.linear_coefs)
              if abs(pyo.value(c)) / escala >= LIMIAR_COEFICIENTE]
    if len(manter) == len(repn.linear_coefs):
        return corpo
    return LinearExpression(constant=repn.constant,
                            linear_coefs=[repn.linear_coefs[i] for i in manter],
                            linear_vars=[repn.linear_vars[i] for i in manter])


# Multiplicadores convertem a unidade da linha para a unidade penalizada.
FISICAS = {
    "hydro_bal": 1 / 0.0036, "vol_limits": 1 / 0.0036, "hydro_target": 1 / 0.0036,
    "power_bal": 1, "equacao_evaporacao": 1, "potencia_fpha": 1,
    "limite_grupo_fpha": 1, "limites_fpha": 1,
    "gt_limits": 1, "oferta_renovavel": 1, "limites_bomba": 1,
    "q_limits": 1, "limite_ger_eng": 1,
}

PENALIDADES_ESPECIFICAS = {
    "limites_fpha": "VIOLACAO_FPHA",
    "equacao_evaporacao": "VIOLACAO_EVAPORACAO",
    "hydro_target": "VIOLACAO_META_VOLUME",
}


def _fator_escala(corpo):
    # Equilibra linhas com coeficientes grandes por uma potência de dois.
    # Evita que a divisão elimine um coeficiente que já atinge o limiar.
    repn = generate_standard_repn(corpo, quadratic=False)
    magnitudes = [abs(c) for c in repn.linear_coefs if c]
    if not magnitudes:
        return 1
    # A folga também entra na linha, inicialmente com coeficiente unitário.
    menor = min((a for a in magnitudes if a >= LIMIAR_COEFICIENTE), default=1.0)
    divisor = min(max(magnitudes), min(1.0, menor) / LIMIAR_COEFICIENTE)
    return 2 ** floor(log2(divisor)) if divisor >= 2 else 1


def _definir_linha(r, inf, corpo, sup, escala, constante):
    # O HiGHS recebe o limite líquido após transpor a constante do corpo.
    rhs = [abs((pyo.value(limite) - pyo.value(constante)) / escala)
           for limite in (inf, sup) if limite is not None]
    fator = max(map(fator_limite_pequeno, rhs), default=1)
    if fator > 1:
        coeficientes = generate_standard_repn(corpo, quadratic=False).linear_coefs
        maior = max(max(rhs), max((abs(c) / escala for c in coeficientes), default=0))
        fator = min(fator, 2 ** max(0, floor(log2(1e6) - log2(maior))))
    escala /= fator
    if r.parent_component().local_name in ("power_bal", "hydro_bal", "hydro_target"):
        fatores = r.model().fatores_duais
        if escala != 1:
            fatores[r] = 1 / escala
        else:
            fatores.pop(r, None)
    if escala != 1:
        inf = None if inf is None else inf / escala
        sup = None if sup is None else sup / escala
        corpo = corpo / escala
    r.set_value((inf, corpo, sup))


def ajustar_escala_folga(peso, escala_linha):
    """Unidades físicas por unidade da coluna de folga no PL.

    Para custos altos, aproxima o coeficiente de 16 mil R$ por potência de
    dois. Limita a redução para manter a coluna visível após escalar a linha.
    """
    alvo_rs = 16_000
    if peso <= 2 * alvo_rs:
        return 1.0
    expoente = min(floor(log2(peso / alvo_rs)), max(0, floor(-log2(escala_linha * LIMIAR_COEFICIENTE))))
    return 2.0 ** -expoente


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
        m.fatores_duais = {}
    if componentes is None:
        componentes = m.component_objects(pyo.Constraint, active=True)
    parcelas = {True: [], False: []}
    for componente in componentes:
        nome = componente.local_name
        eh_fisica = nome in FISICAS
        custo = fisica * FISICAS[nome] if eh_fisica else custos.get(nome, padrao)
        if nome in PENALIDADES_ESPECIFICAS:
            custo = penalidades.get(PENALIDADES_ESPECIFICAS[nome], custo)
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
            escala = (_fator_escala(corpo) if nome.startswith(("RE_", "RH_"))
                      or nome in ("limites_fpha", "limite_grupo_fpha") else 1)
            repn = generate_standard_repn(corpo, compute_values=False, quadratic=False)
            if nome in ("q_limits", "limite_ger_eng") and r.index() in getattr(m, "limite_eng_local", ()):
                # As secantes mudam entre PLs. A mesma expressão nomeada alimenta
                # a restrição e a medição física do desvio, inclusive sem folgas.
                if not hasattr(m, "linhas_eng_arredondadas"):
                    m.linhas_eng_arredondadas = pyo.Expression(pyo.Any)
                    m.corpos_eng_originais = {}
                chave = (nome, *r.index())
                m.corpos_eng_originais[chave] = corpo
                m.linhas_eng_arredondadas[chave] = arredondar_linha(corpo, escala, repn)
                corpo = m.linhas_eng_arredondadas[chave]
            else:
                corpo = arredondar_linha(corpo, escala, repn)
            unidade = ajustar_escala_folga(peso, escala)
            parcelas[eh_fisica].append((peso * unidade) * (positiva + negativa))
            m.linhas_com_folga.append((r, inferior, corpo, superior, igualdade, peso, escala, repn.constant))
            ajustado = corpo + unidade * (positiva - negativa)
            _definir_linha(r, inferior, ajustado, superior, escala, repn.constant)
    m.pen_slack.set_value(m.pen_slack.expr + pyo.quicksum(parcelas[False]))
    m.pen_fisica.set_value(m.pen_fisica.expr + pyo.quicksum(parcelas[True]))


def aplicar_relaxacoes(m, registrar_ajuste, tolerancia=1e-7, manter_folgas=False, direto=False):
    """Registra as violações. Transfere os desvios apenas quando haverá PL sem folgas."""
    if not manter_folgas and not hasattr(m, "ajustes_balancos"):
        m.ajustes_balancos = {}
    quantidade = 0
    for r, inf, corpo, sup, igualdade, custo, escala, constante in m.linhas_com_folga:
        # Um método de pontos interiores pode devolver folgas pequenas em ambos
        # os sentidos, inclusive em linhas satisfeitas. Medir a violação da linha original.
        realizado = pyo.value(corpo)
        excesso = max(0, realizado - pyo.value(sup)) if sup is not None else 0
        falta = max(0, pyo.value(inf) - realizado) if inf is not None else 0
        desvio = excesso - falta
        if abs(desvio) > tolerancia:
            quantidade += 1
            limite = pyo.value(sup if desvio > 0 else inf)
            if manter_folgas:
                registrar_ajuste(r, desvio, custo, limite, limite)
                continue
            novo_limite = realizado
            if direto and round(realizado, 7) != realizado:
                sentido = ROUND_CEILING if desvio > 0 else ROUND_FLOOR
                novo_limite = float(Decimal(str(realizado)).quantize(Decimal("0.0000001"), rounding=sentido))
            if direto:
                registrar_ajuste(r, desvio, custo, limite, novo_limite)
            else:
                registrar_ajuste(r, desvio, custo, limite)
            familia = r.parent_component().local_name
            if familia in ("hydro_bal", "power_bal"):
                chave = (familia, r.index())
                if direto:
                    if not hasattr(m, "balancos_relaxados"):
                        m.balancos_relaxados = {}
                    m.balancos_relaxados[chave] = (corpo, limite)
                else:
                    m.ajustes_balancos[chave] = m.ajustes_balancos.get(chave, 0) + desvio
            if igualdade and not direto:
                inf = sup = inf + desvio
            elif desvio > 0:
                sup = novo_limite if direto else sup + desvio
            else:
                inf = novo_limite if direto else inf + desvio
        if not manter_folgas:
            _definir_linha(r, inf, corpo, sup, escala, constante)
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
