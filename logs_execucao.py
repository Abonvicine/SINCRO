"""Diagnóstico de uma execução do despacho, em texto e JSON Lines."""

from contextlib import contextmanager
from datetime import datetime
import json
import logging
from shutil import copy2
from traceback import print_exc

from pyomo.common.log import LogStream

from core.diagnostico import FISICAS


def registrar(arquivo, evento, **campos):
    print(json.dumps({"evento": evento, **campos}, ensure_ascii=False, allow_nan=False),
          file=arquivo, flush=True)


@contextmanager
def abrir_logs(saidas, config):
    """Preserva os logs da execução anterior antes de iniciar os do caso atual."""
    saidas.mkdir(parents=True, exist_ok=True)
    for nome in ("highs.log", "inviab.log"):
        atual = saidas / nome
        if atual.is_file():
            copy2(atual, atual.with_suffix(".anterior.log"))
    with (saidas / "highs.log").open("a", encoding="utf-8", buffering=1) as highs, (
        saidas / "inviab.log"
    ).open("w", encoding="utf-8") as inviabilidades:
        highs.truncate(0)
        inicio = datetime.now().astimezone().isoformat(timespec="seconds")
        modo = "validacao" if config.get("MODO_VALIDACAO") else "completo"
        print(f"Estudo: {config['NOME_ESTUDO']} | Modo: {modo} | Início: {inicio}", file=highs)
        registrar(inviabilidades, "inicio", versao=3, estudo=config["NOME_ESTUDO"],
                  modo=modo, inicio=inicio, sequencia=config.get("SEQUENCIA_EXECUCAO", "SEQUENCIAL"))
        try:
            yield highs, inviabilidades
        except Exception as erro:
            print_exc(file=highs)
            print(f"Erro: {type(erro).__name__}: {erro}", file=highs)
            registrar(inviabilidades, "erro", tipo=type(erro).__name__, mensagem=str(erro))
            raise


def configurar_log_solver(solver, arquivo):
    logger = logging.Logger("despacho.highs", level=logging.INFO)
    logger.addHandler(logging.StreamHandler(arquivo))
    config = getattr(solver, "config", None)
    if hasattr(config, "solver_output_logger"):
        config.solver_output_logger = logger
    elif hasattr(config, "tee"):
        config.tee = LogStream(logging.INFO, logger)
    else:
        solver.options["log_file"] = arquivo.name


def registrar_ajuste(inviabilidades, etapa, r, desvio, custo, limite, limite_ajustado=None):
    componente = r.parent_component()
    campos = {}
    if hasattr(componente, "vigencias"):
        hora, inicio, fim = componente.vigencias[r.index()]
        campos = dict(COD=componente.codigo, hora=hora.isoformat(),
                      DATA_I=inicio.isoformat(), DATA_F=fim.isoformat())
    elif isinstance(r.index(), tuple) and isinstance(r.index()[-1], datetime):
        campos = dict(COD=r.index()[0], hora=r.index()[-1].isoformat())
    if limite_ajustado is None:
        limite_ajustado = limite + desvio
        ajuste = desvio
    else:
        ajuste = limite_ajustado - limite
    registrar(inviabilidades, "violacao", numero=etapa, restricao=r.name,
              familia="fisica" if componente.local_name in FISICAS else "operativa",
              lado="LSUP" if desvio > 0 else "LINF", ajuste=ajuste,
              limite_anterior=limite, limite_ajustado=limite_ajustado,
              magnitude=abs(desvio), custo_rs=abs(desvio) * custo, **campos)
