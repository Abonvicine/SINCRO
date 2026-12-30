"""Limites horários de turbinamento segundo a seção 9.16 do DESSEM 22."""

from math import isfinite

from .regularizacao import volume_em
import pyomo.environ as pyo
from sincro.dados.alteracoes import hidro, estados
from .diagnostico import arredondar_linha

from .jusante import cota_canal, cota_operativa, nivel_montante, nivel_reservatorio_jusante, vazao_canal
from .variaveis import queda_liquida

TOLERANCIA_ENGOLIMENTO = 0.1  # m³/s por UHE e hora

def criar_engolimento(m, cadastro):
    m.hef_eng = {}
    m.expoente_eng = {}
    m.alturas_efetivas = {}
    grupos = set()
    for u in m.uhe:
        for cad in estados(cadastro,u):
            ativos = [i for i in m.len_vec if cad.get(f"MAQ{i}",m.maq[u,i]) > 0]
            if not ativos:
                continue
            expoente = cad.get("FATOR_ENG")
            if expoente is None or not isfinite(expoente) or expoente <= 0:
                raise ValueError(f"UHE {u}: FATOR_ENG inválido ({expoente})")
            for i in ativos:
                for nome,param in (("HEF",m.hef),("QEF",m.qef),("POTEF",m.potef)):
                    valor = cad.get(f"{nome}{i}",param[u,i])
                    if not isfinite(valor) or valor <= 0:
                        raise ValueError(f"UHE {u}, grupo {i}: {nome} deve ser positivo")
                grupos.add((u,i))
            if cad.get("PROD_ESP",m.prod[u]) <= 0:
                raise ValueError(f"UHE {u}: PROD_ESP deve ser positivo")
            unidades = sum(cad.get(f"MAQ{i}",m.maq[u,i]) for i in ativos)
            altura = sum(cad.get(f"MAQ{i}",m.maq[u,i]) * cad.get(f"HEF{i}",m.hef[u,i]) for i in ativos) / unidades
            m.alturas_efetivas[id(cad)] = altura
            m.hef_eng.setdefault(u,altura)
            m.expoente_eng.setdefault(u,expoente)
    m.grupos_eng = pyo.Set(dimen=2, initialize=sorted(grupos))

    def inicial(m, u, i, t):
        volume = m.volmin[u] + m.v_util[u]
        jusante = m.hjus_ref[u] if u in getattr(m,"curvas_jus",{}) else hidro(m,"CFUGAMED",u,t,m.jusmed[u])
        altura = max(0, queda_liquida(m,u,nivel_montante(m,u,volume,t)-jusante,t))
        return limite_maquina(m,u,i,altura,t)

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
    jusante = cota_operativa(m, u, t) if hasattr(m, "curvas_jus") else hidro(m,"CFUGAMED",u,t,m.jusmed[u])
    bruta = nivel_montante(m, u, volume,t) - jusante
    return max(0.0, queda_liquida(m, u, bruta,t))


def capacidades_maquina(m, u, i, altura, t, sem_queda=0):
    if not altura or not hidro(m,f"MAQ{i}",u,t,m.maq[u,i]):
        return 0.0, sem_queda
    hef = m.hef_eng[u]
    if u in getattr(m,"vigencias_uhe",{}):
        hef = m.alturas_efetivas[id(m.cadastro_uhe.em(u,t))]
    expoente = hidro(m,"FATOR_ENG",u,t,m.expoente_eng[u])
    turbina = hidro(m,f"QEF{i}",u,t,m.qef[u,i]) * (altura / hef) ** expoente
    gerador = hidro(m,f"POTEF{i}",u,t,m.potef[u,i]) / (hidro(m,"PROD_ESP",u,t,m.prod[u]) * altura)
    return turbina, gerador


def limite_maquina(m, u, i, altura, t=None):
    return min(capacidades_maquina(m,u,i,altura,t))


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
            final = pyo.value(volume_em(m, u, t))
            altura = altura_eng(m, u, (anterior + final) / 2, t)
            anterior = final
            desvio = 0.0
            limites = {}
            for i in grupos:
                chave = (u, i, t)
                limites[chave] = limite_maquina(m, u, i, altura,t)
                aplicado = limite_aplicado(m, chave)
                desvio += hidro(m,f"MAQ{i}",u,t,m.maq[u,i]) * abs(limites[chave] - aplicado)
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
            final = pyo.value(volume_em(m, u, t))
            volume = (anterior + final) / 2
            anterior = final
            if (u, t) not in pendentes:
                continue
            montante = nivel_montante(m, u, volume,t)
            q = vazao_canal(m, u, t)
            passo = m.qref_eng.get((u, t), 0) - q
            if abs(passo) < 0.01:
                passo = 0.01
            curva = m.curvas_jus.get(u)
            nivel = nivel_reservatorio_jusante(m, u, t)
            alturas = []
            for vazao in (q, q + passo):
                jus = cota_canal(curva, vazao, nivel) if curva else hidro(m,"CFUGAMED",u,t,m.jusmed[u])
                alturas.append(max(0, queda_liquida(m, u, montante - jus,t)))
            jus = cota_canal(curva, q, nivel) if curva else hidro(m,"CFUGAMED",u,t,m.jusmed[u])
            alturas.append(max(0, queda_liquida(m, u, nivel_montante(m, u, volume + 0.01,t) - jus,t)))
            # As três alturas amostram a referência, uma perturbação na vazão
            # e outra no volume. As secantes entram no próximo PL como termos
            # lineares separados para a capacidade da turbina e a do gerador.
            delta_q = m.fator_q_fpha[u] * m.u[u, t] + m.qlat_fpha[u, t] - q
            delta_v = m.volume_medio_fpha[u, t] - volume
            for i in m.len_vec:
                k = u, i, t
                if (u, i) in m.grupos_eng:
                    turb, ger = zip(*(capacidades_maquina(m,u,i,h,t,m.q_maq[k].ub) for h in alturas))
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
