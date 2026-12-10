import pyomo.environ as pyo
import ast
from numbers import Real
from math import isfinite
from functools import lru_cache

UNIDADES_RESTRICOES = {

    # Balanços
    "hydro_bal": "volume",
    "power_bal": "energia",

    # Capacidades físicas
    "vol_limits": "volume",
    "q_limits": "vazao",
    "limite_ger_eng": "vazao",
    "limites_fpha": "energia",
    "potencia_fpha": "energia",
    "limite_grupo_fpha": "energia",
    "gt_limits": "energia",
    "oferta_renovavel": "energia",
    "limites_bomba": "vazao",

    # Restrições operativas
    "hydro_target": "volume",
    "volume_espera": "volume",
    "minimo_bomba": "vazao",
    "minimo_termico": "energia",
    "minimo_renovavel": "energia",
    "rampas_contratos": "energia",
}


UNIDADES_VARIAVEIS = {

    # Volume
    "VARM": "volume",

    # Vazão
    "QTUR": "vazao",
    "QVER": "vazao",
    "QDES": "vazao",
    "QBOM": "vazao",
    "QDEF": "vazao",

    # Potência
    "GHID": "energia",
    "GERH": "energia",
    "GERH_GRUPO": "energia",
    "GERT": "energia",
    "INT": "energia",
    "SAE": "energia",
    "DEMANDA": "energia",
    "RENOVAVEIS": "energia",
    "OFERTA_RENOVAVEL": "energia",
    "CONTRATO": "energia",
}

FATORES_PADRAO = {
    "FATOR_BALANCO_ELETRICO": 50.0,
    "FATOR_BALANCO_HIDRICO": 30.0,
    "FATOR_CAPACIDADE_FISICA": 10.0,
    "FATOR_RESTRICAO_OPERATIVA": 1.0,
}


FATORES_RESTRICOES = {

    # Balanços físicos
    "power_bal": "FATOR_BALANCO_ELETRICO",
    "hydro_bal": "FATOR_BALANCO_HIDRICO",

    # Capacidades físicas
    "vol_limits": "FATOR_CAPACIDADE_FISICA",
    "q_limits": "FATOR_CAPACIDADE_FISICA",
    "limite_ger_eng": "FATOR_CAPACIDADE_FISICA",
    "limites_fpha": "FATOR_CAPACIDADE_FISICA",
    "potencia_fpha": "FATOR_CAPACIDADE_FISICA",
    "limite_grupo_fpha": "FATOR_CAPACIDADE_FISICA",
    "gt_limits": "FATOR_CAPACIDADE_FISICA",
    "oferta_renovavel": "FATOR_CAPACIDADE_FISICA",
    "limites_bomba": "FATOR_CAPACIDADE_FISICA",
}


PENALIDADES_ESPECIFICAS = {
    "limites_fpha": "VIOLACAO_FPHA",
    "equacao_evaporacao": "VIOLACAO_EVAPORACAO",
    "hydro_target": "VIOLACAO_META_VOLUME",
}

def produtibilidades_acumuladas(prod_max, jusantes):

    visitando = set()

    @lru_cache(maxsize=None)
    def acumulada(u):

        if u in visitando:
            raise ValueError(
                f"Ciclo na cascata hidráulica: UHE {u}"
            )

        visitando.add(u)

        try:

            rho = prod_max[u]
            destino = jusantes.get(u)

            if destino in prod_max:
                rho += acumulada(destino)

            return rho

        finally:

            visitando.remove(u)

    return {
        u: acumulada(u)
        for u in prod_max
    }


def calcular_produtibilidade_referencia(m):

    from .jusante import nivel_montante
    from .variaveis import queda_liquida

    prod_max = {}

    for u in m.uhe:

        volume = pyo.value(m.volmax[u])

        montante = nivel_montante(m, u, volume)

        jusante = pyo.value(m.jusmed[u])

        altura_bruta = montante - jusante

        altura_liquida = max(
            0.0,
            queda_liquida(m, u, altura_bruta)
        )

        prod_max[u] = (
            pyo.value(m.prod[u]) * altura_liquida
        )

    jusantes = {
        origem: destino
        for destino in m.uhe
        for origem in m.uhe_mont[destino]
    }

    prod_acum = produtibilidades_acumuladas(
        prod_max,
        jusantes
    )

    rho_ref = max(
        prod_acum.values(),
        default=0.0
    )

    return rho_ref, prod_max, prod_acum

def calcular_referencias(penalidades, rho_ref):

    """Calcula as referências econômicas das folgas."""

    deficit = penalidades["DEFICIT"]

    operativa = penalidades.get(
        "FOLGA_OPERATIVA", deficit
    )

    energia = max(deficit, operativa)

    if not isfinite(energia) or energia <= 0:
        raise ValueError(
            "Referência energética deve ser finita e positiva"
        )

    # Estudos exclusivamente energéticos.
    if rho_ref is None:
        return {"energia": energia}

    if not isfinite(rho_ref) or rho_ref <= 0:
        raise ValueError(
            "Produtibilidade de referência deve ser finita e positiva"
        )

    vazao = energia * rho_ref
    volume = vazao / 0.0036

    return {
        "energia": energia,
        "vazao": vazao,
        "volume": volume,
    }

def inferir_unidade_expressao(expressao):

    """Identifica a unidade de expressões homogêneas."""

    arvore = ast.parse(
        expressao.strip(),
        mode="eval"
    )

    unidades = set()

    for no in ast.walk(arvore):

        if not isinstance(no, ast.Call):
            continue

        if not isinstance(no.func, ast.Name):
            return None

        unidade = UNIDADES_VARIAVEIS.get(no.func.id)

        if unidade is None:
            return None

        unidades.add(unidade)

    if len(unidades) == 1:
        return next(iter(unidades))

    return None


def unidade_restricao_declarada(declaracao):

    unidade = declaracao.get("UNIDADE_FOLGA")

    if unidade is not None:

        if unidade not in ("energia", "vazao", "volume"):

            raise ValueError(
                f"UNIDADE_FOLGA inválida: {unidade!r}"
            )

        return unidade

    return inferir_unidade_expressao(
        declaracao["EXPR"]
    )


def unidade_restricao(componente):

    nome = componente.local_name

    if nome in UNIDADES_RESTRICOES:

        return UNIDADES_RESTRICOES[nome]

    unidade = getattr(
        componente,
        "unidade_folga",
        None
    )

    if unidade is not None:
        return unidade

    if getattr(componente, "origem", None) == "elec_res":
        return "energia"

    return None

def fator_restricao(componente, penalidades):

    nome = componente.local_name

    chave = FATORES_RESTRICOES.get(
        nome,
        "FATOR_RESTRICAO_OPERATIVA"
    )

    fator = penalidades.get(
        chave,
        FATORES_PADRAO[chave]
    )
    
    if (
        not isinstance(fator, Real)
        or isinstance(fator, bool)
        or not isfinite(fator)
        or fator < 1
    ):

        raise ValueError(
            f"{chave} deve ser finito "
            "e maior ou igual a 1"
        )

    return float(fator)

def custo_folga(componente, penalidades, referencias):

    """Determina o custo unitário da violação."""

    nome = componente.local_name

    # Prioridade 1: custo declarado individualmente.
    custo = getattr(
        componente,
        "custo_folga",
        None
    )

    # Prioridade 2: penalidade específica.
    if custo is None:

        chave = PENALIDADES_ESPECIFICAS.get(nome)

        if chave is not None:
            custo = penalidades.get(chave)

    # Prioridade 3: metodologia automática.
    if custo is None:

        unidade = unidade_restricao(componente)

        if unidade is None:

            raise ValueError(
                f"Unidade de folga indeterminada "
                f"para {nome}. Informe UNIDADE_FOLGA "
                "ou CUSTO_FOLGA."
            )

        fator = fator_restricao(
            componente,
            penalidades
        )

        if unidade not in referencias:

            raise ValueError(
                f"Referência {unidade} indisponível "
                f"para {nome}. Informe CUSTO_FOLGA."
            )

        custo = referencias[unidade] * fator

    if (
        not isinstance(custo, Real)
        or isinstance(custo, bool)
        or not isfinite(custo)
        or custo <= 0
    ):

        raise ValueError(
            f"Penalidade inválida para {nome}: {custo}"
        )

    return custo

def referencias_modelo(m, penalidades):

    rho_ref = None

    if hasattr(m, "uhe") and len(m.uhe) > 0:

        rho, _, _ = calcular_produtibilidade_referencia(m)

        if rho > 0:
            rho_ref = rho

    return calcular_referencias(
        penalidades,
        rho_ref
    )