from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from sincro import DECK_PADRAO


def criar_template():
    arquivos = [DECK_PADRAO / "config.json"]
    for pasta in (DECK_PADRAO / "entradas", DECK_PADRAO / "sistema"):
        if not pasta.is_dir():
            raise FileNotFoundError(f"Pasta do deck modelo ausente: {pasta}")
        arquivos.extend(sorted(p for p in pasta.rglob("*") if p.is_file()))

    destino = Path.cwd() / "deck_modelo.zip"
    with destino.open("xb") as arquivo:
        try:
            with ZipFile(arquivo, "w", compression=ZIP_DEFLATED) as modelo:
                for origem in arquivos:
                    modelo.write(origem, origem.relative_to(DECK_PADRAO.parent))
        except BaseException:
            arquivo.close()
            destino.unlink()
            raise
    return destino
