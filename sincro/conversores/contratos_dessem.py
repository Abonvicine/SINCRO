"""Conversão dos registros CI e CE do ENTDADOS para a grade SINCRO."""
from math import inf, isfinite
from enum import IntEnum

import numpy as np

from sincro.dados.contratos import gravar_limites
from . import decomp, restricoes


class Campo(IntEnum):
    MINIMO = 0
    MAXIMO = 1
    PRECO = 2
    DESCIDA = 3
    SUBIDA = 4
    PERCENTUAL = 5
    ATIVO = 6


def converter(ds, caso, horas, equivalencias):
    linhas = ds.arquivo("DADGER").read_text("latin1").splitlines()
    janela = ds.janela_tm(horas)
    cadastro, series = {}, {}
    redes = [(estagio, int(linha[29:30].strip() or 0))
             for estagio, linha in zip(ds.estagios_tm, (l for l in linhas if l.startswith("TM ")), strict=True)]
    for linha in linhas:
        tipo = linha[:2]
        if tipo not in ("CI", "CE") or linha[2:3] != " ":
            continue
        codigo = int(linha[3:6])
        nome = linha[7:17].strip()
        local = int(linha[18:23])
        modalidade = int(linha[23])
        inicio, fim = ds.horizonte
        a = restricoes.instante(linha[25:32], inicio, fim) if linha[25:32].strip() else inicio
        b = restricoes.instante(linha[33:40], inicio, fim) if linha[33:40].strip() else fim
        if b <= a:
            raise ValueError(f"{tipo} {codigo}: vigência inválida")
        if b <= inicio:
            continue

        a = max(a, inicio)
        subs = set()
        for estagio, rede in redes:
            if estagio.fim <= a or estagio.inicio >= b:
                continue
            sub = equivalencias.get("barras_submercados", {}).get(local) if rede else local
            if sub is None:
                raise ValueError(f"{tipo} {codigo}: informe equivalencias.barras_submercados.{local} para a barra do DESSEM")
            subs.add(sub)
        if len(subs) != 1:
            raise ValueError(f"{tipo} {codigo}: submercado ambíguo na vigência")
        dados = dict(TIPO=tipo, SUB=subs.pop(), NOME=nome)
        cad = cadastro.setdefault(codigo, dados)
        if any(cad[k] != v for k, v in dados.items()):
            raise ValueError(f"Contrato {codigo}: declarações de cadastro incompatíveis")
        lo, hi, preco, inicial = (float(linha[i:i+10]) if linha[i:i+10].strip() else None
                                  for i in (43, 53, 63, 73))
        if any(v is not None and (not isfinite(v) or v < 0) for v in (lo, hi, preco, inicial)):
            raise ValueError(f"Contrato {codigo}: limite, rampa, preço ou valor inicial inválido")
        if modalidade == 2 and hi is not None and (lo or 0) > hi:
            raise ValueError(f"Contrato {codigo}: mínimo superior ao máximo")
        if inicial is not None:
            if cad.setdefault("INICIAL", inicial) != inicial:
                raise ValueError(f"Contrato {codigo}: valores iniciais conflitantes")
        if codigo not in series:
            valores = np.zeros((len(janela.amostras), len(Campo)))
            valores[:, Campo.DESCIDA:Campo.SUBIDA+1] = inf
            series[codigo] = valores
        valores = series[codigo]
        mascara = (janela.amostras >= a) & (janela.amostras < b)
        valores[mascara & (valores[:, Campo.ATIVO] == 0), Campo.MAXIMO] = inf
        valores[mascara & (valores[:, Campo.ATIVO] == 0), Campo.PRECO] = np.nan
        valores[mascara, Campo.ATIVO] = 1
        if modalidade == 2:
            valores[mascara, :Campo.MAXIMO+1] = [lo or 0, hi if hi is not None else inf]
        elif modalidade == 1:
            unidade = int(linha[41:42].strip() or 0)
            if unidade not in (0, 1):
                raise ValueError(f"Contrato {codigo}: unidade de rampa inválida")
            valores[mascara, Campo.DESCIDA:Campo.PERCENTUAL+1] = [lo if lo is not None else inf, hi if hi is not None else inf, unidade]
        else:
            raise ValueError(f"Contrato {codigo}: modalidade {modalidade} desconhecida")
        if preco is not None:
            valores[mascara, Campo.PRECO] = preco

    registros = []
    for codigo, valores in series.items():
        if np.isnan(valores[:, Campo.PRECO]).any():
            raise ValueError(f"Contrato {codigo}: vigência sem preço declarado")
        for col in (Campo.DESCIDA, Campo.SUBIDA):
            percentual = (valores[:, Campo.PERCENTUAL] == 1) & np.isfinite(valores[:, col])
            if not np.isfinite(valores[percentual, Campo.MAXIMO]).all():
                raise ValueError(f"Contrato {codigo}: rampa percentual requer limite superior finito")
            valores[percentual, col] *= valores[percentual, Campo.MAXIMO] / 100
        colunas = [janela.medias_horarias(col) for col in valores[:, :Campo.PRECO+1].T]
        ativos = janela.medias_horarias(valores[:, Campo.ATIVO])
        # A potência já foi ponderada pelo tempo ativo; o preço é por MWh entregue.
        np.divide(colunas[Campo.PRECO], ativos, out=colunas[Campo.PRECO], where=ativos > 0)
        rampas = janela.limites_horarios(valores[:, Campo.DESCIDA:Campo.SUBIDA+1])
        if ativos[0] and not valores[janela.recorte.start, Campo.ATIVO]:
            cadastro[codigo].setdefault("INICIAL", 0.)
        limites = [(*[float(v) if isfinite(v) else None for v in vs], *(rampa or (None, None)))
                   if ativo else None for ativo, vs, rampa in zip(ativos, zip(*colunas), rampas)]
        registros.extend(decomp.intervalos(codigo, horas, limites, False))
    decomp.salvar_yaml(caso/"sistema/contratos.yaml", cadastro)
    gravar_limites(caso/"entradas/contratos.xlsx", registros)
    return cadastro
