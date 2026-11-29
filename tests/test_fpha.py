import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

import read_data
import utils
from core.fpha import envoltoria, obter_cortes


class TestFPHA(unittest.TestCase):
    def test_discretizacao_individual_do_estudo(self):
        pasta = Path(__file__).resolve().parents[1]
        entradas = pasta / "Dados de Entrada"
        cadastro = utils.apply_modifs(read_data.ler_cadastro(entradas / "cadastro_uhe.xlsx"),
                                      read_data.modif(entradas / "modifs.xlsx"))
        grade = read_data.parse_yaml(pasta / "sistema/dados_fpha.yaml")["grade"]
        self.assertEqual(grade.keys(), cadastro.keys())
        for uhe, dados in cadastro.items():
            with self.subTest(uhe=uhe):
                self.assertEqual(grade[uhe]["nv"], 2 if dados["VOLMAX"] > dados["VOLMIN"] else 1)
                self.assertEqual(grade[uhe]["nq"], 5)

    def test_envoltoria_com_volume_fixo_e_trecho_nao_concavo(self):
        q = np.array([0., 1., 2., 3.])
        gh = np.array([[0., 4., 5., 8.]])
        planos = envoltoria(np.array([100.]), q, gh)
        teto = np.min(planos[:, :1] + 100 * planos[:, 1:2] + q * planos[:, 2:3], axis=0)
        np.testing.assert_allclose(teto, [0, 4, 6, 8])

    def test_grade_coplanar(self):
        v = np.array([90., 100., 110.])
        q = np.array([0., 2., 4.])
        gh = np.tile(0.5 * q, (len(v), 1))
        np.testing.assert_allclose(envoltoria(v, q, gh), [[0, 0, 0.5]], atol=1e-12)

    def test_reuso_exige_mesmas_entradas_e_coeficientes_integros(self):
        with TemporaryDirectory() as pasta, patch("core.fpha.construir") as construir:
            arquivo = Path(pasta) / "cortes.json"
            construir.return_value = {"planos": [[0, 0, 0.5, 0]]}
            dados = {"1": {"rho": 0.009}}
            esperado = obter_cortes(dados, arquivo, True)
            self.assertEqual(esperado, obter_cortes(dados, arquivo, True))
            self.assertEqual(construir.call_count, 1)
            dados["1"]["rho"] = 0.008
            obter_cortes(dados, arquivo, True)
            self.assertEqual(construir.call_count, 2)
            editado = json.loads(arquivo.read_text())
            editado["usinas"]["1"]["planos"] = []
            arquivo.write_text(json.dumps(editado))
            self.assertEqual(esperado, obter_cortes(dados, arquivo, True))
            self.assertEqual(construir.call_count, 3)
            obter_cortes(dados, arquivo, False)
            self.assertEqual(construir.call_count, 4)
