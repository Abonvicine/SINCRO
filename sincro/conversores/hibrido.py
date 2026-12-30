"""Conversão híbrida orientada pelo mapa de origens do projeto."""
from datetime import timedelta
from functools import cached_property
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import date, datetime, time, timedelta

import pandas as pd
import yaml

from sincro.conversores import cortes, decomp, fontes_dessem, restricoes
from sincro.conversores.tempo_dessem import JanelaTM, ler_tm
from sincro import DECK_PADRAO

# As etapas DECOMP usam o conversor semanal. Somente adaptadores implementados
# podem substituir uma etapa, para que o mapa sempre descreva a fonte real.
ETAPAS = {
    "cadastro_hidraulico", "modificacoes_cadastro", "usinas_e_estado_hidraulico",
    "afluencias", "irrigacao", "bombeamento", "viagem_e_defluencias",
    "restricoes_hidraulicas", "termicas", "rede", "demanda", "renovaveis",
    "restricoes_eletricas_e_parametros", "cortes_fcf", "custo_deficit",
}


def validar_barras(grupo):
    if not isinstance(grupo, dict) or any(type(k) != int or type(v) != int for k, v in grupo.items()):
        raise ValueError("O mapa de barras exige códigos inteiros de barra e submercado")


class LeitorMapa(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        chaves = [self.construct_object(k) for k, _ in node.value]
        if len(set(chaves)) != len(chaves):
            raise ValueError("Chave duplicada em mapa_conversor.yaml")
        return super().construct_mapping(node, deep)


def caminho(raiz, nome):
    if not isinstance(nome, str) or not nome.strip() or Path(nome).is_absolute():
        raise ValueError(f"Esperado caminho relativo à pasta {raiz}: {nome!r}")
    destino = (raiz / nome).resolve()
    if raiz not in destino.parents:
        raise ValueError(f"Caminho fora de {raiz}: {nome}")
    return destino


def semana_acoplamento(mapa, ultima_hora):
    """Identifica o estágio semanal da FCF."""

    inicio = datetime.combine(mapa.inicio, time.min)
    terminal = ultima_hora + timedelta(hours=1)

    semana, resto = divmod(
        terminal - inicio,
        timedelta(days=7)
    )

    if resto or not 1 <= semana <= mapa.semanas:
        raise ValueError(
            f"Acoplamento da FCF incompatível com "
            f"o horizonte: {terminal:%d/%m/%Y %H:%M}"
        )

    return semana

def mapa_projeto(raiz):
    try:
        mapa = yaml.load((raiz/"mapa_conversor.yaml").read_text("utf-8-sig"), Loader=LeitorMapa)
    except yaml.YAMLError as exc:
        raise ValueError(f"mapa_conversor.yaml inválido: {exc}") from exc
    campos = {"versao", "decks", "discretizacao", "etapas"}
    if not isinstance(mapa, dict) or set(mapa) - {"equivalencias"} != campos or mapa["versao"] != 1:
        raise ValueError(f"Esperado mapa versão 1 com os campos {sorted(campos)}")
    decks, etapas = mapa["decks"], mapa["etapas"]
    if not isinstance(decks, dict) or set(decks) != {"DECOMP", "DESSEM"}:
        raise ValueError("Declare as pastas DECOMP e DESSEM em decks.")
    if not isinstance(etapas, dict):
        raise ValueError("etapas deve associar cada etapa à sua origem")
    if set(etapas) != ETAPAS:
        raise ValueError(f"Etapas ausentes ou desconhecidas: {sorted(ETAPAS ^ set(etapas),key=str)}")
    for nome, fonte in etapas.items():
        if fonte not in ("DECOMP", "DESSEM"):
            raise ValueError(f"{nome}: origem deve ser DECOMP ou DESSEM")
    equivalencias = mapa.get("equivalencias", {})
    if not isinstance(equivalencias,dict) or set(equivalencias)-{"contratos","renovaveis","barras_submercados"}:
        raise ValueError("Equivalências aceitas: contratos, renovaveis e barras_submercados")
    for nome, grupo in equivalencias.items():
        if nome == "barras_submercados":
            validar_barras(grupo)
            continue
        if not isinstance(grupo,dict) or any(type(k)!=int or not isinstance(v,str) or not v.strip() for k,v in grupo.items()):
            raise ValueError("Cada equivalência exige código inteiro e expressão SINCRO")
    dc, ds = (caminho(raiz, decks[n]) for n in ("DECOMP", "DESSEM"))
    for pasta, indice in ((dc, "caso.dat"), (ds, "dessem.arq")):
        if not pasta.is_dir() or not (pasta/indice).is_file():
            raise ValueError(f"Esperado deck descompactado com {indice} em {pasta}")
    if dc == ds:
        raise ValueError("Indique pastas distintas para os decks.")
    grade = caminho(raiz, mapa["discretizacao"])
    if not grade.is_file() or grade.suffix.lower() != ".xlsx":
        raise ValueError(f"Discretização XLSX ausente ou inválida: {grade}")
    return mapa, dc, ds, grade


class Dessem:
    def __init__(self, pasta):
        self.pasta = Path(pasta).resolve()
        self.indice = {}
        for linha in (pasta/"dessem.arq").read_text("latin1").splitlines():
            if linha.strip() and not linha.lstrip().startswith("&"):
                self.indice[linha[:9].strip()] = linha[49:].strip()

    def arquivo(self, nome):
        return caminho(self.pasta, self.indice[nome])

    @cached_property
    def estagios_tm(self):
        arquivos = {n: self.arquivo(n).read_text("latin1").splitlines() for n in ("VAZOES", "DADGER")}
        return ler_tm(arquivos)

    @cached_property
    def horizonte(self):
        return self.estagios_tm[0].inicio, self.estagios_tm[-1].fim

    def janela_tm(self, horas):
        return JanelaTM(self.estagios_tm, horas[0][0], horas[-1][0] + decomp.HORA)

    @cached_property
    def dad(self):
        from idessem.dessem.entdados import Entdados
        return Entdados.read(str(self.arquivo("DADGER")))

    def alteracoes(self):
        linhas = []
        for linha in self.arquivo("DADGER").read_text("latin1").splitlines():
            if linha.startswith("AC "):
                campos = linha.split()
                if campos[2] == "COTTAR":
                    campos[2] = "COTARE"
                if campos[2] in ("COTVOL","COTARE"):
                    campos[3] = str(int(campos[3]) + 1)
                esperado = 5 if campos[2] in ("COTVOL","COTARE","COFEVA","POTEFE","VAZEFE","ALTEFE","NUMMAQ","DESVIO") else 4
                if len(campos) != esperado:
                    raise ValueError(f"AC DESSEM com vigência ou campos não suportados: {linha}")
                linhas.append(f"AC  {int(campos[1]):3d} " + " ".join(campos[2:]))
        return linhas

    def instante(self, linha, lado):
        dia, hora, meia = (getattr(linha, f"{campo}_{lado}") for campo in ("dia", "hora", "meia_hora"))
        if pd.isna(dia):
            return self.horizonte[0 if lado == "inicial" else 1]
        if str(dia) in ("I", "F"):
            return self.horizonte[str(dia) == "F"]
        campo = f"{int(dia):2} {0 if pd.isna(hora) else int(hora):2} {0 if pd.isna(meia) else int(meia)}"
        return restricoes.instante(campo, *self.horizonte)

    def series(self, tabela, horas, coluna, entidade, *, sinal=1, ausencia=None):
        """Última declaração vigente por meia hora, agregada por duração."""
        resultado = []
        janela = self.janela_tm(horas)
        amostras = janela.amostras
        for codigo, grupo in tabela.groupby(entidade):
            valores = pd.Series(ausencia if ausencia is not None else float("nan"), index=amostras, dtype=float)
            for r in grupo.itertuples():
                ini, fim = self.instante(r,"inicial"), self.instante(r,"final")
                if fim <= ini:
                    raise ValueError(f"Vigência inválida em {coluna}, entidade {codigo}")
                valores.loc[(amostras >= ini) & (amostras < fim)] = sinal * float(getattr(r,coluna))
            if valores.isna().any():
                raise ValueError(f"{coluna} sem cobertura para {codigo} em {valores[valores.isna()].index[0]}")
            medias = [(float(v),) for v in janela.medias_horarias(valores)]
            resultado.append((int(codigo), medias))
        return resultado


def substituir_series(ds, caso, horas, etapas):
    entradas = caso/"entradas"
    def selecionada(nome):
        return etapas[nome] == "DESSEM"
    if selecionada("demanda"):
        dp = ds.dad.dp(df=True)
        reais = {c for c,s in fontes_dessem.cadastro(caso,"sub").items() if s["TIPO"]=="REAL"}
        if dp.loc[~dp.codigo_submercado.isin(reais),"demanda"].ne(0).any():
            raise ValueError("DP com demanda não nula em submercado fictício")
        dp = dp[dp.codigo_submercado.isin(reais)]
        grupos = ds.series(dp, horas, "demanda", "codigo_submercado")
        ri = ds.dad.ri(df=True)
        if ri is not None:
            grupos += ds.series(ri.assign(sub=50), horas, "carga_ande", "sub")
        linhas = [r for c,vs in grupos for r in decomp.intervalos(c,horas,vs,True)]
        decomp.planilha(entradas/"demanda.xlsx","Series",decomp.SERIES,linhas)
    if selecionada("irrigacao") or selecionada("afluencias"):
        usos = pd.read_excel(entradas/"usos_consultivos.xlsx")
        ativos = set(pd.read_excel(entradas/"hidro_init.xlsx").COD)
        if selecionada("afluencias"):
            from idessem.dessem.dadvaz import Dadvaz
            tabela = Dadvaz.read(str(ds.arquivo("VAZOES"))).vazoes
            tabela = tabela[tabela.codigo_usina.isin(ativos)]
            if ativos - set(tabela.codigo_usina) or not set(tabela.tipo_dado) <= {1,3}:
                raise ValueError("DADVAZ precisa declarar vazões incrementais ou regularizadas para todas as UHE do caso")
            tipos = tabela.groupby("codigo_usina").tipo_dado.unique()
            if any(len(t)!=1 for t in tipos):
                raise ValueError("Mudança do tipo de afluência dentro do horizonte")
            positivos, negativos = [], []
            for c, vs in ds.series(tabela, horas, "vazao", "codigo_usina"):
                tipo = int(tipos[c][0])
                positivos.extend(decomp.intervalos(c,horas,[(max(0,v),tipo) for v, in vs],False))
                negativos.extend(decomp.intervalos(c,horas,[(v,"VAZ_INCR") if v<0 else None for v, in vs],False))
            decomp.planilha(entradas/"vazoes.xlsx","VAZOES",["COD","DATA_I","DATA_F","VAZ_INCR","TIPO_DADVAZ"],positivos)
            usos = pd.concat([usos[usos.ORIGEM != "VAZ_INCR"], pd.DataFrame(negativos,columns=usos.columns)])
        if selecionada("irrigacao"):
            tabela = ds.dad.da(df=True)
            retiradas = []
            if tabela is not None:
                for c, vs in ds.series(tabela[tabela.codigo_usina.isin(ativos)], horas, "taxa", "codigo_usina", sinal=-1, ausencia=0):
                    retiradas.extend(decomp.intervalos(c, horas, [(v,"DA") for v, in vs],False))
            usos = pd.DataFrame(usos[usos.ORIGEM != "TI"].values.tolist()+retiradas,columns=usos.columns)
        decomp.planilha(entradas/"usos_consultivos.xlsx","USOS",usos.columns,usos.values)


def iniciar_por_dessem(caso, ds, grade, inicio, fim, arquivo_hidr, registro, linhas_ac):
    from struct import unpack_from
    intervalos = pd.read_excel(grade)
    if intervalos.empty or not {"PER","DUR"} <= set(intervalos):
        raise ValueError("Discretização vazia ou sem PER e DUR")
    primeiro = pd.Timestamp(intervalos.PER.iloc[0])
    if primeiro != inicio:
        raise ValueError(f"Estado inicial DESSEM declarado para {inicio}; grade começa em {primeiro}")
    if (pd.to_datetime(intervalos.PER)+pd.to_timedelta(intervalos.DUR,unit="h")).max()>fim:
        raise ValueError(f"Discretização ultrapassa o fim do DESSEM ({fim})")
    semanas = max(1,(fim-inicio).days//7+1)
    horas = decomp.grade(grade,inicio,semanas)
    if horas[-1][0]+decomp.HORA > fim:
        raise ValueError(f"Discretização ultrapassa o fim do DESSEM ({fim})")
    caso.mkdir()
    dados = decomp.Caso(caso,horas)
    uh = ds.dad.uh(df=True)
    usinas = decomp.cadastro_hidr(arquivo_hidr,list(uh.codigo_usina),registro)
    estados = decomp.alteracoes(linhas_ac, usinas, (inicio.year,inicio.month), semanas)
    binario = arquivo_hidr.read_bytes()
    for cadastro in [usinas, *estados.values()]:
        for u in cadastro.values():
            j = u["JUSANTE"]
            visitados = set()
            while j and j not in cadastro:
                if j in visitados or not 0 < j <= len(binario)//registro:
                    raise ValueError(f"Jusante inválida para {u['NOME']}: {j}")
                visitados.add(j)
                j = unpack_from("<i",binario,(j-1)*registro+32)[0]
            u["JUSANTE"] = j
    dados.alteracoes_hidro(usinas, estados)
    dados.cad["cadastro_uhe"] = usinas
    dados.cad["sub"] = fontes_dessem.cadastro(DECK_PADRAO,"sub")
    for nome in ("restricoes_eletricas","restricoes_hidraulicas","param_eletricos","cortes_decomp"):
        dados.cad[nome] = {}
    dados.salvar()
    decomp.salvar_estado_hidraulico(dados.entradas, uh, estados[1])
    decomp.planilha(dados.entradas/"discretizacao.xlsx","DISCRETIZACAO",["ESTAGIO","PER","DUR","PATAMAR"],
                    [(i,t,1,p) for i,(t,_,p) in enumerate(horas,1)])
    decomp.planilha(dados.entradas/"usos_consultivos.xlsx","USOS",["COD","DATA_I","DATA_F","VAZAO","ORIGEM"],[])
    fontes_dessem.salvar(caso,"penalidades",fontes_dessem.cadastro(DECK_PADRAO,"penalidades"))
    config = json.loads((DECK_PADRAO/"config.json").read_text("utf8"))
    config.update(PER_INI=inicio.strftime("%d/%m/%Y %H:%M"),PER_FIM=horas[-1][0].strftime("%d/%m/%Y %H:%M"),
                  PROD_HIDR="CONSTANTE",HABILITA_MOD_HIDRO=True,HABILITA_SAE=False,HABILITA_FCF=False,
                  LIMITAR_POTENCIA_NOMINAL_UHE=True,HABILITA_POLI_JUSANTE=False,HABILITA_ENGOLIMENTO_MAXIMO=False,
                  ENGOLIMENTO_POR_CORTES_FPHA=False,HABILITA_AFOGAMENTO_EXPLICITO=False)
    (caso/"config.json").write_text(json.dumps(config),encoding="utf8")


def converter(projeto, **opcoes):
    raiz = Path(projeto).resolve()
    mapa, dc, pasta_ds, grade = mapa_projeto(raiz)
    destino = raiz/"caso_sincro"
    return converter_fontes(mapa,dc,pasta_ds,grade,destino,raiz.name, **opcoes)


def converter_fontes(mapa, dc, pasta_ds, grade, destino, nome_estudo, *,
                     limite_horas_regularizacao=None, estrategia_folgas=None):
    if destino.exists():
        raise FileExistsError(f"Destino já existe: {destino}")
    etapas = mapa["etapas"]
    ds = Dessem(pasta_ds)
    selecionadas = {k for k,v in etapas.items() if v == "DESSEM"}
    temporais = selecionadas - {"cadastro_hidraulico", "bombeamento"}
    if temporais:
        inicio, fim = ds.horizonte
        primeiro = pd.read_excel(grade, nrows=1).PER.iloc[0]
        if not inicio <= primeiro < fim:
            raise ValueError(f"{', '.join(sorted(temporais))}: início da grade {primeiro} fora do horizonte DESSEM [{inicio}, {fim})")

    args = {"etapas_dessem":selecionadas}
    if "cadastro_hidraulico" in selecionadas:
        arquivo_hidr = ds.arquivo("CADUSIH")
        args.update(
            arquivo_hidr=arquivo_hidr,
            registro=decomp.detectar_registro_hidr(arquivo_hidr)
        )           
    if "modificacoes_cadastro" in selecionadas:
        args["linhas_ac"] = ds.alteracoes()
    if "usinas_e_estado_hidraulico" in selecionadas:
        args["uh_selecionadas"] = ds.dad.uh(df=True)
    with TemporaryDirectory(dir=destino.parent) as tmp:
        caso = Path(tmp)/"caso"
        if ETAPAS - selecionadas <= {"cadastro_hidraulico","cortes_fcf"}:
            hidr = args["arquivo_hidr"] if "arquivo_hidr" in args else dc/"hidr.dat"
            iniciar_por_dessem(caso,ds,grade,inicio,fim,hidr,
                               args.get("registro") or decomp.detectar_registro_hidr(hidr),args["linhas_ac"])
        else:
            decomp.converter(dc, grade, caso, agrupar=False, **args)
        sistema = caso/"sistema"
        config = json.loads((caso/"config.json").read_text("utf8"))
        decomp.configurar_modelo(config, limite_horas_regularizacao, estrategia_folgas)
        tabela = pd.read_excel(caso/"entradas/discretizacao.xlsx")
        horas = [(r.PER, r.ESTAGIO, r.PATAMAR) for r in tabela.itertuples()]
        if temporais and horas[-1][0] + decomp.HORA > fim:
            raise ValueError(f"Discretização ultrapassa o fim do DESSEM ({fim}) para {sorted(temporais)}")
        substituir_series(ds, caso, horas, etapas)
        if "viagem_e_defluencias" in selecionadas:
            fontes_dessem.historico(ds,caso,horas)
        if "renovaveis" in selecionadas:
            fontes_dessem.renovaveis(ds,caso,horas)
            if "restricoes_eletricas_e_parametros" not in selecionadas:
                fontes_dessem.remapear_renovaveis_decomp(caso,mapa.get("equivalencias",{}).get("renovaveis",{}))
        if selecionadas & {"rede","termicas","restricoes_eletricas_e_parametros"}:
            eletricas = fontes_dessem.Eletricas(caso,horas)
            if "rede" in selecionadas:
                fontes_dessem.rede(ds,eletricas)
            if "termicas" in selecionadas:
                fontes_dessem.termicas(ds,eletricas)
            if "restricoes_eletricas_e_parametros" in selecionadas:
                fontes_dessem.restricoes_eletricas(ds,eletricas,mapa.get("equivalencias",{}),etapas)
            eletricas.salvar()
        if "bombeamento" in selecionadas:
            bombas = {}
            tabela = ds.dad.usie(df=True)
            ativos = set(pd.read_excel(caso/"entradas/hidro_init.xlsx").COD)
            for r in ([] if tabela is None else tabela.itertuples()):
                de, para = int(r.codigo_usina_montante), int(r.codigo_usina_jusante)
                if de not in ativos or para not in ativos or de in bombas:
                    raise ValueError(f"USIE {r.codigo_usina}: ligação {de}>{para} incompatível com UHE do caso")
                bombas[de] = dict(NOME=r.nome_usina, SUB=int(r.codigo_submercado),JUSANTE=para,
                                  QMIN=float(r.vazao_minima_bombeavel),QMAX=float(r.vazao_maxima_bombeavel),
                                  CONS=float(r.taxa_consumo))
            decomp.salvar_yaml(sistema/"bomb.yaml",bombas)
        if "custo_deficit" in selecionadas:
            cd = ds.dad.cd(df=True)
            custos = set(cd.custo)
            if len(custos) != 1:
                raise ValueError("O SINCRO requer custo de déficit único no horizonte")
            arquivo = sistema/"penalidades.yaml"
            dados = yaml.safe_load(arquivo.read_text("utf8"))
            dados["DEFICIT"] = float(custos.pop())
            decomp.salvar_yaml(arquivo,dados)
        if "restricoes_hidraulicas" in selecionadas:
            fontes_dessem.controle_cheias(ds, caso, horas)
            restricoes.converter(pasta_ds, caso, projeto=caso, sobrescrever=True,
                                 periodo=(horas[0][0],horas[-1][0]+decomp.HORA))
        if "cortes_fcf" in selecionadas:
            dados = ds.arquivo("VAZOES").read_text("latin1").splitlines()
            i = next((i for i,l in enumerate(dados) if "sem da FCF" in l), None)
            if i is None:
                raise ValueError("Semana da FCF ausente no DADVAZ")
            semana = int(dados[i+2].split()[1])
            documento, *_ = cortes.converter(ds.arquivo("MAPFCF").read_bytes(),ds.arquivo("CORTFCF").read_bytes(),semana)
            decomp.salvar_yaml(sistema/"cortes_decomp.yaml",documento)
            config["HABILITA_FCF"] = True
        elif dc is not None and any(p.name.lower().startswith(("mapcut","cortdeco")) for p in dc.iterdir()):
            mapcut, cortdeco = cortes.ler_deck(dc)
            mapa_fcf = cortes.ler_mapa(mapcut)
            semana = semana_acoplamento(mapa_fcf, horas[-1][0])
            documento, *_ = cortes.converter(mapcut, cortdeco, semana=semana)
            decomp.salvar_yaml(sistema/"cortes_decomp.yaml",documento)
            config["HABILITA_FCF"] = True
        config["NOME_ESTUDO"] = nome_estudo
        if dc is None:
            from sincro.conversores import fpha_dessem
            fpha_dessem.converter(ds,caso,config)
            config.update(HABILITA_RES_HIDRO_VAR=True, HABILITA_RES_HIDRO_MED=True,
                          HABILITA_ENGOLIMENTO_MAXIMO=True, HABILITA_AFOGAMENTO_EXPLICITO=True,
                          ENGOLIMENTO_POR_CORTES_FPHA=True)
        (caso/"config.json").write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding="utf8")
        if dc is not None:
            decomp.salvar_yaml(caso/"mapa_conversor.yaml", mapa)
        from sincro.dados.read_data import carregar_sistema
        from sincro.conversores.grupos import gravar_grupos
        gravar_grupos(caso)
        fontes_dessem.validar_referencias(carregar_sistema(caso,config,Path(tmp)/"validacao"))
        caso.rename(destino)
    return destino

