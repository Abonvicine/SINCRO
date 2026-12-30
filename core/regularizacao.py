"""Classificação fixa para o horizonte e acesso ao armazenamento em hm³."""
import ast
from math import isfinite

import pyomo.environ as pyo

from sincro.dados.alteracoes import estados
from .restricoes import tipos_hidro_habilitados


def horas_regularizacao(cadastro):
    """Horas de esvaziamento à vazão nominal, sem afluências."""
    util = cadastro["VOLMAX"] - cadastro["VOLMIN"]
    if util < 0:
        raise ValueError("Volume máximo inferior ao mínimo")
    if util == 0:
        return 0.0
    vazao = sum(cadastro[f"MAQ{i}"] * cadastro[f"QEF{i}"] for i in range(1, 6))
    return util / (0.0036 * vazao) if vazao > 0 else float("inf")


def _volumes_restritos(sist):
    # Mesmo com volume inicial compatível, preservar as RH e seus duais.
    tipos = tipos_hidro_habilitados(sist["config"])
    for codigo, dados in sist.get("hidr_res", {}).items():
        if dados.get("TIPO", "LIMITE") not in tipos or not sist["hidr_res_limites"].get(codigo):
            continue
        for no in ast.walk(ast.parse(dados["EXPR"].strip(), mode="eval")):
            if isinstance(no, ast.Call) and isinstance(no.func, ast.Name) and no.func.id == "VARM":
                yield no.args[0].value


def criar_volumes(m, sist):
    config = sist["config"]
    limite = config.get("LIMITE_HORAS_REGULARIZACAO", 0)
    if type(limite) not in (float, int) or not isfinite(limite) or limite < 0:
        raise ValueError("LIMITE_HORAS_REGULARIZACAO deve ser finito e não negativo")
    protegidas = set(_volumes_restritos(sist))
    protegidas.update(u for u, t in sist.get("volume_espera", {}) if t in m.T)
    m.volume_fixo = {}
    m.horas_regularizacao = {}
    for u in m.uhe:
        cadastros = estados(sist["uhe"], u)
        # Uma única classificação, conservadora em todas as vigências.
        horas = max(horas_regularizacao(cad) for cad in cadastros)
        m.horas_regularizacao[u] = horas
        if horas > limite or u in protegidas:
            continue
        inicial = m.volmin[u] + m.v_util[u]
        if not all(cad["VOLMIN"] <= inicial <= cad["VOLMAX"] for cad in cadastros):
            continue
        if config.get("HABILITA_META_VARM"):
            final = cadastros[-1]
            util = final["VOLMAX"] - final["VOLMIN"]
            if inicial < final["VOLMIN"] + util * sist["uhe_init"][u]["VMETA"] / 100:
                continue
        m.volume_fixo[u] = inicial
    m.uhe_estado = pyo.Set(initialize=[u for u in m.uhe if u not in m.volume_fixo])
    m.v = pyo.Var(m.uhe_estado, m.T, domain=pyo.NonNegativeReals)


def volume_em(m, u, t):
    """Consulta o volume sem criar uma variável ou expressão por hora nas UHEs fixas."""
    fixos = getattr(m, "volume_fixo", {})
    return fixos[u] if u in fixos else m.v[u, t]
