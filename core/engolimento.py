"""Limites horários de turbinamento segundo a seção 9.16 do DESSEM 22."""

from math import isfinite

import pyomo.environ as pyo
from .diagnostico import arredondar_linha

from .jusante import cota_canal, cota_operativa, nivel_montante, nivel_reservatorio_jusante, vazao_canal
from .variaveis import queda_liquida

TOLERANCIA_ENGOLIMENTO = 0.1  # m³/s por UHE e hora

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
    if getattr(m, "grupos_fpha", ()) and hasattr(m, "curvas_jus"):
        m.qref_eng = {}
        def limite_inicial(m, u, i, t):
            return m.qmax_maq[u, i, t].value
        m.limite_eng_local = pyo.Expression(m.grupos_fpha, m.T, rule=limite_inicial)
        m.limite_ger_local = pyo.Expression(m.grupos_fpha, m.T, rule=limite_inicial)
        m.limite_ger_eng = pyo.Constraint(m.grupos_fpha, m.T, rule=lambda m, u, i, t:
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
    if hasattr(m, "limite_eng_local") and chave in m.limite_eng_local:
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
            limites = {}
            for i in grupos:
                chave = (u, i, t)
                limites[chave] = limite_maquina(m, u, i, altura)
                aplicado = limite_aplicado(m, chave)
                desvio += m.maq[u, i] * abs(limites[chave] - aplicado)
            if desvio > TOLERANCIA_ENGOLIMENTO:
                novos.update(limites)
            desvio_max = max(desvio_max, desvio)
    return novos, desvio_max


def atualizar_limites_locais(m, novos):
    """Linearização sucessiva em Qjus para os PLs com FPHA (m³/s por m³/s)."""
    pendentes = {(u, t) for u, i, t in novos}
    for u in m.uhe_fpha:
        anterior = m.volmin[u] + m.v_util[u]
        for t in m.T:
            final = m.v[u, t].value
            volume = (anterior + final) / 2
            anterior = final
            if (u, t) not in pendentes:
                continue
            montante = nivel_montante(m, u, volume)
            q = vazao_canal(m, u, t)
            passo = m.qref_eng.get((u, t), 0) - q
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
            # As três alturas amostram a referência, uma perturbação na vazão
            # e outra no volume. As secantes entram no próximo PL como termos
            # lineares separados para a capacidade da turbina e a do gerador.
            delta_q = m.fator_q_fpha[u] * m.u[u, t] + m.qlat_fpha[u, t] - q
            delta_v = m.volume_medio_fpha[u, t] - volume
            for i in m.len_vec:
                k = u, i, t
                if (u, i) in m.grupos_eng:
                    turb = [m.qef[u, i] * (h / m.hef_eng[u]) ** m.expoente_eng[u] for h in alturas]
                    ger = [m.potef[u, i] / (m.prod[u] * h) if h > 0 else m.q_maq[k].ub for h in alturas]
                    m.qmax_maq[k] = turb[0]
                    m.limite_eng_local[k] = _limite_linear(turb, passo, delta_q, delta_v)
                    m.limite_ger_local[k] = _limite_linear(ger, passo, delta_q, delta_v)
                    for nome in ("q_limits", "limite_ger_eng"):
                        chave = (nome, u, i, t)
                        if chave in getattr(m, "corpos_eng_originais", ()):
                            corpo = m.corpos_eng_originais[chave]
                            m.linhas_eng_arredondadas[chave] = arredondar_linha(corpo, 1)
            m.qref_eng[u, t] = q


def _limite_linear(limites, passo_q, delta_q, delta_v):
    # Cada iteração publica a expressão com os coeficientes numéricos vigentes.
    base, com_vazao, com_volume = limites
    expressao = base
    if com_vazao != base:
        expressao += ((com_vazao - base) / passo_q) * delta_q
    if com_volume != base:
        expressao += ((com_volume - base) / 0.01) * delta_v
    return expressao
