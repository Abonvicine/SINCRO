"""Folgas contínuas e transferência dos desvios para os limites do próximo PL."""
import math
from sincro.terminal import mensagem

import pyomo.environ as pyo
from pyomo.repn import generate_standard_repn
from pyomo.core.expr.numeric_expr import LinearExpression
from .penalidades import FATORES_RESTRICOES, referencias_modelo, custo_folga

def arredondar_linha(corpo, escala, repn=None):
    
    """Limpa resíduos abaixo de um passo de precisão da linha agregada."""
    
    if repn is None:
        repn = generate_standard_repn(corpo, compute_values=False, quadratic=False)
    
    if not repn.is_linear():
        raise ValueError("O arredondamento da matriz exige uma restrição linear")
    
    magnitudes = [abs(pyo.value(c)) for c in repn.linear_coefs]
    limiar = min(math.ulp(max(magnitudes, default=0.0)), escala * math.ulp(1.0))
    
    manter = [i for i, a in enumerate(magnitudes) if a >= limiar or not pyo.is_constant(repn.linear_coefs[i])]
    
    if len(manter) == len(repn.linear_coefs):
        return corpo
    return LinearExpression(constant=repn.constant,
                            linear_coefs=[repn.linear_coefs[i] for i in manter],
                            linear_vars=[repn.linear_vars[i] for i in manter])

# Multiplicadores convertem a unidade da linha para a unidade penalizada.

FISICAS = frozenset(FATORES_RESTRICOES)

def _definir_linha(r, inf, corpo, sup):
    r.set_value((inf, corpo, sup))


def _chave_folga_compartilhada(r):

    nome = r.parent_component().local_name
    indice = r.index()

    if not isinstance(indice, tuple) or len(indice) != 3:
        return None

    # Folgas compartilhadas de FPHA

    if nome == "limites_fpha":

        u, k, t = indice

        return ("FPHA", u, t)

    # Folgas compartilhadas de engolimento

    if nome in ("q_limits", "limite_ger_eng"):

        u, i, t = indice

        return ("ENGOLIMENTO", u, i, t)


    return None


def _lados_necessarios(repn, inferior, superior):
    """Prova redundância a partir de bounds rígidos desta tentativa."""
    lados = inferior is not None, superior is not None
    if not repn.is_linear() or not pyo.is_constant(repn.constant):
        return lados
    minimo = maximo = pyo.value(repn.constant)
    for var, coef in zip(repn.linear_vars, repn.linear_coefs):
        if not pyo.is_constant(coef):
            return lados
        a = pyo.value(coef)
        if not a:
            continue
        lo, hi = var.bounds
        if a < 0:
            lo, hi = hi, lo
        minimo = -math.inf if lo is None else minimo + a * lo
        maximo = math.inf if hi is None else maximo + a * hi
    return (inferior is not None and (not pyo.is_constant(inferior) or minimo < pyo.value(inferior)),
            superior is not None and (not pyo.is_constant(superior) or maximo > pyo.value(superior)))


def abrir_folgas(m, sistema, componentes=None, *, referencias=None, nivel=None):

    penalidades = sistema["penalidades"]

    if referencias is None:

        referencias = referencias_modelo(m, penalidades)
    
    if not hasattr(m, "folgas"):
        m.folgas = pyo.VarList(domain=pyo.NonNegativeReals, initialize=0)
        m.linhas_com_folga = []
    
    if componentes is None:
        componentes = m.component_objects(pyo.Constraint, active=True)
    parcelas = {True: [], False: []}
    folgas_compartilhadas = {}

    for componente in componentes:
        
        # Os cortes da FCF não necessitam de folgas,
        # pois a variável de custo futuro não possui
        # limite superior.
    
        nome = componente.local_name    

        if nome == "future_cost":
            continue

        if not any(r.active for r in componente.values()):
            continue

        eh_fisica = nome in FISICAS

        custo = custo_folga(componente, penalidades,referencias)
        
        for r in componente.values():
            
            if not r.active:
                continue
            
            inferior, corpo, superior = r.to_bounded_expression()
            
            # Guardar as expressões dos limites preserva os parâmetros mutáveis de engolimento.
            igualdade = r.equality
            peso = custo

            repn = generate_standard_repn(corpo, compute_values=False, quadratic=False)
            folga_inferior = inferior is not None
            folga_superior = superior is not None
            if nivel is not None and not eh_fisica:
                folga_inferior, folga_superior = _lados_necessarios(repn, inferior, superior)
                if not folga_inferior and not folga_superior:
                    continue  # Mantém a linha e seus duais, sem colunas auxiliares.

            # hydro_bal tem corpo V - V_anterior - delta. Falta de água
            # requer subtrair a folga, assim como excesso de oferta elétrica.
            if nivel == 2 and igualdade and (
                nome == "hydro_bal" or
                (nome == "power_bal" and r.index() in getattr(m, "df", ()))
            ):
                folga_inferior = False

            if nome == "vol_limits" and folga_inferior:

                v = m.v[r.index()]

                if v.has_lb() and pyo.value(inferior) <= v.lb:
                    folga_inferior = False

            # Nos submercados reais, o déficit domina
            # economicamente a folga de insuficiência.
            if (
                nome == "power_bal"
                and igualdade
                and hasattr(m, "df")
                and r.index() in m.df
                and m.df[r.index()].ub is None
                and peso > penalidades["DEFICIT"]
            ):
                folga_inferior = False

            chave = _chave_folga_compartilhada(r)

            if (
                chave is not None
                and inferior is None
                and superior is not None
            ):

                positiva = 0

                if chave not in folgas_compartilhadas:

                    negativa = m.folgas.add()

                    folgas_compartilhadas[chave] = negativa

                    parcelas[eh_fisica].append(peso * negativa)

                else:

                    negativa = folgas_compartilhadas[chave]

            else:

                positiva = m.folgas.add() if folga_inferior else 0
                negativa = m.folgas.add() if folga_superior else 0

                parcelas[eh_fisica].append(
                    peso * (positiva + negativa)
                )

            if nome in ("q_limits", "limite_ger_eng") and r.index() in getattr(m, "limite_eng_local", ()):
                
                # As secantes mudam entre PLs. A mesma expressão nomeada alimenta
                # a restrição e a medição física do desvio, inclusive sem folgas.
                
                if not hasattr(m, "linhas_eng_arredondadas"):
                    m.linhas_eng_arredondadas = pyo.Expression(pyo.Any)
                    m.corpos_eng_originais = {}
                
                chave = (nome, *r.index())
                m.corpos_eng_originais[chave] = corpo
                m.linhas_eng_arredondadas[chave] = arredondar_linha(corpo, 1.0, repn)
                corpo = m.linhas_eng_arredondadas[chave]
            else:
                corpo = arredondar_linha(corpo, 1.0, repn)
            
            m.linhas_com_folga.append((r, inferior, corpo, superior, igualdade, peso))
            ajustado = corpo + positiva - negativa
            _definir_linha(r, inferior, ajustado, superior)
    
    m.pen_slack.set_value(m.pen_slack.expr + pyo.quicksum(parcelas[False]))
    m.pen_fisica.set_value(m.pen_fisica.expr + pyo.quicksum(parcelas[True]))

def verificar_viabilidade(m, tolerancia=1e-8):

    violacoes = []

    for r in m.component_data_objects(
        pyo.Constraint, active=True
    ):

        corpo = pyo.value(r.body)

        inferior = (
            pyo.value(r.lower)
            if r.has_lb() else -math.inf
        )

        superior = (
            pyo.value(r.upper)
            if r.has_ub() else math.inf
        )

        desvio = max(
            inferior - corpo,
            corpo - superior,
            0.0
        )

        if desvio > tolerancia:
            violacoes.append((r.name, desvio))
            
    # Verificação das disponibilidades físicas rígidas.
    familias = ("ren", "gt", "b", "geracao_fpha")
    if getattr(m, "limites_hidraulicos_transferidos", False):
        familias += ("v", "q_maq")
    for nome in familias:

        componente = getattr(m, nome, None)

        if componente is None:
            continue

        for v in componente.values():

            valor = pyo.value(v)

            inferior = (
                v.lb if v.has_lb() else -math.inf
            )

            superior = (
                v.ub if v.has_ub() else math.inf
            )

            desvio = max(
                inferior - valor,
                valor - superior,
                0.0
            )

            if desvio > tolerancia:

                violacoes.append(
                    (v.name, desvio)
                )

    violacoes.sort(key=lambda x: x[1], reverse=True)

    mensagem("AVISO",f"Violações residuais após relaxação: {len(violacoes)}")

    return violacoes

def aplicar_relaxacoes(m, registrar_ajuste, tolerancia=1e-7, manter_folgas=False):

    """Registra as violações. Transfere os desvios apenas quando haverá PL sem folgas."""

    def arredondar_inferior(valor, casas=6):
        fator = 10 ** casas
        limite = math.floor(valor * fator) / fator
        return math.nextafter(limite, -math.inf)

    def arredondar_superior(valor, casas=6):
        fator = 10 ** casas
        limite = math.ceil(valor * fator) / fator
        return math.nextafter(limite, math.inf)

    if not manter_folgas and not hasattr(m, "ajustes_balancos"):
        m.ajustes_balancos = {}

    quantidade = 0

    # Identificar o hiperplano de maior violação
    # para cada folga compartilhada da FPHA.

    # Identificar a maior violação de cada grupo
    # de restrições com folga compartilhada.

    maiores_violacoes = {}

    for r, inf, corpo, sup, _, _ in m.linhas_com_folga:

        chave = _chave_folga_compartilhada(r)

        if chave is None or inf is not None or sup is None:
            continue

        excesso = max(
            0.0,
            pyo.value(corpo) - pyo.value(sup)
        )

        if excesso <= tolerancia:
            continue

        anterior = maiores_violacoes.get(chave)

        if anterior is None or excesso > anterior[0]:

            maiores_violacoes[chave] = (excesso, r)

    for r, inf, corpo, sup, igualdade, custo in m.linhas_com_folga:

        realizado = pyo.value(corpo)
        excesso = max(0, realizado - pyo.value(sup)) if sup is not None else 0
        falta = max(0, pyo.value(inf) - realizado) if inf is not None else 0
        desvio = excesso - falta

        if abs(desvio) > tolerancia:

            quantidade += 1
            limite = pyo.value(sup if desvio > 0 else inf)

            chave_fpha = _chave_folga_compartilhada(r)

            if chave_fpha is not None and inf is None and sup is not None:

                maior = maiores_violacoes.get(chave_fpha)

                if maior is not None and maior[1] is not r:
                    custo = 0.0

            if manter_folgas:
                registrar_ajuste(r, desvio, custo, limite, limite)
                continue

            # Incorporando relaxações.

            if igualdade:
                inf = sup = realizado
            elif desvio > 0:
                sup = arredondar_superior(realizado)
            else:
                inf = arredondar_inferior(realizado)

            registrar_ajuste(
                r, desvio, custo, limite,
                pyo.value(sup if desvio > 0 else inf)
            )

            familia = r.parent_component().local_name

            if familia in ("hydro_bal", "power_bal"):
                chave = (familia, r.index())
                m.ajustes_balancos[chave] = m.ajustes_balancos.get(chave, 0) + desvio

        # Restaurar todas as restrições, mesmo sem violações.

        if not manter_folgas:
            _definir_linha(r, inf, corpo, sup)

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
       
        fixo = u in getattr(m, "volume_fixo", {})
        reserva = 0.0 if fixo else float(m.v_util[u])
        menor_reserva = reserva
        primeira = None
       
        for t in m.T:
            
            evap = evaporacao.get((u, t.year, t.month), 0.0)
            if fixo:
                reserva = 0.0  # Uma sobra na hora anterior não cobre o déficit atual.
            reserva += 0.0036 * (m.afl[u, t] + m.quso[u, t] - evap)
            menor_reserva = min(menor_reserva, reserva)
            
            if primeira is None and reserva < -1e-6:
                primeira = t
        
        if primeira is not None:
            yield u, primeira, -menor_reserva
