"""Conversão dos estágios determinísticos do DECOMP para o despacho horário."""
from __future__ import annotations

import ast
import csv
import json
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from math import isfinite
from pathlib import Path

import pandas as pd
import yaml

from sincro import DECK_PADRAO
from sincro.dados.alteracoes import COLUNAS
from sincro.terminal import mensagem

HORA = timedelta(hours=1)
SERIES = ["COD", "DATA_I", "DATA_F", "VALOR"]
LIMITES = ["COD", "DATA_I", "DATA_F", "LINF", "LSUP"]


def grade(arquivo, inicio, semanas):
    tabela = pd.read_excel(arquivo)
    campos = ["ESTAGIO", "PER", "DUR", "PATAMAR"]
    if set(campos) - set(tabela) or tabela.empty:
        raise ValueError(f"{arquivo}: informe {', '.join(campos)}")
    horas = []
    proxima = inicio
    corte = inicio + timedelta(weeks=semanas)
    descartadas = 0
    for i, (est, data, dur, pat) in enumerate(tabela[campos].itertuples(index=False, name=None), 1):
        if est != i or data != proxima:
            raise ValueError(f"{arquivo}, estágio {i}: esperado início em {proxima:%d/%m/%Y %H:%M}")
        if not pd.notna(dur) or dur <= 0 or int(dur) != dur:
            raise ValueError(f"{arquivo}, estágio {i}: DUR precisa ser um número inteiro positivo de horas")
        proxima += HORA * int(dur)
        if data < corte and pat not in (1, 2, 3):
            raise ValueError(f"{arquivo}, estágio {i}: PATAMAR deve ser 1, 2 ou 3")
        for h in range(int(dur)):
            t = data + HORA * h
            if t < corte:
                horas.append((t, 1 + (t - inicio).days // 7, int(pat)))
            else:
                descartadas += 1
    if descartadas:
        mensagem("AVISO", f"{descartadas} horas do estágio mensal ou posterior ignoradas.")
    return horas


def planilha(arquivo, aba, colunas, linhas):
    pd.DataFrame(linhas, columns=colunas).to_excel(arquivo, sheet_name=aba, index=False, engine="openpyxl")


def planilha_alteracoes(arquivo, linhas):
    tabela = pd.DataFrame(linhas, columns=COLUNAS)
    with pd.ExcelWriter(arquivo, engine="openpyxl") as writer:
        tabela.to_excel(writer, sheet_name="ALTERACOES", index=False)
        folha = writer.sheets["ALTERACOES"]
        folha.freeze_panes = "A2"
        folha.auto_filter.ref = folha.dimensions
        for coluna, largura in zip("ABCDE", (10, 18, 22, 22, 20)):
            folha.column_dimensions[coluna].width = largura


def salvar_yaml(arquivo, dados):
    arquivo.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False, width=160), encoding="utf-8")


def cards(arquivo):
    with arquivo.open(encoding="latin1") as f:
        for linha in csv.reader(f, delimiter=";"):
            if linha and linha[0].strip() and not linha[0].lstrip().startswith(("&", "*")):
                yield [x.strip() for x in linha]


def limites(a, b):
    return tuple(None if pd.isna(v) or abs(float(v)) >= 1e30 else float(v) for v in (a, b))


def intervalos(codigo, horas, valores, exclusivo):
    """Compacta valores contíguos. None marca ausência de restrição."""
    linhas = []
    anterior = None
    for (hora, est, pat), valor in zip(horas, valores, strict=True):
        if valor is not None:
            fim = hora + HORA if exclusivo else hora
            if anterior == valor:
                linhas[-1][2] = fim
            else:
                linhas.append([codigo, hora, fim, *valor])
        anterior = valor
    return linhas


class Caso:
    def __init__(self, pasta, horas):
        self.sistema = pasta / "sistema"
        self.entradas = pasta / "entradas"
        self.sistema.mkdir()
        self.entradas.mkdir()
        self.horas = horas
        self.chaves = sorted({(e, p) for _, e, p in horas})
        self.cad = defaultdict(dict)
        self.linhas = defaultdict(list)

    def serie(self, arquivo, cod, valores):
        self.linhas[arquivo].extend(intervalos(cod, self.horas, ((valores[e,p],) for _,e,p in self.horas), True))

    def restricao(self, arquivo, cod, expr, valores, finais=False, custo=None, *, por_patamar=False):
        if por_patamar:
            if finais or arquivo != "restricoes_hidraulicas":
                raise ValueError("Média por patamar requer restrição hidráulica de vazão")
            if cod in self.cad[arquivo]:
                raise ValueError(f"Código repetido {cod}")
            inicio = self.horas[0][0]
            grupos = {(e, p) for _, e, p in self.horas}
            dados = {"TIPO": "MEDIA", "INTERVALO": "PATAMAR", "EXPR": expr}
            if custo is not None:
                dados["CUSTO_FOLGA"] = custo
            self.cad[arquivo][cod] = dados
            for (e, p), par in sorted(valores.items()):
                if par is None or par == (None, None):
                    continue
                if (e, p) not in grupos:
                    raise ValueError(f"{cod}: patamar {p} ausente no estágio {e}")
                a = inicio + timedelta(weeks=e - 1)
                b = inicio + timedelta(weeks=e) - HORA
                self.linhas[arquivo].append([cod, a, b, *par, p])
            return
        if cod in self.cad[arquivo]:
            raise ValueError(f"Código repetido {cod}")
        dados = {"TIPO": "LIMITE", "EXPR": expr}
        if custo:
            dados["CUSTO_FOLGA"] = custo
        self.cad[arquivo][cod] = dados
        inicio = self.horas[0][0]
        pares = [valores.get((e,p)) if not finais or t + HORA == inicio + timedelta(weeks=e) else None
                 for t,e,p in self.horas]
        self.linhas[arquivo].extend(intervalos(cod, self.horas, pares, False))

    def alteracoes_hidro(self, base, estados):
        for cod, original in base.items():
            campos = {k for usinas in estados.values() for k,v in usinas[cod].items() if original.get(k) != v}
            for campo in sorted(campos):
                por_estagio = {e: usinas[cod].get(campo) for e,usinas in estados.items()}
                pares = [(por_estagio[e],) if por_estagio[e] != original.get(campo) else None
                         for _,e,_ in self.horas]
                for c,a,b,v in intervalos(cod, self.horas, pares, False):
                    self.linhas["alterar_hidro"].append([c,campo,a,b,v])

    def salvar(self):
        for nome in ("alterar_hidro", "alterar_term"):
            planilha_alteracoes(self.entradas / (nome + ".xlsx"), self.linhas[nome])
        for nome in ("restricoes_eletricas", "restricoes_hidraulicas"):
            linhas = self.linhas[nome]
            if nome == "restricoes_hidraulicas":
                linhas = [list(r) + [None] if len(r) == 5 else r for r in linhas]
                planilha(self.entradas / (nome+".xlsx"), "LIM", LIMITES + ["PATAMAR"], linhas)
            else:
                planilha(self.entradas / (nome+".xlsx"), "LIM", LIMITES, linhas)
        for nome in ("demanda","renovaveis","param_eletricos"):
            planilha(self.entradas / (nome+".xlsx"), "Series", SERIES, self.linhas[nome])
        for nome, dados in self.cad.items():
            salvar_yaml(self.sistema / (nome+".yaml"), dados)


def mercado(caso, dad, pasta):
    dp = dad.dp(df=True)
    for sub, grupo in dp.groupby("codigo_submercado"):
        if sub != 11:
            caso.serie("demanda", int(sub), {(int(r.estagio),p): getattr(r,f"carga_{p}")
                        for r in grupo.itertuples() for p in (1,2,3)})
    pee = defaultdict(dict)
    for tag, *v in cards(pasta / "renovaveis.csv"):
        cod = int(v[0])
        if tag == "PEE-CAD":
            pee[cod]["nome"] = v[1]
        elif tag == "PEE-SUBM":
            pee[cod]["sub"] = int(v[1])
        elif tag in ("PEE-CONFIG-PER", "PEE-GER-PER-PAT"):
            for e in range(int(v[1]), int(v[2])+1):
                if tag == "PEE-CONFIG-PER":
                    pee[cod][e] = v[3].lower()
                else:
                    pee[cod][e,int(v[3])] = float(v[4])
    nomes = {}
    def fonte(cod, sub, nome, corte, valores):
        caso.cad["unsi"][cod] = dict(NOME=nome, HABILITA_CORTE=corte, SUB=sub)
        caso.serie("renovaveis", cod, valores)
        return f"RENOVAVEIS({sub},{cod})"
    for cod, d in pee.items():
        modos = {d[e] for e,p in caso.chaves}
        if len(modos)!=1 or not modos <= {"fixo","centralizado"}:
            raise ValueError(f"PEE {cod}: configuração não suportada {modos}")
        nomes[f"ger_pee({cod})"] = fonte(cod,d["sub"],d["nome"],modos=={"centralizado"},d)
    

    pq = dad.pq(df=True)

    for n, ((sub, nome), g) in enumerate(
        pq.groupby(["codigo_submercado", "nome"]),
        max(pee) + 1
    ):
        g = g.sort_values("estagio")
        valores = {}

        for e, p in caso.chaves:
            vigentes = g[g.estagio <= e]

            if vigentes.empty:
                raise ValueError(
                    f"PQ {nome}, submercado {sub}: "
                    f"sem declaração vigente no estágio {e}, "
                    f"patamar {p}."
                )

            valores[e, p] = float(
                vigentes.iloc[-1][f"geracao_{p}"]
            )

        sigla = {1: "SE", 2: "S", 3: "NE", 4: "N"}[sub]

        nomes[f"peq_{nome}_{sigla}"] = fonte(
            n, int(sub), nome, False, valores
        )

        
    ri = dad.ri(df=True)
    for r in ri.itertuples():
        if r.estagio != 1:
            raise ValueError("RI com alterações temporais ainda não suportado")
        valores = {(e,p):getattr(r,f"carga_ande_{p}") for e,p in caso.chaves}
        caso.serie("demanda",50,valores)
        nomes["carga_ande"] = "DEMANDA(50)"
        for grupo,hz in [(1,50),(2,60)]:
            caso.restricao("restricoes_eletricas",f"RI_{hz}",f"GERH_GRUPO(66,{grupo})",
                {(e,p):(getattr(r,f"geracao_minima_{hz}_hz_{p}"),getattr(r,f"geracao_maxima_{hz}_hz_{p}")) for e,p in caso.chaves})
    return nomes


def especiais(caso, pasta, nomes):
    aliases, valores, formulas, vigencias = {}, defaultdict(dict), {}, {}
    lim = defaultdict(dict)
    for tag,*v in cards(pasta / "lib_restricao-eletrica-especial.csv"):
        cod = int(v[0])
        if tag == "ALIAS-ELETRICO":
            aliases[cod] = v[1]
        elif tag == "EXPRESSAO-ELETRICA":
            nomes[v[1]] = v[2]
        elif tag == "RESTRICAO-ELETRICA-FORMULA":
            formulas[cod] = v[1]
        elif tag == "RESTRICAO-ELETRICA-HORIZONTE-PERIODO":
            vigencias[cod] = tuple(map(int,v[1:3]))
        elif tag in ("ALIAS-ELETRICO-VALOR-PERIODO-PATAMAR","RESTRICAO-ELETRICA-LIMITES-FORMULA-PERIODO-PATAMAR"):
            for e,p in caso.chaves:
                if int(v[1]) <= e <= int(v[2]) and v[3] in ("NA","",str(p)):
                    if tag.startswith("ALIAS"):
                        valores[cod][e,p] = float(v[4])
                    else:
                        lim[cod][e,p] = limites(*v[4:6])
        else:
            raise ValueError(f"Card elétrico desconhecido: {tag}")
    for cod,nome in aliases.items():
        caso.cad["param_eletricos"][nome] = {"DESCRICAO": f"ALIAS-ELETRICO {cod}"}
        caso.serie("param_eletricos",nome,valores[cod])
        nomes[nome] = f'PARAM("{nome}")'

    chamadas = {"ener_interc":"INT","ger_usih":"GERH","ger_usit":"GERT","ger_conjh":"GERH_GRUPO","val_demanda":"DEMANDA"}
    class Traduzir(ast.NodeTransformer):
        def visit_Name(self,no):
            return expandir(no.id)
        def visit_Call(self,no):
            nome = no.func.id
            if nome in ("PARAM","DEMANDA","RENOVAVEIS"):
                return no
            args = [int(i.value) for i in no.args]
            if nome == "ger_pee":
                return expandir(f"ger_pee({args[0]})")
            if nome == "ener_interc":
                args = [12 if c==6 else c for c in args]
            return ast.Call(ast.Name(chamadas[nome],ast.Load()),[ast.Constant(i) for i in args],[])
    @lru_cache(None)
    def expandir(nome):
        if nome not in nomes:
            raise ValueError(f"Expressão elétrica não declarada: {nome}")
        return Traduzir().visit(ast.parse(nomes[nome].strip(),mode="eval").body)
    for c,formula in formulas.items():
        expr = ast.unparse(Traduzir().visit(ast.parse(formula.strip(), mode="eval").body))
        i,f = vigencias[c]
        vs = {k:v for k,v in lim[c].items() if i<=k[0]<=f and v!=(None,None)}
        caso.restricao("restricoes_eletricas",f"ESPECIAL_{c}",expr,vs)


def termicas(caso, dad, gnl=None):
    estados = []

    tabela = dad.ct(df=True)

    if gnl is not None:
        tg = gnl.tg(df=True)

        if tg is not None and not tg.empty:
            tg = tg.rename(columns={"nome": "nome_usina"})

            tabela = pd.concat(
                [tabela, tg],
                ignore_index=True
            )

    caso.cad["cadastro_ute"] = {}
    if tabela is not None:
        for cod, grupo in tabela.groupby("codigo_usina"):
            cod = int(cod)
            grupo = grupo.sort_values("estagio")
            if grupo.estagio.duplicated().any():
                raise ValueError(f"UTE {cod}: estágio CT/TG duplicado")
            primeira = grupo.iloc[0]
            caso.cad["cadastro_ute"][cod] = dict(NOME=primeira.nome_usina, SUB=int(primeira.codigo_submercado),
                POT=0, FCMAX=100, CVU=0, GTMIN=0, TEIF=0, IP=0)
            estados.append((cod, primeira.nome_usina, 99999, 0))
            por_estagio = {e: grupo[grupo.estagio <= e] for e,_ in caso.chaves}
            for campo, coluna in (("GTMIN","inflexibilidade"), ("POT","disponibilidade"), ("CVU","cvu")):
                valores = {k: float(por_estagio[k[0]].iloc[-1][f"{coluna}_{k[1]}"])
                           if not por_estagio[k[0]].empty else 0 for k in caso.chaves}
                for c,a,b,v in intervalos(cod, caso.horas, [(valores[e,p],) for _,e,p in caso.horas], False):
                    caso.linhas["alterar_term"].append([c,campo,a,b,v])

    planilha(caso.entradas / "term_init.xlsx", "UTE", ["COD", "NOME", "TEMPO", "STATUS"], estados)


def rede(caso, linhas):
    subs = yaml.safe_load((DECK_PADRAO/"sistema/sub.yaml").read_text("utf8"))
    mapa = {"N":4,"NE":3,"SE":1,"S":2,"FC":11,"IV":12}
    ligacoes = defaultdict(dict)
    for l in linhas:
        if l.startswith("IA "):
            _,est,de,para,*val = l.split()
            for direcao,(i,j) in enumerate(((mapa[de],mapa[para]),(mapa[para],mapa[de]))):
                ligacoes[i,j][int(est)] = list(map(float,val[direcao::2]))
    for i,j in [(1,50),(50,1)]:
        ligacoes[i,j][1] = [99999.0]*3
    for (i,j),dados in ligacoes.items():
        chave=f"{i:02d}>{j:02d}"
        v={k:dados[max(s for s in dados if s<=k[0])][k[1]-1] for k in caso.chaves}
        caso.cad["interc"].setdefault(i,{})[chave]=dict(NOME=chave,LIM=max(v.values()))
        if len(set(v.values())) > 1:
            caso.cad["interc"][i][chave]["VIGENCIAS"] = [
                [a.isoformat(), b.isoformat(), x] for _,a,b,x in
                intervalos(chave, caso.horas, [(v[e,p],) for _,e,p in caso.horas], False)]
    for cod,sub in subs.items():
        sub["INTERC"]=[j for i,j in ligacoes if i==cod]
    caso.cad["sub"]=subs

def detectar_registro_hidr(arquivo):
    """Identifica o formato binário do cadastro hidráulico."""

    tamanho = arquivo.stat().st_size

    formatos = [n for n in (792, 832) if tamanho and tamanho % n == 0]
    if len(formatos) != 1:
        raise ValueError(
            f"{arquivo}: tamanho HIDR não suportado "
            f"({tamanho} bytes)"
        )

    return formatos[0]

def cadastro_hidr(arquivo, codigos, registro=832):
    """Lê registros HIDR de 792 ou 832 bytes."""
    
    import struct
    dados=arquivo.read_bytes()
    if not len(codigos) or min(codigos) < 1:
        raise ValueError("Lista de UHE vazia ou com código inválido")
    if len(dados)%registro or max(codigos)*registro>len(dados):
        raise ValueError(f"{arquivo}: esperado HIDR com registros de {registro} bytes")
    cadastro={}
    for cod in codigos:
        base=(cod-1)*registro
        def ler(pos,formato):
            if registro == 792:
                if pos in (64,104) and formato == "5d":
                    pos,formato = (64 if pos == 64 else 84),"5f"
                elif pos >= 144:
                    pos -= 40
            return struct.unpack_from("<"+formato,dados,base+pos)
        u={"NOME":dados[base:base+12].decode("latin1").strip()}
        for campo,pos,tipo in (("POSTO",12,"i"),("SUB",24,"i"),("JUSANTE",32,"i"),("DESVIO",36,"i"),
            ("VOLMIN",40,"f"),("VOLMAX",44,"f"),("VOLVERT",48,"f"),("VOLDESV",52,"f"),("CMIN",56,"f"),("CMAX",60,"f"),
            ("CONJ_MAQ",192,"i"),("PROD_ESP",576,"f"),("PERDAS",580,"f"),("CFUGAMED",732,"f"),
            ("VERT_CFUGA",736,"i"),("QMIN_HIST",748,"i"),("TIPO_TURBINA",756,"i"),("TIPO_PERDAS",772,"i"),
            ("VOLREF",827,"f")):
            u[campo]=ler(pos,tipo)[0]
        for campo,pos,fmt,idx in (("PCV",64,"5d",0),("PAC",104,"5d",0),("EVAPM",144,"12i",1),
            ("MAQ",196,"5i",1),("POTEF",216,"5f",1),("HEF",536,"5f",1),("QEF",556,"5i",1)):
            u.update({f"{campo}{i}":v for i,v in enumerate(ler(pos,fmt),idx)})
        for i in range(1,6):
            u[f"SUB_MAQ{i}"] = (50 if i==1 else 12) if cod==66 else u["SUB"]
        u["REGUL"] = chr(dados[base + registro - 1]).strip()
        cadastro[cod]=u
    return cadastro


def alteracoes(linhas, cadastro, mes_operativo, semanas):
    """Cadastros independentes por estágio, respeitando a vigência do AC."""
    meses="JAN FEV MAR ABR MAI JUN JUL AGO SET OUT NOV DEZ".split()
    mudancas=defaultdict(list)
    campos={"VOLREF":"VOLREF","VOLMIN":"VOLMIN","VOLMAX":"VOLMAX","VMDESV":"VOLDESV","VSVERT":"VOLVERT",
            "JUSMED":"CFUGAMED","NUMJUS":"JUSANTE","NUMPOS":"POSTO","JUSENA":"JUSENA","NPOSNW":"NPOSNW",
            "VAZMIN":"QMIN_HIST","NUMCON":"CONJ_MAQ","DESVIO":"DESVIO",
            "PROESP":"PROD_ESP","PERHID":"PERDAS","TIPERH":"TIPO_PERDAS",
            "VERTJU":"VERT_CFUGA","VTFUGA":"VERT_CFUGA"}
    for l in linhas:
        if not l.startswith("AC "):
            continue
        cod=int(l[4:7])
        if cod not in cadastro:
            continue
        tipo,*v=l[8:68].split()
        data=l[68:].split()
        semana=1
        if data:
            mes,sem,ano=data
            if (int(ano),meses.index(mes)+1)>mes_operativo:
                continue
            semana=int(sem) if (int(ano),meses.index(mes)+1)==mes_operativo else 1
        indexados={"COTVOL":"PCV","COTARE":"PAC","NUMMAQ":"MAQ","POTEFE":"POTEF",
                   "COFEVA":"EVAPM","ALTEFE":"HEF","VAZEFE":"QEF"}
        if tipo in indexados:
            campo=indexados[tipo]+str(int(v[0])-(tipo in ("COTVOL","COTARE")))
            valor=float(v[1].replace("D","E"))
        else:
            if tipo not in campos:
                raise ValueError(f"UHE {cod}: AC {tipo} sem campo equivalente no cadastro SINCRO")
            campo=campos[tipo]
            valor=float(v[0].replace("D","E"))
        if tipo in ("NUMMAQ","NUMPOS","NPOSNW","JUSENA","NUMJUS","DESVIO","NUMCON"):
            valor=int(valor)
        mudancas[semana].append((cod,campo,valor))
        if tipo=="DESVIO":
            mudancas[semana].append((cod,"QDESMAX",float(v[1])))
    atual=cadastro
    result={}
    for e in range(1,semanas+1):
        atual={c:dict(u) for c,u in atual.items()}
        for c,k,v in mudancas[e]:
            atual[c][k]=v
        result[e]=atual
    return result


def hidraulicas(caso,dad,estados,bombas):
    for cab,lim,comp in (("re","lu","fu"),("hv","lv","cv"),("hq","lq","cq")):
        declaracoes=getattr(dad,cab)(df=True)
        if declaracoes is None:
            continue
        ls=getattr(dad,lim)(df=True)
        cs=getattr(dad,comp)(df=True)
        eletrica=cab=="re"
        arquivo="restricoes_eletricas" if eletrica else "restricoes_hidraulicas"
        for r in declaracoes.itertuples():
            c=int(r.codigo_restricao)
            componentes=cs[cs.codigo_restricao==c]
            limites_c=ls[ls.codigo_restricao==c]
            variantes=defaultdict(dict)
            for e,p in caso.chaves:
                if not r.estagio_inicial<=e<=r.estagio_final:
                    continue
                termos=[]
                for _,g in componentes.groupby(["codigo_usina"]+([] if eletrica else ["tipo"])):
                    g=g[g.estagio<=e]
                    if g.empty:continue
                    for t in g[g.estagio==g.estagio.max()].itertuples():
                        u=int(t.codigo_usina)
                        if eletrica:
                            termo=f"GERH({u})" if pd.isna(t.frequencia) else f"GERH_GRUPO({u},{1 if t.frequencia==50 else 2})"
                        else:
                            if cab == "hv" and t.tipo != "VARM":
                                raise ValueError(f"HV {c}: {t.tipo} requer conversão de volume acumulado específica")
                            if t.tipo=="QBOM":
                                u=bombas[u]
                            termo=f"{t.tipo}({u})"
                            if t.tipo=="VARM":
                                termo=f"({termo} - {estados[e][u]['VOLMIN']})"
                        termos.append(f"{t.coeficiente} * {termo}")
                vig=limites_c[limites_c.estagio<=e].sort_values("estagio")
                if vig.empty:continue
                sufixo="" if cab=="hv" else f"_{p}"
                par=limites(*(vig.iloc[-1]["limite_"+k+sufixo] for k in ("inferior","superior")))
                if par!=(None,None):
                    if not termos:raise ValueError(f"{cab} {c} sem componentes")
                    variantes[" + ".join(termos)][e,p]=par
            for n,(expr,v) in enumerate(variantes.items(),1):
                cod=f"{cab.upper()}_{c}"+(f"_{n}" if len(variantes)>1 else "")
                caso.restricao(arquivo,cod,expr,v,finais=cab=="hv",por_patamar=cab=="hq")


def configurar_modelo(config, limite_horas_regularizacao=None, estrategia_folgas=None):
    """Mantém os padrões do deck quando a opção não foi informada."""
    if limite_horas_regularizacao is not None:
        config["LIMITE_HORAS_REGULARIZACAO"] = limite_horas_regularizacao
    if estrategia_folgas is not None:
        config["ESTRATEGIA_FOLGAS"] = estrategia_folgas
    limite = config.get("LIMITE_HORAS_REGULARIZACAO", 0)
    if type(limite) not in (float, int) or not isfinite(limite) or limite < 0:
        raise ValueError("LIMITE_HORAS_REGULARIZACAO deve ser finito e não negativo")
    if config.get("ESTRATEGIA_FOLGAS", "COMPLETA") not in ("ADAPTATIVA", "COMPLETA"):
        raise ValueError("ESTRATEGIA_FOLGAS deve ser COMPLETA ou ADAPTATIVA")


def salvar_estado_hidraulico(entradas, uh, vigentes):
    """Usa o UH da fonte selecionada e o cadastro após os AC iniciais."""
    if uh.codigo_usina.duplicated().any() or set(uh.codigo_usina) != set(vigentes):
        raise ValueError("Registros UH repetidos ou incompatíveis com o cadastro convertido")
    linhas = []
    for r in uh.itertuples():
        c = int(r.codigo_usina)
        u = vigentes[c]
        minimo, maximo = u["VOLMIN"], u["VOLMAX"]
        if not (isfinite(minimo) and isfinite(maximo) and minimo <= maximo):
            raise ValueError(f"UHE {c}: limites de volume inválidos [{minimo}, {maximo}]")
        if pd.notna(r.volume_inicial):
            percentual = float(r.volume_inicial)
        elif maximo == minimo:
            percentual = 0.0
        else:
            referencia = u["VOLREF"]
            # O HIDR armazena hm³ em precisão simples e os AC podem ser decimais.
            tol = 1e-7 * max(abs(minimo), abs(maximo))
            if not minimo - tol <= referencia <= maximo + tol:
                raise ValueError(f"UHE {c}: UH sem volume inicial e VOLREF {referencia} "
                                 f"fora de [{minimo}, {maximo}] hm³")
            volume = min(maximo, max(minimo, referencia))
            percentual = 100 * ((volume - minimo) / (maximo - minimo))
            mensagem("AVISO", f"UHE {c}: UH sem volume inicial, usado VOLREF de {referencia:g} hm³ "
                  f"({percentual:g}% do volume útil).")
        if not 0 <= percentual <= 100:
            raise ValueError(f"UHE {c}: volume inicial inválido ({percentual}%)")
        evapora = pd.notna(r.evaporacao) and r.evaporacao == 1
        linhas.append([c, getattr(r, "nome_usina", u["NOME"]), percentual, 0, bool(evapora)])
    planilha(entradas/"hidro_init.xlsx", "UHE",
             ["COD", "NOME", "VUTIL", "VMETA", "HABILITA_EVAPORACAO"], linhas)


def agua(caso,dad,pasta,linhas,previsoes,mes_operativo,*,arquivo_hidr=None,registro=None,
         uh_selecionadas=None, converter_afluencias=True):
    from struct import unpack_from
    if uh_selecionadas is None:
        uh=dad.uh(df=True)
        uh=uh[uh.configuracao_newave.fillna("")!="NW"]
    else:
        uh=uh_selecionadas.assign(limite_superior_vertimento=None)
    codigos=list(map(int,uh.codigo_usina))
    arquivo=arquivo_hidr or pasta/"hidr.dat"
    if registro is None:
        registro = detectar_registro_hidr(arquivo)
    base=cadastro_hidr(arquivo,codigos,registro)
    binario=arquivo.read_bytes()
    semanas=max(e for e,p in caso.chaves)
    inicio=caso.horas[0][0]
    estados=alteracoes(linhas,base,mes_operativo,semanas)
    for usinas in [base, *estados.values()]:
        for u in usinas.values():
            j=u["JUSANTE"]
            visitados=set()
            while j and j not in usinas:
                if j in visitados:raise ValueError(f"Ciclo de jusante em {j}")
                visitados.add(j)
                if j < 1 or j * registro > len(binario):
                    raise ValueError(f"{arquivo}: jusante {j} fora do cadastro")
                j=unpack_from("<i",binario,(j-1)*registro+32)[0]
            u["JUSANTE"]=j
    caso.alteracoes_hidro(base, estados)
    salvar_estado_hidraulico(caso.entradas, uh, estados[1])
    vazoes=[]
    usos=[]
    registros_rq = dad.rq(df=True)
    percentuais_rq = {} if registros_rq is None else {int(r.codigo_ree): r for r in registros_rq.itertuples()}
    for r in uh.itertuples():
        c=int(r.codigo_usina)
        caso.cad["cadastro_uhe"][c] = base[c]
        if pd.notna(r.limite_superior_vertimento):
            caso.restricao("restricoes_hidraulicas",f"UH_VERT_{c}",f"QVER({c})",
                           {k:(None,float(r.limite_superior_vertimento)) for k in caso.chaves}, por_patamar=True)
        rq = percentuais_rq.get(r.codigo_ree)
        if rq:
            minimo = {k:estados[k[0]][c]["QMIN_HIST"] * getattr(rq, f"vazao_{k[0]}") / 100
                      for k in caso.chaves}
            if any(v > 0 for v in minimo.values()):
                caso.restricao("restricoes_hidraulicas",f"RQ_{c}",f"QDEF({c})",
                               {k:(v,None) for k,v in minimo.items() if v>0}, por_patamar=True)
        valores=[]
        if not converter_afluencias:
            continue
        for _,e,p in caso.horas:
            posto=str(estados[e][c]["POSTO"])
            if posto not in previsoes.columns:
                raise ValueError(f"UHE {c}, estágio {e}: posto {posto} do cadastro sem previsão no DECOMP")
            valores.append((float(previsoes.loc[e,posto]),))
        vazoes.extend(intervalos(c,caso.horas,[(max(0,v),) for v, in valores],False))
        negativos=[(v,"VAZ_INCR") if v<0 else None for v, in valores]
        usos.extend(intervalos(c,caso.horas,negativos,False))
    planilha(caso.entradas/"vazoes.xlsx","VAZOES",["COD","DATA_I","DATA_F","VAZ_INCR"],vazoes)
    hist=[]
    vi = dad.vi(df=True)
    for r in (() if vi is None else vi.itertuples()):
        c=int(r.codigo_usina)
        dur=int(r.duracao)
        for usinas in estados.values():
            caso.cad["tviag"][f"{c}>{usinas[c]['JUSANTE']}"] = dur
        for h in range(1,dur+1):
            hist.append([c,inicio-h*HORA,inicio-h*HORA,getattr(r,f"vazao_{1+(h-1)//168}")])
    planilha(caso.entradas/"defluencias.xlsx","HIST",["COD","DATA_I","DATA_F","VAZ_DFL"],hist)
    simuladas = set(codigos)
    ti = dad.ti(df=True)
    for r in (() if ti is None else ti.itertuples()):

        c = int(r.codigo_usina)

        if c not in simuladas:
            print(
                f"[AVISO] Registro TI da UHE {c} ignorado: "
                "usina não simulada."
            )
            continue

        usos.extend(intervalos(
            c,
            caso.horas,
            [(-getattr(r, f"taxa_{e}"), "TI")
            for _, e, _ in caso.horas],
            False
        ))

    planilha(caso.entradas/"usos_consultivos.xlsx","USOS",["COD","DATA_I","DATA_F","VAZAO","ORIGEM"],usos)
    # VE (volume de espera) intencionalmente não convertido.
    bombas={}
    for l in linhas:
        if l.startswith("UE "):
            _,cod,sub,*rest=l.split()
            de,para,qmin,qmax,cons=rest[-5:]
            bombas[int(cod)]=int(de)
            caso.cad["bomb"][int(de)]=dict(NOME=" ".join(rest[:-5]),SUB=int(sub),JUSANTE=int(para),
                                            QMIN=float(qmin),QMAX=float(qmax),CONS=float(cons))
    hidraulicas(caso,dad,estados,bombas)


def converter(pasta, discretizacao, destino, *, arquivo_hidr=None, registro=None, linhas_ac=None,
              uh_selecionadas=None, etapas_dessem=frozenset(), agrupar=True,
              limite_horas_regularizacao=None, estrategia_folgas=None):
    from idecomp.decomp import Dadger, Vazoes, Dadgnl
    pasta, destino=Path(pasta),Path(destino)
    if destino.exists():
        raise ValueError(f"Destino já existe: {destino}")
    revisao=(pasta/"caso.dat").read_text("latin1").strip()
    indice=(pasta/revisao).read_text("latin1").splitlines()
    arquivo=pasta/indice[0].strip()
    dad=Dadger.read(str(arquivo))
    vazoes=Vazoes.read(str(pasta/indice[1].strip()))
    previsoes=vazoes.previsoes.set_index("estagio")
    cabecalho=next(s for s in vazoes.data if hasattr(s,"mes_inicial"))
    inicio=datetime(dad.dt.ano,dad.dt.mes,dad.dt.dia)
    horas=grade(discretizacao,inicio,len(previsoes))
    if len(vazoes.numero_aberturas_estagios)>len(previsoes):
        mensagem("AVISO", f"Dados a partir do estágio mensal {len(previsoes)+1} ignorados.")
    linhas=arquivo.read_text("latin1").splitlines()
    destino.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=destino.parent) as temporario:
        novo=Path(temporario)/"caso"
        novo.mkdir()
        caso=Caso(novo,horas)
        for nome in ("bomb","tviag","cortes_decomp","restricoes_eletricas","restricoes_hidraulicas","param_eletricos"):
            caso.cad[nome]={}
        if "rede" not in etapas_dessem:
            rede(caso,linhas)
        else:
            caso.cad["sub"]=yaml.safe_load((DECK_PADRAO/"sistema/sub.yaml").read_text("utf8"))
        if "termicas" not in etapas_dessem:
            arquivo_gnl = pasta / f"dadgnl{arquivo.suffix}"

            gnl = (
                Dadgnl.read(str(arquivo_gnl))
                if arquivo_gnl.exists()
                else None
            )

            termicas(caso, dad, gnl)
        nomes = {}
        if not {"demanda","renovaveis","restricoes_eletricas_e_parametros"} <= etapas_dessem:
            nomes = mercado(caso,dad,pasta)
        if "restricoes_eletricas_e_parametros" not in etapas_dessem:
            especiais(caso,pasta,nomes)
        if linhas_ac is not None:
            linhas = [l for l in linhas if not l.startswith("AC ")] + linhas_ac
        agua(caso,dad,pasta,linhas,previsoes,(cabecalho.ano_mes_inicial,cabecalho.mes_inicial),
             arquivo_hidr=arquivo_hidr,registro=registro,uh_selecionadas=uh_selecionadas,
             converter_afluencias="afluencias" not in etapas_dessem)
        caso.salvar()
        planilha(caso.entradas/"discretizacao.xlsx","DISCRETIZACAO",["ESTAGIO","PER","DUR","PATAMAR"],
                 [(i,t,1,p) for i,(t,e,p) in enumerate(horas,1)])
        config=json.loads((DECK_PADRAO/"config.json").read_text("utf8"))
        configurar_modelo(config, limite_horas_regularizacao, estrategia_folgas)
        config.update(NOME_ESTUDO=pasta.name,PER_INI=inicio.strftime("%d/%m/%Y %H:%M"),
                      PER_FIM=horas[-1][0].strftime("%d/%m/%Y %H:%M"),PROD_HIDR="CONSTANTE",
                      HABILITA_MOD_HIDRO=True,HABILITA_SAE=False,HABILITA_FCF=False,LIMITAR_POTENCIA_NOMINAL_UHE=True,
                      HABILITA_RES_HIDRO_MED=("restricoes_hidraulicas" not in etapas_dessem or
                                               config.get("HABILITA_RES_HIDRO_MED", False)),
                      HABILITA_POLI_JUSANTE=False,HABILITA_ENGOLIMENTO_MAXIMO=False,
                      ENGOLIMENTO_POR_CORTES_FPHA=False,HABILITA_AFOGAMENTO_EXPLICITO=False)
        (novo/"config.json").write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding="utf8")
        penal=yaml.safe_load((DECK_PADRAO/"sistema/penalidades.yaml").read_text("utf8"))
        penal["DEFICIT"]=float(dad.cd(df=True).iloc[0].custo_1)
        salvar_yaml(caso.sistema/"penalidades.yaml",penal)
        if agrupar:
            from sincro.conversores.grupos import gravar_grupos
            gravar_grupos(novo)
        novo.rename(destino)
    return destino

