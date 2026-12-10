"""Controle de cheias por reservatório (DESSEM, seção 23.5)."""
from datetime import timedelta
from math import isfinite

import pandas as pd

from .alteracoes import vigente
from .series import ler_series


def limites_volume_espera(declaradas, arquivo, cadastro, simuladas, periodo):
    inicio, fim = periodo
    if not isinstance(declaradas, dict):
        raise ValueError("controle_cheias.yaml deve associar cada código de UHE ao seu cadastro")
    for u in declaradas:
        if type(u) != int or u not in simuladas or u not in cadastro:
            raise ValueError(f"controle_cheias.yaml: UHE {u} ausente das usinas simuladas")
        mudancas = getattr(cadastro, "vigencias", {}).get(u)
        for t in (mudancas[0] if mudancas else [inicio]):
            dados = vigente(cadastro, u, t)
            minimo, maximo = dados["VOLMIN"], dados["VOLMAX"]
            if maximo == minimo:
                raise ValueError(f"controle_cheias.yaml: UHE {u} a fio d'água em {t}, volume útil nulo")
            if not (isfinite(minimo) and isfinite(maximo) and maximo > minimo):
                raise ValueError(f"controle_cheias.yaml: UHE {u} com volumes inválidos em {t}")
    if not declaradas and not arquivo.exists():
        return {}
    series = ler_series(arquivo, declaradas, horaria=True)
    limites = {}
    for u, registros in series.items():
        for a, b, percentual in registros:
            if percentual > 100:
                raise ValueError(f"volume_espera.xlsx: UHE {u}, percentual {percentual} acima de 100")
            for t in pd.date_range(max(inicio, a), min(fim, b - timedelta(hours=1)), freq="h"):
                dados = vigente(cadastro, u, t)
                minimo = dados["VOLMIN"]
                limites[u, t] = minimo + (dados["VOLMAX"] - minimo) * percentual / 100
    return limites
