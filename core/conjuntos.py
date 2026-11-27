"""Índices temporais, usinas e ligações entre subsistemas."""

from datetime import datetime, timedelta

import pyomo.environ as pyo


def _horas(inicio, fim):
    quantidade = int((fim - inicio).total_seconds() / 3600) + 1
    return [inicio + timedelta(hours=h) for h in range(quantidade)]


def create_sets(model, sist):
    config = sist["config"]
    inicio = datetime.strptime(config["PER_INI"], "%d/%m/%Y %H:%M")
    fim = datetime.strptime(config["PER_FIM"], "%d/%m/%Y %H:%M")
    historico = inicio - timedelta(hours=max(sist["tviag"].values()))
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
    model.cuts = pyo.Set(initialize=list(sist["cortes"]["cuts"]))

    fluxos = []
    for ligacoes in sist["interc"].values():
        for ligacao in ligacoes:
            origem, destino = ligacao.split(">")
            fluxos.append((int(origem), int(destino)))
    model.flux = pyo.Set(initialize=fluxos)

    subs = sist["sub"]
    model.sub = pyo.Set(initialize=list(subs))
    model.ree = pyo.Set(initialize=list(sist["ree"]))
    model.real = pyo.Set(initialize=[s for s, sub in subs.items() if sub["TIPO"] == "REAL"])
    model.fict = pyo.Set(initialize=[s for s, sub in subs.items() if sub["TIPO"] == "FICT"])
    model.sub_mne = pyo.Set(initialize=[sub["NOME"] for sub in subs.values()])

    usinas = [(cod, uhe) for cod, uhe in sist["uhe"].items() if cod in model.uhe]
    model.conj_uhe_desv = pyo.Set(initialize=[cod for cod, uhe in usinas if uhe["DESVIO"]])
    model.conj_uhe_bomb = pyo.Set(initialize=list(sist["bomb"]))
    model.uhe_tviag = pyo.Set(initialize=[(int(cod), int(uhe["JUSANTE"])) for cod, uhe in usinas])
    return model
