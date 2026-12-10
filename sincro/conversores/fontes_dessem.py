"""Etapas de conversão dos registros operativos do DESSEM."""
import ast
from collections import defaultdict
from datetime import timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
import yaml

from sincro.conversores import contratos_dessem, decomp, restricoes

SUB = {"SE":1, "S":2, "NE":3, "N":4, "FC":11, "IV":12, "ANDE":50}


def cadastro(caso, nome):
    return yaml.safe_load((caso/"sistema"/(nome+".yaml")).read_text("utf8")) or {}


def salvar(caso, nome, dados):
    decomp.salvar_yaml(caso/"sistema"/(nome+".yaml"), dados)


def controle_cheias(ds, caso, horas):
    """Projeta limites VE vigentes na grade horária; lacunas ficam sem restrição."""
    tabela = ds.dad.ve(df=True)
    declaradas, linhas = {}, []
    if tabela is not None:
        usinas = cadastro(caso, "cadastro_uhe")
        janela = ds.janela_tm(horas)
        for codigo, grupo in tabela.groupby("codigo_usina"):
            u = int(codigo)
            valores = np.full(len(janela.amostras), np.nan)
            for r in grupo.itertuples():
                a, b = ds.instante(r, "inicial"), ds.instante(r, "final")
                if not 0 <= r.volume <= 100 or b <= a:
                    raise ValueError(f"VE da UHE {u}: percentual ou vigência inválida")
                valores[(janela.amostras >= a) & (janela.amostras < b)] = r.volume
            limites = janela.limites_horarios([(None, v) for v in valores])
            registros = decomp.intervalos(u, horas, [None if v is None else (v[1],) for v in limites], True)
            if registros:
                if u not in usinas:
                    raise ValueError(f"VE da UHE {u}: usina ausente do cadastro")
                declaradas[u] = {"NOME": usinas[u]["NOME"]}
                linhas.extend(registros)
    salvar(caso, "controle_cheias", declaradas)
    decomp.planilha(caso/"entradas/volume_espera.xlsx", "Series", decomp.SERIES, linhas)


def remapear_renovaveis_decomp(caso, mapa):
    class Tradutor(ast.NodeTransformer):
        def visit_Call(self, no):
            if isinstance(no.func,ast.Name) and no.func.id=="RENOVAVEIS":
                codigo = no.args[1].value
                if codigo not in mapa:
                    raise ValueError(f"Informe equivalencias.renovaveis.{codigo} para a oferta DECOMP no cadastro DESSEM")
                return ast.parse(mapa[codigo],mode="eval").body
            return self.generic_visit(no)
    restricoes = cadastro(caso,"restricoes_eletricas")
    for dados in restricoes.values():
        expr = ast.parse(dados["EXPR"],mode="eval")
        dados["EXPR"] = ast.unparse(Tradutor().visit(expr))
    salvar(caso,"restricoes_eletricas",restricoes)


def validar_referencias(sistema):
    """Confere os códigos depois que os cadastros das duas fontes foram combinados."""
    uhes = set(sistema["uhe_init"])
    subs = {c for c,s in sistema["sub"].items() if s["TIPO"]=="REAL"}
    fontes = {(f["SUB"],c) for c,f in sistema["unsi"].items()}
    dominios = {"CONTRATO":set(sistema.get("contratos",{})),"GERH":uhes,"GERT":set(sistema["ute_init"]),"DEMANDA":subs,
                "RENOVAVEIS":fontes,"OFERTA_RENOVAVEL":fontes,
                "PARAM":set(sistema.get("param_eletricos",{})),
                "GERH_GRUPO":{(c,g) for c in uhes for g in range(1,6)},
                "INT":{tuple(map(int,lig.split(">"))) for grupo in sistema["interc"].values() for lig in grupo},
                "QBOM":set(sistema["bomb"])}
    for nome in ("VARM","QTUR","QVER","QDES","QDEF","GHID"):
        dominios[nome]=uhes
    for grupo in ("elec_res","hidr_res","lpp"):
        for codigo,r in sistema.get(grupo,{}).items():
            for expr in [r["EXPR"],*r.get("CONTROLES",[]),*r.get("SELETORES",[])]:
                for no in ast.walk(ast.parse(expr,mode="eval")):
                    if isinstance(no,ast.Call):
                        if not isinstance(no.func,ast.Name) or no.func.id not in dominios or not all(isinstance(a,ast.Constant) for a in no.args):
                            raise ValueError(f"{codigo}: referência inválida em {expr}")
                        args = tuple(a.value for a in no.args)
                        chave = args[0] if len(args)==1 else args
                        if chave not in dominios[no.func.id]:
                            raise ValueError(f"{codigo}: {ast.unparse(no)} ausente no cadastro selecionado")
    if sistema["config"]["HABILITA_FCF"] and set(sistema["cortes"]["uhe"])-uhes:
        raise ValueError("Os cortes da FCF contêm usinas ausentes no caso híbrido")


class Eletricas:
    def __init__(self, caso, horas):
        self.caso = caso
        self.horas = horas
        self.nome = "restricoes_eletricas"
        self.cad = cadastro(caso,self.nome)
        self.arquivo = caso/"entradas"/(self.nome+".xlsx")
        self.linhas = pd.read_excel(self.arquivo).values.tolist()

    def remover(self, prefixos):
        self.cad = {k:v for k,v in self.cad.items() if not k.startswith(prefixos)}
        self.linhas = [r for r in self.linhas if r[0] in self.cad]

    def adicionar(self, cod, expr, valores):
        self.cad[cod] = {"TIPO":"LIMITE","EXPR":expr}
        self.linhas.extend(decomp.intervalos(cod,self.horas,valores,False))

    def salvar(self):
        salvar(self.caso,self.nome,self.cad)
        decomp.planilha(self.arquivo,"LIM",decomp.LIMITES,self.linhas)


def rede(ds, eletricas):
    caso, horas = eletricas.caso, eletricas.horas
    subs = cadastro(caso, "sub")
    for sub in subs.values():
        sub["INTERC"] = []
    for r in ds.dad.sist(df=True).itertuples():
        cod = int(r.codigo_submercado)
        subs.setdefault(cod, {"REE":[], "TIPO":"FICTICIO" if r.ficticio else "REAL","INTERC":[]})
        subs[cod]["NOME"] = r.nome_submercado
    eletricas.remover("IA_")
    interc = {}
    def ligacao(i,j,vs):
        chave = f"{i:02d}>{j:02d}"
        subs[i]["INTERC"].append(j)
        interc.setdefault(i,{})[chave] = {"NOME":chave,"LIM":max(vs)}
        if min(vs) != max(vs):
            interc[i][chave]["VIGENCIAS"] = [[a.isoformat(), b.isoformat(), x] for _,a,b,x in
                decomp.intervalos(chave, horas, [(v,) for v in vs], False)]
    ia = ds.dad.ia(df=True)
    for (de,para),g in ia.groupby(["nome_submercado_de","nome_submercado_para"]):
        for i,j,col in ((de,para,"capacidade_de"),(para,de,"capacidade_para")):
            _, valores = ds.series(g.assign(grupo=1), horas,col,"grupo")[0]
            ligacao(SUB[i],SUB[j],[v for v, in valores])
    for i,j in [(1,50),(50,1)]:
        ligacao(i,j,[99999.0]*len(horas))
    salvar(caso,"sub",subs)
    salvar(caso,"interc",interc)


def renovaveis(ds, caso, horas):
    usinas, subs, series = {}, {}, {}
    janela = ds.janela_tm(horas)
    inicio = janela.amostras[0]
    @lru_cache(None)
    def indice(dia,hora,meia):
        t = restricoes.instante(f"{dia:>2} {hora or '0':>2} {meia or '0'}",*ds.horizonte)
        return max(0,min(len(janela.amostras),int((t-inicio)/timedelta(minutes=30))))
    for tag,*v in decomp.cards(ds.arquivo("EOLICA")):
        c = int(v[0])
        if tag == "EOLICA":
            usinas[c] = (v[1],bool(int(v[4])))
        elif tag == "EOLICASUBM":
            subs[c] = SUB[v[1]]
        elif tag == "EOLICA-GERACAO":
            if c not in series:
                series[c] = np.full(len(janela.amostras),np.nan)
            series[c][indice(*v[1:4]):indice(*v[4:7])] = float(v[7])
    dados, linhas = {}, []
    for c,(nome,corte) in usinas.items():
        if c not in series or np.isnan(series[c]).any():
            raise ValueError(f"EOLICA {c}: série incompleta no horizonte solicitado")
        dados[c] = dict(NOME=f"{nome} ({c})",HABILITA_CORTE=corte,SUB=subs[c])
        medias = janela.medias_horarias(series[c])
        linhas.extend(decomp.intervalos(c,horas,[(float(v),) for v in medias],True))
    salvar(caso,"unsi",dados)
    decomp.planilha(caso/"entradas/renovaveis.xlsx","Series",decomp.SERIES,linhas)


def estado_hidraulico(ds, caso):
    uhes = cadastro(caso,"cadastro_uhe")
    uh = ds.dad.uh(df=True)
    if set(uh.codigo_usina) != set(uhes):
        raise ValueError("UH do DESSEM e cadastro convertido têm conjuntos de UHE distintos. Confira as usinas antes de combinar estados e restrições.")
    linhas = [(int(r.codigo_usina),r.nome_usina,float(r.volume_inicial),0,bool(r.evaporacao == 1)) for r in uh.itertuples()]
    decomp.planilha(caso/"entradas/hidro_init.xlsx","UHE",["COD","NOME","VUTIL","VMETA","HABILITA_EVAPORACAO"],linhas)


def historico(ds,caso,horas):
    from idessem.dessem.deflant import Deflant
    uhes = cadastro(caso,"cadastro_uhe")
    from sincro.dados.alteracoes import Cadastro
    uhes = Cadastro(uhes, caso/"entradas/alterar_hidro.xlsx", horas[0][0], horas[-1][0])
    tabela = ds.dad.tviag(df=True)
    dados = Deflant.read(str(ds.arquivo("DEFLANT"))).defant(df=True)
    tempos, linhas = {}, []
    inicio = horas[0][0]
    for r in tabela.itertuples():
        if r.tipo_elemento_jusante != "H":
            continue  # O balanço do SINCRO calcula somente trânsito entre usinas.
        i,j,dur = int(r.codigo_usina_montante),int(r.codigo_elemento_jusante),int(r.duracao)
        if i not in uhes or uhes[i]["JUSANTE"] != j:
            raise ValueError(f"TVIAG {i}>{j} incompatível com a cascata do caso")
        tempos[f"{i}>{j}"] = dur
        inicio_hist = inicio - timedelta(hours=dur)
        if not dur:
            continue
        amostras = pd.date_range(inicio_hist,periods=2*dur,freq="30min")
        vs = pd.Series(np.nan,index=amostras)
        for v in dados[(dados.codigo_usina_montante==i)&(dados.codigo_elemento_jusante==j)&(dados.tipo_elemento_jusante=="H")].itertuples():
            def data(lado):
                d = getattr(v,"dia_"+lado)
                if d == "F":
                    return inicio
                if d == "I":
                    return inicio_hist
                h,m = getattr(v,"hora_"+lado),getattr(v,"meia_hora_"+lado)
                base = inicio.normalize().replace(day=1)
                if int(d)>=inicio.day:
                    base -= pd.DateOffset(months=1)
                return base.replace(day=int(d)) + pd.Timedelta(hours=0 if pd.isna(h) else int(h),
                                                               minutes=0 if pd.isna(m) else 30*int(m))
            vs.loc[(amostras>=data("inicial"))&(amostras<data("final"))] = v.defluencia
        medias = vs.resample("h").mean()
        if vs.isna().any():
            lacunas = vs[vs.isna()].index
            decomp.mensagem("AVISO",f"DEFANT {i}>{j}: {len(lacunas)}/{2*dur} meias-horas ausentes entre "
                            f"{lacunas[0]} e {lacunas[-1]}. Média das amostras disponíveis; horas vazias omitidas.")
        linhas.extend([i,t,t,float(v)] for t,v in medias.dropna().items())
    salvar(caso,"tviag",tempos)
    decomp.planilha(caso/"entradas/defluencias.xlsx","HIST",["COD","DATA_I","DATA_F","VAZ_DFL"],linhas)


def termicas(ds, eletricas):
    from idessem.dessem.termdat import Term
    from idessem.dessem.operut import Operut
    term = Term.read(str(ds.arquivo("CADTERM")))
    oper = Operut.read(str(ds.arquivo("OPERUT")))
    limites = oper.limites_e_condicoes_operativas
    estados = oper.condicoes_iniciais
    unidades = term.cadunidt(df=True)
    ut = ds.dad.ut(df=True)
    combinados = term.cadconf(df=True)
    cc = set(combinados.codigo_usina) if combinados is not None else set()
    eletricas.remover("CT_")
    dados, init, alteracoes = {}, [], []
    if ut is not None:
        desconhecidas = set(ut.codigo_usina) - set(term.cadusit(df=True).codigo_usina)
        if desconhecidas:
            raise ValueError(f"UT ausente em CADTERM: {sorted(desconhecidas)}")
    for r in term.cadusit(df=True).itertuples():
        c = int(r.codigo_usina)
        un = unidades[unidades.codigo_usina == c]
        ls = limites[limites.codigo_usina == c]
        es = estados[estados.codigo_usina == c]
        custos = set(ls.custo.dropna())
        if len(custos)!=1 or un.empty:
            raise ValueError(f"UTE {c}: agregação por usina exige unidades cadastradas com CVU único")
        limites_usina = ut[ut.codigo_usina == c] if ut is not None else None
        if c in cc:
            if limites_usina is None or limites_usina.empty:
                raise ValueError(f"UTE {c}: falta limite agregado UT para o ciclo combinado")
        pmax = float(un.capacidade_geracao.sum())
        if c in cc:
            # UT já fornece a capacidade agregada das configurações de ciclo combinado.
            teto_operativo = float(limites_usina.geracao_maxima.max())
        else:
            teto_operativo = pmax
        maximos = np.full(len(eletricas.horas), teto_operativo)
        minimos = np.zeros(len(eletricas.horas))
        individuais = ls.dropna(subset=["geracao_maxima"])
        if not individuais.empty:
            if c not in cc:
                maximos = np.zeros(len(eletricas.horas))
                for unidade in un.itertuples():
                    capacidade = float(unidade.capacidade_geracao)
                    g = individuais[individuais.indice_unidade_geradora == unidade.codigo_unidade]
                    if g.empty:
                        maximos += capacidade
                    else:
                        _,valores = ds.series(g,eletricas.horas,"geracao_maxima","codigo_usina",ausencia=capacidade)[0]
                        maximos += np.minimum(capacidade,[v for v, in valores])
            elif (individuais.geracao_maxima.eq(0).all() and
                    set(individuais.indice_unidade_geradora)==set(un.codigo_unidade) and
                    all(ds.instante(l,"inicial")<=eletricas.horas[0][0] and ds.instante(l,"final")>=eletricas.horas[-1][0]+decomp.HORA
                        for l in individuais.itertuples())):
                maximos.fill(0)
            elif limites_usina is None or limites_usina.geracao_maxima.max()!=0:
                raise ValueError(f"UTE {c}: limites OPERUT parciais por unidade exigem representação individual")
        if ls.geracao_minima.fillna(0).any():
            raise ValueError(f"UTE {c}: mínimo OPERUT por unidade exige representação individual")
        dados[c] = dict(NOME=r.nome_usina,SUB=int(r.codigo_submercado),POT=pmax,GTMIN=0,FCMAX=100,CVU=0,TEIF=0,IP=0)
        alteracoes.append([c,"CVU",eletricas.horas[0][0],eletricas.horas[-1][0],float(custos.pop())])
        init.append([c,r.nome_usina,int(es.tempo_permanencia_estado.min()) if not es.empty else 0,
                     int(es.estado.any())])
        if limites_usina is not None and not limites_usina.empty:
            if not limites_usina.tipo_restricao.eq(2).all() or limites_usina.unidade_restricao.dropna().ne(0).any():
                raise ValueError(f"UT {c}: esperados limites de geração em MW")
            def serie(coluna):
                _, valores = ds.series(limites_usina, eletricas.horas, coluna, "codigo_usina")[0]
                return [v for v, in valores]
            minimos = serie("geracao_minima")
            maximos = np.minimum(maximos, serie("geracao_maxima"))
        for campo,valores in (("GTMIN",minimos),("POT",maximos)):
            pares = [(float(v),) if v != dados[c][campo] else None for v in valores]
            for _,a,b,v in decomp.intervalos(c,eletricas.horas,pares,False):
                alteracoes.append([c,campo,a,b,v])
    salvar(eletricas.caso,"cadastro_ute",dados)
    decomp.planilha_alteracoes(eletricas.caso/"entradas/alterar_term.xlsx", alteracoes)
    decomp.planilha(eletricas.caso/"entradas/term_init.xlsx","UTE",["COD","NOME","TEMPO","STATUS"],init)


def restricoes_eletricas(ds, eletricas, equivalencias, fontes):
    caso, horas = eletricas.caso, eletricas.horas
    eletricas.remover(("RE_","ESPECIAL_","RI_"))
    parametros, linhas = {}, []
    def parametro(nome,valores):
        parametros[nome] = {"DESCRICAO": f"Demanda especial {nome} do DESSEM"}
        linhas.extend(decomp.intervalos(nome,horas,valores,True))
    de = ds.dad.de(df=True)
    if de is not None:
        for c,vs in ds.series(de,horas,"demanda","codigo_demanda_especial"):
            parametro(f"DE_{c}",vs)
    ri = ds.dad.ri(df=True)
    if ri is not None:
        for g,hz in enumerate((50,60),1):
            pares = [ds.series(ri.assign(c=1),horas,f"geracao_{col}_{hz}hz","c")[0][1] for col in ("minima","maxima")]
            eletricas.adicionar(f"RI_{hz}",f"GERH_GRUPO(66,{g})",[(a[0],b[0]) for a,b in zip(*pares)])
    unsi = cadastro(caso,"unsi")
    termos = defaultdict(list)
    defs = ds.dad.re(df=True)
    lu = ds.dad.lu(df=True)
    contratos = contratos_dessem.converter(ds, caso, horas, equivalencias)
    for tag in ("fh","ft","fi","fr","fc","fe"):
        tabela = getattr(ds.dad,tag)(df=True)
        if tabela is None:
            continue
        for r in tabela.itertuples():
            c = int(r.codigo_restricao)
            if tag == "fh":
                u = int(r.codigo_usina)
                termo = f"GERH({u})" if pd.isna(r.codigo_conjunto) or not r.codigo_conjunto else f"GERH_GRUPO({u},{int(r.codigo_conjunto)})"
            elif tag == "ft":
                termo = f"GERT({int(r.codigo_usina)})"
            elif tag == "fi":
                termo = f"INT({SUB[r.nome_submercado_de]},{SUB[r.nome_submercado_para]})"
            elif tag == "fc":
                termo = f'PARAM("DE_{int(r.codigo_demanda_especial)}")'
            elif tag == "fe":
                u = int(r.codigo_contrato)
                if u not in contratos and u not in equivalencias.get("contratos",{}):
                    raise ValueError(f"RE {c}: informe equivalencias.contratos.{u} para o contrato FE")
                termo = equivalencias.get("contratos", {}).get(u, f"CONTRATO({u})")
            else:
                u = int(r.codigo_usina)
                if fontes["renovaveis"] == "DESSEM":
                    sub = unsi[u]["SUB"]
                    termo = f"RENOVAVEIS({sub},{u})"
                else:
                    if u not in equivalencias.get("renovaveis",{}):
                        raise ValueError(f"RE {c}: informe equivalencias.renovaveis.{u} para associar FR ao cadastro DECOMP")
                    termo = equivalencias["renovaveis"][u]
            ini,fim = ds.instante(r,"inicial"),ds.instante(r,"final")
            termos[c].append((ini,fim,f"{float(r.coeficiente)} * ({termo})"))
    def expressao(c,t):
        partes = [s for a,b,s in termos[c] if a<=t<b]
        if not partes:
            raise ValueError(f"RE {c} sem componentes vigentes em {t}")
        while len(partes)>1:
            partes = [f"({partes[i]} + {partes[i+1]})" if i+1<len(partes) else partes[i]
                      for i in range(0,len(partes),2)]
        return partes[0]
    if defs is not None and lu is not None:
        janela = ds.janela_tm(horas)
        for c,grupo in lu.groupby("codigo_restricao"):
            declaracoes = defs[defs.codigo_restricao == c]
            vigencias = [(ds.instante(r,"inicial"),ds.instante(r,"final")) for r in declaracoes.itertuples()]
            limites = [(ds.instante(r,"inicial"),ds.instante(r,"final"),decomp.limites(r.limite_inferior,r.limite_superior)) for r in grupo.itertuples()]
            variantes = {}
            for i,h in enumerate(janela.amostras):
                if not any(a<=h<b for a,b in vigencias):
                    continue
                par = next((v for a,b,v in reversed(limites) if a<=h<b),(None,None))
                if par == (None,None):
                    continue
                expr = expressao(c,h)
                if expr not in variantes:
                    variantes[expr] = [None] * len(janela.amostras)
                variantes[expr][i] = par
            for n,(expr,vs) in enumerate(variantes.items(),1):
                eletricas.adicionar(f"RE_{c}_{n}",expr,janela.limites_horarios(vs))
    salvar(caso,"param_eletricos",parametros)
    decomp.planilha(caso/"entradas/param_eletricos.xlsx","Series",decomp.SERIES,linhas)
    if "RSTLPP" in ds.indice:
        lpp(ds,caso,horas,termos,expressao)


def lpp(ds,caso,horas,termos,expressao):
    ini, fim = horas[0][0], horas[-1][0]+decomp.HORA
    def referencia(tipo, numero):
        if tipo == "CARGA":
            return " + ".join(f"DEMANDA({i})" for i in (1,2,3,4)) if numero=="SIN" else f"DEMANDA({SUB[numero]})"
        if tipo != "RELE":
            raise ValueError(f"Tipo LPP não suportado: {tipo}")
        c = int(numero)
        if any(ini<t<fim for a,b,_ in termos[c] for t in (a,b)):
            raise ValueError(f"RE {c} da LPP muda de composição dentro do horizonte")
        return expressao(c,ini)
    dados = {}
    registros = ds.arquivo("RSTLPP").read_text("latin1").splitlines()
    for linha in registros:
        if not linha.strip() or linha.lstrip().startswith("&"):
            continue
        tag,*v = linha.split()
        if tag in ("RSTSEG","ADICRS"):
            c = int(linha[15:19])
            if linha[19] != "1":
                raise ValueError(f"LPP {c}: esperado alvo RE")
            if tag=="RSTSEG":
                dados[c] = dict(DESCRICAO=v[0],EXPR=referencia("RELE",v[2]),CONTROLES=[],SELETORES=[],CURVAS={})
            dados[c]["CONTROLES"].append(referencia(v[3],v[4]))
        elif tag=="PARAM":
            dados[int(v[0])]["SELETORES"].append(referencia(v[1],v[2]))
        elif tag=="VPARM":
            curva = dados[int(v[0])]["CURVAS"].setdefault(int(v[1]),{"CORTES":[]})
            curva["faixas"] = [float(x) for x in v[2:]]
        elif tag=="RESLPP":
            c,n,k = int(linha[7:11]),int(linha[12]),int(linha[13:15])
            a,b,*outros = map(float,linha[16:].split())
            dados[c]["CURVAS"].setdefault(n,{"CORTES":[]})["CORTES"].append([k,b,a,*outros])
        else:
            raise ValueError(f"Registro RSTLPP desconhecido: {tag}")
    for d in dados.values():
        curvas = sorted(d["CURVAS"].items())
        for i,(n,cv) in enumerate(curvas):
            faixas = cv.get("faixas",[])
            if len(faixas)==1:
                faixas += [curvas[i+1][1]["faixas"][0] if i+1<len(curvas) else None]
            if len(faixas)!=2*len(d["SELETORES"]):
                raise ValueError(f"VPARM incompatível com seletores da curva {n}")
            cv["CURVA"],cv["FAIXAS"] = n,list(map(list,zip(faixas[::2],faixas[1::2])))
            cv.pop("faixas",None)
        d["CURVAS"] = [cv for _,cv in curvas]
    salvar(caso,"restricoes_lpp",{f"LPP_{k}":v for k,v in dados.items()})

