import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pyomo.environ as pyo

from sincro.checkout import avaliar, declaracoes
from sincro.cli import main
from sincro.execucao import modos_execucao
from tests.test_ciclos_relaxacao import caso


class CheckoutTest(TestCase):
    def test_solucao_final_contra_declaracao_original(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(initialize=4)
        m.RE = pyo.Constraint(expr=(0, m.x, 3))
        m.RE.origem = "elec_res"
        m.r = pyo.Constraint(expr=m.x >= 2)
        m.r.classe_checkout = "LPP"
        m.off = pyo.Constraint(expr=m.x >= 10)
        m.off.deactivate()
        originais = declaracoes(m)
        m.RE.set_value(m.x <= 5)
        m.x.set_value(4.5)
        resultado = avaliar(m, originais, 1e-6)
        self.assertEqual(resultado["total"], {"Elétricas declaradas": 1, "LPP": 1})
        falha, = resultado["ocorrencias"]["Elétricas declaradas"]
        self.assertEqual((falha["lado"],falha["realizado"],falha["limite"],falha["desvio"]),
                         ("LSUP",4.5,3,1.5))
        m.x.set_value(3.0000001)
        self.assertFalse(avaliar(m, originais, 1e-6)["ocorrencias"])

    def test_checkout_cli_usa_despacho_final_com_e_sem_folgas(self):
        for manter in (True, False):
            with self.subTest(manter=manter), TemporaryDirectory() as tmp:
                pasta = Path(tmp)
                m, sis = caso()
                sis["config"].update(SEQUENCIA_EXECUCAO="DIRETO", NUMERO_THREADS=0,
                                     HABILITA_FOLGAS_ULTIMO_PL=manter)
                (pasta/"config.json").write_text(json.dumps(sis["config"]),encoding="utf8")
                (pasta/"saidas").mkdir()
                with (pasta/"saidas/inviab.log").open("w", encoding="utf8") as eventos, \
                     patch.object(modos_execucao.model, "build", return_value=m), \
                     patch.object(modos_execucao.read_data, "report"):
                    modos_execucao._resolver(sis, pasta, io.StringIO(), eventos)
                saida = io.StringIO()
                with redirect_stdout(saida), patch.object(modos_execucao, "_resolver", side_effect=AssertionError):
                    self.assertEqual(main(["-checkout", tmp]), 2)
                for classe in ("FPHA", "Elétricas declaradas", "Balanço elétrico"):
                    self.assertIn(f"{classe}: 0 atendidas, 1 violadas", saida.getvalue())

    def test_execucao_incompleta(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta/"config.json").write_text("{}",encoding="utf8")
            (pasta/"saidas").mkdir()
            (pasta/"saidas/inviab.log").write_text('{"evento":"inicio"}\n',encoding="utf8")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(["-checkout", tmp]), 1)
