import json
import time
from datetime import timedelta
from pathlib import Path

import modos_execucao


def main():
    inicio = time.perf_counter()
    pasta = Path(__file__).resolve().parent
    print("☰SINCRO☰ - Simulador Individualizado Cronologico da Operação ")
    print("versao 0.30.0 - Windows")
    with (pasta / "config.json").open(encoding="utf-8") as arquivo:
        config = json.load(arquivo)
    print("\n Configurações")
    for parametro, valor in config.items():
        print(f" -> {parametro.ljust(20)}:{valor}")

    saidas = Path("Saidas")
    if config.get("MODO_VALIDACAO", False):
        saidas = saidas / "validacao"
    modos_execucao.executar_estudo(pasta, config, saidas)
    print(f"Tempo de execução {timedelta(seconds=int(time.perf_counter() - inicio))}")


if __name__ == "__main__":
    main()
