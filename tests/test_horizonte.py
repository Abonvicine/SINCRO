from datetime import datetime, timedelta
import unittest

from sincro.execucao.modos_execucao import _reduzir_horizonte


class HorizonteTest(unittest.TestCase):
    def test_recorte_das_series_e_do_historico(self):
        base = datetime(2026, 1, 1)
        horas = [base + timedelta(hours=i) for i in range(24)]
        registros = [{"PER": t} for t in horas]
        sistema = {
            "config": {"PER_INI": "01/01/2026 03:00"},
            "tviag": {"1>2": 2}, "demanda": dict.fromkeys(horas, 10),
            "vazoes": registros, "renovaveis": {"SUL": registros}, "defluencias": registros,
        }
        for validacao, fim_estudo, fim in ((False, 20, 20), (True, 20, 14), (True, 6, 6), (True, 3, 3)):
            with self.subTest(validacao=validacao, fim_estudo=fim_estudo):
                sistema["config"].update(MODO_VALIDACAO=validacao, PER_FIM=horas[fim_estudo].strftime("%d/%m/%Y %H:%M"))
                recorte = _reduzir_horizonte(sistema)
                self.assertEqual(list(recorte["demanda"]), horas[3:fim + 1])
                self.assertEqual(recorte["vazoes"], registros[3:fim + 1])
                self.assertEqual(recorte["renovaveis"]["SUL"], registros[3:fim + 1])
                self.assertEqual(recorte["defluencias"], registros[1:4])
                self.assertEqual(recorte["config"]["PER_FIM"], horas[fim].strftime("%d/%m/%Y %H:%M"))
