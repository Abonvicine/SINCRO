"""Executa o deck padrão pelo atalho do Windows ou por python main.py."""

from sincro import DECK_PADRAO
from sincro.cli import main


if __name__ == "__main__":
    raise SystemExit(main(["-run", str(DECK_PADRAO)]))
