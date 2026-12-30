"""Validação estática do deck e do PL original, antes das relaxações."""
import ast
import json
from collections import Counter
from datetime import datetime
from math import inf, isfinite
from zipfile import BadZipFile

import pyomo.environ as pyo
import yaml
from pyomo.repn import generate_standard_repn

from core.sae import sae_habilitado
from core.model import build
from core.folgas_adaptativas import estrategia_folgas
from core.restricoes import ELETRICAS, HIDRAULICAS, tipos_hidro_habilitados
from sincro.dados.read_data import carregar_sistema
from sincro.terminal import mensagem


class Diagnosticos:
    def __init__(self):
        self.contagens = Counter()
        self.exemplos = {}

    def registrar(self, nivel, grupo, detalhe):
        chave = nivel, grupo
        self.contagens[chave] += 1
        self.exemplos.setdefault(chave, detalhe)

    def concluir(self):
        totais = Counter()
        for (nivel, grupo), n in self.contagens.items():
            totais[nivel] += n
            detalhe = self.exemplos[nivel, grupo]
            repeticoes = f" ({n} ocorrências; primeira exibida)" if n > 1 else ""
            mensagem(nivel, f"{grupo}: {detalhe}{repeticoes}")
        nivel = "ERRO" if totais["ERRO"] else "AVISO" if totais["AVISO"] else "OK"
        mensagem(nivel, f"Validação concluída com {totais['ERRO']} erro(s) e {totais['AVISO']} aviso(s).")
        return int(bool(totais["ERRO"]))


def verificar_cadastros(sistema, diagnosticos):
    for tipo in ("uhe", "ute"):
        cadastro = sistema[tipo]
        for cod, inicial in sistema[tipo + "_init"].items():
            usina = f"{tipo.upper()} {cod}"
            if cod not in cadastro:
                diagnosticos.registrar("ERRO", usina, "declarada no estado inicial e ausente no cadastro")
                continue
            if tipo == "uhe":
                for campo in ("VUTIL", "VMETA"):
                    valor = inicial[campo]
                    if not 0 <= valor <= 100:
                        diagnosticos.registrar("ERRO", usina, f"{campo}={valor} fora de 0 a 100%")
            datas, dados = cadastro.vigencias.get(cod, ([cadastro.periodo[0]], [cadastro[cod]]))
            for t, registro in zip(datas, dados):
                if registro["SUB"] not in sistema["sub"]:
                    diagnosticos.registrar("ERRO", usina, f"{t}: SUB={registro['SUB']} sem cadastro")
                if tipo == "ute":
                    disp = registro["POT"] * registro["FCMAX"] / 100
                    minimo = registro["GTMIN"]
                    if minimo > disp:
                        diagnosticos.registrar("ERRO", usina, f"{t}: GTMIN={minimo:g} MW supera a disponibilidade de {disp:g} MW")
                elif registro["VOLMIN"] > registro["VOLMAX"]:
                    diagnosticos.registrar("ERRO", usina, f"{t}: VOLMIN maior que VOLMAX")


def verificar_referencias(sistema, diagnosticos):
    hidros, termicas = sistema["uhe_init"], sistema["ute_init"]
    reais = {s for s, sub in sistema["sub"].items() if sub["TIPO"] == "REAL"}
    renovaveis = {(u["SUB"], cod) for cod,u in sistema["unsi"].items()}
    dominios = {
        "CONTRATO": sistema.get("contratos", {}),
        **dict.fromkeys(HIDRAULICAS, hidros), "GERH": hidros, "GERT": termicas,
        "GERH_GRUPO": {(u,g) for u in hidros for g in range(1,6)},
        "INT": {tuple(map(int, k.split(">"))) for rede in sistema["interc"].values() for k in rede},
        "DEMANDA": reais, "RENOVAVEIS": renovaveis, "OFERTA_RENOVAVEL": renovaveis,
        "PARAM": sistema.get("param_eletricos", {}), "SAE": sistema["sae"],
    }
    tipos = tipos_hidro_habilitados(sistema["config"])
    for origem in ("hidr_res", "elec_res", "lpp"):
        if origem != "hidr_res" and not sistema["config"]["HABILITA_RES_ELETR"]:
            continue
        for codigo, dados in sistema.get(origem, {}).items():
            if origem == "hidr_res" and dados.get("TIPO","LIMITE") not in tipos:
                continue
            local = f"{origem} {codigo}"
            for texto in (dados["EXPR"], *dados.get("CONTROLES", ()), *dados.get("SELETORES", ())):
                try:
                    arvore = ast.parse(texto.strip(), mode="eval")
                    permitidas = HIDRAULICAS if origem == "hidr_res" else {*ELETRICAS, "PARAM"}
                    for chamada in (no for no in ast.walk(arvore) if isinstance(no, ast.Call)):
                        nome = chamada.func.id if isinstance(chamada.func, ast.Name) else ""
                        if nome not in permitidas:
                            raise ValueError(f"variável ou função desconhecida em {texto!r}")
                        args = tuple(ast.literal_eval(a) for a in chamada.args)
                        if nome == "SAE" and not sae_habilitado(sistema["config"]):
                            continue  # O despacho representa SAE desabilitado por zero.
                        indice = args[0] if len(args) == 1 else args
                        if indice not in dominios[nome]:
                            raise ValueError(f"{nome}{args} sem declaração correspondente")
                except (ValueError, SyntaxError, TypeError) as erro:
                    diagnosticos.registrar("ERRO", local, str(erro))


def _local(linha):
    componente = linha.parent_component()
    vigencia = getattr(componente, "vigencias", {}).get(linha.index())
    return f"{linha.name} em {vigencia[0]}" if vigencia else linha.name


def verificar_modelo(modelo, diagnosticos, tolerancia):
    # Cada linha univariada fornece limites implícitos para as demais linhas.
    dominios = {}
    origens = {}
    for v in modelo.component_data_objects(pyo.Var, active=True):
        lo, hi = v.bounds
        dominios[id(v)] = [lo if lo is not None else -inf, hi if hi is not None else inf]
        if dominios[id(v)][0] > dominios[id(v)][1]:
            diagnosticos.registrar("ERRO", v.parent_component().name, f"{v.name}: limites invertidos")
    multiplas = []
    componentes = (pyo.Constraint, pyo.Objective)
    for item in modelo.component_data_objects(componentes, active=True):
        objetivo = item.ctype is pyo.Objective
        rep = generate_standard_repn(item.expr if objetivo else item.body)
        grupo = item.parent_component().name
        if not rep.is_linear():
            diagnosticos.registrar("ERRO", grupo, f"{_local(item)}: expressão não linear no PL")
            continue
        constante = rep.constant
        coefs = rep.linear_coefs
        lo, hi = (None, None) if objetivo else (item.lb, item.ub)
        if not all(isfinite(x) for x in (constante, *coefs, lo, hi) if x is not None):
            diagnosticos.registrar("ERRO", grupo, f"{_local(item)}: coeficiente, constante ou limite não finito")
            continue
        magnitudes = [abs(x) for x in coefs if x]
        if magnitudes and max(magnitudes) / min(magnitudes) >= 1e8:
            diagnosticos.registrar("AVISO", grupo, f"{_local(item)}: coeficientes absolutos de {min(magnitudes):.3g} a {max(magnitudes):.3g}")
        if objetivo:
            continue
        inferior = lo - constante if lo is not None else -inf
        superior = hi - constante if hi is not None else inf
        if inferior > superior:
            diagnosticos.registrar("ERRO", grupo, f"{_local(item)}: limite inferior supera o superior")
            continue
        if len(coefs) == 1 and coefs[0]:
            a = coefs[0]
            v = rep.linear_vars[0]
            novo_lo, novo_hi = sorted((inferior/a, superior/a))
            bounds = dominios[id(v)]
            for lado, novo, mais_restritivo in ((0, novo_lo, novo_lo > bounds[0]), (1, novo_hi, novo_hi < bounds[1])):
                if mais_restritivo:
                    bounds[lado] = novo
                    origens[id(v), lado] = item
        else:
            multiplas.append((item, rep, inferior, superior))

    for v in modelo.component_data_objects(pyo.Var, active=True):
        l, h = dominios[id(v)]
        if l > h + tolerancia:
            fontes = [origens.get((id(v), lado)) for lado in (0, 1)]
            nomes = [_local(f) if f is not None else "limite da variável" for f in fontes]
            indice = v.index()
            grupo = v.parent_component().name
            if isinstance(indice, tuple) and isinstance(indice[-1], datetime):
                grupo += "[" + ",".join(map(str, indice[:-1])) + "]"
            diagnosticos.registrar("ERRO", grupo,
                f"{v.name} exige mínimo {l:g} ({nomes[0]}) e máximo {h:g} ({nomes[1]})")

    for item, rep, inferior, superior in multiplas:
        minimo = maximo = 0.0
        for v, a in zip(rep.linear_vars, rep.linear_coefs):
            l, h = dominios[id(v)]
            if l > h:
                break  # A contradição já foi identificada na variável.
            if a:
                minimo += a * (l if a > 0 else h)
                maximo += a * (h if a > 0 else l)
        else:
            if minimo > superior + tolerancia or maximo < inferior - tolerancia:
                k = rep.constant
                diagnosticos.registrar("ERRO", item.parent_component().name,
                    f"{_local(item)}: expressão limitada a [{minimo+k:g}, {maximo+k:g}], "
                    f"exigido [{inferior+k:g}, {superior+k:g}]")


def validar(pasta):

    diagnosticos = Diagnosticos()
    etapa = "config.json"
    try:
        mensagem("ETAPA", f"Validando o deck em {pasta.resolve()}")
        config = json.loads((pasta / etapa).read_text(encoding="utf-8-sig"))
        estrategia_folgas(config)
        inicio, fim = (datetime.strptime(config[k], "%d/%m/%Y %H:%M") for k in ("PER_INI", "PER_FIM"))
        if fim < inicio:
            raise ValueError("PER_FIM anterior a PER_INI")
        tolerancia = float(config.get("TOL_VIABILIDADE_PRIMAL", 1e-7))
        if not isfinite(tolerancia) or tolerancia <= 0:
            raise ValueError("TOL_VIABILIDADE_PRIMAL deve ser finita e positiva")
        etapa = "Leitura dos cadastros e séries"
        sistema = carregar_sistema(pasta, dict(config, MODO_VALIDACAO=False), gravar_saidas=False)
        verificar_cadastros(sistema, diagnosticos)
        verificar_referencias(sistema, diagnosticos)
        if any(nivel == "ERRO" for nivel,_ in diagnosticos.contagens):
            return diagnosticos.concluir()
        sistema["gravar_cache_fpha"] = False
        etapa = "Montagem do modelo"
        mensagem("ETAPA", f"Conferindo declarações e limites de {inicio} a {fim}")
        modelo = build(sistema)
        etapa = "Análise das linhas do modelo"
        verificar_modelo(modelo, diagnosticos, tolerancia)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError,
            ArithmeticError, SyntaxError, yaml.YAMLError, BadZipFile) as erro:
        diagnosticos.registrar("ERRO", etapa, f"verificação interrompida: {erro}")
    return diagnosticos.concluir()
