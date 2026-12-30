import argparse
import sys
from pathlib import Path

from sincro.conversores.cortes import configurar_argumentos, executar
from sincro.terminal import mensagem


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="sincro", description="Executa estudos e consulta resultados do SINCRO."
    )
    comandos = parser.add_subparsers(dest="comando", required=True, metavar="{-run,-validar,-checkout,-deck,-converter,-view,-template}")
    comandos.add_parser("template", prog="sincro -template", help="Gera deck_modelo.zip no diretório atual")
    run = comandos.add_parser("run", prog="sincro -run", help="Executa um deck SINCRO")
    run.add_argument("deck", type=Path, help="Pasta com config.json, entradas e sistema")

    validar = comandos.add_parser("validar", prog="sincro -validar", help="Verifica a consistência do deck")
    validar.add_argument("deck", type=Path, help="Pasta com config.json, entradas e sistema")

    checkout = comandos.add_parser("checkout", prog="sincro -checkout", help="Confere restrições no despacho final por classe")
    checkout.add_argument("deck", type=Path, help="Pasta com config.json, entradas e sistema")

    deck = comandos.add_parser("deck", prog="sincro -deck", help="Visualiza e edita as entradas do deck")
    deck.add_argument("caminho", type=Path, help="Pasta com config.json, entradas e sistema")
    deck.add_argument("--porta", type=int, default=0)
    deck.add_argument("--sem-navegador", action="store_true")

    converter = comandos.add_parser("converter", prog="sincro -converter", help="Converte dados do DESSEM ou DECOMP")
    tipos = converter.add_subparsers(required=True, dest="tipo")
    dessem = tipos.add_parser("dessem", help="Converte um deck DESSEM descompactado")
    dessem.add_argument("deck", type=Path)
    dessem.add_argument("-o","--saida",type=Path,required=True,help="Pasta nova para o caso SINCRO")
    dessem.add_argument("--discretizacao",type=Path,help="Grade horária (padrão: registros TM)")
    dessem.add_argument("--mapa-barras", type=Path, help="YAML associando cada barra de contrato ao submercado")
    hibrido = tipos.add_parser("hibrido", help="Combina os decks conforme mapa_conversor.yaml")
    hibrido.add_argument("projeto", type=Path, help="Pasta do mapa, decks e discretização")
    cortes = tipos.add_parser("cortes", help="Converte os cortes da FCF em YAML")
    configurar_argumentos(cortes)
    decomp = tipos.add_parser("decomp", help="Converte um deck DECOMP em caso horário SINCRO")
    decomp.add_argument("deck", type=Path)
    decomp.add_argument("--discretizacao", type=Path, required=True, metavar="discretizacao.xlsx")
    decomp.add_argument("-o", "--saida", type=Path, required=True, help="Pasta de destino nova")

    for conversor in (decomp, dessem, hibrido):
        conversor.add_argument("--limite-horas-regularizacao", type=float, metavar="HORAS",
                               help="Limite em horas para baixa regularização (0 desativa o critério por horas)")
        conversor.add_argument("--estrategia-folgas", type=str.upper, choices=("ADAPTATIVA", "COMPLETA"),
                               help="Estratégia de folgas do caso gerado")

    view = comandos.add_parser("view", prog="sincro -view", help="Abre o painel de resultados")
    view.add_argument("saidas", type=Path, help="Pasta de resultados do estudo")
    view.add_argument("--porta", type=int, default=0)
    view.add_argument("--sem-navegador", action="store_true")

    argumentos = list(sys.argv[1:] if argv is None else argv)
    if argumentos and argumentos[0] in ("-run", "-validar", "-checkout", "-deck", "-converter", "-view", "-template"):
        argumentos[0] = argumentos[0][1:]
    args = parser.parse_args(argumentos)
    try:
        if args.comando == "deck":
            from sincro.editor import abrir_editor
            abrir_editor(args.caminho, args.porta, args.sem_navegador)
            return 0
        if args.comando == "validar":
            from sincro.validacao import validar
            return validar(args.deck)
        if args.comando == "checkout":
            from sincro.checkout import checkout as conferir_despacho
            return conferir_despacho(args.deck)
        if args.comando == "template":
            from sincro.template import criar_template

            destino = criar_template()
            mensagem("OK", f"Deck modelo criado em {destino}")
            return 0
        if args.comando == "converter":
            if args.tipo != "cortes":
                opcoes = dict(limite_horas_regularizacao=args.limite_horas_regularizacao,
                              estrategia_folgas=args.estrategia_folgas)
            if args.tipo == "dessem":
                from sincro.conversores.dessem import converter as converter_dessem
                destino = converter_dessem(args.deck,args.saida,args.discretizacao,args.mapa_barras, **opcoes)
                mensagem("OK", f"Caso SINCRO criado em {destino}")
                return 0
            if args.tipo == "hibrido":
                from sincro.conversores.hibrido import converter as converter_hibrido
                destino = converter_hibrido(args.projeto, **opcoes)
                mensagem("OK", f"Caso SINCRO criado em {destino}")
                return 0
            if args.tipo == "decomp":
                from sincro.conversores.decomp import converter as converter_decomp
                destino = converter_decomp(args.deck, args.discretizacao, args.saida, **opcoes)
                mensagem("OK", f"Caso SINCRO criado em {destino}")
                return 0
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
