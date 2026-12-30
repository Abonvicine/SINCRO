
"""Evaporação líquida do reservatório."""

from calendar import monthrange
from math import isfinite
from numbers import Real

from numpy.polynomial.polynomial import polyder, polyval
from .regularizacao import volume_em
import pyomo.environ as pyo


def criar_evaporacao(m, sist):
    """Aproxima a área por uma única reta em torno do armazenamento inicial."""

    area_ref = {}
    derivada_area = {}
    limites = {}

    ativas = [
        u for u in m.uhe
        if sist["uhe_init"][u].get("HABILITA_EVAPORACAO", True)
    ]

    # Linearização da área dos reservatórios.

    def geometria(uhe, cadastro):

        for campo in (
            f"{prefixo}{i}"
            for prefixo in ("PCV", "PAC")
            for i in range(5)
        ):
            if not isinstance(cadastro.get(campo), Real) or not isfinite(cadastro[campo]):
                raise ValueError(
                    f"sistema/cadastro_uhe.yaml, UHE {uhe}: "
                    f"{campo} ausente ou inválido"
                )

        pcv = [cadastro[f"PCV{i}"] for i in range(5)]
        pac = [cadastro[f"PAC{i}"] for i in range(5)]

        inicial = m.volmin[uhe] + m.v_util[uhe]

        cota = polyval(inicial, pcv)
        area = polyval(cota, pac)

        inclinacao = (
            polyval(cota, polyder(pac))
            * polyval(inicial, polyder(pcv))
        )

        if not isfinite(area) or not isfinite(inclinacao):
            raise ValueError(
                f"UHE {uhe}: geometria de evaporação "
                "inválida no volume inicial"
            )

        # Calibração da linearização para evitar áreas negativas
        # dentro dos limites operativos originais do reservatório.

        area = max(0.0, area)

        vmin = cadastro.get("VOLMIN", m.volmin[uhe])
        vmax = cadastro.get("VOLMAX", m.volmax[uhe])

        if inicial > vmin:
            inclinacao = min(
                inclinacao,
                area / (inicial - vmin)
            )

        if inicial < vmax:
            inclinacao = max(
                inclinacao,
                -area / (vmax - inicial)
            )


        extremos = [
            area + inclinacao * (v - inicial)
            for v in (vmin, vmax, inicial)
        ]

        return float(area), float(inclinacao), (min(extremos), max(extremos))

    geometrias = {}
    for uhe in ativas:
        area_ref[uhe], derivada_area[uhe], limites[uhe] = geometria(uhe, sist["uhe"][uhe])
        for cad in getattr(sist["uhe"], "vigencias", {}).get(uhe, ((), ()))[1]:
            geometrias[id(cad)] = geometria(uhe, cad)

    # Parâmetros da área linearizada.

    m.area_evap_ref = pyo.Param(
        m.uhe,
        initialize=area_ref,
        default=0.0,
        within=pyo.NonNegativeReals
    )

    m.darea_evap_dv = pyo.Param(
        m.uhe,
        initialize=derivada_area,
        default=0.0,
        within=pyo.Reals
    )

    # Conversão dos coeficientes mensais de evaporação.
    # 1 mm sobre 1 km² corresponde a 1000 m³.

    fatores = {}

    for ano, mes in sorted({(t.year, t.month) for t in m.T}):

        horas_mes = 24 * monthrange(ano, mes)[1]

        for uhe in ativas:

            coef = sist["uhe"][uhe].get(f"EVAPM{mes}")

            if not isinstance(coef, Real) or not isfinite(coef):
                raise ValueError(
                    f"UHE {uhe}: coeficiente EVAPM{mes} inválido"
                )

            fatores[uhe, ano, mes] = coef / (3.6 * horas_mes)

    # Vazão mínima evaporada para diagnóstico de inviabilidades.

    m.qevap_min_mes = {
        chave: min(
            fator * max(0.0, area)
            for area in limites[chave[0]]
        )
        for chave, fator in fatores.items()
    }

    # Sinal da evaporação líquida mensal.

    m.sinal_evap_mes = {
        chave: (1 if fator > 0 else -1)
        for chave, fator in fatores.items()
        if fator != 0 and limites[chave[0]][1] > 0
    }

    # Área linearizada em função do volume médio do estágio.

    def area_linear(m, uhe, t):

        inicial = m.volmin[uhe] + m.v_util[uhe]

        anterior = (
            inicial
            if t == m.T.first()
            else volume_em(m, uhe, m.T.prev(t))
        )

        media = (anterior + volume_em(m, uhe, t)) / 2

        if uhe in getattr(m,"vigencias_uhe",{}):
            area, derivada, _ = geometrias[id(m.cadastro_uhe.em(uhe,t))]
            return area + derivada * (media - inicial)

        return (
            m.area_evap_ref[uhe]
            + m.darea_evap_dv[uhe] * (media - inicial)
        )

    # Vazão evaporada em m³/s.

    def vazao_evaporada(m, uhe, t):

        fator = fatores.get((uhe, t.year, t.month), 0.0)

        if uhe in getattr(m,"vigencias_uhe",{}) and uhe in ativas:
            fator = m.cadastro_uhe.em(uhe,t)[f"EVAPM{t.month}"] / (3.6 * 24 * monthrange(t.year,t.month)[1])

        return fator * area_linear(m, uhe, t) if fator else 0.0

    # Expressão linear da evaporação.

    m.qevap_calculada = pyo.Expression(
        m.uhe,
        m.T,
        rule=vazao_evaporada
    )

    # Evaporação diretamente incorporada ao balanço hídrico,
    # sem variáveis auxiliares ou restrições de igualdade.

    m.qevap = pyo.Expression(
        m.uhe,
        m.T,
        rule=lambda m, u, t: m.qevap_calculada[u, t]
    )
