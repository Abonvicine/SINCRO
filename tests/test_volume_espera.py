from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd
import pyomo.environ as pyo

from core.balancos import create_operative_constraints
from sincro.conversores.decomp import SERIES, planilha
from sincro.dados.alteracoes import Cadastro, COLUNAS
from sincro.dados.cheias import limites_volume_espera


class ControleCheiasTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.horas = list(pd.date_range("2026-01-01", periods=4, freq="h"))
        self.base = {1: dict(VOLMIN=20, VOLMAX=120), 2: dict(VOLMIN=50, VOLMAX=50)}

    def carregar(self, alteracoes, declaradas, linhas):
        a, _, _, d = self.horas
        arq = self.pasta / "alterar_hidro.xlsx"
        planilha(arq, "ALTERACOES", COLUNAS, alteracoes)
        cad = Cadastro(self.base, arq, a, d)
        ve = self.pasta / "volume_espera.xlsx"
        planilha(ve, "Series", SERIES, linhas)
        return limites_volume_espera(declaradas, ve, cad, self.base, (a, d))

    def test_limite_fisico_e_vigencia_no_modelo(self):
        a, b, c, d = self.horas
        tetos = self.carregar([[1, "VOLMIN", b, b, 40], [1, "VOLMAX", b, b, 240]], {1: {}},
                              [[1, a, c, 80], [1, c, d, 0]])
        m = pyo.ConcreteModel()
        m.uhe, m.T = [1, 2], self.horas
        m.v = pyo.Var(m.uhe, m.T)
        m.engolimento_por_cortes = False
        m.ute = m.len_vec = []
        m.volmin = {u: v["VOLMIN"] for u, v in self.base.items()}
        m.volmax = {u: v["VOLMAX"] for u, v in self.base.items()}
        create_operative_constraints(m, {"volume_espera": tetos, "config": {"HABILITA_META_VARM": False}})
        self.assertEqual({k: r.ub for k, r in m.volume_espera.items()},
                         {(1, a): 100, (1, b): 200, (1, c): 20})

    def test_fio_dagua_apos_alteracoes(self):
        a, b, c, d = self.horas
        with self.assertRaisesRegex(ValueError, "UHE 1 a fio d'água"):
            self.carregar([[1, "VOLMAX", c, c, 20]], {1: {}}, [[1, a, d, 80]])
        with self.assertRaisesRegex(ValueError, "UHE 2 a fio d'água"):
            self.carregar([], {2: {}}, [[2, a, d, 100]])
        tetos = self.carregar([[2, "VOLMAX", a, d, 150]], {2: {}}, [[2, a, b, 100]])
        self.assertEqual(tetos, {(2, a): 150})

    def test_planilha_exige_declaracao_e_percentual_valido(self):
        a, b, *_ = self.horas
        for cad, valor in (({}, 80), ({1: {}}, 101), ({1: {}}, -1)):
            with self.subTest(cad=cad, valor=valor), self.assertRaises(ValueError):
                self.carregar([], cad, [[1, a, b, valor]])
