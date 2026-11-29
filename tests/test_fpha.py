import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pyomo.environ as pyo

import read_data
import utils
from core.variaveis import _producao
from core.fpha import envoltoria, obter_cortes


class TestFPHA(unittest.TestCase):
    def test_discretizacao_individual_do_estudo(self):
        pasta = Path(__file__).resolve().parents[1]
        entradas = pasta / "Dados de Entrada"
        cadastro = utils.apply_modifs(read_data.ler_cadastro(pasta / "sistema" / "cadastro_uhe.yaml"),
                                      read_data.modif(entradas / "modifs.xlsx"))
        configuracao = read_data.parse_yaml(pasta / "sistema/dados_fpha.yaml")
        grade = configuracao["grade"]
        self.assertIn(1, grade)  # Camargos, reservatório de acumulação
        self.assertTrue({2, 44, 66, 291}.isdisjoint(grade))
        self.assertTrue({288, 314}.issubset(grade))
        self.assertEqual(configuracao["influencias"][288], {
            "turbinamento": 1, "vertimento": 1, "incrementais": {314: 0.07}, "defluencias": {314: 1},
        })
        for uhe in grade:
            dados = cadastro[uhe]
            with self.subTest(uhe=uhe):
                self.assertGreater(dados["VOLMAX"], dados["VOLMIN"])
                self.assertNotIn("FICT", dados["NOME"])
                self.assertGreater(dados["CONJ_MAQ"], 0)
                self.assertEqual(grade[uhe]["nv"], 2)
                self.assertEqual(grade[uhe]["nq"], 5)

    def test_geracao_mista_por_grupo(self):
        m = pyo.ConcreteModel()
        m.uhe = pyo.Set(initialize=[1, 2])
        m.len_vec = pyo.RangeSet(1, 2)
        m.T = pyo.RangeSet(1)
        m.uhe_fpha = pyo.Set(initialize=[1])
        m.geracao_fpha = pyo.Var([(1, 1)], m.T, initialize=7)
        m.maq = {(1, 1): 2, (1, 2): 0, (2, 1): 3, (2, 2): 1}
        m.q_maq = pyo.Var(m.uhe, m.len_vec, m.T, initialize=5)
        m.prod, m.pcv, m.jusmed = {2: 0.01}, {2: [90, 1]}, {2: 70}
        m.volmin, m.v_util = {2: 10}, {2: 10}
        m.tipo_perdas, m.perdas = {2: 2}, {2: 2}
        _producao(m)
        self.assertEqual(pyo.value(m.gh[1, 1]), 7)
        self.assertAlmostEqual(pyo.value(m.gh[2, 1]), 0.38 * 20)
        m.q_maq[2, 1, 1] = 0
        self.assertAlmostEqual(pyo.value(m.gh[2, 1]), 0.38 * 5)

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
