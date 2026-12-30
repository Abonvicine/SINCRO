from sincro.dados.alteracoes import estados
from datetime import datetime, timedelta
import pyomo.environ as pyo

"""Índices temporais, usinas e ligações entre subsistemas."""

def _horas(inicio, fim):
    quantidade = int((fim - inicio).total_seconds() / 3600) + 1
    return [inicio + timedelta(hours=h) for h in range(quantidade)]

def create_sets(model, sist):
    config = sist["config"]
    inicio = datetime.strptime(config["PER_INI"], "%d/%m/%Y %H:%M")
    fim = datetime.strptime(config["PER_FIM"], "%d/%m/%Y %H:%M")
    historico = inicio - timedelta(hours=max(sist["tviag"].values(), default=0))
    model.T = pyo.Set(initialize=_horas(inicio, fim))
    model.T_ant = pyo.Set(initialize=_horas(historico, inicio))
    model.T_ext = pyo.Set(initialize=_horas(historico, fim))

    model.len_vec = pyo.RangeSet(1, 5)
    model.uhe = pyo.Set(initialize=list(sist["uhe_init"]))
    model.ute = pyo.Set(initialize=list(sist["ute_init"]))
    model.unsi = pyo.Set(initialize=list(sist["unsi"]))
    model.unsi_cut = pyo.Set(initialize=[
        cod for cod, fonte in sist["unsi"].items() if fonte["HABILITA_CORTE"]
    ])

    capacidades = {}
    for ligacoes in sist["interc"].values():
        for ligacao, dados in ligacoes.items():
            origem, destino = ligacao.split(">")
            capacidades[int(origem), int(destino)] = dados["LIM"]
    model.flux = pyo.Set(dimen=2, initialize=list(capacidades))
    model.cap_interc = pyo.Param(model.flux, initialize=capacidades, within=pyo.NonNegativeReals)

    model.limites_interc = {}
    for ligacoes in sist["interc"].values():
        for ligacao, dados in ligacoes.items():
            i, j = map(int, ligacao.split(">"))
            for a,b,v in dados.get("VIGENCIAS", ()):
                for t in _horas(max(inicio, datetime.fromisoformat(a)), min(fim, datetime.fromisoformat(b))):
                    model.limites_interc[i,j,t] = v

    subs = sist["sub"]
    model.sub = pyo.Set(initialize=list(subs))
    model.real = pyo.Set(initialize=[s for s, sub in subs.items() if sub["TIPO"] == "REAL"])

    model.pares_unsi = pyo.Set(
    dimen=2,
    within=model.real * model.unsi,
    initialize=[(dados["SUB"], cod) for cod, dados in sist["unsi"].items()])

    model.unsi_sub = pyo.Set(
    model.real,
    within=model.unsi,
    initialize=lambda m, sub: [cod for s, cod in m.pares_unsi if s == sub])

    usinas = [(cod, uhe) for cod, uhe in sist["uhe"].items() if cod in model.uhe]
    model.conj_uhe_desv = pyo.Set(initialize=[cod for cod, uhe in usinas if any(u["DESVIO"] for u in estados(sist["uhe"], cod))])
    # Um grupo pode entrar em operação após o início do estudo.
    model.grupos_por_uhe = pyo.Set(
        model.uhe, within=model.len_vec,
        initialize=lambda m, u: [i for i in m.len_vec
                                 if any(c[f"MAQ{i}"] for c in estados(sist["uhe"], u))])
    model.grupos_turbina = pyo.Set(
        dimen=2, initialize=[(u, i) for u in model.uhe for i in model.grupos_por_uhe[u]])
    model.conj_uhe_bomb = pyo.Set(initialize=list(sist["bomb"]))
    model.uhe_tviag = pyo.Set(initialize=sorted({(int(cod), int(u["JUSANTE"])) for cod,_ in usinas for u in estados(sist["uhe"],cod)}))
    return model
