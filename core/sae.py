"""Armazenamento elétrico no despacho horário, conforme DESSEM 22, capítulo 13."""

from datetime import datetime
from math import isfinite

import pyomo.environ as pyo


def sae_habilitado(config):
    valor = config.get("HABILITA_SAE", True)
    if type(valor) is not bool:
        raise ValueError("HABILITA_SAE deve ser true ou false.")
    return valor


def numero(registro, campo, codigo):
    valor = registro.get(campo)
    if type(valor) not in (int, float) or not isfinite(valor) or valor < 0:
        raise ValueError(f"SAE {codigo}: {campo} deve ser um número finito não negativo.")
    return valor


def criar_sae(m, cadastro):
    if not isinstance(cadastro, dict):
        raise ValueError("sae.yaml deve conter um cadastro por código de SAE.")
    limites = {}
    iniciais = {}
    por_sub = {s: [] for s in m.real}
    for i, dados in cadastro.items():
        if type(i) is not int or not isinstance(dados, dict):
            raise ValueError(f"Cadastro inválido para SAE {i}.")
        if not isinstance(dados.get("NOME"), str) or not dados["NOME"].strip():
            raise ValueError(f"SAE {i}: informe o NOME da unidade.")
        sub = dados.get("SUBMERCADO")
        if type(sub) is not int or sub not in por_sub:
            raise ValueError(f"SAE {i}: SUBMERCADO deve identificar um submercado real.")
        por_sub[sub].append(i)
        capacidade = numero(dados, "CAPACIDADE_MWH", i)
        inicial = numero(dados, "INICIAL_PCT", i)
        eficiencia = numero(dados, "EFICIENCIA_DESCARGA_PCT", i)
        if capacidade == 0 or inicial > 100 or not 0 < eficiencia <= 100:
            raise ValueError(f"SAE {i}: capacidade, carga inicial ou eficiência fora da faixa.")
        for campo in ("CARGA_MAX_MW", "DESCARGA_MAX_MW"):
            numero(dados, campo, i)
        iniciais[i] = capacidade * inicial / 100
        faixas = dados.get("LIMITES", [])
        if not isinstance(faixas, list):
            raise ValueError(f"SAE {i}: LIMITES deve ser uma lista de vigências.")
        for faixa in faixas:
            if not isinstance(faixa, dict):
                raise ValueError(f"SAE {i}: registro de LIMITES inválido.")
            try:
                inicio, fim = (d if isinstance(d, datetime) else datetime.strptime(d, "%d/%m/%Y %H:%M")
                               for d in (faixa["INICIO"], faixa["FIM"]))
            except (KeyError, TypeError, ValueError) as erro:
                raise ValueError(f"SAE {i}: INICIO e FIM devem usar dd/mm/aaaa hh:mm.") from erro
            unidade = faixa.get("UNIDADE")
            if (unidade not in ("MWh", "%") or inicio > fim
                    or any(d.minute or d.second or d.microsecond for d in (inicio, fim))):
                raise ValueError(f"SAE {i}: unidade ou vigência horária de LIMITES inválida.")
            fator = capacidade / 100 if unidade == "%" else 1
            lo, hi = (numero(faixa, k, i) for k in ("MIN", "MAX"))
            if lo > hi or hi > (100 if unidade == "%" else capacidade):
                raise ValueError(f"SAE {i}: limites de energia fora da capacidade.")
            for t in m.T:
                if inicio <= t <= fim:
                    if (i, t) in limites:
                        raise ValueError(f"SAE {i}: vigências sobrepostas em {t}.")
                    limites[i, t] = lo * fator, hi * fator

    m.sae = pyo.Set(initialize=list(cadastro))
    m.sae_sub = pyo.Set(m.real, initialize=por_sub)
    m.sae_inicial = pyo.Param(m.sae, initialize=iniciais)
    m.sae_carga = pyo.Var(m.sae, m.T, bounds=lambda m, i, t: (0, cadastro[i]["CARGA_MAX_MW"]))
    m.sae_descarga = pyo.Var(m.sae, m.T, bounds=lambda m, i, t: (0, cadastro[i]["DESCARGA_MAX_MW"]))
    m.sae_energia = pyo.Var(m.sae, m.T, bounds=lambda m, i, t:
                            limites.get((i, t), (0, cadastro[i]["CAPACIDADE_MWH"])))
    m.sae_injecao = pyo.Expression(m.sae, m.T, rule=lambda m, i, t:
                                  m.sae_descarga[i, t] * (cadastro[i]["EFICIENCIA_DESCARGA_PCT"] / 100))
    m.sae_liquido = pyo.Expression(m.sae, m.T, rule=lambda m, i, t: m.sae_injecao[i, t] - m.sae_carga[i, t])

    def balanco(m, i, t):
        anterior = m.sae_inicial[i] if t == m.T.first() else m.sae_energia[i, m.T.prev(t)]
        # Cada estágio do SIRIUS dura uma hora.
        return m.sae_energia[i, t] == anterior + m.sae_carga[i, t] - m.sae_descarga[i, t]

    m.sae_balanco = pyo.Constraint(m.sae, m.T, rule=balanco)
