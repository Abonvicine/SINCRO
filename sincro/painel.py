"""Abre o painel local de resultados com python -m sincro.painel."""

import argparse
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from math import isfinite
from pathlib import Path

from urllib.parse import quote, unquote, urlsplit
from shutil import copyfileobj
import webbrowser
from zipfile import BadZipFile

from yaml import YAMLError
from sincro import DECK_PADRAO
from sincro.dados.read_data import abas_renovaveis, ler_cadastro, vazoes
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from sincro.terminal import campo, mensagem


ROOT = Path(__file__).resolve().parent
REPORTS = {
    "balanco": ("balanco_submercado.xlsx", "submercado", ("demanda", "gh", "gt", "ren", "deficit", "curtail", "interc_net", "demanda_liq", "consumo_bombas", "carga_sae", "injecao_sae", "despacho_sae", "folga_energia_adicionada", "folga_energia_retirada", "cmo")),
    "sae": ("sae.xlsx", "sae", ("despacho_sae", "carga_sae", "descarga_bruta", "injecao_sae", "energia_inicial", "energia_final")),
    "cmo": ("cmo.xlsx", "submercado", ("cmo",)),
    "hidro": ("hidro.xlsx", "uhe", ("ghidro", "volume", "qtur", "qvert", "qinc", "qmont", "qdesv", "qbomb", "quso", "qevap", "qevap_calculada", "folga_evaporacao", "folga_agua_adicionada", "folga_agua_retirada", "qmax_eng", "fph_exata_mw", "produtibilidade_mw_por_m3s","produtibilidade_marginal_fpha", "capacidade_hidro_mw", "agua_oportunidade_rs_hm3", "vert_turbina_m3s")),
    "termicas": ("termicas.xlsx", "ute", ("geracao", "disponibilidade", "inflexibilidade", "cvu")),
    "intercambio": ("intercambio.xlsx", "fluxo", ("valor",)),
    "agua_horaria": ("valor_agua.xlsx", "uhe", ("valor_agua", "dual_balanco", "custo_oportunidade", "volume", "volume_util", "volume_minimo", "volume_maximo")),
    "fpha": ("hidro.xlsx", "uhe", ("fph_exata_mw", "fpha_envoltoria_mw", "ghidro", "desvio_envoltoria_mw",
                                    "desvio_geracao_fpha_mw", "qtur", "qmax_eng", "qvert", "qlateral_fpha_m3s")),
}
STATIC = {"/": ("index.html", "text/html"), "/view.css": ("view.css", "text/css"),
          "/view.js": ("view.js", "text/javascript"),
          "/execution.js": ("execution.js", "text/javascript"),
          "/oferta.js": ("oferta.js", "text/javascript"),
          "/cascata.js": ("cascata.js", "text/javascript"),
          "/sincro.svg": ("sincro.svg", "image/svg+xml"),
          "/favicon.png": ("favicon.png", "image/png")}
SHEETS = {"agua": "valor_agua.xlsx", "cadastro": "uhe_modif.xlsx"}
INPUTS = {
    "carga": "entradas/demanda.xlsx", "oferta": "entradas/renovaveis.xlsx",
    "afluencia": "entradas/vazoes.xlsx", "historico": "entradas/defluencias.xlsx",
    "UHE": "sistema/cadastro_uhe.yaml", "UTE": "sistema/cadastro_ute.yaml",
    "submercados-termicas": "sistema/cadastro_ute.yaml",
}


@lru_cache(maxsize=6)
def input_data(key, path, modified, size, abas=None):
    if key in ("afluencia", "historico"):
        campo = "VAZ_INCR" if key == "afluencia" else "VAZ_DFL"
        grupos = {}
        for registro in vazoes(path, campo):
            serie = grupos.setdefault(str(int(registro["COD"])), {})
            serie[registro["PER"].isoformat(timespec="seconds")] = [registro[campo]]
        return json.dumps({"columns": [key], "groups": grupos}, separators=(",", ":")).encode()
    if key == "submercados-termicas":
        return json.dumps({cod: dados["SUB"] for cod, dados in ler_cadastro(path).items()}).encode()
    if key in ("UHE", "UTE"):
        nomes = {cod: dados["NOME"].strip() for cod, dados in ler_cadastro(path).items()}
        return json.dumps(nomes).encode()
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        groups = {}
        columns = []
        for sheet in ([book[nome] for nome in abas] if abas is not None else [book.active]):
            rows = sheet.values
            header = next(rows, ())
            time = header.index("PER")
            fields = [(i, h) for i, h in enumerate(header) if h and h != "PER"]
            if not fields:
                raise ValueError(f"Aba {sheet.title}: faltam as colunas de valores.")
            for line, row in enumerate(rows, 2):
                if all(v is None for v in row):
                    continue
                when = row[time]
                if not isinstance(when, datetime):
                    raise ValueError(f"Aba {sheet.title}, linha {line}: PER inválido.")
                stamp = when.isoformat(timespec="seconds")
                for i, field in fields:
                    group = field if key == "carga" else sheet.title
                    metric = field if key == "oferta" else key
                    if metric not in columns:
                        columns.append(metric)
                    series = groups.setdefault(group, {})
                    values = series.setdefault(stamp, {})
                    if metric in values:
                        raise ValueError(f"Aba {sheet.title}, linha {line}: horário duplicado para {group}.")
                    v = row[i]
                    if v is not None and (type(v) not in (int, float) or not isfinite(v)):
                        raise ValueError(f"Aba {sheet.title}, linha {line}: valor inválido em {header[i]}.")
                    values[metric] = v
        for series in groups.values():
            for stamp, values in series.items():
                series[stamp] = [values.get(col) for col in columns]
        return json.dumps({"columns": columns, "groups": groups}, separators=(",", ":")).encode()
    finally:
        book.close()


def case_files(folder):
    if not folder.is_dir():
        return {}
    return {p.name: p for p in sorted(folder.iterdir())
            if p.is_file() and p.resolve().parent == folder and not p.name.startswith(("~$", "."))}


def read_series(source, report):
    _, entity, metrics = REPORTS[report]
    book = load_workbook(source, read_only=True, data_only=True)
    try:
        if report == "agua_horaria" and "Horario" not in book.sheetnames:
            raise ValueError("A planilha deste estudo não contém a aba Horario. Consulte o valor da água terminal.")
        rows = (book["Horario"] if report == "agua_horaria" else book.active).values
        header = next(rows, ())
        if report == "fpha" and "fpha_envoltoria_mw" not in header:
            return {"columns": [], "groups": {}}
        columns = [key for key in metrics if key in header]
        if report == "hidro":
            columns.extend(k for k in ("q_canal_m3s", "hjus_operativa_m", "hjus_referencia_m",
                                        "hjus_sem_afogamento_m", "nivel_reservatorio_jusante_m",
                                        "correcao_afogamento_m", "valor_agua_rs_hm3") if k in header)
            columns.extend(k for k in header if isinstance(k, str) and k.startswith(("geracao_sub_", "capacidade_sub_")))
        com_regiao = report in ("hidro", "termicas", "sae") and "submercado" in header
        regioes = {}
        indice_regiao = header.index("submercado") if com_regiao else None
        if entity not in header or "hora" not in header or not columns:
            raise ValueError("A planilha não contém o cabeçalho esperado para este relatório.")
        group_index, time_index = header.index(entity), header.index("hora")
        indice_fpha = header.index("fpha_envoltoria_mw") if report == "fpha" else None
        indices = [header.index(key) for key in columns]
        groups = {}
        for line, row in enumerate(rows, 2):
            if all(v is None for v in row):
                continue
            if indice_fpha is not None and row[indice_fpha] is None:
                continue
            when = row[time_index]
            if not isinstance(when, datetime) or row[group_index] is None:
                raise ValueError(f"Entidade ou hora inválida na linha {line}.")
            values = [row[i] for i in indices]
            if any(v is not None and (not isinstance(v, (int, float)) or not isfinite(v)) for v in values):
                raise ValueError(f"Valor não numérico na linha {line}.")
            series = groups.setdefault(str(row[group_index]), {})
            if com_regiao and row[indice_regiao] is not None:
                regioes[str(row[group_index])] = str(row[indice_regiao])
            stamp = when.isoformat(timespec="seconds")
            if stamp in series:
                raise ValueError(f"Hora duplicada para a mesma entidade na linha {line}.")
            series[stamp] = values
        if not groups and report not in ("sae", "fpha"):
            raise ValueError("O relatório está vazio.")
        if report == "termicas" and {"geracao", "cvu"} <= set(columns):
            g, c = columns.index("geracao"), columns.index("cvu")
            for series in groups.values():
                for values in series.values():
                    values.append(values[g] * values[c] if None not in (values[g], values[c]) else None)
            columns.append("custo_horario")
        return {"columns": columns, "groups": groups, **({"submercados": regioes} if com_regiao else {})}
    finally:
        book.close()


@lru_cache(maxsize=2)
def local_report(path, report, modified, size):
    return json.dumps(read_series(path, report), separators=(",", ":"), allow_nan=False).encode()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def serve_report(self, report, upload=None):
        try:
            if report in SHEETS:
                book = load_workbook(upload or self.server.outputs / SHEETS[report], read_only=True, data_only=True)
                try:
                    sheet = book["Terminal"] if report == "agua" and "Terminal" in book.sheetnames else book.active
                    rows = list(sheet.values)
                    if report == "cadastro":
                        rows = list(zip(*rows))
                        if rows:
                            rows[0] = ("UHE", *rows[0][1:])
                    self.reply(200, "application/json", json.dumps(rows, default=str, allow_nan=False).encode())
                finally:
                    book.close()
                return
            if upload is None:
                path = self.server.outputs / REPORTS[report][0]
                stat = path.stat()
                data = local_report(path, report, stat.st_mtime_ns, stat.st_size)
            else:
                data = json.dumps(read_series(upload, report), separators=(",", ":"), allow_nan=False).encode()
            self.reply(200, "application/json", data)
        except FileNotFoundError:
            self.reply(404, "text/plain", "Relatório ausente na pasta de resultados.".encode())
        except (ValueError, OSError, KeyError, BadZipFile, InvalidFileException) as exc:
            self.reply(422, "text/plain", f"Falha ao ler o relatório. {exc}".encode())

    def do_GET(self):
        route = urlsplit(self.path).path
        if route in STATIC:
            filename, mime = STATIC[route]
            self.reply(200, mime, (ROOT / "view" / filename).read_bytes())
        elif route == "/api/cortes-fpha-projeto":
            arquivo = self.server.deck / "sistema" / "cortes_fpha.json"
            if not arquivo.is_file():
                return self.send_error(404)
            self.reply(200, "application/json", arquivo.read_bytes())
        elif route in ("/api/volumes-uhe", "/api/cadastro-uhe"):
            try:
                cadastro = ler_cadastro(self.server.deck / INPUTS["UHE"])
                if route == "/api/cadastro-uhe":
                    campos = list(dict.fromkeys(k for dados in cadastro.values() for k in dados))
                    data = [["COD", *campos]]
                    data.extend([cod, *(dados.get(k) for k in campos)] for cod, dados in cadastro.items())
                else:
                    data = [[cod, dados["VOLMIN"], dados["VOLMAX"]] for cod, dados in cadastro.items()]
                self.reply(200, "application/json", json.dumps(data, allow_nan=False).encode())
            except (OSError, ValueError, KeyError, YAMLError) as exc:
                self.reply(422, "text/plain", f"Falha ao ler o cadastro das UHEs. {exc}".encode())
        elif route.startswith("/api/entrada/") and route.removeprefix("/api/entrada/") in INPUTS:
            key = route.removeprefix("/api/entrada/")
            path = self.server.deck / INPUTS[key]
            try:
                stat = path.stat()
                abas = abas_renovaveis(ler_cadastro(self.server.deck / "sistema/sub.yaml")) if key == "oferta" else None
                data = input_data(key, path, stat.st_mtime_ns, stat.st_size, abas)
                self.reply(200, "application/json", data)
            except (OSError, ValueError, KeyError, YAMLError, BadZipFile, InvalidFileException) as exc:
                self.reply(422, "text/plain", f"{path.name}: {exc}".encode())
        elif route == "/api/estudo":
            available = [k for k, (name, _, _) in REPORTS.items() if (self.server.outputs / name).is_file()]
            files = []
            for name, path in case_files(self.server.outputs).items():
                stat = path.stat()
                files.append({"name": name, "size": stat.st_size, "modified": stat.st_mtime * 1000})
            inicio = None
            try:
                with (self.server.outputs / "inviab.log").open(encoding="utf-8") as log:
                    evento = json.loads(log.readline(8192))
                    if isinstance(evento, dict) and evento.get("evento") == "inicio":
                        inicio = evento.get("inicio")
            except (OSError, ValueError):
                pass
            self.reply(200, "application/json", json.dumps({"name": self.server.outputs.name, "reports": available, "files": files, "inicio": inicio}).encode())
        elif route.startswith("/api/arquivo/"):
            name = unquote(route.removeprefix("/api/arquivo/"))
            path = case_files(self.server.outputs).get(name)
            if path is None:
                return self.send_error(404)
            with path.open("rb") as source:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                copyfileobj(source, self.wfile)
        elif route.startswith("/api/relatorio/") and route.removeprefix("/api/relatorio/") in REPORTS.keys() | SHEETS.keys():
            self.serve_report(route.removeprefix("/api/relatorio/"))
        else:
            self.send_error(404)

    def do_POST(self):
        report = self.path.removeprefix("/api/relatorio/")
        if self.path != "/api/relatorio/" + report or report not in REPORTS.keys() | SHEETS.keys():
            return self.send_error(404)
        if self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            return self.send_error(403)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 128 * 1024**2:
            return self.reply(413, "text/plain", "O limite por relatório é 128 MB.".encode())
        self.serve_report(report, BytesIO(self.rfile.read(size)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saidas", type=Path, default=DECK_PADRAO / "saidas")
    parser.add_argument("--porta", type=int, default=0)
    parser.add_argument("--sem-navegador", action="store_true")
    args = parser.parse_args(argv)
    abrir_painel(args.saidas, args.porta, args.sem_navegador)


def abrir_painel(saidas, porta=0, sem_navegador=False):
    saidas = saidas.expanduser().resolve()
    if not saidas.is_dir():
        raise ValueError(f"Pasta de resultados inexistente: {saidas}")
    with ThreadingHTTPServer(("127.0.0.1", porta), Handler) as server:
        server.outputs = saidas
        server.deck = saidas.parent.parent if saidas.name == "validacao" else saidas.parent
        url = f"http://127.0.0.1:{server.server_port}"
        mensagem("OK", "SINCRO View disponível.")
        campo("Endereço local", url)
        campo("Pasta de resultados", server.outputs)
        campo("Encerrar painel", "Ctrl+C")
        if not sem_navegador:
            webbrowser.open_new_tab(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
