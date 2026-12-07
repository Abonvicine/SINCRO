"""Compacta somas de geração com fator comum ao gravar o caso convertido."""
import ast
from collections import defaultdict

import yaml

from sincro.dados.grupos_eletricos import aplicar_expressoes, soma


def parcelas(no, sinal=1):
    if isinstance(no,ast.BinOp) and isinstance(no.op,(ast.Add,ast.Sub)):
        yield from parcelas(no.left,sinal)
        yield from parcelas(no.right,-sinal if isinstance(no.op,ast.Sub) else sinal)
    else:
        yield sinal,no


def entidade(no, usinas):
    if not isinstance(no,ast.Call) or not isinstance(no.func,ast.Name) or no.keywords:
        return None
    tipo = no.func.id
    aridades = {"GERH":1,"GERH_GRUPO":2,"GERT":1,"RENOVAVEIS":2}
    if len(no.args)!=aridades.get(tipo) or not all(isinstance(a,ast.Constant) and type(a.value) is int for a in no.args):
        return None
    args = tuple(a.value for a in no.args)
    if tipo=="RENOVAVEIS":
        sub,cod = args
        if usinas.get(cod,{}).get("SUB")!=sub:
            return None
        args = (cod,)
    return (tipo,*args)


def gravar_grupos(pasta):
    from sincro.conversores.decomp import salvar_yaml
    sistema = pasta/"sistema"
    usinas = yaml.safe_load((sistema/"unsi.yaml").read_text("utf8")) or {}
    grupos, nomes = {}, {}

    def compactar(codigo, expr):
        partes = list(parcelas(ast.parse(expr.strip(),mode="eval").body))
        blocos = defaultdict(list)
        for i,(sinal,no) in enumerate(partes):
            fator = sinal
            if isinstance(no,ast.BinOp) and isinstance(no.op,ast.Mult):
                try:
                    valor = ast.literal_eval(no.left)
                except (ValueError,TypeError):
                    continue
                if type(valor) not in (int,float):
                    continue
                fator *= valor
                no = no.right
            membro = entidade(no,usinas)
            if membro:
                blocos[fator].append((i,membro))
        trocas = {}
        for fator,itens in blocos.items():
            chave = frozenset(membro for _,membro in itens)
            if len(chave)<3 or len(chave)!=len(itens):
                continue
            if chave not in nomes:
                nome = str(codigo)
                n = 1
                while nome in grupos:
                    n += 1
                    nome = f"{codigo}_{n}"
                nomes[chave] = nome
                grupos[nome] = {}
                for _,(tipo,*args) in itens:
                    grupos[nome].setdefault(tipo,[]).append(args[0] if len(args)==1 else args)
            ref = ast.Call(ast.Name("GRUPO",ast.Load()),[ast.Constant(nomes[chave])],[])
            trocas.update((i,None) for i,_ in itens)
            trocas[itens[0][0]] = ref if fator==1 else ast.BinOp(ast.Constant(fator),ast.Mult(),ref)
        if not trocas:
            return expr
        termos = [trocas.get(i,no if sinal==1 else ast.UnaryOp(ast.USub(),no)) for i,(sinal,no) in enumerate(partes)]
        return ast.unparse(soma([no for no in termos if no is not None]))

    for nome in ("restricoes_eletricas","restricoes_lpp"):
        arquivo = sistema/(nome+".yaml")
        if arquivo.exists():
            cadastro = yaml.safe_load(arquivo.read_text("utf8")) or {}
            aplicar_expressoes(cadastro,compactar)
            salvar_yaml(arquivo,cadastro)
    salvar_yaml(sistema/"grupos_eletricos.yaml",grupos)
