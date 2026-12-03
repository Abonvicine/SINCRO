import argparse
import sys
from pathlib import Path

from sincro.conversores.cortes import configurar_argumentos, executar
from sincro.terminal import mensagem


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="sincro", description="Executa estudos e consulta resultados do SINCRO."
    )
    comandos = parser.add_subparsers(dest="comando", required=True, metavar="{-run,-converter,-view,-template}")
    comandos.add_parser("template", prog="sincro -template", help="Gera deck_modelo.zip no diretório atual")
    run = comandos.add_parser("run", prog="sincro -run", help="Executa um deck SINCRO")
    run.add_argument("deck", type=Path, help="Pasta com config.json, entradas e sistema")

    converter = comandos.add_parser("converter", prog="sincro -converter", help="Converte dados do DESSEM")
    tipos = converter.add_subparsers(required=True, dest="tipo")
    cortes = tipos.add_parser("cortes", help="Converte os cortes da FCF em YAML")
    configurar_argumentos(cortes)

    view = comandos.add_parser("view", prog="sincro -view", help="Abre o painel de resultados")
    view.add_argument("saidas", type=Path, help="Pasta de resultados do estudo")
    view.add_argument("--porta", type=int, default=0)
    view.add_argument("--sem-navegador", action="store_true")

    argumentos = list(sys.argv[1:] if argv is None else argv)
    if argumentos and argumentos[0] in ("-run", "-converter", "-view", "-template"):
        argumentos[0] = argumentos[0][1:]
    args = parser.parse_args(argumentos)
    try:
        if args.comando == "template":
            from sincro.template import criar_template

            destino = criar_template()
            mensagem("OK", f"Deck modelo criado em {destino}")
            return 0
        if args.comando == "converter":
            return executar(args, cortes)
        if args.comando == "run":
            from sincro.execucao.estudo import main as executar_deck

            executar_deck(args.deck)
        else:
            from sincro.painel import abrir_painel

            abrir_painel(args.saidas, args.porta, args.sem_navegador)
    except KeyboardInterrupt:
        mensagem("AVISO", "Execução interrompida pelo usuário.")
        return 130
    except (OSError, ValueError, KeyError, RuntimeError) as erro:
        mensagem("ERRO", str(erro))
        return 1
    return 0
