"""Cadastros efetivos por usina e hora, com precedência pela ordem da planilha."""
from bisect import bisect_right
from collections import defaultdict
from datetime import timedelta
from heapq import heappush, heappop

import pandas as pd

COLUNAS = ["COD", "PARAM", "DATA_I", "DATA_F", "VALOR"]


def _data(valor):
    if pd.isna(valor):
        return None
    if isinstance(valor, str):
        return pd.to_datetime(valor, dayfirst="/" in valor)
    return pd.Timestamp(valor)


class Cadastro(dict):
    """A consulta por código retorna o cadastro no início do estudo."""

    def __init__(self, base, arquivo, inicio, fim):
        super().__init__(base)
        self.base = base
        self.periodo = inicio, fim
        self.vigencias = {}
        if arquivo is None:
            return
        if arquivo.exists():
            tabela = pd.read_excel(arquivo)
        elif arquivo.name == "alterar_hidro.xlsx" and arquivo.with_name("modifs.xlsx").exists():
            arquivo = arquivo.with_name("modifs.xlsx")
            tabela = pd.read_excel(arquivo).assign(DATA_I=None, DATA_F=None)
        else:
            return
        faltam = set(COLUNAS) - set(tabela)
        if faltam:
            raise ValueError(f"{arquivo}: faltam as colunas {sorted(faltam)}")
        linhas = defaultdict(list)
        for n, (cod, campo, a, b, valor) in enumerate(tabela[COLUNAS].itertuples(index=False, name=None), 2):
            if cod not in base or (campo not in base[cod] and campo not in ("QDESMAX", "JUSENA", "NPOSNW")):
                raise ValueError(f"{arquivo}, linha {n}: código ou parâmetro desconhecido ({cod}, {campo})")
            a, b = _data(a), _data(b)
            if any(d is not None and d != d.floor("h") for d in (a,b)):
                raise ValueError(f"{arquivo}, linha {n}: use datas em horas inteiras")
            if pd.isna(valor) or (a is not None and b is not None and b < a):
                raise ValueError(f"{arquivo}, linha {n}: valor ou vigência inválida")
            a, b = max(inicio, a or inicio), min(fim, b or fim)
            if a <= b:
                linhas[cod].append((a, b, campo, valor))
        hora = timedelta(hours=1)
        for cod, registros in linhas.items():
            eventos = defaultdict(list)
            eventos[inicio] = []
            for ordem, (a,b,campo,valor) in enumerate(registros):
                eventos[a].append((campo, (-ordem, b, valor)))
                if b < fim:
                    eventos[b + hora].append((campo, None))
            ativos = defaultdict(list)
            datas, estados = [], []
            atual = base[cod]
            for t, mudancas in sorted(eventos.items()):
                proximo = atual.copy()
                for campo, entrada in mudancas:
                    fila = ativos[campo]
                    if entrada is not None:
                        heappush(fila, entrada)
                    while fila and fila[0][1] < t:
                        heappop(fila)
                    if fila:
                        proximo[campo] = fila[0][2]
                    elif campo in base[cod]:
                        proximo[campo] = base[cod][campo]
                    else:
                        proximo.pop(campo, None)
                if not datas or proximo != atual:
                    datas.append(t)
                    estados.append(proximo)
                atual = proximo
            self[cod] = estados[0]
            if len(datas) > 1:
                self.vigencias[cod] = datas, estados

    def em(self, codigo, hora):
        if not self.periodo[0] <= hora <= self.periodo[1]:
            return self.base[codigo]
        if codigo in self.vigencias:
            datas, estados = self.vigencias[codigo]
            return estados[bisect_right(datas, hora) - 1]
        return self[codigo]


def vigente(cadastro, codigo, hora):
    return cadastro.em(codigo, hora) if isinstance(cadastro, Cadastro) else cadastro[codigo]

def estados(cadastro, codigo):
    if codigo in getattr(cadastro, "vigencias", {}):
        return cadastro.vigencias[codigo][1]
    return [cadastro[codigo]]


def hidro(m, campo, u, t, base):
    if t is not None and u in getattr(m, "vigencias_uhe", {}):
        return m.cadastro_uhe.em(u, t)[campo]
    return base


def rede(m, nome, codigo, hora):
    redes = getattr(m, "redes_horarias", {})
    return redes[hora][nome][codigo] if hora in redes else getattr(m,nome)[codigo]
