"""Editor HTTP local dos arquivos de entrada de um deck SINCRO."""
import hashlib
import json
import os
import threading
import webbrowser
from datetime import date, datetime, time, timedelta
from http.server import ThreadingHTTPServer
from io import BytesIO
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit
from zipfile import BadZipFile

import yaml
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from sincro.dados.read_data import _CadastroRestricoesLoader
from sincro.painel import Handler, ROOT
from sincro.terminal import campo, mensagem


CADASTROS = {"sistema/cadastro_uhe.yaml": "entradas/alterar_hidro.xlsx",
             "sistema/cadastro_ute.yaml": "entradas/alterar_term.xlsx"}
STATIC = {"/": ("deck.html", "text/html"), "/deck.js": ("deck.js", "text/javascript"),
          "/deck.css": ("deck.css", "text/css"), "/view.css": ("view.css", "text/css"),
          "/sincro.svg": ("sincro.svg", "image/svg+xml"), "/favicon.png": ("favicon.png", "image/png")}


def arquivos(raiz):
    candidatos = [raiz / "config.json"]
    for nome, extensoes in (("entradas", {".xlsx"}), ("sistema", {".yaml", ".yml", ".json"})):
        candidatos.extend(p for p in sorted((raiz/nome).iterdir())
                          if p.suffix.lower() in extensoes and not p.name.startswith(("~$", ".")))
    return {p.relative_to(raiz).as_posix(): p for p in candidatos
            if p.is_file() and p.resolve() == p}


def revisao(dados):
    return hashlib.sha256(dados).hexdigest()


def exibir(valor):
    if isinstance(valor, (datetime, date, time)):
        return valor.isoformat()
    if isinstance(valor, timedelta):
        return str(valor)
    return valor


def ler(path, aba):
    dados = path.read_bytes()
    resultado = {"revisao": revisao(dados)}
    if path.suffix.lower() != ".xlsx":
        return dict(resultado, texto=dados.decode("utf-8-sig"))
    livro = load_workbook(BytesIO(dados), read_only=True)
    try:
        folha = livro[aba] if aba else livro.active
        return dict(resultado, abas=livro.sheetnames, aba=folha.title,
                    linhas=[[exibir(v) for v in linha] for linha in folha.values])
    finally:
        livro.close()


def converter_celula(texto, exemplo, coluna):
    if not isinstance(texto, str):
        raise ValueError("Valor de célula inválido")
    if texto == "":
        return None
    if texto.startswith("="):
        return texto
    if isinstance(exemplo, bool):
        opcoes = {"true": True, "false": False, "verdadeiro": True, "falso": False}
        if texto.lower() not in opcoes:
            raise ValueError("Informe verdadeiro ou falso")
        return opcoes[texto.lower()]
    if isinstance(exemplo, (date, datetime)) or coluna in {"DATA_I", "DATA_F", "PER"}:
        try:
            return datetime.fromisoformat(texto)
        except ValueError:
            for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
                try:
                    return datetime.strptime(texto, formato)
                except ValueError:
                    continue
            raise ValueError("Informe uma data como 01/01/2026 08:00") from None
    if isinstance(exemplo, str) and not exemplo.startswith("="):
        return texto
    try:
        numero = float(texto.replace(",", "."))
    except ValueError:
        if isinstance(exemplo, (float, int)):
            raise ValueError("Informe um número") from None
        return texto
    if not isfinite(numero):
        raise ValueError("Informe um número finito")
    return int(numero) if numero.is_integer() else numero


def aplicar(path, dados, pedido):
    if path.suffix.lower() != ".xlsx":
        texto = pedido["texto"]
        if path.suffix.lower() == ".json":
            json.loads(texto)
        else:
            yaml.load(texto, Loader=_CadastroRestricoesLoader)
        if b"\r\n" in dados and b"\n" not in dados.replace(b"\r\n", b""):
            texto = texto.replace("\r\n", "\n").replace("\n", "\r\n")
        return texto.encode("utf-8-sig" if dados.startswith(b"\xef\xbb\xbf") else "utf-8")
    livro = load_workbook(BytesIO(dados))
    try:
        folha = livro[pedido["aba"]]
        ultima, largura = folha.max_row, folha.max_column
        exemplos = {}
        for r, c, texto in pedido["celulas"]:
            if type(r) is not int or type(c) is not int or not (2 <= r <= 1048576 and 1 <= c <= largura):
                raise ValueError("Coordenada fora da tabela")
            celula = folha.cell(r, c)
            exemplo = celula.value
            if exemplo is None:
                if c not in exemplos:
                    exemplos[c] = next((folha.cell(i,c).value for i in range(2, ultima+1)
                                        if folha.cell(i,c).value is not None), None)
                exemplo = exemplos[c]
            try:
                celula.value = converter_celula(texto, exemplo, folha.cell(1,c).value)
            except ValueError as exc:
                raise ValueError(f"{folha.title}!{celula.coordinate}: {exc}") from exc
        excluir = pedido.get("excluir", [])
        if any(type(r) is not int or not 2 <= r <= folha.max_row for r in excluir):
            raise ValueError("Linha de exclusão inválida")
        for r in sorted(set(excluir), reverse=True):
            folha.delete_rows(r)
        if folha.auto_filter.ref and folha.max_row != ultima:
            folha.auto_filter.ref = f"A1:{get_column_letter(largura)}{folha.max_row}"
        saida = BytesIO()
        livro.save(saida)
        return saida.getvalue()
    finally:
        livro.close()


class Editor(Handler):
    def json(self, dados):
        self.reply(200, "application/json", json.dumps(dados, ensure_ascii=False, allow_nan=False).encode())

    def do_GET(self):
        rota = urlsplit(self.path)
        try:
            if self.headers.get("Host") != self.server.endereco:
                return self.send_error(403)
            if rota.path in STATIC:
                nome, mime = STATIC[rota.path]
                return self.reply(200, mime, (ROOT/"view"/nome).read_bytes())
            lista = arquivos(self.server.deck)
            if rota.path == "/api/deck":
                return self.json(dict(nome=self.server.deck.name, arquivos=list(lista), cadastros=CADASTROS))
            if rota.path != "/api/arquivo":
                return self.send_error(404)
            params = parse_qs(rota.query)
            path = lista.get(params.get("nome", [""])[0])
            if path is None:
                return self.send_error(404)
            self.json(ler(path, params.get("aba", [None])[0]))
        except (OSError, ValueError, KeyError, BadZipFile) as exc:
            self.reply(422, "text/plain", str(exc).encode())

    def do_POST(self):
        if self.path != "/api/salvar":
            return self.send_error(404)
        if (self.headers.get("Host") != self.server.endereco
                or self.headers.get("Origin") != "http://" + self.server.endereco
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            tamanho = int(self.headers.get("Content-Length", 0))
            if not 0 < tamanho <= 64 * 1024**2:
                return self.send_error(413)
            pedido = json.loads(self.rfile.read(tamanho))
            with self.server.trava:
                nome = pedido["nome"]
                path = arquivos(self.server.deck).get(nome)
                if path is None or nome in CADASTROS:
                    return self.send_error(403)
                dados = path.read_bytes()
                if revisao(dados) != pedido["revisao"]:
                    return self.reply(409, "text/plain", "O arquivo mudou em disco. Reabra-o antes de salvar.".encode())
                conteudo = aplicar(path, dados, pedido)
                with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                    temporario = Path(temp.name)
                try:
                    temporario.write_bytes(conteudo)
                    if revisao(path.read_bytes()) != pedido["revisao"]:
                        return self.reply(409, "text/plain", "O arquivo mudou durante a edição.".encode())
                    os.replace(temporario, path)
                finally:
                    temporario.unlink(missing_ok=True)
            self.json({"revisao": revisao(conteudo)})
        except (OSError, ValueError, TypeError, KeyError, BadZipFile, yaml.YAMLError) as exc:
            self.reply(422, "text/plain", str(exc).encode())


def abrir_editor(caminho, porta=0, sem_navegador=False):
    raiz = caminho.expanduser().resolve()
    if not (raiz/"config.json").is_file() or not all((raiz/d).is_dir() for d in ("entradas","sistema")):
        raise ValueError(f"Deck inválido em {raiz}. Esperados config.json, entradas e sistema.")
    with ThreadingHTTPServer(("127.0.0.1", porta), Editor) as servidor:
        servidor.deck = raiz
        servidor.trava = threading.Lock()
        servidor.endereco = f"127.0.0.1:{servidor.server_port}"
        url = "http://" + servidor.endereco
        mensagem("OK", "Editor de deck disponível.")
        campo("Endereço local", url)
        campo("Deck", raiz)
        campo("Encerrar editor", "Ctrl+C")
        if not sem_navegador:
            webbrowser.open_new_tab(url)
        try:
            servidor.serve_forever()
        except KeyboardInterrupt:
            pass
