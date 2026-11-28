"""Limites horários de turbinamento segundo a seção 9.16 do DESSEM 22."""

from math import isfinite

import pyomo.environ as pyo

from .jusante import cota_canal, cota_operativa, nivel_montante, nivel_reservatorio_jusante, vazao_canal
from .variaveis import queda_liquida


def criar_engolimento(m, cadastro):
    grupos = [(u, i) for u in m.uhe for i in m.len_vec if m.maq[u, i] > 0]
    m.grupos_eng = pyo.Set(dimen=2, initialize=grupos)
    m.hef_eng = {}
    m.expoente_eng = {}
    for u in m.uhe:
        ativos = [i for i in m.len_vec if (u, i) in m.grupos_eng]
        if not ativos:
            continue
        expoente = cadastro[u].get("FATOR_ENG")
        if expoente is None or not isfinite(expoente) or expoente <= 0:
            raise ValueError(f"UHE {u}: FATOR_ENG inválido ({expoente})")
        for i in ativos:
            for parametro in (m.hef, m.qef, m.potef):
                if not isfinite(parametro[u, i]) or parametro[u, i] <= 0:
                    raise ValueError(f"UHE {u}, grupo {i}: {parametro.name} deve ser positivo")
        if not isfinite(m.prod[u]) or m.prod[u] <= 0:
            raise ValueError(f"UHE {u}: PROD_ESP deve ser positivo")
        unidades = sum(m.maq[u, i] for i in ativos)
        m.hef_eng[u] = sum(m.maq[u, i] * m.hef[u, i] for i in ativos) / unidades
        m.expoente_eng[u] = expoente

    def inicial(m, u, i, t):
        return limite_maquina(m, u, i, altura_eng(m, u, m.volmin[u] + m.v_util[u]))

    m.qmax_maq = pyo.Param(m.grupos_eng, m.T, mutable=True, initialize=inicial)
    if hasattr(m, "qlat_fpha") and hasattr(m, "curvas_jus"):
        m.qref_eng = pyo.Param(m.uhe, m.T, mutable=True, initialize=0)
        m.vref_eng = pyo.Param(m.uhe, m.T, mutable=True, initialize=0)
        m.grad_vol_turb = pyo.Param(m.grupos_eng, m.T, mutable=True, initialize=0)
        m.grad_vol_ger = pyo.Param(m.grupos_eng, m.T, mutable=True, initialize=0)
        m.grad_eng = pyo.Param(m.grupos_eng, m.T, mutable=True, initialize=0)
        m.qger_eng = pyo.Param(m.grupos_eng, m.T, mutable=True, initialize=inicial)
        m.grad_ger = pyo.Param(m.grupos_eng, m.T, mutable=True, initialize=0)

        def limite_local(m, u, i, t):
            canal = m.fator_q_fpha[u] * m.u[u, t] + m.qlat_fpha[u, t]
            return (m.qmax_maq[u, i, t] + m.grad_eng[u, i, t] * (canal - m.qref_eng[u, t])
                    + m.grad_vol_turb[u, i, t] * (m.volume_medio_fpha[u, t] - m.vref_eng[u, t]))
        m.limite_eng_local = pyo.Expression(m.grupos_eng, m.T, rule=limite_local)
        def gerador(m, u, i, t):
            canal = m.fator_q_fpha[u] * m.u[u, t] + m.qlat_fpha[u, t]
            return (m.qger_eng[u, i, t] + m.grad_ger[u, i, t] * (canal - m.qref_eng[u, t])
                    + m.grad_vol_ger[u, i, t] * (m.volume_medio_fpha[u, t] - m.vref_eng[u, t]))
        m.limite_ger_local = pyo.Expression(m.grupos_eng, m.T, rule=gerador)
        m.limite_ger_eng = pyo.Constraint(m.grupos_eng, m.T, rule=lambda m, u, i, t:
            m.q_maq[u, i, t] <= m.limite_ger_local[u, i, t])


def altura_eng(m, u, volume, t=None):
    jusante = cota_operativa(m, u, t) if hasattr(m, "curvas_jus") else m.jusmed[u]
    bruta = nivel_montante(m, u, volume) - jusante
    return max(0.0, queda_liquida(m, u, bruta))


def limite_maquina(m, u, i, altura):
    if altura == 0:
        return 0.0
    turbina = m.qef[u, i] * (altura / m.hef_eng[u]) ** m.expoente_eng[u]
    gerador = m.potef[u, i] / (m.prod[u] * altura)
    return min(turbina, gerador)


def limite_aplicado(m, chave):
    if hasattr(m, "grad_eng"):
        return min(pyo.value(m.limite_eng_local[chave]), pyo.value(m.limite_ger_local[chave]))
    return m.qmax_maq[chave].value


def recalcular_limites(m):
    """Compara o limite aplicado ao recalculado no volume médio da solução."""
    novos = {}
    desvio_max = 0.0
    for u in m.hef_eng:
        anterior = m.volmin[u] + m.v_util[u]
        grupos = [i for i in m.len_vec if (u, i) in m.grupos_eng]
        for t in m.T:
            final = pyo.value(m.v[u, t])
            altura = altura_eng(m, u, (anterior + final) / 2, t)
            anterior = final
            desvio = 0.0
            for i in grupos:
                chave = (u, i, t)
                novos[chave] = limite_maquina(m, u, i, altura)
                aplicado = limite_aplicado(m, chave)
                desvio += m.maq[u, i] * abs(novos[chave] - aplicado)
            desvio_max = max(desvio_max, desvio)
    return novos, desvio_max


def atualizar_limites_locais(m):
    """Linearização sucessiva em Qjus para os PLs com FPHA (m³/s por m³/s)."""
    for u in m.hef_eng:
        anterior = m.volmin[u] + m.v_util[u]
        for t in m.T:
            final = m.v[u, t].value
            volume = (anterior + final) / 2
            montante = nivel_montante(m, u, volume)
            anterior = final
            q = vazao_canal(m, u, t)
            passo = m.qref_eng[u, t].value - q
            if abs(passo) < 0.01:
                passo = 0.01
            curva = m.curvas_jus.get(u)
            nivel = nivel_reservatorio_jusante(m, u, t)
            alturas = []
            for vazao in (q, q + passo):
                jus = cota_canal(curva, vazao, nivel) if curva else m.jusmed[u]
                alturas.append(max(0, queda_liquida(m, u, montante - jus)))
            jus = cota_canal(curva, q, nivel) if curva else m.jusmed[u]
            alturas.append(max(0, queda_liquida(m, u, nivel_montante(m, u, volume + 0.01) - jus)))
            for i in m.len_vec:
                k = u, i, t
                if (u, i) in m.grupos_eng:
                    turb = [m.qef[u, i] * (h / m.hef_eng[u]) ** m.expoente_eng[u] for h in alturas]
                    ger = [m.potef[u, i] / (m.prod[u] * h) if h > 0 else m.q_maq[k].ub for h in alturas]
                    m.qmax_maq[k] = turb[0]
                    m.grad_eng[k] = (turb[1] - turb[0]) / passo
                    m.qger_eng[k] = ger[0]
                    m.grad_ger[k] = (ger[1] - ger[0]) / passo
                    m.grad_vol_turb[k] = (turb[2] - turb[0]) / 0.01
                    m.grad_vol_ger[k] = (ger[2] - ger[0]) / 0.01
            m.qref_eng[u, t] = q
            m.vref_eng[u, t] = volume
