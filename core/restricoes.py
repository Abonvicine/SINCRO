"""Restrições declaradas em YAML, vigências das planilhas e variáveis de folga."""

import ast
import operator
from math import isfinite

import pyomo.environ as pyo
from pyomo.repn import generate_standard_repn

HIDRAULICAS = {
    "VARM": "v", "QTUR": "u", "QVER": "s", "QDES": "dv",
    "QBOM": "b", "QDEF": "qd", "GHID": "gh",
}
ELETRICAS = {"GERH": "gh", "GERT": "gt", "INT": "itc", "SAE": "sae_liquido"}
OPERADORES = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow,
}

def _expressao_horaria(texto, model, componentes):
    """Resolve referências como QDEF(66) e INT(1,3) uma vez por declaração."""
    def interpretar(no):
        if isinstance(no, ast.Constant) and type(no.value) in (int, float):
            return lambda t: no.value
        if isinstance(no, ast.UnaryOp) and isinstance(no.op, (ast.UAdd, ast.USub)):
            sinal = operator.neg if isinstance(no.op, ast.USub) else operator.pos
            operando = interpretar(no.operand)
            return lambda t: sinal(operando(t))
        if isinstance(no, ast.BinOp) and type(no.op) in OPERADORES:
            operacao = OPERADORES[type(no.op)]
            esquerda, direita = interpretar(no.left), interpretar(no.right)
            return lambda t: operacao(esquerda(t), direita(t))
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Name):
            nome = no.func.id
            if nome not in componentes:
                raise ValueError(f"Variável desconhecida: {nome}")
            numero_indices = 2 if nome == "INT" else 1
            if (no.keywords or len(no.args) != numero_indices
                    or not all(isinstance(i, ast.Constant) and type(i.value) is int for i in no.args)):
                raise ValueError(f"{nome} requer {numero_indices} índice(s) inteiro(s)")
            if nome == "SAE" and hasattr(model, "sae_desligado"):
                return lambda t: model.sae_desligado
            componente = getattr(model, componentes[nome])
            indices = tuple(i.value for i in no.args)
            return lambda t: componente[indices + (t,)]
        raise ValueError(f"Expressão de restrição inválida: {texto}")

    return interpretar(ast.parse(texto.strip(), mode="eval").body)


FLAGS_HIDRO = {
    "LIMITE": "HABILITA_RES_HIDRO_LIM",
    "VARIACAO": "HABILITA_RES_HIDRO_VAR",
    "MEDIA": "HABILITA_RES_HIDRO_MED",
}


def validar_cadastros_restricoes(sistema):
    """Verifica identidades entre arquivos e repetições de uma mesma linha operativa."""
    codigos = {}
    vigencias = {}
    simbolos = pyo.ConcreteModel()
    for nome in set(HIDRAULICAS.values()) | set(ELETRICAS.values()):
        simbolos.add_component(nome, pyo.Var(pyo.Any, dense=False))
    for origem, variaveis, arquivo in (("hidr_res", HIDRAULICAS, "restricoes_hidraulicas"),
                                        ("elec_res", ELETRICAS, "restricoes_eletricas")):
        for codigo, dados in sistema.get(origem, {}).items():
            nome = str(codigo).strip()
            local = f"{arquivo}.yaml ({codigo})"
            if not nome or nome in codigos:
                raise ValueError(f"COD vazio ou repetido: {local}, {codigos.get(nome, '')}")
            codigos[nome] = local
            limites = sistema.get(origem + "_limites", {}).get(codigo, ())
            if not limites:
                continue
            expressao = _expressao_horaria(dados["EXPR"], simbolos, variaveis)(0)
            repn = generate_standard_repn(expressao)
            if not repn.is_linear():
                raise ValueError(f"{local}: expressão não linear: {dados['EXPR']}")
            termos = tuple(sorted((v.name, coef) for v, coef in zip(repn.linear_vars, repn.linear_coefs)))
            tipo = dados.get("TIPO", "LIMITE") if origem == "hidr_res" else "LIMITE"
            vi = dados.get("VI") if tipo == "VARIACAO" else None
            for inicio, fim, inf, sup in limites:
                # A constante se cancela na diferença entre estágios, exceto na partida com VI.
                constante = 0 if tipo == "VARIACAO" else repn.constant
                inicial = vi - repn.constant if vi is not None else None
                chave = (termos, tipo, inicial, None if inf is None else inf - constante,
                         None if sup is None else sup - constante)
                anteriores = vigencias.setdefault(chave, [])
                for a, b, anterior in anteriores:
                    repetida = (inicio, fim) == (a, b) if tipo == "MEDIA" else inicio <= b and a <= fim
                    if repetida:
                        raise ValueError(f"Restrição duplicada em {local} e {anterior}: {inicio} a {fim}")
                anteriores.append((inicio, fim, local))


def tipos_hidro_habilitados(config):
    legado = config.get("HABILITA_RES_HIDRO", False)
    return {tipo for tipo, flag in FLAGS_HIDRO.items() if config.get(flag, legado)}


def _valores_vigencia(tempos, horas, expressao, tipo, vi):
    if tipo == "MEDIA":
        yield horas[-1], pyo.quicksum(expressao(t) for t in horas) / len(horas)
        return
    for t in horas:
        if tipo == "VARIACAO":
            if t == tempos.first() and vi is None:
                continue
            anterior = vi if t == tempos.first() else expressao(tempos.prev(t))
            yield t, expressao(t) - anterior
        else:
            yield t, expressao(t)


def _incluir_limites(model, declaracoes, limites, prefixo, componentes, tipos=None):
    for codigo, declaracao in declaracoes.items():
        tipo = declaracao.get("TIPO", "LIMITE") if tipos is not None else "LIMITE"
        if tipos is not None:
            if tipo not in FLAGS_HIDRO:
                raise ValueError(f"RH {codigo}: TIPO inválido: {tipo!r}")
            if tipo not in tipos:
                continue
        vi = declaracao.get("VI")
        if tipo == "VARIACAO" and vi is not None and (type(vi) not in (int, float) or not isfinite(vi)):
            raise ValueError(f"RH {codigo}: VI deve ser um número finito")
        custo = declaracao.get("CUSTO_FOLGA")
        if custo is not None and (type(custo) not in (int, float) or not isfinite(custo) or custo <= 0):
            raise ValueError(f"{prefixo} {codigo}: CUSTO_FOLGA deve ser um número finito positivo")
        restricoes = pyo.ConstraintList()
        restricoes.vigencias = {}
        restricoes.origem = "hidr_res" if tipos is not None else "elec_res"
        restricoes.custo_folga = custo
        restricoes.codigo = codigo
        model.add_component(f"{prefixo}_{codigo}", restricoes)
        expressao = None
        for inicio, fim, inferior, superior in limites[codigo]:
            horas = [t for t in model.T if inicio <= t <= fim]
            if not horas:
                continue
            if expressao is None:
                expressao = _expressao_horaria(declaracao["EXPR"], model, componentes)
            for t, valor in _valores_vigencia(model.T, horas, expressao, tipo, vi):
                if pyo.polynomial_degree(valor) not in (0, 1):
                    raise ValueError(f"{prefixo} {codigo}: expressão não linear: {declaracao['EXPR']}")
                linha = restricoes.add((inferior, valor, superior))
                restricoes.vigencias[linha.index()] = (t, inicio, fim)
    return model


def create_hydro_constraints(model, declaracoes, limites, tipos=FLAGS_HIDRO):
    return _incluir_limites(model, declaracoes, limites, "RH", HIDRAULICAS, tipos)


def create_electrical_constraints(model, declaracoes, limites):
    return _incluir_limites(model, declaracoes, limites, "RE", ELETRICAS)
