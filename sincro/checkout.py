"""Atendimento das restrições originais pelo despacho do último PL."""
import json
from collections import Counter, defaultdict
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

import pyomo.environ as pyo

from sincro.terminal import mensagem


def _classe(componente):

    nome = componente.local_name

    if getattr(componente, "classe_checkout", None):
        return componente.classe_checkout

    if nome == "volume_espera":
        return "Controle de cheias"

    if getattr(componente, "origem", None) == "hidr_res":
        return "Hidráulicas declaradas"

    if getattr(componente, "origem", None) == "elec_res":
        return "Elétricas declaradas"

    if nome in (
        "geracao_fpha",
        "limite_grupo_fpha",
        "limites_fpha"
    ):
        return "FPHA"

    if nome in (
        "hydro_bal",
        "vol_limits",
        "hydro_target",
        "q_limits",
        "limite_ger_eng",
        "b",
        "minimo_bomba"
    ):
        return "Hidráulicas físicas e operativas"

    if nome == "power_bal":
        return "Balanço elétrico"

    if nome in ("gt", "minimo_termico"):
        return "Térmicas"

    if nome == "ren":
        return "Renováveis"

    if nome in ("limite_volume_fcf", "future_cost"):
        return "FCF"

    if nome == "medicao_vert_turbina":
        return "Medição de penalidades"

    if nome in ("contrato", "rampas_contratos"):
        return "Contratos"

    if nome.startswith("sae_"):
        return "Armazenamento SAE"

    if componente.ctype is pyo.Var:
        return "Limites de variáveis"

    return nome
    
    if nome in ("hydro_bal", "vol_limits", "hydro_target", "q_limits", "limite_ger_eng",
                "limites_bomba", "minimo_bomba"):
        return "Hidráulicas físicas e operativas"
    if nome == "power_bal":
        return "Balanço elétrico"
    if nome in ("gt", "minimo_termico"):
        return "Térmicas"
    if nome in ("limite_volume_fcf", "future_cost"):
        return "FCF"
    if nome in ("medicao_vert_turbina"):
        return "Medição de penalidades"
    if nome in ("contrato", "rampas_contratos"):
        return "Contratos"
    if nome == "ren":
        return "Renováveis"
    if nome.startswith("sae_"):
        return "Armazenamento SAE"
    if componente.ctype is pyo.Var:
        return "Limites de variáveis"
    return nome


def declaracoes(modelo):
    # Preservar expressões, inclusive parâmetros atualizados entre PLs.
    return [(r, *r.to_bounded_expression()) for r in
            modelo.component_data_objects(pyo.Constraint, active=True)]


def avaliar(modelo, originais, tolerancia):

    if not isfinite(tolerancia) or tolerancia < 0:
        raise ValueError("TOL_RELAXACAO inválida para o checkout")

    total = Counter()
    ocorrencias = defaultdict(list)

    def conferir(item, inferior, corpo, superior):

        c = item.parent_component()
        classe = _classe(c)
        total[classe] += 1

        numeros = []

        for expr in (inferior, corpo, superior):
            v = pyo.value(expr, exception=False)
            numeros.append(
                v if v is not None and isfinite(v) else None
            )

        lo, realizado, hi = numeros

        if (
            realizado is None
            or (inferior is not None and lo is None)
            or (superior is not None and hi is None)
        ):
            dados = {"lado": "indeterminado"}

        elif lo is not None and lo - realizado > tolerancia:
            dados = dict(
                lado="LINF",
                limite=lo,
                realizado=realizado,
                desvio=lo - realizado
            )

        elif hi is not None and realizado - hi > tolerancia:
            dados = dict(
                lado="LSUP",
                limite=hi,
                realizado=realizado,
                desvio=realizado - hi
            )

        else:
            return

        dados["restricao"] = item.name
        vigencia = getattr(c, "vigencias", {}).get(item.index())

        if vigencia:
            dados["vigencia"] = [str(t) for t in vigencia]

        ocorrencias[classe].append(dados)

    # Verificação das restrições originais.

    for r, lo, corpo, hi in originais:
        conferir(r, lo, corpo, hi)

    # Verificação dos limites das variáveis.

    for v in modelo.component_data_objects(pyo.Var, active=True):

        if v.parent_component().local_name == "folgas":
            continue

        lo, hi = v.bounds

        if lo is not None or hi is not None:
            conferir(v, lo, v, hi)

    return dict(
        tolerancia=tolerancia,
        total=dict(total),
        ocorrencias=dict(ocorrencias)
    )


def mostrar(resultado):
    print(f"Checkout do despacho final | tolerância absoluta {resultado['tolerancia']:g}")
    status = 0
    for classe, total in sorted(resultado["total"].items()):
        falhas = resultado["ocorrencias"].get(classe, [])
        ausentes = sum(f["lado"] == "indeterminado" for f in falhas)
        print(f"{classe}: {total-len(falhas)} atendidas, {len(falhas)-ausentes} violadas, "
              f"{ausentes} indeterminadas de {total}")
        for f in falhas:
            rotulo = f["restricao"]
            if "vigencia" in f:
                hora, inicio, fim = f["vigencia"]
                rotulo += f" | hora {hora} | vigência {inicio} a {fim}"
            if f["lado"] == "indeterminado":
                mensagem("ERRO", f"{rotulo} | valor indisponível")
                status = 1
            else:
                mensagem("AVISO", f"{rotulo} | {f['lado']} {f['limite']:.12g} | "
                         f"realizado {f['realizado']:.12g} | desvio {f['desvio']:.9g}")
                if status == 0:
                    status = 2
    return status


def checkout(pasta):
    from sincro.dados.read_data import carregar_sistema
    from sincro.execucao.modos_execucao import _resolver

    config = json.loads((pasta/"config.json").read_text("utf-8-sig"))
    saidas = pasta/"saidas"
    if config.get("MODO_VALIDACAO"):
        saidas /= "validacao"
    log = saidas/"inviab.log"
    if log.exists():
        resultado = resumo = inicio = None
        with log.open(encoding="utf8") as arquivo:
            for linha in arquivo:
                evento = json.loads(linha)
                tipo = evento["evento"]
                if tipo == "inicio":
                    inicio, resultado, resumo = evento.get("inicio"), None, None
                elif tipo == "checkout_final":
                    resultado = evento
                elif tipo == "resumo":
                    resumo = evento
                elif tipo == "erro":
                    raise ValueError(f"Execução registrada terminou com erro: {evento.get('mensagem')}")
        if resumo is None or resumo.get("termino") != "optimal":
            raise ValueError(f"Execução sem despacho final ótimo em {log}")
        if resultado is not None:
            data = f" (início {inicio})" if inicio else ""
            mensagem("ETAPA", f"Despacho registrado em {log}{data}")
            return mostrar(resultado)
    mensagem("ETAPA", "Sem checkout final gravado. Calculando um novo despacho do deck em pasta temporária.")
    with TemporaryDirectory() as tmp:
        destino = Path(tmp)
        sistema = carregar_sistema(pasta, config, saidas=destino, gravar_saidas=False)
        sistema["gravar_cache_fpha"] = False
        with (destino/"highs.log").open("w", encoding="utf8") as highs, (destino/"inviab.log").open("w", encoding="utf8") as eventos:
            resultado = _resolver(sistema, destino, highs, eventos, apenas_checkout=True)
        return mostrar(resultado)
