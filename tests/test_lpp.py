from datetime import datetime, timedelta
from pathlib import Path
import unittest

import pyomo.environ as pyo

from core.lpp import incluir_lpp, lpp_habilitada, vincular_series
from sincro.dados.read_data import ler_cadastro_restricoes


class TestLPP(unittest.TestCase):
    def test_ativacao_respeita_flag_geral_e_decks_anteriores(self):
        for geral in (True, False):
            config = {"HABILITA_RES_ELETR": geral}
            self.assertEqual(lpp_habilitada(config), geral)
            for flag in (True, False):
                self.assertEqual(lpp_habilitada(dict(config, HABILITA_RES_ELETR_LPP=flag)), geral and flag)
        with self.assertRaisesRegex(ValueError, "HABILITA_RES_ELETR_LPP"):
            lpp_habilitada(dict(config, HABILITA_RES_ELETR_LPP="false"))

    def test_duas_faixas_na_lpp_114(self):
        cadastro = ler_cadastro_restricoes(Path(__file__).resolve().parent
                                           / "dados/lpp_fronteiras.yaml")
        dados = dict(cadastro["LPP_114"], EXPR="INT(12,2)", CONTROLES=["0"] * 3)
        m = pyo.ConcreteModel()
        t = datetime(2026, 2, 1)
        fim = t + timedelta(hours=1)
        m.T = pyo.Set(initialize=[t])
        m.itc = pyo.Var([(12, 2)], m.T, initialize=0)
        vincular_series(m, {"CARGA_SIN": [(t, fim, 85000)], "DE_9": [(t, fim, 3000)]})
        incluir_lpp(m, {"LPP_114": dados})
        esperados = [c[1] for c in dados["CURVAS"][3]["CORTES"]]
        self.assertEqual([-pyo.value(c.body) for c in m.LPP_114.values()], esperados)

    def test_envoltoria_e_transicao_na_fronteira(self):
        cadastro = ler_cadastro_restricoes(Path(__file__).resolve().parent
                                           / "dados/lpp_fronteiras.yaml")
        dados = dict(cadastro["LPP_101"], EXPR="INT(11,1)",
                     CONTROLES=["INT(4,1)", "GERH(251)"])
        m = pyo.ConcreteModel()
        t = datetime(2026, 1, 1)
        u = t + timedelta(hours=1)
        fim = u + timedelta(hours=1)
        m.T = pyo.Set(initialize=[t, u])
        m.itc = pyo.Var([(11, 1), (4, 1)], m.T)
        m.gh = pyo.Var([251], m.T)
        vincular_series(m, {"CARGA_SIN": [(t, u, 75999), (u, fim, 76000)]})
        incluir_lpp(m, {"LPP_101": dados})
        self.assertEqual(len(m.LPP_101), 8)
        for hora in (t, u):
            m.itc[4, 1, hora].fix(5000)
            m.gh[251, hora].fix(1000)
        m.obj = pyo.Objective(expr=sum(m.itc[11, 1, h] for h in (t, u)), sense=pyo.maximize)
        result = pyo.SolverFactory("appsi_highs").solve(m)
        self.assertTrue(pyo.check_optimal_termination(result))
        self.assertAlmostEqual(pyo.value(m.itc[11, 1, t]), 4171)
        self.assertAlmostEqual(pyo.value(m.itc[11, 1, u]), 4371)
        with self.assertRaisesRegex(ValueError, "falta valor"):
            m.parametro_eletrico("CARGA_SIN", fim)

