import unittest
from datetime import datetime, timedelta

import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

from core.balancos import _balanco_eletrico
from core.sae import criar_sae


class ArmazenamentoTest(unittest.TestCase):
    def setUp(self):
        self.m = pyo.ConcreteModel()
        inicio = datetime(2026, 1, 1)
        self.horas = [inicio, inicio + timedelta(hours=1)]
        self.m.T = pyo.Set(initialize=self.horas, ordered=True)
        self.m.real = pyo.Set(initialize=[1, 2])
        self.dados = dict(NOME="Teste", SUBMERCADO=1, CAPACIDADE_MWH=20, INICIAL_PCT=25,
                          CARGA_MAX_MW=10, DESCARGA_MAX_MW=15, EFICIENCIA_DESCARGA_PCT=80)

    def test_carga_barata_e_descarga_no_pico(self):
        m = self.m
        h0, h1 = self.horas
        self.dados["LIMITES"] = [dict(INICIO="01/01/2026 01:00", FIM="01/01/2026 01:00",
                                      UNIDADE="%", MIN=25, MAX=100)]
        criar_sae(m, {3: self.dados})
        m.sub = [1, 2]
        m.flux = m.unsi = m.conj_uhe_bomb = []
        m.unsi_sub = {1: [], 2: []}
        m.maq_sub = {1: [], 2: []}
        m.ute_sub = {1: [1], 2: [2]}
        m.gt = pyo.Var(m.sub, m.T, domain=pyo.NonNegativeReals)
        m.df = pyo.Param(m.sub, m.T, default=0)
        m.demanda = pyo.Param(m.sub, m.T, default=10)
        _balanco_eletrico(m)
        m.obj = pyo.Objective(expr=sum(m.gt[s, h0] + 100 * m.gt[s, h1] for s in m.sub))
        Highs().solve(m)
        for t, esperado in [(h0, (10, 0, 15, -10, 20)), (h1, (0, 10, 5, 8, 2))]:
            obtido = [m.sae_carga[3,t], m.sae_descarga[3,t], m.sae_energia[3,t], m.sae_liquido[3,t], m.gt[1,t]]
            for valor, alvo in zip(obtido, esperado):
                self.assertAlmostEqual(pyo.value(valor), alvo)
            self.assertAlmostEqual(pyo.value(m.gt[2,t]), 10)

    def test_eficiencia_invalida(self):
        self.dados["EFICIENCIA_DESCARGA_PCT"] = 105
        with self.assertRaisesRegex(ValueError, "SAE 3"):
            criar_sae(self.m, {3: self.dados})

    def test_cadastro_vazio(self):
        criar_sae(self.m, {})
        self.assertEqual(len(self.m.sae_balanco), 0)
        self.assertEqual(list(self.m.sae_sub[1]), [])
