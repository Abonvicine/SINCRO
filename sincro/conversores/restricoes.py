#!/usr/bin/env python3
"""Converte o OPERUH de um deck DESSEM em cadastro YAML e vigências XLSX do SIRIUS.

Exemplo: python -m sincro.conversores.restricoes deck.zip -o estudo
O destino recebe sistema/restricoes_hidraulicas.yaml e entradas/restricoes_hidraulicas.xlsx.
--projeto seleciona o cadastro hidráulico e as modificações usados na conversão de unidades.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import groupby
from pathlib import Path, PurePosixPath

from tempfile import TemporaryDirectory

import pandas as pd
import yaml
from numpy.polynomial import Polynomial
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill

from sincro import DECK_PADRAO
from sincro.conversores.cortes import selecionar

HORA = timedelta(hours=1)
PROJETO = DECK_PADRAO
VARIAVEIS = {1: "COTA", 2: "VU%", 3: "QTUR", 4: "QVER", 5: "QDES",
             6: "QDEF", 7: "GHID", 8: "QBOM", 9: "QAFL"}


def linhas(dados):
    for linha in dados.splitlines():
        try:
            yield linha.decode("utf-8-sig")
        except UnicodeDecodeError:
            yield linha.decode("cp1252")


def arquivos_deck(nomes, ler):
    indice = selecionar(nomes, "dessem.arq")
    base = PurePosixPath(indice).parent
    caminhos = {nome.casefold(): nome for nome in nomes}
    arquivos = {}
    for linha in linhas(ler(indice)):
        chave = linha[:9].strip().upper()
        if chave in ("OPERUH", "DADGER", "VAZOES"):
            nome = (base / linha[49:].strip().replace("\\", "/")).as_posix().casefold()
            if chave in arquivos or nome not in caminhos:
                raise ValueError(f"{indice}: referência ausente ou ambígua para {chave}: {nome}")
            arquivos[chave] = list(linhas(ler(caminhos[nome])))
    if arquivos.keys() != {"OPERUH", "DADGER", "VAZOES"}:
        raise ValueError("O índice dessem.arq deve identificar OPERUH, DADGER e VAZOES.")
    return arquivos


def ler_deck(deck):
    if deck.is_dir():
        nomes = [p.relative_to(deck).as_posix() for p in deck.rglob("*") if p.is_file()]
        return arquivos_deck(nomes, lambda nome: (deck / nome).read_bytes())
    if zipfile.is_zipfile(deck):
        with zipfile.ZipFile(deck) as arquivo:
            return arquivos_deck(arquivo.namelist(), arquivo.read)
    raise ValueError("Informe uma pasta ou um deck ZIP válido.")


def horizonte(arquivos):
    datas = [re.fullmatch(r"\s*(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{4})\s*", linha)
             for linha in arquivos["VAZOES"]]
    datas = [m for m in datas if m]
    if len(datas) != 1:
        raise ValueError("DADVAZ: data inicial (hora, dia, mês e ano) ausente ou ambígua.")
    hora, dia, mes, ano = map(int, datas[0].groups())
    inicio = datetime(ano, mes, dia, hora)
    fim = inicio
    bombas = {}
    for linha in arquivos["DADGER"]:
        if linha.startswith("USIE "):
            bombas[int(linha[4:8])] = int(linha[28:32])
        if linha.startswith("TM "):
            dia, hora, meia, duracao = linha.split()[1:5]
            if (int(dia), int(hora), int(meia)*30) != (fim.day, fim.hour, fim.minute):
                raise ValueError(f"TM incompatível com a sequência temporal em {fim}: {linha}")
            duracao = float(duracao)
            if not math.isfinite(duracao) or duracao <= 0:
                raise ValueError(f"Duração inválida: {linha}")
            fim += timedelta(hours=duracao)
    if fim <= inicio or fim.minute or fim.second or fim.microsecond:
        raise ValueError("O horizonte TM precisa conter horas completas.")
    return inicio, fim, bombas


def instante(campo, inicio, fim):
    dia = campo[:2].strip()
    if dia in ("I", "F"):
        return inicio if dia == "I" else fim
    hora = int(campo[3:5].strip() or 0)
    meia = int(campo[6:7].strip() or 0)
    if meia not in (0, 1) or not 0 <= hora < 24:
        raise ValueError(f"Horário inválido: {campo!r}")
    dias = (inicio + timedelta(days=i) for i in range((fim.date()-inicio.date()).days+1))
    horarios = [d.replace(hour=hora, minute=30*meia) for d in dias if d.day == int(dia)]
    if len(horarios) != 1:
        raise ValueError(f"Dia fora do horizonte ou ambíguo: {campo!r}")
    return horarios[0]


def numero(campo):
    if campo.strip() in ("", "."):
        return None
    valor = float(campo)
    if not math.isfinite(valor):
        raise ValueError(f"Valor não finito: {campo}")
    return valor


@dataclass
class Regra:
    codigo: str
    linha: int
    natureza: str
    intervalo: str
    vi: float | None
    janela: str
    notas: list
    elementos: list = field(default_factory=list)
    vigencias: list = field(default_factory=list)
    motivos: set = field(default_factory=set)
    expressao: str = ""
    unidade: str = ""
    excluida: bool = False

    @property
    def tipo(self):
        if self.natureza == "V":
            return "VARIACAO"
        return "LIMITE" if self.intervalo == "P" else "MEDIA"

    @property
    def nome(self):
        return " + ".join(nome for _, _, _, nome in self.elementos)


def ler_operuh(arquivo, inicio, fim):
    regras, fonte, notas, condicionadas = {}, [], [], set()
    for n, linha in enumerate(arquivo, 1):
        if linha.startswith("&"):
            nota = linha.strip("& ").strip()
            if not nota or any(s in nota.upper() for s in ("PERUH", "XXXX", "----")):
                notas.clear()
            else:
                notas.append(nota)
            continue
        if not linha.startswith("OPERUH"):
            notas.clear()
            continue
        try:
            registro = linha[7:13].strip()
            codigo = f"{int(linha[14:19]):05d}"
            fonte.append((codigo, n, linha))
            if registro == "REST":
                if codigo in regras:
                    raise ValueError(f"REST duplicado: {codigo}")
                regras[codigo] = Regra(codigo, n, linha[21], linha[23:24].strip() or "P",
                                       numero(linha[40:50]), linha[51:52].strip(), notas.copy())
            elif registro == "COND":
                condicionadas.add(codigo)
            elif registro == "ELEM":
                regras[codigo].elementos.append((int(linha[20:23]), int(linha[40:42]),
                                                 float(linha[43:48]), linha[25:37].strip()))
            elif registro in ("LIM", "VAR"):
                r = regras[codigo]
                if (r.natureza == "V") != (registro == "VAR"):
                    raise ValueError("Registro de vigência incompatível com REST")
                r.notas.extend(notas)
                pos = 20 if registro == "LIM" else 19
                campos = (38, 48) if registro == "LIM" else (37, 47, 57, 67)
                a = instante(linha[pos:pos+7], inicio, fim)
                b = instante(linha[pos+8:pos+15], inicio, fim)
                if not inicio <= a < b <= fim:
                    raise ValueError("Vigência inválida ou fora da grade TM")
                r.vigencias.append((a, b, [numero(linha[i:i+10]) for i in campos]))
            else:
                raise ValueError(f"Registro desconhecido: {registro}")
        except (KeyError, ValueError, IndexError) as exc:
            raise ValueError(f"OPERUH, linha {n}: {exc}") from exc
        notas.clear()
    for codigo in condicionadas:
        if codigo not in regras:
            raise ValueError(f"COND sem REST: {codigo}")
        regras[codigo].excluida = True
        regras[codigo].motivos.add("Restrição controlada por registro COND.")
    return regras, fonte


class ForaDoCadastro(ValueError):
    """Registro válido do DESSEM que não se aplica à seleção estrutural."""


def cadastro(projeto):
    def carregar(nome):
        return yaml.safe_load((projeto / "sistema" / nome).read_text(encoding="utf8"))
    entradas = projeto / "entradas"
    plantas = carregar("cadastro_uhe.yaml")
    config = json.loads((projeto / "config.json").read_text(encoding="utf8"))
    from sincro.dados.alteracoes import Cadastro
    simuladas = pd.read_excel(entradas / "hidro_init.xlsx").COD
    inicio, fim = (datetime.strptime(config[k], "%d/%m/%Y %H:%M") for k in ("PER_INI", "PER_FIM"))
    arquivo = entradas / "alterar_hidro.xlsx" if config.get("HABILITA_MOD_HIDRO", True) else None
    plantas = Cadastro(plantas, arquivo, inicio, fim)
    for u in set(plantas) - set(simuladas):
        del plantas[u]
    return plantas, carregar("bomb.yaml") or {}


def volume_da_cota(planta, limites):
    lo, hi = planta["VOLMIN"], planta["VOLMAX"]
    curva = Polynomial([planta[f"PCV{i}"] for i in range(5)])
    derivada = curva.deriv()
    pontos = [lo, hi] + [r.real for r in derivada.deriv().roots() if r.imag == 0 and lo < r.real < hi]
    if hi <= lo or min(derivada(x) for x in pontos) <= 0:
        raise ForaDoCadastro("Curva cota-volume sem inversão crescente única.")
    resultado = []
    for lado, valor in enumerate(limites):
        if valor is None or (lado == 0 and valor <= curva(lo)) or (lado == 1 and valor >= curva(hi)):
            resultado.append(None)
            continue
        if not curva(lo) <= valor <= curva(hi):
            raise ForaDoCadastro("Cota incompatível com o intervalo físico da curva local.")
        a, b = lo, hi
        for _ in range(64):
            meio = (a + b) / 2
            if curva(meio) < valor:
                a = meio
            else:
                b = meio
        resultado.append((a+b)/2)
    return resultado


def preparar(r, inicio, fim, plantas, bombas, usie):
    if r.natureza not in ("L", "V") or r.intervalo not in ("P", "D") or r.janela not in ("", "0"):
        raise ForaDoCadastro("Tipo, janela de variação ou histórico semanal sem equivalente direto.")
    notas = unicodedata.normalize("NFKD", " ".join(r.notas)).encode("ascii", "ignore").decode().lower()
    condicao = r"condicionad|condicao para|compatibiliz|flexibiliz|indisponibilidade do dado|regua 11|ponto de controle|taxa max|2o estagio|\bnp de\b"
    if re.search(condicao, notas) or ("sazonal" not in notas and ("previsibilidade" in notas or "tabela" in notas)):
        raise ForaDoCadastro("Valor condicionado, flexibilizado ou específico da operação descrita na fonte.")
    if not r.vigencias or not r.elementos:
        raise ForaDoCadastro("Declaração sem elementos ou vigências.")
    if any(a.minute or b.minute for a,b,_ in r.vigencias):
        raise ForaDoCadastro("Fronteira de meia hora sem representação horária exata.")
    parcial = any((a,b) != (inicio,fim) for a,b,_ in r.vigencias)
    if parcial and not re.search(r"outorga|resolucao|diretriz", notas):
        raise ForaDoCadastro("Vigência parcial sem indicação de regra estrutural na fonte.")

    termos, unidades = [], set()
    minimo = maximo = 0
    for u, v, fator, nome in r.elementos:
        if v == 8:
            u = usie.get(u)
            if u not in bombas:
                raise ForaDoCadastro(f"Elevatória {nome} sem correspondência USIE no cadastro.")
        if u not in plantas:
            raise ForaDoCadastro(f"UHE {u} fora do cadastro simulado.")
        if v not in range(1,9) or not math.isfinite(fator) or fator == 0:
            raise ForaDoCadastro("Variável ou fator sem correspondência.")
        if (v in (1,2) or r.tipo == "VARIACAO") and (len(r.elementos) != 1 or fator != 1):
            raise ForaDoCadastro("Combinação de volumes, cotas ou rampas sem conversão validada.")
        if v in (1,2) and r.tipo == "VARIACAO" or v == 1 and r.tipo == "MEDIA":
            raise ForaDoCadastro("Variação de armazenamento ou média de cota sem conversão direta.")
        planta = plantas[u]
        unidade = "hm³" if v in (1,2) else "MW" if v == 7 else "m³/s"
        unidades.add(unidade)
        termo = f"{'VARM' if v in (1,2) else VARIAVEIS[v]}({u})"
        termos.append(termo if fator == 1 else f"{fator!r} * {termo}")
        lo, hi = 0, math.inf
        if v in (1,2):
            lo, hi = planta["VOLMIN"], planta["VOLMAX"]
        elif v == 8:
            lo, hi = bombas[u]["QMIN"], bombas[u]["QMAX"]
        elif v == 5 and not planta["DESVIO"]:
            hi = 0
        minimo += min(fator*lo, fator*hi)
        maximo += max(fator*lo, fator*hi)
    if len(unidades) != 1:
        raise ForaDoCadastro("Combinação de unidades distintas.")
    r.unidade = unidades.pop()
    r.expressao = " + ".join(sorted(termos))
    horas = {}
    for a, b, valores in r.vigencias:
        if r.tipo == "VARIACAO":
            if any(x is not None for x in valores[:2]):
                raise ForaDoCadastro("Rampa percentual depende da capacidade de referência do DESSEM.")
            inferior, superior = valores[2:]
            if inferior is not None:
                inferior = -inferior
        else:
            inferior, superior = valores
            if v == 1:
                inferior, superior = volume_da_cota(planta, valores)
                r.motivos.add("Cota convertida pela inversa do PCV do cadastro SIRIUS.")
            elif v == 2:
                inferior, superior = [None if x is None else lo+(hi-lo)*x/100 for x in valores]
                r.motivos.add("Percentual útil convertido em volume total (hm³).")
            if inferior is not None and inferior <= minimo:
                inferior = None
                r.motivos.add("LINF coberto pelo domínio físico.")
            if superior is not None and superior >= maximo:
                superior = None
                r.motivos.add("LSUP coberto pelo domínio físico.")
        if inferior is not None and superior is not None and inferior > superior:
            raise ValueError(f"OPERUH {r.codigo}: LINF maior que LSUP.")
        while a < b:
            horas[a] = inferior, superior
            a += HORA
    if r.tipo == "MEDIA":
        for dia, itens in groupby(sorted(horas), key=datetime.date):
            valores = [horas[h] for h in itens]
            if len(valores) != 24 or len(set(valores)) != 1:
                raise ForaDoCadastro(f"Média em dia incompleto ou com mudança de limite em {dia}.")
    return horas


def selecionar_limites(regras, inicio, fim, plantas, bombas, usie):
    candidatos = defaultdict(list)
    for r in regras.values():
        if r.excluida:
            continue
        try:
            horas = preparar(r, inicio, fim, plantas, bombas, usie)
            codigos = {u for u,_,_,_ in r.elementos}
            limites = sorted({t for u,(datas,_) in getattr(plantas,"vigencias",{}).items()
                              if u in codigos for t in datas if inicio < t < fim})
            for a,b in zip(limites, limites[1:] + [fim]):
                efetivas = {u: plantas.em(u,a) for u in plantas}
                novos = preparar(r, inicio, fim, efetivas, bombas, usie)
                horas.update({t:v for t,v in novos.items() if a <= t < b})
        except ForaDoCadastro as exc:
            r.excluida = True
            r.motivos.add(str(exc))
            continue
        for hora, limites in horas.items():
            vi = r.vi if r.tipo == "VARIACAO" and hora == inicio else None
            candidatos[r.expressao, r.tipo, hora, vi].append((r.codigo, *limites))

    vencedores = defaultdict(dict)
    for (expr, tipo, hora, _), linhas_hora in candidatos.items():
        for lado, escolher in ((1, max), (2, min)):
            opcoes = [(linha[lado], linha[0]) for linha in linhas_hora if linha[lado] is not None]
            if not opcoes:
                continue
            limite = escolher(valor for valor, _ in opcoes)
            codigo = min(c for valor, c in opcoes if valor == limite)
            if tipo == "MEDIA":
                meia_noite = hora.replace(hour=0)
                # Cada uma das 24 horas deve implicar o mesmo lado da média.
                cobertura = []
                for i in range(24):
                    limites = candidatos.get((expr, "LIMITE", meia_noite+i*HORA, None), [])
                    suficientes = [c for c, *par in limites if par[lado-1] is not None
                                   and escolher(limite, par[lado-1]) == par[lado-1]]
                    if not suficientes:
                        break
                    cobertura.append(min(suficientes))
                if len(cobertura) == 24:
                    origem = ", ".join(sorted(set(cobertura)))
                    for _, c in opcoes:
                        regras[c].motivos.add(f"Limites horários {origem} implicam o lado da média.")
                    continue
            vencedores[codigo].setdefault(hora, [None, None])[lado-1] = limite
            for _, c in opcoes:
                if c != codigo:
                    regras[c].motivos.add(f"{'LINF' if lado == 1 else 'LSUP'} coberto por OPERUH {codigo}.")
    return vencedores


def agrupar(horas, diaria):
    inicio = anterior = None
    limites = None
    for hora, par in sorted(horas.items()):
        if inicio is None or hora != anterior + HORA or par != limites or (diaria and hora.hour == 0):
            if inicio is not None:
                yield inicio, anterior, *limites
            inicio, limites = hora, par
        anterior = hora
    if inicio is not None:
        yield inicio, anterior, *limites


def escrever(deck, inicio, fim, regras, fonte, vencedores, yml, xlsx):
    livro = Workbook()
    lim = livro.active
    lim.title = "LIM"
    lim.append(["COD", "DATA_I", "DATA_F", "LINF", "LSUP", "Unidade", "Usina"])
    lim["C1"].comment = Comment("Última hora incluída. Cada média diária ocupa uma vigência.", "SIRIUS")
    auditoria = livro.create_sheet("Mapeamento")
    auditoria.append(["OPERUH", "Decisão", "Tipo SIRIUS", "Intervalo DESSEM", "Usina no deck",
                      "Expressão", "Linha REST", "Comentário técnico", "Observação do deck"])
    origem = livro.create_sheet("Fonte")
    origem.append(["OPERUH", "Linha", "Registro original de OPERUH"])
    for linha in fonte:
        origem.append(linha)
    texto = [f"# Deck {deck.name!r}. Horizonte de {inicio:%d/%m/%Y %H:%M} até {fim-HORA:%d/%m/%Y %H:%M}.",
             "# LIM usa datas inclusivas. Consulte Mapeamento e Fonte para as decisões por código."]
    for codigo, r in regras.items():
        chave = "OPERUH_" + codigo
        motivo = " ".join(sorted(r.motivos))
        if codigo in vencedores:
            status = "Incluída"
            declaracao = dict(DESCRICAO=r.nome, TIPO=r.tipo, INTERVALO="PERIODO", EXPR=r.expressao)
            if r.tipo == "VARIACAO" and r.vi is not None:
                declaracao["VI"] = r.vi
            texto.extend(["", f"# OPERUH, linha {r.linha}. {motivo}".rstrip(),
                          yaml.safe_dump({chave: declaracao}, allow_unicode=True, sort_keys=False).rstrip()])
            for a, b, inferior, superior in agrupar(vencedores[codigo], r.tipo == "MEDIA"):
                lim.append([chave, a, b, inferior, superior, r.unidade, r.nome])
                for celula in lim[lim.max_row][1:3]:
                    celula.number_format = "dd/mm/yyyy hh:mm"
        else:
            status = "Excluída" if r.excluida else "Dominada"
            motivo = motivo or "Limites já cobertos pelo domínio físico."
        expressao_fonte = " + ".join(f"{fator:g} * {VARIAVEIS.get(v,v)}({u})"
                                    for u,v,fator,_ in r.elementos)
        auditoria.append([codigo, status, r.tipo, r.intervalo, r.nome, r.expressao or expressao_fonte,
                          r.linha, motivo or "Aplicação direta do registro vigente.", " / ".join(r.notas)])
    if not vencedores:
        texto.append("{}")
    yml.write_text("\n".join(texto)+"\n", encoding="utf8")
    for folha, larguras in ((lim, (20,24,24,18,18,12,42)), (auditoria, (14,17,18,19,44,44,14,90,100)),
                            (origem, (14,14,110))):
        folha.freeze_panes = "A2"
        folha.auto_filter.ref = folha.dimensions
        for celula, largura in zip(folha[1], larguras):
            folha.column_dimensions[celula.column_letter].width = largura
            celula.font = Font(color="FFFFFF", bold=True)
            celula.fill = PatternFill("solid", fgColor="233B50")
    livro.save(xlsx)


def converter(deck, saida=".", *, projeto=PROJETO, sobrescrever=False, periodo=None):
    """Lê uma pasta ou ZIP e devolve os caminhos do YAML e do XLSX publicados em saida."""
    deck, saida = Path(deck), Path(saida)
    nome = "restricoes_hidraulicas"
    destinos = (saida/"sistema"/(nome+".yaml"), saida/"entradas"/(nome+".xlsx"))
    for destino in destinos:
        if destino.exists() and not sobrescrever:
            raise FileExistsError(f"{destino} já existe. Use --sobrescrever para substituí-lo.")
    arquivos = ler_deck(deck)
    inicio, fim, usie = horizonte(arquivos)
    regras, fonte = ler_operuh(arquivos["OPERUH"], inicio, fim)
    plantas, bombas = cadastro(Path(projeto))
    vencedores = selecionar_limites(regras, inicio, fim, plantas, bombas, usie)
    if periodo is not None:
        de, ate = periodo
        if not inicio <= de < ate <= fim:
            raise ValueError("Período de conversão fora do horizonte do DESSEM")
        vencedores = {c:{t:v for t,v in horas.items() if de<=t<ate}
                      for c,horas in vencedores.items()}
        vencedores = {c:horas for c,horas in vencedores.items() if horas}
        inicio,fim = de,ate
    for destino in destinos:
        destino.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=saida) as tmp:
        novos = [Path(tmp)/p.name for p in destinos]
        escrever(deck, inicio, fim, regras, fonte, vencedores, *novos)
        esperado = {"OPERUH_"+c for c in vencedores}
        if set(yaml.safe_load(novos[0].read_text(encoding="utf8"))) != esperado:
            raise ValueError("Falha na validação do cadastro YAML.")
        livro = load_workbook(novos[1], read_only=True)
        try:
            codigos = {r[0] for r in livro["LIM"].iter_rows(min_row=2, values_only=True)}
            if codigos != esperado:
                raise ValueError("Os códigos da aba LIM divergem do YAML.")
        finally:
            livro.close()
        trava = saida / ".converter_restricoes.lock"
        try:
            trava.touch(exist_ok=False)
        except FileExistsError as exc:
            raise FileExistsError(f"Publicação em andamento ou interrompida: {trava}") from exc
        try:
            # Reserva ambos os destinos e reverte a publicação se o segundo estiver aberto no Excel.
            backups, reservados = {}, []
            try:
                for destino, novo in zip(destinos, novos):
                    if sobrescrever and destino.exists():
                        backup = Path(tmp)/(destino.name+".bak")
                        destino.replace(backup)
                        backups[destino] = backup
                    destino.touch(exist_ok=False)
                    reservados.append(destino)
                    novo.replace(destino)
            except OSError:
                for caminho in reversed(reservados):
                    caminho.unlink(missing_ok=True)
                for destino, backup in backups.items():
                    backup.replace(destino)
                raise
        finally:
            trava.unlink()
    return destinos


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("deck", type=Path, help="Pasta ou ZIP com dessem.arq")
    parser.add_argument("-o", "--output", default=Path("."), type=Path, help="Pasta raiz de saída")
    parser.add_argument("--projeto", type=Path, default=PROJETO, help="Projeto SIRIUS com os cadastros")
    parser.add_argument("--sobrescrever", action="store_true", help="Permite substituir os dois arquivos")
    args = parser.parse_args(argv)
    try:
        for caminho in converter(args.deck, args.output, projeto=args.projeto, sobrescrever=args.sobrescrever):
            print(f"[OK] {caminho.resolve()}")
    except (OSError, ValueError, zipfile.BadZipFile, yaml.YAMLError) as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
