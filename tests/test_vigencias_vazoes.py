import unittest
from unittest.mock import patch

import pandas as pd

from sincro.dados.read_data import vazoes


class VigenciasVazoesTest(unittest.TestCase):
    def ler(self, colunas, linhas):
        dados = pd.DataFrame(linhas, columns=colunas)
        with patch("sincro.dados.read_data.pd.read_excel", return_value=dados):
            return vazoes("vazoes.xlsx")

    def test_limites_inclusivos_lacunas_e_usinas_independentes(self):
        horas = pd.date_range("2026-01-01 22:00", periods=5, freq="h")
        registros = self.ler(["COD", "DATA_I", "DATA_F", "VAZ_INCR"], [
            (1, horas[4], horas[4], 0), (2, horas[0], horas[1], 8),
            (1, horas[0], horas[2], 5),
        ])
        self.assertEqual([(r["COD"], r["PER"], r["VAZ_INCR"]) for r in registros], [
            (1, horas[0], 5), (1, horas[1], 5), (1, horas[2], 5),
            (1, horas[4], 0), (2, horas[0], 8), (2, horas[1], 8),
        ])

    def test_rejeita_sobreposicao_inclusive_na_extremidade(self):
        a, b, c = pd.date_range("2026-01-01", periods=3, freq="h")
        with self.assertRaisesRegex(ValueError, "sobreposição.*UHE 7"):
            self.ler(["COD", "DATA_I", "DATA_F", "VAZ_DFL"], [(7, b, c, 4), (7, a, b, 4)])

    def test_per_legado_e_duplicado(self):
        hora = pd.Timestamp("2026-01-01")
        linha = (1, hora, 0)
        colunas = ["COD", "PER", "VAZ_DFL"]
        self.assertEqual(self.ler(colunas, [linha])[0]["PER"], hora)
        with self.assertRaisesRegex(ValueError, "sobreposição"):
            self.ler(colunas, [linha, linha])

    def test_rejeita_vigencia_incompleta_invertida_ou_fracionaria(self):
        hora = pd.Timestamp("2026-01-01")
        for fim in (pd.NaT, hora - pd.Timedelta(hours=1), hora + pd.Timedelta(minutes=30)):
            with self.subTest(fim=fim), self.assertRaises(ValueError):
                self.ler(["COD", "DATA_I", "DATA_F", "VAZ_INCR"], [(1, hora, fim, 5)])
