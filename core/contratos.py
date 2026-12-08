"""Despacho, saldo por submercado e custo líquido dos contratos."""
import pyomo.environ as pyo

from sincro.dados.contratos import INATIVO


def criar_contratos(m, cadastro):
    m.contratos = pyo.Set(initialize=list(cadastro))
    m.dados_contratos = cadastro

    def valores(c, t):
        return cadastro[c]["HORAS"].get(t, INATIVO)

    def sinal(c):
        return 1 if cadastro[c]["TIPO"] == "CI" else -1

    m.contrato = pyo.Var(m.contratos, m.T, domain=pyo.NonNegativeReals,
                          bounds=lambda m, c, t: valores(c, t)[:2])
    m.saldo_contratos = pyo.Expression(m.sub, m.T, rule=lambda m, s, t: sum(
        sinal(c) * m.contrato[c, t] for c in cadastro if cadastro[c]["SUB"] == s))
    m.custo_contratos = pyo.Expression(expr=sum(sinal(c) * valores(c, t)[2] * m.contrato[c, t]
                                                for c in cadastro for t in m.T))
    m.rampas_contratos = pyo.ConstraintList()
    for c in cadastro:
        anterior = cadastro[c].get("INICIAL")
        for t in m.T:
            atual = m.contrato[c, t]
            descida, subida = valores(c, t)[3:]
            if descida is not None:
                m.rampas_contratos.add(anterior - atual <= descida)
            if subida is not None:
                m.rampas_contratos.add(atual - anterior <= subida)
            anterior = atual
