#!/usr/bin/env python3
"""Extrai cortes de armazenamento DECOMP/DESSEM para o YAML v1 do SINCRO.

Layout binário (little-endian) conferido no deck CCEE janeiro/2026 RV0;
referência: idecomp/decomp/modelos/{mapcut,cortdeco}.py, projeto idecomp.
Não implementa a FCF completa do DESSEM: não incorpora QDEF passada, GNL,
abatimentos, descontos ou transformação de unidades/referência de volume.
Preserva os valores binários de RHS e pi_varm (double).

Requer Python >= 3.10 e PyYAML (pip install pyyaml).
Exemplo: sincro -converter cortes deck.zip --semana 1 -o cortes_decomp.yaml
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path, PurePosixPath

import yaml


TAM_MAPCUT = 48020


@dataclass(frozen=True)
class Mapa:
    inicio: date
    iteracoes: int
    total_cortes: int
    tamanho_corte: int
    uhes: tuple[int, ...]
    ultimos: tuple[int, ...]
    primeiros_nos: tuple[int, ...]
    semanas: int
    num_tviag: int
    lag_tviag: int


def ler_mapa(dados: bytes) -> Mapa:
    """Le cabeçalho, códigos e índices de nós do MAPCUT suportado."""
    if len(dados) < 20 * TAM_MAPCUT or len(dados) % TAM_MAPCUT:
        raise ValueError("MAPCUT incompatível: esperados registros de 48020 bytes.")
    nit, nc, ns, nu, nn = struct.unpack_from("<5i", dados)
    if not (nit > 0 and nc > 0 and ns > 0 and 0 < nu <= TAM_MAPCUT // 4
            and 0 < nn <= (TAM_MAPCUT - 20) // 4):
        raise ValueError("Cabeçalho MAPCUT inválido ou layout não suportado.")
    ultimos = struct.unpack_from(f"<{nn}i", dados, 20)
    tam, dia, mes, ano = struct.unpack_from("<4i", dados, TAM_MAPCUT)
    uhes = struct.unpack_from(f"<{nu}i", dados, 2 * TAM_MAPCUT)
    _, ne, nw, ntv, lag = struct.unpack_from("<5i", dados, 19 * TAM_MAPCUT)
    if not (0 < nw <= ne <= nn and 5 + 2 * ne + ntv * ne <= TAM_MAPCUT // 4
            and ntv >= 0 and lag >= 0 and tam >= 4 + 8 * (1 + nu)):
        raise ValueError("Dimensões dos estágios/cortes inválidas.")
    primeiros = struct.unpack_from(f"<{ne}i", dados, 19 * TAM_MAPCUT + 20)
    if primeiros[0] != 1 or tuple(sorted(set(primeiros))) != primeiros or primeiros[-1] > nn:
        raise ValueError("Índices dos primeiros nós inválidos.")
    if any(u <= 0 for u in uhes) or len(set(uhes)) != nu:
        raise ValueError("Códigos de UHE inválidos ou repetidos no MAPCUT.")
    return Mapa(date(ano, mes, dia), nit, nc, tam, uhes, ultimos, primeiros, nw, ntv, lag)


def nos_do_estagio(mapa: Mapa, estagio: int) -> range:
    if not 1 <= estagio <= len(mapa.primeiros_nos):
        raise ValueError("Estágio fora do intervalo do MAPCUT.")
    inicio = mapa.primeiros_nos[estagio - 1]
    fim = (mapa.primeiros_nos[estagio] if estagio < len(mapa.primeiros_nos)
           else len(mapa.ultimos) + 1)
    return range(inicio, fim)


def ler_cortes(mapa: Mapa, dados: bytes, semana: int, no: int | None = None):
    """Percorre ponteiros reais (índices de registros, base 1), sem misturar nós."""
    if not 1 <= semana <= mapa.semanas:
        raise ValueError(f"Semana fora do intervalo 1..{mapa.semanas}.")
    nos = nos_do_estagio(mapa, semana)
    if no is None:
        if len(nos) != 1:
            raise ValueError(f"Estágio {semana} tem vários nós; informe --no explicitamente.")
        no = nos.start
    if no not in nos:
        raise ValueError(f"Nó {no} não pertence ao estágio {semana}.")
    if len(dados) % mapa.tamanho_corte:
        raise ValueError("CORTDECO: tamanho não é múltiplo do registro informado pelo MAPCUT.")
    nreg = len(dados) // mapa.tamanho_corte
    ultimo = mapa.ultimos[no - 1]
    if not 1 <= ultimo <= nreg:
        raise ValueError(f"Nó {no} sem cortes ou ponteiro inválido: {ultimo}.")

    # Alguns arquivos CEPEL contêm um corte adicional no penúltimo estágio.
    # Só o anexamos quando o layout do deck testado é reconhecido: um único
    # registro extra, único nó no penúltimo estágio e ponteiro para o último
    # corte declarado daquele nó. Não inferimos o dono em layouts diferentes.
    penultimo = len(mapa.primeiros_nos) - 1
    if semana == penultimo and nreg > mapa.total_cortes:
        if nreg != mapa.total_cortes + 1 or len(nos) != 1:
            raise ValueError("Registro adicional no penúltimo estágio: layout não validado.")
        anterior = struct.unpack_from("<i", dados, (nreg - 1) * mapa.tamanho_corte)[0]
        if anterior != ultimo:
            raise ValueError("Não foi possível confirmar o vínculo do corte adicional.")
        ultimo = nreg

    registros = []
    visitados = set()
    while ultimo:
        if not 1 <= ultimo <= nreg or ultimo in visitados:
            raise ValueError(f"Encadeamento inválido/cíclico em CORTDECO: {ultimo}.")
        visitados.add(ultimo)
        offset = (ultimo - 1) * mapa.tamanho_corte
        anterior = struct.unpack_from("<i", dados, offset)[0]
        valores = struct.unpack_from(f"<{1 + len(mapa.uhes)}d", dados, offset + 4)
        if not all(math.isfinite(v) for v in valores):
            raise ValueError(f"Coeficiente não finito no registro {ultimo}.")
        registros.append((ultimo, valores[0], list(valores[1:])))
        ultimo = anterior
    registros.reverse()  # ordem cronológica dos cortes no nó
    return no, registros


def converter(mapcut: bytes, cortdeco: bytes, semana: int = 1, no: int | None = None):
    """Retorna documento v1, metadados do mapa, nó e IDs binários dos cortes."""
    mapa = ler_mapa(mapcut)
    no, registros = ler_cortes(mapa, cortdeco, semana, no)
    documento = {
        "version": 1,
        "uhe": list(mapa.uhes),
        "cuts": {f"C{i:03d}D{no:03d}": {"rhs": rhs, "coef": coef}
                 for i, (_, rhs, coef) in enumerate(registros, 1)},
    }
    return documento, mapa, no, [r[0] for r in registros]


def selecionar(nomes, prefixo: str) -> str:
    candidatos = [n for n in nomes if PurePosixPath(n).name.lower().startswith(prefixo)]
    if len(candidatos) != 1:
        raise ValueError(f"Esperado um arquivo {prefixo} no deck; encontrados: {candidatos}.")
    return candidatos[0]


def ler_deck(caminho: Path) -> tuple[bytes, bytes]:
    """Localiza os binários em ZIP ou pasta, sem extrair arquivos ao disco."""
    if caminho.is_dir():
        arquivos = [p for p in caminho.rglob("*") if p.is_file()]
        nomes = [p.relative_to(caminho).as_posix() for p in arquivos]
        return ((caminho / selecionar(nomes, "mapcut")).read_bytes(),
                (caminho / selecionar(nomes, "cortdeco")).read_bytes())
    if zipfile.is_zipfile(caminho):
        with zipfile.ZipFile(caminho) as z:
            nomes = [i.filename for i in z.infolist() if not i.is_dir()]
            return z.read(selecionar(nomes, "mapcut")), z.read(selecionar(nomes, "cortdeco"))
    raise ValueError("Informe uma pasta ou um deck ZIP válido.")

def exportar_todas_semanas(mapcut, cortdeco, destino,
                          sobrescrever=False):

    mapa = ler_mapa(mapcut)
    destino = Path(destino)

    destino.mkdir(parents=True, exist_ok=True)

    total = 0

    for semana in range(1, mapa.semanas + 1):

        for no in nos_do_estagio(mapa, semana):

            if mapa.ultimos[no - 1] == 0:
                print(
                    f"[AVISO] Semana {semana}, "
                    f"nó {no}: sem cortes."
                )
                continue

            doc, _, _, ids = converter(
                mapcut,
                cortdeco,
                semana=semana,
                no=no
            )

            arquivo = destino / (
                f"cortes_sem{semana:02d}_no{no:03d}.yaml"
            )

            conteudo = yaml.safe_dump(
                doc,
                sort_keys=False,
                allow_unicode=True
            )

            if yaml.safe_load(conteudo) != doc:
                raise ValueError(
                    f"Falha na validação de {arquivo.name}"
                )

            modo = "w" if sobrescrever else "x"

            with arquivo.open(modo, encoding="utf-8") as f:

                f.write(
                    f"# MAPCUT início "
                    f"{mapa.inicio.isoformat()}, "
                    f"estágio {semana}, nó {no}.\n"
                )

                f.write(conteudo)

            print(
                f"[OK] Semana {semana:02d} | "
                f"Nó {no:03d} | "
                f"Cortes: {len(ids):5d} | "
                f"{arquivo.name}"
            )

            total += 1

    if total == 0:
        raise ValueError("Nenhum corte disponível.")

    print(f"[OK] {total} arquivos de FCF gerados.")

    return total

def configurar_argumentos(parser):
    parser.add_argument("deck", nargs="?", type=Path, help="Deck ZIP ou pasta")
    parser.add_argument("--mapcut", type=Path, help="Arquivo MAPCUT avulso")
    parser.add_argument("--cortdeco", "--cortedeco", type=Path, help="Arquivo CORTDECO avulso")

    periodo = parser.add_mutually_exclusive_group()

    periodo.add_argument(
        "--semana",
        type=int,
        default=1,
        help="Estágio semanal (padrão: 1)"
    )

    periodo.add_argument(
        "--todas",
        action="store_true",
        help="Exporta os cortes de todas as semanas e nós"
    )
    
    parser.add_argument("--no", type=int, help="Nó do estágio, se houver mais de um")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Arquivo YAML ou diretório para exportação em lote")
    parser.add_argument("--sobrescrever", action="store_true", help="Permite substituir YAML existente")


def executar(args, parser):
    try:
        if args.deck is not None and args.mapcut is None and args.cortdeco is None:
            mb, cb = ler_deck(args.deck)
        elif args.deck is None and args.mapcut is not None and args.cortdeco is not None:
            mb, cb = args.mapcut.read_bytes(), args.cortdeco.read_bytes()
        else:
            parser.error("Informe o deck OU os dois arquivos --mapcut e --cortdeco.")

        if args.todas:

            if args.no is not None:
                raise ValueError(
                    "--no não pode ser utilizado com --todas"
                )

            exportar_todas_semanas(
                mb,
                cb,
                destino=args.output or Path("cortes"),
                sobrescrever=args.sobrescrever
            )

            return 0

        if args.output is None:
            args.output = Path("cortes_decomp.yaml")
    
        doc, mapa, no, ids = converter(mb, cb, args.semana, args.no)
        # Preserva a ordenação dos códigos e a precisão float64 (round-trip).
        conteudo = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
        if yaml.safe_load(conteudo) != doc:
            raise ValueError("Falha na validação de ida e volta do YAML.")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w" if args.sobrescrever else "x", encoding="utf-8") as f:
            f.write("# FCF de armazenamento (projeção v1); ver limitações em sincro.conversores.cortes.\n")
            f.write(f"# MAPCUT início {mapa.inicio.isoformat()}, estágio {args.semana}, nó {no}.\n")
            f.write(conteudo)
        print(f"[OK] YAML: {args.output.resolve()}")
        print(f"  Início DECOMP     {mapa.inicio:%d/%m/%Y}")
        print(f"  Estágio / nó      {args.semana} / {no}")
        if args.semana == 1 and mapa.inicio.weekday() == 5:
            print(f"  Final 1ª semana   {mapa.inicio + timedelta(days=6):%d/%m/%Y} (inclusive)")
        print(f"  UHEs              {len(doc['uhe'])}")
        print(f"  Cortes            {len(ids)}")
        print(f"  Registros         {', '.join(map(str, ids))}")
        print("[AVISO] Somente RHS e armazenamento; não inclui termos explícitos de"
              " defluência passada, GNL, descontos ou abatimentos. Confirme unidades"
              " e referência de volume antes do uso operativo.")
        return 0
    except (OSError, ValueError, struct.error, zipfile.BadZipFile, yaml.YAMLError) as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    configurar_argumentos(parser)
    return executar(parser.parse_args(argv), parser)


if __name__ == "__main__":
    raise SystemExit(main())
