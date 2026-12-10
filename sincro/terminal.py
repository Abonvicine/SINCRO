"""Apresentação do SINCRO no terminal, com suporte ao Prompt de Comando."""

import os
import sys
from textwrap import wrap


def _aceita_cor(saida):
    if not saida.isatty() or "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return False
    if os.name != "nt":
        return True
    import ctypes
    import msvcrt
    from ctypes import wintypes

    try:
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(saida.fileno()))
    except (OSError, ValueError):
        return False
    modo = wintypes.DWORD()
    kernel = ctypes.windll.kernel32
    return bool(kernel.GetConsoleMode(handle, ctypes.byref(modo))
                and kernel.SetConsoleMode(handle, modo.value | 0x0004))


def destaque(texto, cor, saida):
    return f"\033[{cor}m{texto}\033[0m" if _aceita_cor(saida) else texto


def mensagem(rotulo, texto):
    cores = {"ETAPA": "96", "AVISO": "93", "OK": "92", "ERRO": "91"}
    saida = sys.stderr if rotulo == "ERRO" else sys.stdout
    print(destaque(f"[{rotulo}]", cores[rotulo], saida), texto, file=saida, flush=True)


def campo(nome, valor):
    print(f"  {nome:<24} {valor}", flush=True)


def cabecalho(config, saidas):
    print(destaque("≡SINCRO≡ - Simulador Individualizado e Cronológico da Operação",
                   "1;96", sys.stdout))
    campo("Versão", "Pré-Produção")
    campo("Estudo", config["NOME_ESTUDO"])
    campo("Modo", "Validação" if config.get("MODO_VALIDACAO") else "Despacho completo")
    campo("Sequência de execução", config.get("SEQUENCIA_EXECUCAO", "SEQUENCIAL"))
    campo("Período configurado", f"{config['PER_INI']} a {config['PER_FIM']}")
    campo("Solver", f"{config['SOLVER']}  |  PL: {config.get('METODO_LP', 'hipo')}  |  Threads: {config['NUMERO_THREADS']}")
    campo("Gap de convergência", config["GAP_CONVERGENCIA"])
    crossover = config.get("HABILITA_CROSSOVER", True)

    if isinstance(crossover, list):
        texto = " | ".join(
            f"PL {i}: {'ON' if ativo else 'OFF'}"
            for i, ativo in enumerate(crossover, start=1)
        )
    else:
        texto = "ON" if crossover else "OFF"

    campo("Crossover", texto)
    campo("Precisão numérica", config["PRECISAO_NUMERICA"])
    campo("Viabilidade primal", config["TOL_VIABILIDADE_PRIMAL"])
    campo("Viabilidade dual", config["TOL_VIABILIDADE_DUAL"])
    campo("Tolerância de relaxação", config["TOL_RELAXACAO"])
    campo("Saídas", saidas.resolve())
    for ativo, titulo in ((True, "Habilitado"), (False, "Desabilitado")):
        itens = [
            k.removeprefix("HABILITA_")
            for k, v in config.items()
            if k.startswith("HABILITA_")
            and k != "HABILITA_CROSSOVER"
            and v is ativo
        ]
        for i, linha in enumerate(wrap(", ".join(itens), width=64)):
            campo(titulo if i == 0 else "", linha)
    campo("Produção hidráulica", config["PROD_HIDR"])
    if config.get("SALVAR_MODELO_TXT"):
        campo("Modelo em texto", "model.txt")
    print(flush=True)
