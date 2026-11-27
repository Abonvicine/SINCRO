import json
import time
from datetime import timedelta
from pathlib import Path

import modos_execucao
import read_data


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

    Path("Saidas").mkdir(exist_ok=True)
    sistema = read_data.carregar_sistema(pasta, config)
    modos_execucao.executar_despacho(sistema)
    print(f"Tempo de execução {timedelta(seconds=int(time.perf_counter() - inicio))}")


if __name__ == "__main__":
    main()
