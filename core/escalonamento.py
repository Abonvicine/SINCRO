"""Equilibração geométrica do PL ativo e recuperação das unidades do modelo."""
from contextlib import contextmanager
from math import isfinite, sqrt

import pyomo.environ as pyo
from pyomo.common.collections import ComponentMap
from pyomo.core.expr.numeric_expr import LinearExpression
from pyomo.repn import generate_standard_repn


# O objetivo público do SINCRO e a variável da FCF usam mil reais.
REAIS_POR_UNIDADE_OBJETIVO = 1000.


def fator_custo(config):
    habilitado = config.get("HABILITA_ESCALONAMENTO_PL", False)
    if type(habilitado) is not bool:
        raise ValueError("HABILITA_ESCALONAMENTO_PL deve ser true ou false")
    k = config.get("FATOR_ESCALA_CUSTO_PL", REAIS_POR_UNIDADE_OBJETIVO)
    if type(k) not in (int, float) or not isfinite(k) or k <= 0:
        raise ValueError("FATOR_ESCALA_CUSTO_PL deve ser finito e positivo")
    return k if habilitado else None


def _fator(minimo, maximo):
    # As raízes separadas evitam overflow no produto dos extremos.
    return (1 / sqrt(maximo)) / sqrt(minimo)


def _linear(expressao):
    rep = generate_standard_repn(expressao, quadratic=False)
    if not rep.is_linear():
        raise ValueError("O escalonamento do PL requer expressões lineares")
    return rep


def _expressao(rep, colunas, fator):
    return LinearExpression(constant=rep.constant * fator, linear_vars=rep.linear_vars,
                            linear_coefs=[a * colunas.get(v, 1.) * fator
                                          for v, a in zip(rep.linear_vars, rep.linear_coefs)])


class EscalasPL:
    def __init__(self, k):
        self.custo = REAIS_POR_UNIDADE_OBJETIVO / k
        self.colunas = ComponentMap()
        self.linhas = ComponentMap()
        self.solucao_valida = True

    def primal_original(self, variavel, valor):
        return valor * self.colunas.get(variavel, 1.)

    def dual_original(self, linha, valor):
        return valor * self.linhas[linha] / self.custo

    def custo_reduzido_original(self, variavel, valor):
        return valor / self.colunas.get(variavel, 1.) / self.custo


@contextmanager
def escalonar_pl(modelo, k):
    """Escalona somente durante o solve, preservando componentes para a base persistente."""
    
    escala = EscalasPL(k)
    linhas = []
    extremos = ComponentMap()
    theta = modelo.component("fcf_mil")
    cortes = modelo.component("future_cost")
    folgas = modelo.component("folgas")
    
    if theta is not None:
        # A variável e os cortes da FCF passam de mil R$ para unidades de K R$.
        # Seu coeficiente no objetivo permanece unitário antes da equilibração.
        escala.colunas[theta] = 1 / escala.custo
    
    for r in modelo.component_data_objects(pyo.Constraint, active=True):
        inferior, corpo, superior = r.to_bounded_expression(evaluate_bounds=True)
        rep = _linear(corpo)
        linhas.append((r, rep, inferior, superior))
        unidade_linha = escala.custo if r.parent_component() is cortes else 1.
        
        for v, coef in zip(rep.linear_vars, rep.linear_coefs):

            # Preserva o escalonamento específico das folgas
            # penalizadas realizado durante a montagem do PL.
            
            if v.parent_component() is folgas:
                continue

            a = abs(coef * unidade_linha * escala.colunas.get(v, 1.))

            if a:
                limites = extremos.get(v)

                if limites is None:
                    extremos[v] = [a, a]
                else:
                    limites[0] = min(a, limites[0])
                    limites[1] = max(a, limites[1]) 

    for v, (menor, maior) in extremos.items():
        if v.is_continuous():
            escala.colunas[v] = escala.colunas.get(v, 1.) * _fator(menor, maior)
    
    extremos.clear()

    objetivo, = modelo.component_data_objects(pyo.Objective, active=True)
    expr_objetivo = objetivo.expr
    obj = _linear(expr_objetivo)
    
    variaveis = []
    originais = []
    
    sufixos = [(s, ComponentMap(s)) for nome in ("dual", "rc")
               if (s := modelo.component(nome)) is not None]
   
    try:
        for s, _ in sufixos:
            s.clear()
        
        for v, d in escala.colunas.items():
            if d == 1:
                continue
            lb, ub = v.bounds
            dominio = v.domain
            # Ler os limites explícitos separadamente dos limites do domínio.
            v.domain = pyo.Reals
            variaveis.append((v, dominio, v.lower, v.upper, v.value))
            v.setlb(None if lb is None else lb / d)
            v.setub(None if ub is None else ub / d)
            if v.value is not None:
                v.set_value(v.value / d, skip_validation=True)
        
        for r, rep, lb, ub in linhas:
            magnitudes = [abs(a * escala.colunas.get(v, 1.))
                          for v, a in zip(rep.linear_vars, rep.linear_coefs) if a]
            d = _fator(min(magnitudes), max(magnitudes)) if magnitudes else 1.
            escala.linhas[r] = d
            originais.append((r, r.expr))
            r.set_value((None if lb is None else lb * d, _expressao(rep, escala.colunas, d),
                         None if ub is None else ub * d))
        
        linhas.clear()
        objetivo.set_value(_expressao(obj, escala.colunas, escala.custo))
        yield escala
        if escala.solucao_valida:
            for s, _ in sufixos:
                converter = escala.dual_original if s.local_name == "dual" else escala.custo_reduzido_original
                for componente in s:
                    s[componente] = converter(componente, s[componente])
    except BaseException:
        escala.solucao_valida = False
        raise
    finally:
        if not escala.solucao_valida:
            for s, anteriores in sufixos:
                s.clear()
                s.update(anteriores)
        objetivo.set_value(expr_objetivo)
        for r, expr in originais:
            r.set_value(expr)
        for v, dominio, lb, ub, inicial in variaveis:
            valor = inicial
            if escala.solucao_valida and v.value is not None:
                valor = escala.primal_original(v, v.value)
            v.domain = dominio
            v.setlb(lb)
            v.setub(ub)
            v.set_value(valor, skip_validation=True)
