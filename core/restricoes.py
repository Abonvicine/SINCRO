"""Restrições declaradas em YAML, vigências das planilhas e variáveis de folga."""

import ast
import operator
from math import isfinite

import pyomo.environ as pyo

HIDRAULICAS = {
    "VARM": "v", "QTUR": "u", "QVER": "s", "QDES": "dv",
    "QBOM": "b", "QDEF": "qd", "GHID": "gh",
}
ELETRICAS = {"GERH": "gh", "GERT": "gt", "INT": "itc"}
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
            componente = getattr(model, componentes[nome])
            indices = tuple(i.value for i in no.args)
            return lambda t: componente[indices + (t,)]
        raise ValueError(f"Expressão de restrição inválida: {texto}")

    return interpretar(ast.parse(texto.strip(), mode="eval").body)


def _incluir_limites(model, declaracoes, limites, prefixo, componentes, add_slack):
    for codigo, declaracao in declaracoes.items():
        permite = declaracao.get("PERMITE_FOLGA", True)
        custo = declaracao.get("CUSTO_FOLGA")
        if type(permite) is not bool:
            raise ValueError(f"{prefixo} {codigo}: PERMITE_FOLGA deve ser true ou false")
        if permite and custo is None:
            raise ValueError(f"{prefixo} {codigo}: informe CUSTO_FOLGA quando PERMITE_FOLGA for true")
        if custo is not None and (type(custo) not in (int, float) or not isfinite(custo) or custo < 0):
            raise ValueError(f"{prefixo} {codigo}: CUSTO_FOLGA deve ser um número finito não negativo")
        if add_slack and permite:
            model.custos_individuais_folga[prefixo, codigo] = custo
        restricoes = pyo.ConstraintList()
        model.add_component(f"{prefixo}_{codigo}", restricoes)
        expressao = None
        for inicio, fim, inferior, superior in limites[codigo]:
            for t in model.T:
                if not inicio <= t <= fim:
                    continue
                if expressao is None:
                    expressao = _expressao_horaria(declaracao["EXPR"], model, componentes)
                valor = expressao(t)
                if add_slack and permite:
                    chave = (prefixo, codigo, t, inicio, fim)
                    model.slack_index.add(chave)
                    valor = valor + model.slack_pos[chave] - model.slack_neg[chave]
                restricoes.add((inferior, valor, superior))
    return model


def create_hydro_constraints(model, declaracoes, limites, add_slack=False):
    model.rh = pyo.ConstraintList()
    return _incluir_limites(model, declaracoes, limites, "RH", HIDRAULICAS, add_slack)


def create_electrical_constraints(model, declaracoes, limites, add_slack=False):
    model.re = pyo.ConstraintList()
    return _incluir_limites(model, declaracoes, limites, "RE", ELETRICAS, add_slack)


def create_slacks(model):
    model.custos_individuais_folga = {}
    model.slack_index = pyo.Set(dimen=5)
    model.slack_pos = pyo.Var(model.slack_index, within=pyo.NonNegativeReals)
    model.slack_neg = pyo.Var(model.slack_index, within=pyo.NonNegativeReals)
    return model


def add_constraint(model, name, rule):
    return model.add_component(name, pyo.Constraint(rule=rule))
