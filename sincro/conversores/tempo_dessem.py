"""Discretização TM do DESSEM e projeção de parâmetros na grade horária."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
import re

import numpy as np
import pandas as pd


MEIA_HORA = timedelta(minutes=30)
HORA = timedelta(hours=1)


@dataclass(frozen=True)
class Estagio:
    inicio: datetime
    fim: datetime
    patamar: str


def ler_tm(arquivos):
    datas = [m for linha in arquivos["VAZOES"] if (m := re.fullmatch(
        r"\s*(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{4})\s*", linha))]
    if len(datas) != 1:
        raise ValueError("DADVAZ: data inicial (hora, dia, mês e ano) ausente ou ambígua.")
    hora, dia, mes, ano = map(int, datas[0].groups())
    proximo = datetime(ano, mes, dia, hora)
    estagios = []
    for linha in arquivos["DADGER"]:
        if not linha.startswith("TM "):
            continue
        campos = linha.split()
        dia, hora, meia = map(int, campos[1:4])
        if (dia, hora, meia*30) != (proximo.day, proximo.hour, proximo.minute):
            raise ValueError(f"TM incompatível com a sequência temporal em {proximo}: {linha}")
        duracao = float(campos[4])
        if not isfinite(duracao) or duracao <= 0 or not (2*duracao).is_integer():
            raise ValueError(f"Duração TM inválida: {linha}")
        fim = proximo + timedelta(hours=duracao)
        estagios.append(Estagio(proximo, fim, campos[-1].upper()))
        proximo = fim
    if not estagios or proximo.minute:
        raise ValueError("O horizonte TM precisa conter horas completas.")
    return estagios


class JanelaTM:
    """Inclui os estágios de origem inteiros, mesmo se a grade pedida recortar um deles."""

    def __init__(self, estagios, inicio, fim):
        if not estagios[0].inicio <= inicio < fim <= estagios[-1].fim or inicio.minute or fim.minute:
            raise ValueError(f"Grade horária fora do horizonte TM: {inicio} a {fim}")
        blocos = [e for e in estagios if e.inicio < fim and e.fim > inicio]
        origem = blocos[0].inicio
        self.amostras = pd.date_range(origem, blocos[-1].fim, freq="30min", inclusive="left")
        self.recorte = slice((inicio-origem)//MEIA_HORA, (fim-origem)//MEIA_HORA)
        self.longos = [slice((e.inicio-origem)//MEIA_HORA, (e.fim-origem)//MEIA_HORA)
                       for e in blocos if e.fim-e.inicio > HORA]

    def medias_horarias(self, valores):
        serie = np.array(valores, dtype=float, copy=True)
        if len(serie) != len(self.amostras):
            raise ValueError("Quantidade de amostras incompatível com a grade TM")
        for bloco in self.longos:
            valores_bloco = serie[bloco]
            if not np.all(valores_bloco == valores_bloco[0]):
                serie[bloco] = valores_bloco.mean()
        return serie[self.recorte].reshape(-1, 2).mean(axis=1)

    def limites_horarios(self, pares):
        """Agrega cada lado separadamente, preservando as vigências declaradas."""
        lados = np.array([(None, None) if p is None else p for p in pares], dtype=float)
        for bloco in self.longos:
            for coluna in lados[bloco].T:
                presentes = np.isfinite(coluna)
                if presentes.any():
                    coluna[presentes] = coluna[presentes].mean()
        resultado = []
        for hora in lados[self.recorte].reshape(-1, 2, 2):
            par = tuple(float(v[np.isfinite(v)].mean()) if np.isfinite(v).any() else None for v in hora.T)
            resultado.append(None if par == (None,None) else par)
        return resultado
