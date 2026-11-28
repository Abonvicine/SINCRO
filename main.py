import json
import time
from datetime import timedelta
from pathlib import Path

import modos_execucao
from terminal import cabecalho, campo, mensagem


def main():
    inicio = time.perf_counter()
    pasta = Path(__file__).resolve().parent
    with (pasta / "config.json").open(encoding="utf-8") as arquivo:
        config = json.load(arquivo)

    saidas = Path("Saidas")
    if config.get("MODO_VALIDACAO", False):
        saidas = saidas / "validacao"
    cabecalho(config, saidas)
    try:
        modos_execucao.executar_estudo(pasta, config, saidas)
    finally:
        campo("Tempo total", timedelta(seconds=int(time.perf_counter() - inicio)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        mensagem("AVISO", "Execução interrompida pelo usuário.")
        raise SystemExit(130)
    except (OSError, ValueError, KeyError, RuntimeError) as erro:
        mensagem("ERRO", f"{type(erro).__name__}: {erro}")
        raise SystemExit(1)
