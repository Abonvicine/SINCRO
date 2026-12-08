"""Limites horários e preços de contratos de energia."""
from math import isfinite

import pandas as pd

COLUNAS = ("COD", "DATA_I", "DATA_F", "LINF", "LSUP", "PRECO", "RAMPA_DESCIDA", "RAMPA_SUBIDA")
INATIVO = (0., 0., 0., None, None)


def gravar_limites(arquivo, linhas):
    tabela = pd.DataFrame(linhas, columns=COLUNAS)
    with pd.ExcelWriter(arquivo, engine="openpyxl") as writer:
        tabela.to_excel(writer, sheet_name="LIM", index=False)
        folha = writer.sheets["LIM"]
        folha.freeze_panes = "B2"
        folha.auto_filter.ref = folha.dimensions
        for coluna, largura in zip("ABCDEFGH", (10, 22, 22, 13, 13, 15, 20, 20)):
            folha.column_dimensions[coluna].width = largura


def numero(valor, campo):
    valor = float(valor)
    if not isfinite(valor) or valor < 0:
        raise ValueError(f"Contratos: {campo} inválido ({valor})")
    return valor


def ler_contratos(cadastro, arquivo, subs, periodo):
    if not isinstance(cadastro, dict):
        raise ValueError("contratos.yaml deve associar códigos aos dados dos contratos")
    for codigo, dados in cadastro.items():
        if (type(codigo) != int or not isinstance(dados, dict) or dados.get("TIPO") not in ("CI", "CE")
                or type(dados.get("SUB")) != int or dados["SUB"] not in subs):
            raise ValueError(f"Contrato {codigo}: confira código, TIPO (CI/CE) e SUB")
        if dados.get("INICIAL") is not None:
            dados["INICIAL"] = numero(dados["INICIAL"], "INICIAL")
        dados["HORAS"] = {}
    if not cadastro and not arquivo.exists():
        return cadastro
    tabela = pd.read_excel(arquivo, sheet_name="LIM")
    faltas = set(COLUNAS) - set(tabela.columns)
    if faltas:
        raise ValueError(f"contratos.xlsx: colunas ausentes {sorted(faltas)}")
    for coluna in ("DATA_I", "DATA_F"):
        tabela[coluna] = [pd.to_datetime(v, dayfirst=isinstance(v, str) and "/" in v)
                          for v in tabela[coluna]]
    anteriores = {}
    for r in tabela.sort_values(["COD", "DATA_I"]).itertuples():
        if r.COD not in cadastro:
            raise ValueError(f"contratos.xlsx: COD {r.COD} ausente do cadastro")
        a, b = r.DATA_I, r.DATA_F
        if any(pd.isna(t) or t != t.floor("h") for t in (a, b)) or b < a or (r.COD in anteriores and a <= anteriores[r.COD]):
            raise ValueError(f"Contrato {r.COD}: vigência inválida ou sobreposta em {a}")
        anteriores[r.COD] = b
        lo, hi, preco, descida, subida = (
            None if pd.isna(v) else numero(v, k) for k, v in zip(COLUNAS[3:], (r.LINF, r.LSUP, r.PRECO, r.RAMPA_DESCIDA, r.RAMPA_SUBIDA)))
        lo = lo or 0.
        if preco is None or (hi is not None and lo > hi):
            raise ValueError(f"Contrato {r.COD}: preço ausente ou limites invertidos em {a}")
        dados = cadastro[r.COD]
        for hora in pd.date_range(max(a, periodo[0]), min(b, periodo[1]), freq="h"):
            dados["HORAS"][hora] = (lo, hi, preco, descida, subida)
        if a <= periodo[0] <= b and (descida is not None or subida is not None) and dados.get("INICIAL") is None:
            raise ValueError(f"Contrato {r.COD}: rampa na primeira hora requer INICIAL")
    return cadastro
