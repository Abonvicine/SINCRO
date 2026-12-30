"""Restrições declaradas em YAML, vigências das planilhas e variáveis de folga."""

import ast
import operator
from datetime import timedelta
from math import isfinite

import pyomo.environ as pyo
from pyomo.repn import generate_standard_repn

from .penalidades import unidade_restricao_declarada

HIDRAULICAS = {
    "VARM": "v", "QTUR": "u", "QVER": "s", "QDES": "dv",
    "QBOM": "b", "QDEF": "qd", "GHID": "gh",
}
ELETRICAS = {"CONTRATO": "contrato", "GERH": "gh", "GERH_GRUPO": "gh_maq", "GERT": "gt", "INT": "itc",
             "SAE": "sae_liquido", "DEMANDA": "demanda", "RENOVAVEIS": "ren",
             "OFERTA_RENOVAVEL": "gen_ren_max"}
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
            if nome == "PARAM" and componentes is ELETRICAS:
                if (no.keywords or len(no.args) != 1 or not isinstance(no.args[0], ast.Constant)
                        or not isinstance(no.args[0].value, str)):
                    raise ValueError('Use PARAM("codigo")')
                return lambda t: model.parametro_eletrico(no.args[0].value, t)
            if nome not in componentes:
                raise ValueError(f"Variável desconhecida: {nome}")
            numero_indices = 2 if nome in ("INT", "GERH_GRUPO", "RENOVAVEIS", "OFERTA_RENOVAVEL") else 1
            if (no.keywords or len(no.args) != numero_indices
                    or not all(isinstance(i, ast.Constant) and type(i.value) is int for i in no.args)):
                raise ValueError(f"{nome} requer {numero_indices} índice(s) inteiro(s)")
            if nome == "SAE" and hasattr(model, "sae_desligado"):
                return lambda t: model.sae_desligado
            componente = getattr(model, componentes[nome])
            indices = tuple(i.value for i in no.args)
            # Manter o zero físico das UHEs sem desvio/bomba, sem mascarar
            # códigos inválidos nem interferir no modelo simbólico da validação.
            if nome in ("QDES", "QBOM") and indices[0] in getattr(model, "uhe", ()):
                conjunto = "conj_uhe_desv" if nome == "QDES" else "conj_uhe_bomb"
                if indices[0] not in getattr(model, conjunto, model.uhe):
                    return lambda t: 0.0
            return lambda t: componente[indices + (t,)]
        raise ValueError(f"Expressão de restrição inválida: {texto}")

    return interpretar(ast.parse(texto.strip(), mode="eval").body)


FLAGS_HIDRO = {
    "LIMITE": "HABILITA_RES_HIDRO_LIM",
    "VARIACAO": "HABILITA_RES_HIDRO_VAR",
    "MEDIA": "HABILITA_RES_HIDRO_MED",
}


def _intervalo(declaracao, tipo, hidraulica=True):
    if "HORAS" in declaracao:
        raise ValueError("HORAS legado: reconverta o deck para INTERVALO: PATAMAR")
    modo = declaracao.get("INTERVALO", "PERIODO")
    if modo not in ("PERIODO", "PATAMAR"):
        raise ValueError(f"INTERVALO inválido: {modo!r}")
    if modo == "PATAMAR" and (tipo != "MEDIA" or not hidraulica):
        raise ValueError("INTERVALO: PATAMAR requer média hidráulica")
    return modo


def _vigencia(registro, modo):
    if len(registro) != (5 if modo == "PATAMAR" else 4):
        raise ValueError("Vigência incompatível com INTERVALO/PATAMAR")
    inicio, fim, inferior, superior = registro[:4]
    patamar = registro[4] if modo == "PATAMAR" else None
    if modo == "PATAMAR" and (type(patamar) is not int or patamar <= 0):
        raise ValueError("PATAMAR deve ser inteiro positivo")
    return inicio, fim, inferior, superior, patamar


def validar_cadastros_restricoes(sistema):
    """Verifica identidades entre arquivos e repetições de uma mesma linha operativa."""
    codigos = {}
    vigencias = {}
    simbolos = pyo.ConcreteModel()
    simbolos.auxiliar = pyo.Param(pyo.Any, mutable=True, default=1)
    simbolos.parametro_eletrico = lambda nome, t: simbolos.auxiliar[nome]
    for nome in set(HIDRAULICAS.values()) | set(ELETRICAS.values()):
        if nome in ("demanda", "gen_ren_max"):
            simbolos.add_component(nome, pyo.Param(pyo.Any, mutable=True, default=1))
        else:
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
            arvore = ast.parse(dados["EXPR"].strip(), mode="eval")
            temporal = any(isinstance(no, ast.Call) and isinstance(no.func, ast.Name)
                           and no.func.id in ("PARAM", "DEMANDA", "OFERTA_RENOVAVEL")
                           for no in ast.walk(arvore))
            repn = generate_standard_repn(expressao)
            if not repn.is_linear():
                raise ValueError(f"{local}: expressão não linear: {dados['EXPR']}")
            termos = tuple(sorted((v.name, coef) for v, coef in zip(repn.linear_vars, repn.linear_coefs)))
            tipo = dados.get("TIPO", "LIMITE") if origem == "hidr_res" else "LIMITE"
            vi = dados.get("VI") if tipo == "VARIACAO" else None
            modo = _intervalo(dados, tipo, origem == "hidr_res")
            for registro in limites:
                inicio, fim, inf, sup, patamar = _vigencia(registro, modo)
                # A constante se cancela na diferença entre estágios, exceto na partida com VI.
                constante = 0 if tipo == "VARIACAO" else repn.constant
                inicial = vi - repn.constant if vi is not None else None
                chave = (termos, tipo, inicial, None if inf is None else inf - constante,
                         None if sup is None else sup - constante)
                if temporal:
                    chave += (ast.dump(arvore),)
                if tipo == "MEDIA" and modo == "PATAMAR":
                    chave += ("PATAMAR", patamar)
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


def _incluir_limites(model, declaracoes, limites, prefixo, componentes, tipos=None, patamares=None):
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
        restricoes.unidade_folga = unidade_restricao_declarada(declaracao)  
              
        model.add_component(f"{prefixo}_{codigo}", restricoes)
        expressao = None
        modo = _intervalo(declaracao, tipo, tipos is not None)
        for registro in limites[codigo]:
            inicio, fim, inferior, superior, patamar = _vigencia(registro, modo)
            horas = [t for t in model.T if inicio <= t <= fim]
            if not horas:
                continue
            if modo == "PATAMAR":
                if (horas[0] != inicio or horas[-1] != fim
                        or len(horas) != (fim-inicio)//timedelta(hours=1)+1):
                    raise ValueError(f"{prefixo} {codigo}: média por patamar requer vigência completa")
                if patamares is None or any(t not in patamares for t in horas):
                    raise ValueError(f"{prefixo} {codigo}: falta classificação em discretizacao.xlsx")
                horas = [t for t in horas if patamares[t] == patamar]
                if not horas:
                    raise ValueError(f"{prefixo} {codigo}: nenhuma hora do patamar {patamar} na vigência")
            if expressao is None:
                expressao = _expressao_horaria(declaracao["EXPR"], model, componentes)
            for t, valor in _valores_vigencia(model.T, horas, expressao, tipo, vi):
                if pyo.polynomial_degree(valor) not in (0, 1):
                    raise ValueError(f"{prefixo} {codigo}: expressão não linear: {declaracao['EXPR']}")
                if isinstance(valor, (int, float)):
                    # Mantém limites puramente exógenos no PL, inclusive para medir folgas.
                    if not hasattr(model, "zero_restricoes"):
                        model.zero_restricoes = pyo.Param(initialize=0.0, mutable=True)
                    valor = model.zero_restricoes + valor
                linha = restricoes.add((inferior, valor, superior))
                restricoes.vigencias[linha.index()] = (t, inicio, fim)
    return model


def create_hydro_constraints(model, declaracoes, limites, tipos=FLAGS_HIDRO, *, patamares=None):
    return _incluir_limites(model, declaracoes, limites, "RH", HIDRAULICAS, tipos, patamares)


def create_electrical_constraints(model, declaracoes, limites):
    return _incluir_limites(model, declaracoes, limites, "RE", ELETRICAS)
