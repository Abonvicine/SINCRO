"""Seleção de curvas DESSEM e aplicação simultânea dos cortes no despacho."""

from bisect import bisect_right
from math import isfinite

import pyomo.environ as pyo

from .restricoes import ELETRICAS, _expressao_horaria


def lpp_habilitada(config):
    flag = config.get("HABILITA_RES_ELETR_LPP", True)
    if type(flag) is not bool:
        raise ValueError("HABILITA_RES_ELETR_LPP deve ser true ou false.")
    return config["HABILITA_RES_ELETR"] and flag


def vincular_series(model, series):
    inicios = {nome: [r[0] for r in registros] for nome, registros in series.items()}

    def parametro(nome, hora):
        if nome not in series:
            raise ValueError(f"Parâmetro elétrico desconhecido: {nome}")
        i = bisect_right(inicios[nome], hora) - 1
        if i < 0 or hora >= series[nome][i][1]:
            raise ValueError(f"{nome}: falta valor vigente em {hora}")
        return series[nome][i][2]

    model.parametro_eletrico = parametro


def incluir_lpp(model, cadastro):
    for codigo, dados in cadastro.items():
        inicio, fim = model.T.first(), model.T.last()
        def compilar(texto):
            return _expressao_horaria(texto, model, ELETRICAS)

        alvo = compilar(dados["EXPR"])
        controles = [compilar(x) for x in dados["CONTROLES"]]
        seletores = [compilar(x) for x in dados["SELETORES"]]
        linhas = pyo.ConstraintList()
        linhas.origem = "elec_res"
        linhas.classe_checkout = "LPP"
        linhas.codigo = codigo
        linhas.custo_folga = dados.get("CUSTO_FOLGA")
        linhas.vigencias = {}
        model.add_component(codigo, linhas)
        for t in model.T:
            valores = [s(t) for s in seletores]
            if any(not pyo.is_fixed(v) for v in valores):
                raise ValueError(f"{codigo}: seletor depende do despacho")
            valores = [pyo.value(v) for v in valores]
            curvas = [c for c in dados["CURVAS"]
                      if len(c["FAIXAS"]) == len(valores)
                      and all(lo <= v and (hi is None or v < hi)
                              for v, (lo, hi) in zip(valores, c["FAIXAS"]))]
            if len(curvas) != 1:
                raise ValueError(f"{codigo} em {t}: {len(curvas)} curvas para {valores}")
            cortes = curvas[0]["CORTES"]
            if not cortes:
                raise ValueError(f"{codigo}: curva sem cortes em {t}")
            for corte in cortes:
                indice, intercepto, *coefs = corte
                if len(coefs) != len(controles) or not all(isfinite(v) for v in corte):
                    raise ValueError(f"{codigo}: corte inválido {indice}")
                residual = alvo(t) - intercepto - sum(a * x(t) for a, x in zip(coefs, controles) if a)
                if pyo.polynomial_degree(residual) not in (0, 1):
                    raise ValueError(f"{codigo}: corte {indice} não linear")
                linha = linhas.add((None, residual, 0))
                linhas.vigencias[linha.index()] = (t, inicio, fim)

