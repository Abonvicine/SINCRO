"""Classificação horária de patamares, independente do modelo de origem."""
from datetime import datetime, timedelta
from math import isfinite

import pandas as pd

HORA = timedelta(hours=1)


def hora_valida(t):
    return (isinstance(t, datetime) and pd.notna(t) and t.tzinfo is None
            and not (t.minute or t.second or t.microsecond or getattr(t, "nanosecond", 0)))


def inteiro_positivo(v):
    return (not isinstance(v, bool) and isinstance(v, (int, float))
            and isfinite(v) and v > 0 and v == int(v))


def ler_patamares(caminho, periodo):
    if not caminho.is_file():
        raise ValueError(f"Média por patamar requer {caminho}")
    tabela = pd.read_excel(caminho)
    campos = ["PER", "DUR", "PATAMAR"]
    if set(campos) - set(tabela) or tabela.empty:
        raise ValueError(f"{caminho.name}: informe PER, DUR e PATAMAR")
    inicio, fim = periodo
    if not hora_valida(inicio) or not hora_valida(fim) or fim < inicio:
        raise ValueError("Horizonte inválido para médias por patamar")
    mapa = {}
    anterior = None
    for linha, (t, dur, p) in enumerate(tabela[campos].itertuples(index=False, name=None), 2):
        if not hora_valida(t) or not inteiro_positivo(dur) or not inteiro_positivo(p):
            raise ValueError(f"{caminho.name}, linha {linha}: PER, DUR ou PATAMAR inválido")
        if anterior is not None and t != anterior:
            raise ValueError(f"{caminho.name}, linha {linha}: lacuna, duplicidade ou ordem temporal inválida")
        anterior = t + int(dur) * HORA
        # Expande apenas as horas do horizonte, inclusive se DUR > 1.
        h = max(t, inicio)
        while h < anterior and h <= fim:
            mapa[h] = int(p)
            h += HORA
    esperadas = int((fim-inicio)//HORA) + 1
    if len(mapa) != esperadas:
        raise ValueError(f"{caminho.name}: cobertura incompleta do horizonte para médias por patamar")
    return mapa
