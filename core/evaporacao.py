"""Evaporação líquida do reservatório"""

from calendar import monthrange
from math import isfinite
from numbers import Real

from numpy.polynomial.polynomial import polyder, polyval
import pyomo.environ as pyo

def criar_evaporacao(m, sist):
    """Constrói a tangente de área no armazenamento inicial, para uso no balanço linear."""
    area_ref = {}
    derivada_area = {}
    limites = {}
    ativas = [u for u in m.uhe if sist["uhe_init"][u].get("HABILITA_EVAPORACAO", True)]
    for uhe in m.uhe:
        if m.volmax[uhe] < m.volmin[uhe]:
            raise ValueError(f"UHE {uhe}: volume máximo inferior ao mínimo")
    for uhe in ativas:
        cadastro = sist["uhe"][uhe]
        for campo in (f"{prefixo}{i}" for prefixo in ("PCV", "PAC") for i in range(5)):
            if not isinstance(cadastro.get(campo), Real) or not isfinite(cadastro[campo]):
                raise ValueError(f"cadastro_uhe.xlsx, UHE {uhe}: {campo} ausente ou inválido")
        pcv = [cadastro[f"PCV{i}"] for i in range(5)]
        pac = [cadastro[f"PAC{i}"] for i in range(5)]
        inicial = m.volmin[uhe] + m.v_util[uhe]
        cota = polyval(inicial, pcv)
        area = polyval(cota, pac)
        inclinacao = polyval(cota, polyder(pac)) * polyval(inicial, polyder(pcv))
        if not isfinite(area) or not isfinite(inclinacao):
            raise ValueError(f"UHE {uhe}: geometria de evaporação inválida no volume inicial")
        area_ref[uhe] = float(area)
        derivada_area[uhe] = float(inclinacao)
        extremos = [area + inclinacao * (v - inicial) for v in (m.volmin[uhe], m.volmax[uhe], inicial)]
        limites[uhe] = min(extremos), max(extremos)

    m.area_evap_ref = pyo.Param(m.uhe, initialize=area_ref, default=0.0, within=pyo.Reals)
    m.darea_evap_dv = pyo.Param(m.uhe, initialize=derivada_area, default=0.0, within=pyo.Reals)
    # 1 mm sobre 1 km² = 1000 m³. Dividir pelas horas do mês e por 3,6 dá m³/s.
    fatores = {}
    for ano, mes in sorted({(t.year, t.month) for t in m.T}):
        horas_mes = 24 * monthrange(ano, mes)[1]
        for uhe in ativas:
            coef = sist["uhe"][uhe].get(f"EVAPM{mes}")
            if not isinstance(coef, Real) or not isfinite(coef):
                raise ValueError(f"UHE {uhe}: coeficiente EVAPM{mes} inválido")
            fatores[uhe, ano, mes] = coef / (3.6 * horas_mes)

    # Limite inferior válido também para coeficientes mensais negativos.
    m.qevap_min_mes = {
        chave: min(fator * max(0.0, area) for area in limites[chave[0]])
        for chave, fator in fatores.items()
    }

    m.sinal_evap_mes = {k: (1 if f > 0 else -1) for k, f in fatores.items()
                        if f != 0 and limites[k[0]][1] > 0}

    def area_linear(m, uhe, t):
        inicial = m.volmin[uhe] + m.v_util[uhe]
        anterior = inicial if t == m.T.first() else m.v[uhe, m.T.prev(t)]
        media = (anterior + m.v[uhe, t]) / 2
        return m.area_evap_ref[uhe] + m.darea_evap_dv[uhe] * (media - inicial)

    # Se a tangente cruza zero, impor exatamente A = max(0, tangente) no despacho.
    cruzamentos = [(u, t) for u in ativas if limites[u][0] < 0 < limites[u][1]
                   for t in m.T if fatores[u, t.year, t.month] != 0]
    m.area_evap_tangente = pyo.Expression(cruzamentos, rule=area_linear)
    m.area_evap_positiva = pyo.Var(cruzamentos, domain=pyo.Binary)
    m.area_evap_recortada = pyo.Var(cruzamentos, domain=pyo.NonNegativeReals)
    m.limites_area_evap = pyo.ConstraintList()
    for u, t in cruzamentos:
        reta = m.area_evap_tangente[u, t]
        minimo, maximo = limites[u]
        area_efetiva = m.area_evap_recortada[u, t]
        positivo = m.area_evap_positiva[u, t]
        m.limites_area_evap.add(area_efetiva >= reta)
        m.limites_area_evap.add(area_efetiva <= maximo * positivo)
        m.limites_area_evap.add(area_efetiva <= reta - minimo * (1 - positivo))

    def vazao_evaporada(m, uhe, t):
        if uhe not in limites:
            return 0.0
        fator = fatores[uhe, t.year, t.month]
        if limites[uhe][1] <= 0 or fator == 0:
            return 0.0
        if limites[uhe][0] >= 0:
            return fator * area_linear(m, uhe, t)
        return fator * m.area_evap_recortada[uhe, t]

    m.qevap = pyo.Expression(m.uhe, m.T, rule=vazao_evaporada)
