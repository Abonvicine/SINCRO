from sincro.dados.alteracoes import hidro
from datetime import timedelta
from .regularizacao import volume_em
import pyomo.environ as pyo

"""Canal de fuga por trechos e famílias"""

def selecionar(x, limite, abaixo, acima):
    return abaixo if x <= limite else acima

def cota_familia(trechos, vazao):
    minimo, maximo = trechos[0][0], trechos[-1][1]
    q = selecionar(vazao, minimo, minimo, selecionar(vazao, maximo, vazao, maximo))
    h = None
    for _, limite, a0, a1, a2, a3, a4 in reversed(trechos):
        trecho = (((a4 * q + a3) * q + a2) * q + a1) * q + a0
        h = trecho if h is None else selecionar(q, limite, trecho, h)
    return h

def cota_interpolada(curva, vazao, nivel_jusante):
    familias = curva["familias"]
    if nivel_jusante is None:
        return cota_familia(familias[0]["trechos"], vazao)
    superior = familias[-1]
    h_sup = cota_familia(superior["trechos"], vazao)
    h = h_sup
    for inferior in reversed(familias[:-1]):
        h_inf = cota_familia(inferior["trechos"], vazao)
        peso = (nivel_jusante - inferior["hjus_ref"]) / (superior["hjus_ref"] - inferior["hjus_ref"])
        h = selecionar(nivel_jusante, superior["hjus_ref"], h_inf + peso * (h_sup - h_inf), h)
        superior, h_sup = inferior, h_inf
    return selecionar(nivel_jusante, superior["hjus_ref"], h_sup, h)


def corrigir_afogamento(cota_livre, nivel_jusante, habilitado):
    """piso físico do canal de fuga."""
    if habilitado and nivel_jusante is not None:
        return selecionar(cota_livre, nivel_jusante, nivel_jusante, cota_livre)
    return cota_livre


def cota_canal(curva, vazao, nivel_jusante):
    livre = cota_interpolada(curva, vazao, nivel_jusante)
    return corrigir_afogamento(livre, nivel_jusante, curva["afogamento_explicito"])


def nivel_montante(m, u, volume, t=None):
    return sum(hidro(m,f"PCV{grau}",u,t,coef) * volume**grau for grau, coef in enumerate(m.pcv[u]))


def volume_medio(m, u, t):
    anterior = (m.volmin[u] + m.v_util[u] if t == m.T.first()
                else pyo.value(volume_em(m, u, t - timedelta(hours=1))))
    return (anterior + pyo.value(volume_em(m, u, t))) / 2

def nivel_reservatorio_jusante(m, u, t):
    destino = hidro(m,"JUSANTE",u,t,m.destino_jus[u])
    if destino in m.uhe:
        vol = m.volmin[destino] + m.v_util[destino] if t is None else volume_medio(m, destino, t)
        return nivel_montante(m, destino, vol,t)
    return None

def cota_operativa(m, u, t=None):
    if u not in m.curvas_jus:
        return hidro(m,"CFUGAMED",u,t,m.jusmed[u])
    nivel = nivel_reservatorio_jusante(m, u, t)
    q = m.vazao_ref_jus[u] if t is None else vazao_canal(m, u, t)
    return cota_canal(m.curvas_jus[u], q, nivel)

def diagnostico_canal(m, u, t):
    q = vazao_canal(m, u, t)
    nivel = nivel_reservatorio_jusante(m, u, t)
    curva = m.curvas_jus.get(u)
    habilitado = bool(curva and curva["afogamento_explicito"])
    livre = cota_interpolada(curva, q, nivel) if curva else hidro(m,"CFUGAMED",u,t,m.jusmed[u])
    efetiva = corrigir_afogamento(livre, nivel, habilitado)
    return {"q_canal_m3s": q, "hjus_operativa_m": efetiva, "hjus_referencia_m": m.hjus_ref[u],
            "curva_jusante": curva is not None, "afogamento_habilitado": habilitado,
            "hjus_sem_afogamento_m": livre, "nivel_reservatorio_jusante_m": nivel,
            "correcao_afogamento_m": efetiva - livre if habilitado and nivel is not None else None}

def vazao_canal(m, u, t):
    if u in getattr(m, "uhe_fpha", ()):
        return pyo.value(m.fator_q_fpha[u] * m.u[u, t] + m.qlat_fpha[u, t])
    return pyo.value(m.u[u, t]) + (m.s[u, t].value if hidro(m,"VERT_CFUGA",u,t,m.vert_cfuga[u]) else 0)

def preparar_jusante(m, sist):
    dados = sist["poli_jusante"]
    explicito = sist["config"].get("HABILITA_AFOGAMENTO_EXPLICITO", True)
    m.curvas_jus = {
        u: {"afogamento_explicito": explicito and dados[u]["afogamento_explicito"],
            "familias": sorted(dados[u]["familias"].values(), key=lambda f: f["hjus_ref"])}
        for u in m.uhe if u in dados
    }
    m.destino_jus = {u: sist["uhe"][u]["JUSANTE"] for u in m.uhe}
    m.vert_cfuga = {u: sist["uhe"][u]["VERT_CFUGA"] for u in m.uhe}
    hora = m.T.first() - timedelta(hours=1)
    m.vazao_ref_jus = {}
    for u in m.curvas_jus:
        nominal = sum(m.maq[u, i] * m.qef[u, i] for i in m.len_vec)
        q = m.qd_ant[u, hora] if (u, hora) in m.qd_ant.index_set() else 0
        m.vazao_ref_jus[u] = q if m.vert_cfuga[u] else min(q, nominal)
        if u in getattr(m, "uhe_fpha", ()):
            influencia = (sist["dados_fpha"].get("influencias") or {}).get(u, {})
            turb = min(q, nominal)
            ks = influencia.get("vertimento", int(m.vert_cfuga[u]))
            ref = m.fator_q_fpha[u] * turb + ks * (q - turb)
            ref += sum(f * m.afl[j, m.T.first()] for j, f in influencia.get("incrementais", {}).items())
            ref += sum(f * m.qd_ant[j, hora] for j, f in influencia.get("defluencias", {}).items()
                       if (j, hora) in m.qd_ant.index_set())
            m.vazao_ref_jus[u] = ref
    m.hjus_ref = {u: cota_operativa(m, u) for u in m.uhe}
