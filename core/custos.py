from sincro.dados.alteracoes import hidro, rede
from math import isfinite
from datetime import timedelta

import pyomo.environ as pyo
from .diagnostico import ALVO_MINIMO_ESCALA

"""Cortes de custo futuro, custos imediatos e penalidades do despacho."""

def create_future_cost_constraint(model, sist):

    def volume_transito(m, uhe):
        if not considerar_transito:
            return 0.0

        return 0.0036 * pyo.quicksum(
            m.qd[origem, ultima_hora - timedelta(hours=h)]
            for origem in rede(m,"uhe_mont",uhe,ultima_hora)
            for h in range(int(m.tviag[origem, uhe]))
        )

    def volume_equivalente(uhe, coef):

        if maximos[uhe] == minimos[uhe]:
            return model.v_fcf[uhe]

        if considerar_transito and coef <= 0:
            return model.v_fcf[uhe] - minimos[uhe]

        return model.v[uhe, ultima_hora] - minimos[uhe]

   
    
    # Variaveis, conjuntos de acoplamento e opções.
    
    cortes = sist.get("cortes")

    if (
        not isinstance(cortes, dict)
        or not cortes.get("uhe")
        or not cortes.get("cuts")
    ):
        raise ValueError(
            "FCF habilitada, mas o arquivo "
            "cortes_decomp.yaml está vazio ou incompleto."
        )
    
    usinas = sist["cortes"]["uhe"]
    ultima_hora = model.T.last()
    minimos = {u: hidro(model, "VOLMIN", u, ultima_hora, model.volmin[u]) for u in usinas}
    maximos = {u: hidro(model, "VOLMAX", u, ultima_hora, model.volmax[u]) for u in usinas}
    considerar_transito = sist["config"].get("HABILITA_FCF_ABATIMENTO_VIAGEM", False)
    ajustar_coef = sist["config"].get("HABILITA_FCF_AJUSTE_COEF", False)

    model.v_transito = pyo.Expression(
        model.uhe,
        rule=volume_transito
    )
    
    reservatorios = { uhe for uhe in usinas if maximos[uhe] > minimos[uhe] }

    fio_dagua = { uhe for uhe in usinas if maximos[uhe] == minimos[uhe]}

    fio_dagua_transito = { uhe for uhe in fio_dagua
        if considerar_transito and any(
            model.tviag[origem, uhe] > 0
            for origem in rede(model,"uhe_mont",uhe,ultima_hora)
        )
    }

    if considerar_transito:

        model.v_fcf = pyo.Var(
            sorted(reservatorios | fio_dagua_transito),
            domain=pyo.NonNegativeReals,
            bounds=lambda m, uhe: (
                0,
                maximos[uhe] if uhe in reservatorios else None
            )
        )

        def limite_volume_fcf(m, uhe):

            if uhe in fio_dagua_transito:
                return m.v_fcf[uhe] == m.v_transito[uhe]

            return m.v_fcf[uhe] <= (
                m.v[uhe, ultima_hora]
                + m.v_transito[uhe]
            )

        model.limite_volume_fcf = pyo.Constraint(
            model.v_fcf.index_set(),
            rule=limite_volume_fcf
        )

    model.future_cost = pyo.ConstraintList()
    
    # Arquivo e variável em mil R$. Dividir a linha inteira mantém o peso da FCF
    # no objetivo e evita coeficientes e lados direitos excessivos no solver.
    
    model.escalas_fcf = {}
    
    if len(set(usinas)) != len(usinas):
        raise ValueError("FCF: UHE repetida na lista de volumes dos cortes")
    
    for codigo, corte in sist["cortes"]["cuts"].items():
       
        if len(corte["coef"]) != len(usinas):
            raise ValueError(f"FCF, corte {codigo}: esperado um coeficiente por UHE")
      
        if not all(type(x) in (int, float) and isfinite(x) for x in (corte["rhs"], *corte["coef"])):
            raise ValueError(f"FCF, corte {codigo}: intercepto e coeficientes devem ser reais finitos")
       
        termos = []

        for uhe, coef in zip(usinas, corte["coef"]):

            if uhe in fio_dagua and uhe not in fio_dagua_transito:
                continue

            if ajustar_coef:
                coef = -0.001 if 0 <= coef < 0.001 else coef

            if coef != 0:
                termos.append((uhe, coef))

        # Escalonamento numérico do corte.

        menor_coef = min((abs(coef) for _, coef in termos), default=1.0)
        escala_corte = max(1.0, min(10_000.0, menor_coef / ALVO_MINIMO_ESCALA))

        parcela_volume = pyo.quicksum(
            (coef / escala_corte) * volume_equivalente(uhe, coef)
            for uhe, coef in termos
        )

        linha = model.future_cost.add(
            model.fcf_mil / escala_corte
            >= corte["rhs"] / escala_corte + parcela_volume
        )

        model.escalas_fcf[linha.index()] = escala_corte

 
    return model

def create_objective(model, penalidades):
   
    m = model
    m.ct = pyo.Expression(expr=sum(m.gt[i, t] * m.cvu[i, t] for i in m.ute for t in m.T))
    m.cdef = pyo.Expression(expr=penalidades["DEFICIT"] * sum(m.df[s, t] for s in m.real for t in m.T))
    m.pen_vert = pyo.Expression(expr=penalidades["VERTIMENTO"] * sum(m.s[i, t] for i in m.uhe for t in m.T))
    m.pen_turb = pyo.Expression(expr=penalidades.get("TURBINAMENTO", 0) * pyo.quicksum(m.u.values()))
    m.pen_vert_turbina = pyo.Expression(expr=0)
    movimento = pyo.quicksum(m.sae_carga.values()) + pyo.quicksum(m.sae_descarga.values())
    m.pen_sae = pyo.Expression(expr=penalidades.get("MOVIMENTACAO_SAE", 0.01) * movimento)

    if hasattr(m, "vert_turbina"):
        preco = penalidades.get("VERTIMENTO_TURBINA", 0.05)
        if not isfinite(preco) or preco <= 0:
            raise ValueError("VERTIMENTO_TURBINA deve ser positivo no modo por cortes")
        m.pen_vert_turbina.set_value(preco * pyo.quicksum(m.vert_turbina.values()))
    
    m.pen_desvio = pyo.Expression(expr=penalidades.get("DESVIO", 0) * pyo.quicksum(
        m.dv[i, t] for i in m.conj_uhe_desv for t in m.T))
    m.pen_interc = pyo.Expression(expr=penalidades.get("INTERCAMBIO", 0) * pyo.quicksum(m.itc.values()))
    preco_corte = penalidades.get("CORTE_RENOVAVEL", 0)
    m.pen_corte = pyo.Expression(expr=0)
   
    if preco_corte:
        # Epígrafo horário: uma oferta relaxada nunca gera crédito por corte negativo.
        ofertas = [(s, f, t) for s, f, t in m.oferta_renovavel
                   if f in m.unsi_cut and m.gen_ren_max[s, f, t] > 0]
        m.corte_renovavel = pyo.Var(ofertas, domain=pyo.NonNegativeReals,
                                    bounds=lambda m, *k: (0, m.gen_ren_max[k]))
        m.medicao_corte = pyo.Constraint(ofertas, rule=lambda m, *k:
            m.corte_renovavel[k] + m.ren[k] >= m.gen_ren_max[k])
        m.pen_corte.set_value(preco_corte * pyo.quicksum(m.corte_renovavel.values()))
    
    m.pen_slack = pyo.Expression(expr=0)
    m.pen_fisica = pyo.Expression(expr=0)
    # A função objetivo é expressa em milhares de reais (1000 $).
    m.obj = pyo.Objective(expr=(m.ct + getattr(m, 'custo_contratos', 0) + m.cdef + m.fcf + m.pen_vert + m.pen_turb + m.pen_desvio
                                + m.pen_vert_turbina + m.pen_sae + m.pen_interc + m.pen_corte + m.pen_slack + m.pen_fisica) / 1000,
                          sense=pyo.minimize)
    return model
