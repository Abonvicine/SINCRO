"""Leitura de séries por código com vigência [DATA_I, DATA_F)."""

from datetime import datetime
from math import isfinite
from numbers import Real

import pandas as pd


def ler_series(caminho, cadastro, *, horaria=False):
    tabela = pd.read_excel(caminho, sheet_name="Series")
    campos = ["COD", "DATA_I", "DATA_F", "VALOR"]
    if faltantes := set(campos).difference(tabela.columns):
        raise ValueError(f"{caminho}: faltam as colunas {sorted(faltantes)}")
    series = {nome: [] for nome in cadastro}
    for nome, inicio, fim, valor in tabela[campos].itertuples(index=False, name=None):
        if horaria and (not isinstance(inicio, (pd.Timestamp, datetime))
                        or not isinstance(fim, (pd.Timestamp, datetime))):
            raise ValueError(f"{caminho}: informe datas do Excel para {nome}")
        inicio, fim = pd.Timestamp(inicio), pd.Timestamp(fim)
        if (nome not in series or pd.isna(inicio) or pd.isna(fim) or inicio >= fim
                or not isinstance(valor, Real) or not isfinite(valor)):
            raise ValueError(f"{caminho}: intervalo ou valor inválido para {nome}: {inicio} a {fim}")
        if horaria and (inicio != inicio.floor("h") or fim != fim.floor("h") or valor < 0):
            raise ValueError(f"{caminho}: {nome} requer horas inteiras e valor não negativo")
        series[nome].append((inicio, fim, float(valor)))
    for nome, registros in series.items():
        registros.sort()
        if not registros or any(a[1] > b[0] for a, b in zip(registros, registros[1:])):
            raise ValueError(f"{caminho}: série ausente ou intervalos sobrepostos em {nome}")
    return series
