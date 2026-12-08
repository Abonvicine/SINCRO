import json
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from openpyxl import Workbook, load_workbook
from sincro.editor import Editor


class EditorTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root/"entradas").mkdir()
        (self.root/"sistema").mkdir()
        (self.root/"config.json").write_text("{}", encoding="utf8")
        (self.root/"sistema/cadastro_uhe.yaml").write_text("1: {}", encoding="utf8")
        self.file = "entradas/alterar_hidro.xlsx"
        wb = Workbook()
        wb.active.title = "Dados"
        wb.active.append(["COD", "DATA_I", "VALOR"])
        wb.active.append([1, None, 50])
        wb.active.append([2, None, 100])
        wb.create_sheet("Outra")["A1"] = "=2+2"
        wb.save(self.root/self.file)
        wb.close()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Editor)
        server.deck, server.trava = self.root, Lock()
        server.endereco = f"127.0.0.1:{server.server_port}"
        self.url = "http://" + server.endereco
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def read(self, path):
        with urlopen(self.url + "/api/arquivo?" + urlencode({"nome": path})) as res:
            return json.load(res)

    def save(self, data):
        req = Request(self.url+"/api/salvar", json.dumps(data).encode(),
                      {"Origin": self.url, "Content-Type": "application/json"})
        with urlopen(req) as res:
            return json.load(res)

    def test_planilha_em_disco_e_conflito(self):
        original = self.read(self.file)
        pedido = dict(nome=self.file, revisao=original["revisao"], aba="Dados",
                      celulas=[[2,2,"08/12/2026 03:00"], [2,3,"61,5"], [4,1,"3"]], excluir=[3])
        self.save(pedido)
        wb = load_workbook(self.root/self.file)
        try:
            self.assertEqual(wb["Dados"]["B2"].value, datetime(2026,12,8,3))
            self.assertEqual(wb["Dados"]["C2"].value, 61.5)
            self.assertEqual(wb["Dados"]["A3"].value, 3)
            self.assertEqual(wb["Outra"]["A1"].value, "=2+2")
        finally:
            wb.close()
        with self.assertRaises(HTTPError) as ctx:
            self.save(pedido)
        self.assertEqual(ctx.exception.code, 409)

    def test_texto_validado_e_cadastro_protegido(self):
        nome = "config.json"
        rev = self.read(nome)["revisao"]
        with self.assertRaises(HTTPError) as ctx:
            self.save(dict(nome=nome,revisao=rev,texto="{"))
        self.assertEqual(ctx.exception.code, 422)
        self.assertEqual(self.read(nome)["revisao"], rev)
        self.save(dict(nome=nome,revisao=rev,texto='{"estudo":"A"}'))
        self.assertEqual(json.loads(self.read(nome)["texto"]), {"estudo":"A"})
        nome = "sistema/cadastro_uhe.yaml"
        with self.assertRaises(HTTPError) as ctx:
            self.save(dict(nome=nome,revisao=self.read(nome)["revisao"],texto="{}"))
        self.assertEqual(ctx.exception.code, 403)
