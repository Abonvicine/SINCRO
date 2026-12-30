"""Entradas da FPHA a partir dos arquivos indicados pelo deck DESSEM."""

from collections import defaultdict
from datetime import datetime

from sincro.dados.alteracoes import Cadastro, estados
from struct import iter_unpack

from sincro.conversores import decomp, fontes_dessem
from sincro.conversores.hibrido import caminho


def ler_mlt(arquivo):
    dados = arquivo.read_bytes()
    if len(dados) != 12 * 320 * 4:
        raise ValueError(f"{arquivo}: esperados 12 registros mensais de 320 postos (int32)")
    meses = iter_unpack("<320i", dados)
    return {posto:list(serie) for posto,serie in enumerate(zip(*meses),1)}


def ler_curvas(arquivo):
    familias, quantidades, segmentos, afogamento = {}, {}, defaultdict(dict), {}
    prefixo = "HIDRELETRICA-CURVAJUSANTE"
    for tag, cod, *v in decomp.cards(arquivo):
        u = int(cod)
        if tag == prefixo+"-AFOGAMENTO-EXPLICITO-USINA":
            afogamento[u] = v[0].lower()=="sim"
            continue
        chave = u,int(v[0])
        if tag == prefixo:
            familias[chave] = float(v[1])
        elif tag == prefixo+"-POLINOMIOPORPARTES":
            quantidades[chave] = int(v[1])
        elif tag == prefixo+"-POLINOMIOPORPARTES-SEGMENTO":
            segmentos[chave][int(v[1])] = list(map(float,v[2:9]))
        else:
            raise ValueError(f"{arquivo}: registro de curva desconhecido: {tag}")
    curvas = {}
    if familias.keys()!=quantidades.keys() or familias.keys()!=segmentos.keys():
        raise ValueError(f"{arquivo}: família de curvas incompleta")
    for (u,i), nivel in familias.items():
        trechos = segmentos[u,i]
        if set(trechos)!=set(range(1,quantidades[u,i]+1)):
            raise ValueError(f"{arquivo}: segmentos incompletos para UHE {u}, família {i}")
        curva = curvas.setdefault(u,dict(afogamento_explicito=afogamento.get(u,False),familias={}))
        curva["familias"][i] = dict(hjus_ref=nivel,trechos=[trechos[j] for j in sorted(trechos)])
    return curvas


def converter(ds, caso, config):
    if "MLT" not in ds.indice:
        raise ValueError("FPHA: falta a entrada MLT em dessem.arq")
    mlt = ler_mlt(ds.arquivo("MLT"))
    cadastro = fontes_dessem.cadastro(caso,"cadastro_uhe")
    periodo = [datetime.strptime(config[k], "%d/%m/%Y %H:%M") for k in ("PER_INI","PER_FIM")]
    cadastro = Cadastro(cadastro, caso/"entradas/alterar_hidro.xlsx", *periodo)
    grade, influencias = {}, {}
    for u in cadastro:
        vigentes = estados(cadastro, u)
        if any(cad[f"MAQ{i}"] > 0 for cad in vigentes for i in range(1, 6)):
            tem_volume = any(cad["VOLMAX"] > cad["VOLMIN"] for cad in vigentes)
            grade[u] = {"nv": 5 if tem_volume else 1, "nq": 5}
    fp = ds.dad.fp(df=True)
    if fp is not None:
        for r in fp.to_dict("records"):
            import pandas as pd
            u = int(r["codigo_usina"])
            if u in grade:
                for coluna, campo in (("numero_pontos_volume","nv"),("numero_pontos_turbinamento","nq"),("comprimento_janela_volume","janela_percentual")):
                    if pd.notna(r[coluna]):
                        grade[u][campo] = float(r[coluna]) if campo=="janela_percentual" else int(r[coluna])
    if "ILIBS" in ds.indice:
        for tag, *v in decomp.cards(ds.arquivo("ILIBS")):
            if tag == "HIDRELETRICA-CADASTRO-RESERVATORIO-CURVAJUSANTE":
                curvas = ler_curvas(caminho(ds.pasta,v[-1]))
                fontes_dessem.salvar(caso,"poli_jusante",curvas)
                config["HABILITA_POLI_JUSANTE"] = bool(curvas)
            elif tag == "HIDRELETRICA-CADASTRO-RESERVATORIO":
                for registro,cod,*val in decomp.cards(caminho(ds.pasta,v[-1])):
                    if int(cod) not in grade:
                        continue
                    d = influencias.setdefault(int(cod),{})
                    tipo = registro.removeprefix("HIDRELETRICA-VAZAO-JUSANTE-INFLUENCIA-")
                    if tipo == "DEFLUENCIA":
                        d.update(turbinamento=float(val[0]),vertimento=float(val[1]))
                    elif tipo in ("POSTO","USINA"):
                        nome = "incrementais" if tipo=="POSTO" else "defluencias"
                        d.setdefault(nome,{})[int(val[0])] = float(val[1])
                    else:
                        raise ValueError(f"Registro de influência lateral não suportado: {registro}")
    fontes_dessem.salvar(caso,"mlt",{"mlt":mlt})
    fontes_dessem.salvar(caso,"dados_fpha",dict(grade=grade,influencias=influencias))
    config["PROD_HIDR"] = "FPHA"
