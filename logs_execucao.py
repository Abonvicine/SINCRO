"""Diagnóstico de uma execução do despacho, em texto e JSON Lines."""

from contextlib import contextmanager
from datetime import datetime
import json
import logging

from pyomo.environ import value

TOLERANCIA = 1e-4


def registrar(arquivo, evento, **campos):
    print(json.dumps({"evento": evento, **campos}, ensure_ascii=False, allow_nan=False),
          file=arquivo, flush=True)


@contextmanager
def abrir_logs(saidas, config):
    """Substitui ambos os logs antes da leitura do caso e fecha os arquivos ao terminar."""
    saidas.mkdir(parents=True, exist_ok=True)
    with (saidas / "highs.log").open("a", encoding="utf-8", buffering=1) as highs, (
        saidas / "inviab.log"
    ).open("w", encoding="utf-8") as inviabilidades:
        highs.truncate(0)
        inicio = datetime.now().astimezone().isoformat(timespec="seconds")
        modo = "validacao" if config.get("MODO_VALIDACAO") else "completo"
        print(f"Estudo: {config['NOME_ESTUDO']} | Modo: {modo} | Início: {inicio}", file=highs)
        registrar(inviabilidades, "inicio", versao=1, estudo=config["NOME_ESTUDO"],
                  modo=modo, inicio=inicio, tolerancia=TOLERANCIA)
        try:
            yield highs, inviabilidades
        except Exception as erro:
            print(f"Erro: {type(erro).__name__}: {erro}", file=highs)
            registrar(inviabilidades, "erro", tipo=type(erro).__name__, mensagem=str(erro))
            raise


def configurar_log_solver(solver, arquivo):
    # O adaptador Appsi encaminha a saída nativa do HiGHS ao logger do Pyomo.
    if hasattr(getattr(solver, "config", None), "solver_output_logger"):
        logger = logging.Logger("despacho.highs", level=logging.INFO)
        logger.addHandler(logging.StreamHandler(arquivo))
        solver.config.solver_output_logger = logger
    else:
        solver.options["log_file"] = arquivo.name


def registrar_violacoes(arquivo, model, sistema):
    """Recupera o valor da expressão antes das folgas e compara com os limites da vigência."""
    total = 0
    for familia, prefixo, cadastro in (
        ("hidraulica", "RH", "hidr_res"), ("eletrica", "RE", "elec_res")
    ):
        for codigo, vigencias in sistema.get(f"{cadastro}_limites", {}).items():
            componente = model.component(f"{prefixo}_{codigo}")
            if componente is None:
                continue
            # A ConstraintList segue a ordem das vigências e, em cada uma, das horas.
            restricoes = iter(componente.values())
            for inicio, fim, inferior, superior in vigencias:
                for hora in model.T:
                    if not inicio <= hora <= fim:
                        continue
                    restricao = next(restricoes)
                    chave = (prefixo, codigo, hora, inicio, fim)
                    if chave not in model.slack_index:
                        continue
                    folga = value(model.slack_pos[chave]) - value(model.slack_neg[chave])
                    if abs(folga) <= TOLERANCIA:
                        continue
                    realizado = value(restricao.body) - folga
                    if inferior is not None and inferior - realizado > TOLERANCIA:
                        lado, limite, desvio = "LINF", inferior, inferior - realizado
                    elif superior is not None and realizado - superior > TOLERANCIA:
                        lado, limite, desvio = "LSUP", superior, realizado - superior
                    else:
                        continue
                    registrar(arquivo, "violacao", familia=familia, COD=codigo,
                              hora=hora.isoformat(), DATA_I=inicio.isoformat(),
                              DATA_F=fim.isoformat(), lado=lado, limite=limite,
                              valor_modelado=round(realizado, 9), magnitude=round(desvio, 9))
                    total += 1
    for componente, familia, sentido, unidade in (
        ("agua_adicionada", "balanco_hidrico", "adicao", "m3/s"),
        ("agua_retirada", "balanco_hidrico", "retirada", "m3/s"),
        ("folga_evaporacao", "evaporacao", "reducao_da_magnitude", "m3/s"),
        ("energia_adicionada", "balanco_eletrico", "adicao", "MW"),
        ("energia_retirada", "balanco_eletrico", "retirada", "MW"),
        ("meta_nao_atendida", "meta_volume", "abaixo", "hm3"),
    ):
        for chave, var in getattr(model, componente, {}).items():
            magnitude = value(var)
            if magnitude > TOLERANCIA:
                entidade, hora = chave if isinstance(chave, tuple) else (chave, model.T.last())
                registrar(arquivo, "violacao", familia=familia, COD=entidade,
                          hora=hora.isoformat(), sentido=sentido, unidade=unidade, magnitude=round(magnitude, 9))
                total += 1
    return total
