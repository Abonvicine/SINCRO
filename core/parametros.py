from bisect import bisect_left, bisect_right
from math import isfinite
from numbers import Real
from sincro.dados.alteracoes import vigente
import numpy as np
import pyomo.environ as pyo

"""Conversão dos cadastros e das séries do estudo em parâmetros do modelo."""

def _series(m, sist):
    nomes = {sub["NOME"]: cod for cod, sub in sist["sub"].items()}

    def vazoes(registros, coluna, horas):
        return {
            (r["COD"], r["PER"].to_pydatetime()): r[coluna]
            for r in registros if r["COD"] in m.uhe and r["PER"] in horas
        }

    demanda = {
        (nomes[sub], hora.to_pydatetime()): valor
        for hora, valores in sist["demanda"].items() for sub, valor in valores.items()
    }
    renovaveis = {
        (nomes[sub], cod, r["PER"].to_pydatetime()): r[cod] if cod in r else r[fonte["NOME"]]
        for sub, registros in sist["renovaveis"].items()
        for r in registros for cod, fonte in sist["unsi"].items()
        if fonte.get("SUB", nomes[sub]) == nomes[sub] and (cod in r or fonte["NOME"] in r)
    }
    dominio = pyo.NonNegativeReals
    m.afl = pyo.Param(m.uhe, m.T, initialize=vazoes(sist["vazoes"], "VAZ_INCR", m.T), domain=dominio, default=0)
    m.afluencias_regularizadas = {(r["COD"],r["PER"]) for r in sist["vazoes"] if r.get("TIPO_DADVAZ")==3}
    m.qd_ant = pyo.Param(m.uhe, m.T_ant, initialize=vazoes(sist["defluencias"], "VAZ_DFL", m.T_ant), domain=dominio, default=0)
    m.demanda = pyo.Param(m.real, m.T, initialize=demanda, domain=dominio, default=0)
    m.gen_ren_max = pyo.Param(m.pares_unsi, m.T, initialize=renovaveis, domain=dominio, default=0)

def _usos_consultivos(m, registros):
    """Soma as contribuições declaradas para cada UHE e hora do horizonte efetivo."""
    horas = list(m.T)
    vazoes = {}
    for codigo, inicio, fim, vazao in registros:
        for hora in horas[bisect_left(horas, inicio):bisect_right(horas, fim)]:
            chave = (codigo, hora)
            vazoes[chave] = vazoes.get(chave, 0.0) + vazao
    m.quso = pyo.Param(m.uhe, m.T, initialize=vazoes, domain=pyo.Reals, default=0.0)


def _hidreletricas(m, cadastro, iniciais, aplicar_perdas=True):
    def coluna(nome):
        return {cod: uhe[nome] for cod, uhe in cadastro.items()}

    def grupos(nome):
        return {(cod, i): uhe[f"{nome}{i}"] for cod, uhe in cadastro.items() for i in m.len_vec}

    def volume_util(campo):
        return {
            cod: (estado[campo] / 100) * (cadastro[cod]["VOLMAX"] - cadastro[cod]["VOLMIN"])
            for cod, estado in iniciais.items()
        }

    dominio = pyo.NonNegativeReals
    m.volmax = pyo.Param(m.uhe, initialize=coluna("VOLMAX"), domain=dominio)
    m.volmin = pyo.Param(m.uhe, initialize=coluna("VOLMIN"), domain=dominio)
    for uhe in m.uhe:
        if m.volmax[uhe] < m.volmin[uhe]:
            raise ValueError(f"UHE {uhe}: volume máximo inferior ao mínimo")
    m.maq = pyo.Param(m.uhe, m.len_vec, initialize=grupos("MAQ"), domain=pyo.NonNegativeIntegers)
    m.qef = pyo.Param(m.uhe, m.len_vec, initialize=grupos("QEF"), domain=dominio)
    m.hef = pyo.Param(m.uhe, m.len_vec, initialize=grupos("HEF"), domain=dominio)
    m.potef = pyo.Param(m.uhe, m.len_vec, initialize=grupos("POTEF"), domain=dominio)
    coeficientes = {
        cod: np.array([uhe[f"PCV{i}"] for i in range(5)]) for cod, uhe in cadastro.items()
    }
    m.pcv = pyo.Param(m.uhe, initialize=coeficientes, domain=pyo.Any)
    m.jusmed = pyo.Param(m.uhe, initialize=coluna("CFUGAMED"), domain=pyo.Reals)
    m.prod = pyo.Param(m.uhe, initialize=coluna("PROD_ESP"), domain=dominio)
    for cod, uhe in (cadastro.items() if aplicar_perdas else ()):
        tipo, perda = uhe.get("TIPO_PERDAS"), uhe.get("PERDAS")
        if tipo not in (1, 2):
            raise ValueError(f"sistema/cadastro_uhe.yaml, UHE {cod}: TIPO_PERDAS inválido ({tipo}); use 1 (%) ou 2 (m)")
        if not isinstance(perda, Real) or not isfinite(perda) or perda < 0 or (tipo == 1 and perda > 100):
            raise ValueError(f"sistema/cadastro_uhe.yaml, UHE {cod}: PERDAS={perda} inválido para TIPO_PERDAS={tipo}")
    m.tipo_perdas = pyo.Param(m.uhe, initialize=coluna("TIPO_PERDAS") if aplicar_perdas else 2, within=pyo.Integers)
    m.perdas = pyo.Param(m.uhe, initialize=coluna("PERDAS") if aplicar_perdas else 0, within=dominio)
    m.v_util = pyo.Param(m.uhe, initialize=volume_util("VUTIL"), domain=dominio)
    m.v_meta = pyo.Param(m.uhe, initialize=volume_util("VMETA"), domain=dominio)


def _rede(m, sist, hidros, termicas):
    maquinas = {sub: [] for sub in m.sub}
    montantes = {cod: [] for cod in hidros}
    desvios = {cod: [] for cod in hidros}
    bombas = {cod: [] for cod in hidros}
    for cod, uhe in hidros.items():
        for i in m.len_vec:
            sub = uhe[f"SUB_MAQ{i}"]
            if sub > 0:
                maquinas[sub].append((cod, i))
        destino = uhe["JUSANTE"]
        if destino in hidros:
            montantes[destino].append(cod)
        desvio = uhe["DESVIO"]
        if desvio and desvio in hidros:
            desvios[desvio].append(cod)

    for cod, bomba in sist["bomb"].items():
        bombas[bomba["JUSANTE"]].append(cod)
    termicas_sub = {sub: [cod for cod, u in termicas.items() if u["SUB"] == sub] for sub in m.sub}
    m.maq_sub = pyo.Param(m.sub, initialize=maquinas, domain=pyo.Any, default=[])
    m.ute_sub = pyo.Param(m.sub, initialize=termicas_sub, domain=pyo.Any, default=[])
    m.uhe_mont = pyo.Param(m.uhe, initialize=montantes, domain=pyo.Any, default=[])
    m.uhe_desv = pyo.Param(m.uhe, initialize=desvios, domain=pyo.Any, default=[])
    m.uhe_bomb = pyo.Param(m.uhe, initialize=bombas, domain=pyo.Any, default=[])

    m.redes_horarias = {}
    redes = {}
    hid = sist["uhe"]
    term = sist["ute"]
    datas = set()
    for cadastro,campos in ((hid, ["JUSANTE","DESVIO",*(f"SUB_MAQ{i}" for i in m.len_vec)]), (term, ["SUB"])):
        for ds, registros in getattr(cadastro,"vigencias",{}).values():
            for t, anterior, atual in zip(ds[1:],registros,registros[1:]):
                if any(anterior[c] != atual[c] for c in campos):
                    datas.add(t)
    for t in m.T:
        if t in datas:
            redes = {}
            for nome, inicial in (("uhe_mont",montantes),("uhe_desv",desvios),("maq_sub",maquinas),("ute_sub",termicas_sub)):
                redes[nome] = {k: [] for k in inicial}
            for cod in hidros:
                dados = vigente(hid,cod,t)
                for campo,nome in (("JUSANTE","uhe_mont"),("DESVIO","uhe_desv")):
                    if dados[campo] in hidros:
                        redes[nome][dados[campo]].append(cod)
                for i in m.len_vec:
                    sub = dados[f"SUB_MAQ{i}"]
                    if sub > 0:
                        redes["maq_sub"][sub].append((cod,i))
            for cod in termicas:
                redes["ute_sub"][vigente(term,cod,t)["SUB"]].append(cod)
        if redes:
            m.redes_horarias[t] = redes

    tempos = {ligacao: 0 for ligacao in m.uhe_tviag}
    for ligacao, horas in sist["tviag"].items():
        origem, destino = ligacao.split(">")
        tempos[int(origem), int(destino)] = horas
    m.tviag = pyo.Param(m.uhe_tviag, initialize=tempos, default=0, domain=pyo.NonNegativeIntegers)


def create_params(model, sist):
    model.aplicar_perdas = sist["config"].get("HABILITA_PERDAS_HIDRAULICAS", True)
    model.cadastro_uhe = sist["uhe"]
    model.vigencias_uhe = getattr(sist["uhe"], "vigencias", {})
    hidros = {cod: u for cod, u in sist["uhe"].items() if cod in model.uhe}
    termicas = {cod: u for cod, u in sist["ute"].items() if cod in model.ute}
    _series(model, sist)
    usos = sist.get("usos_consultivos", ()) if sist["config"].get("HABILITA_USOS_CONSULTIVOS", True) else ()
    _usos_consultivos(model, usos)
    _hidreletricas(model, hidros, sist["uhe_init"], sist["config"].get("HABILITA_PERDAS_HIDRAULICAS", True))
    _rede(model, sist, hidros, termicas)

    dominio = pyo.NonNegativeReals
    def termica(u, t):
        return vigente(sist["ute"], u, t)

    model.cvu = pyo.Param(model.ute, model.T, initialize=lambda m,u,t: termica(u,t)["CVU"], domain=dominio)
    model.disp_term = pyo.Param(model.ute, model.T, initialize=lambda m,u,t:
        termica(u,t)["POT"] * termica(u,t)["FCMAX"] / 100, domain=dominio)
    model.inflex_term = pyo.Param(model.ute, model.T, initialize=lambda m,u,t:
        termica(u,t).get("GTMIN", sist["ute_init"][u].get("GTMIN", 0)), domain=dominio)

    consumo = {cod: b["CONS"] for cod, b in sist["bomb"].items()}
    subs = {cod: b["SUB"] for cod, b in sist["bomb"].items()}
    model.bomb_demand = pyo.Param(model.conj_uhe_bomb, initialize=consumo, domain=dominio, default=0)
    model.bomb_sub = pyo.Param(model.conj_uhe_bomb, initialize=subs, domain=pyo.Integers)
    return model
