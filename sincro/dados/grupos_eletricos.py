"""Grupos de geração usados nas expressões elétricas e nas LPP."""
import ast


def soma(termos):
    # A árvore balanceada também comporta grupos com milhares de usinas.
    while len(termos) > 1:
        termos = [ast.BinOp(termos[i], ast.Add(), termos[i+1]) if i+1 < len(termos) else termos[i]
                  for i in range(0, len(termos), 2)]
    return termos[0]


def aplicar_expressoes(cadastro, transformar):
    for codigo, dados in cadastro.items():
        dados["EXPR"] = transformar(codigo, dados["EXPR"])
        for campo in ("CONTROLES", "SELETORES"):
            if campo in dados:
                dados[campo] = [transformar(codigo, expr) for expr in dados[campo]]


def expandir_grupos(sistema, grupos):
    if not isinstance(grupos,dict):
        raise ValueError("grupos_eletricos.yaml deve associar cada nome de grupo às suas entidades")
    expressoes = {}
    dominios = {"GERH": sistema["uhe_init"], "GERT": sistema["ute_init"], "RENOVAVEIS": sistema["unsi"]}
    for nome, categorias in grupos.items():
        if not isinstance(nome,str) or not nome.strip() or not isinstance(categorias,dict):
            raise ValueError(f"grupos_eletricos.yaml: declaração inválida para {nome!r}")
        termos = []
        for tipo, membros in categorias.items():
            if tipo not in (*dominios,"GERH_GRUPO") or not isinstance(membros,list):
                raise ValueError(f"Grupo {nome}: lista de entidades inválida para {tipo}")
            vistos = set()
            for membro in membros:
                args = membro if tipo == "GERH_GRUPO" and isinstance(membro,list) else [membro]
                if not all(type(x) is int for x in args) or len(args) != (2 if tipo=="GERH_GRUPO" else 1):
                    raise ValueError(f"Grupo {nome}: índices inválidos para {tipo}: {membro!r}")
                cod = args[0]
                if tipo == "GERH_GRUPO":
                    valido = cod in sistema["uhe_init"] and 1 <= args[1] <= sistema["uhe"][cod]["CONJ_MAQ"]
                else:
                    valido = cod in dominios[tipo]
                if not valido or tuple(args) in vistos:
                    raise ValueError(f"Grupo {nome}: entidade ausente ou repetida em {tipo}: {membro}")
                vistos.add(tuple(args))
                if tipo == "RENOVAVEIS":
                    args = [sistema["unsi"][cod]["SUB"], cod]
                termos.append(ast.Call(ast.Name(tipo,ast.Load()),[ast.Constant(x) for x in args],[]))
        if not termos:
            raise ValueError(f"Grupo elétrico vazio: {nome}")
        expressoes[nome] = soma(termos)

    class Expandir(ast.NodeTransformer):
        def visit_Call(self,no):
            if isinstance(no.func,ast.Name) and no.func.id == "GRUPO":
                if no.keywords or len(no.args)!=1 or not isinstance(no.args[0],ast.Constant) or not isinstance(no.args[0].value,str):
                    raise ValueError('Informe GRUPO("nome")')
                nome = no.args[0].value
                if nome not in expressoes:
                    raise ValueError(f"Grupo elétrico desconhecido: {nome}")
                return expressoes[nome]
            return self.generic_visit(no)

    def transformar(codigo,expr):
        if "GRUPO" not in expr:
            return expr
        return ast.unparse(Expandir().visit(ast.parse(expr.strip(),mode="eval")))

    for chave in ("elec_res","lpp"):
        aplicar_expressoes(sistema.get(chave,{}),transformar)
