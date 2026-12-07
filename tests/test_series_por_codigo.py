from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

import pandas as pd

from sincro.dados.read_data import _tabela_horaria


class SeriesPorCodigoTest(TestCase):
    def tabela(self, intervalos):
        inicio = datetime(2026, 1, 1)
        registros = [(1, inicio + timedelta(hours=a), inicio + timedelta(hours=b), valor)
                     for a, b, valor in intervalos]
        dados = pd.DataFrame(registros, columns=["COD", "DATA_I", "DATA_F", "VALOR"])
        with patch("sincro.dados.series.pd.read_excel", return_value=dados):
            return _tabela_horaria("demanda.xlsx", {1: "Sudeste"}, (inicio, inicio + timedelta(hours=2)))

    def test_fronteira_exclusiva(self):
        self.assertEqual(self.tabela([(0, 2, 10), (2, 3, 20)])[1].tolist(), [10, 10, 20])

    def test_lacuna_e_sobreposicao(self):
        with self.assertRaisesRegex(ValueError, "falta valor"):
            self.tabela([(0, 1, 10), (2, 3, 20)])
        with self.assertRaisesRegex(ValueError, "sobrepostos"):
            self.tabela([(0, 2, 10), (1, 3, 20)])
