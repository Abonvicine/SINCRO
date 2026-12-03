import json
import time
from datetime import timedelta
from pathlib import Path

from sincro import DECK_PADRAO
from sincro.execucao import modos_execucao
from sincro.terminal import cabecalho, campo


def main(pasta=DECK_PADRAO):
    inicio = time.perf_counter()
    pasta = Path(pasta).expanduser().resolve()
    with (pasta / "config.json").open(encoding="utf-8") as arquivo:
        config = json.load(arquivo)

    saidas = pasta / "saidas"
    if config.get("MODO_VALIDACAO", False):
        saidas = saidas / "validacao"
    cabecalho(config, saidas)
    try:
        modos_execucao.executar_estudo(pasta, config, saidas)
    finally:
        campo("Tempo total", timedelta(seconds=int(time.perf_counter() - inicio)))
