"""Abre o painel local de resultados com python view.py."""

import argparse
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from math import isfinite
from pathlib import Path
from urllib.parse import urlsplit
import webbrowser
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


ROOT = Path(__file__).resolve().parent
REPORTS = {
    "balanco": ("balanco_submercado.xlsx", "submercado", ("demanda", "gh", "gt", "ren", "deficit", "curtail", "interc_net", "demanda_liq")),
    "cmo": ("cmo.xlsx", "submercado", ("cmo",)),
    "hidro": ("hidro.xlsx", "uhe", ("ghidro", "volume", "qtur", "qvert", "qinc", "qmont", "qdesv", "qbomb", "quso", "qevap")),
    "termicas": ("termicas.xlsx", "ute", ("geracao", "disponibilidade", "inflexibilidade", "cvu")),
    "intercambio": ("intercambio.xlsx", "fluxo", ("valor",)),
}
STATIC = {"/": ("index.html", "text/html"), "/view.css": ("view.css", "text/css"),
          "/view.js": ("view.js", "text/javascript")}


def read_series(source, report):
    _, entity, metrics = REPORTS[report]
    book = load_workbook(source, read_only=True, data_only=True)
    try:
        rows = book.active.values
        header = next(rows, ())
        columns = [key for key in metrics if key in header]
        if entity not in header or "hora" not in header or not columns:
            raise ValueError("A planilha não contém o cabeçalho esperado para este relatório.")
        group_index, time_index = header.index(entity), header.index("hora")
        indices = [header.index(key) for key in columns]
        groups = {}
        for line, row in enumerate(rows, 2):
            if all(v is None for v in row):
                continue
            when = row[time_index]
            if not isinstance(when, datetime) or row[group_index] is None:
                raise ValueError(f"Entidade ou hora inválida na linha {line}.")
            values = [row[i] for i in indices]
            if any(v is not None and (not isinstance(v, (int, float)) or not isfinite(v)) for v in values):
                raise ValueError(f"Valor não numérico na linha {line}.")
            series = groups.setdefault(str(row[group_index]), {})
            stamp = when.isoformat(timespec="seconds")
            if stamp in series:
                raise ValueError(f"Hora duplicada para a mesma entidade na linha {line}.")
            series[stamp] = values
        if not groups:
            raise ValueError("O relatório está vazio.")
        return {"columns": columns, "groups": groups}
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
        elif route == "/api/estudo":
            available = [k for k, (name, _, _) in REPORTS.items() if (self.server.outputs / name).is_file()]
            self.reply(200, "application/json", json.dumps({"name": self.server.outputs.name, "reports": available}).encode())
        elif route.startswith("/api/relatorio/") and route.removeprefix("/api/relatorio/") in REPORTS:
            self.serve_report(route.removeprefix("/api/relatorio/"))
        else:
            self.send_error(404)

    def do_POST(self):
        report = self.path.removeprefix("/api/relatorio/")
        if self.path != "/api/relatorio/" + report or report not in REPORTS:
            return self.send_error(404)
        if self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            return self.send_error(403)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 128 * 1024**2:
            return self.reply(413, "text/plain", "O limite por relatório é 128 MB.".encode())
        self.serve_report(report, BytesIO(self.rfile.read(size)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saidas", type=Path, default=ROOT / "Saidas")
    parser.add_argument("--porta", type=int, default=0)
    parser.add_argument("--sem-navegador", action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.porta), Handler) as server:
        server.outputs = args.saidas.resolve()
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"SINCRO View — {url}\nCtrl+C encerra o painel.", flush=True)
        if not args.sem_navegador:
            webbrowser.open_new_tab(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
