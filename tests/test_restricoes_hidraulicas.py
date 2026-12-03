from datetime import datetime, timedelta
import unittest

import pyomo.environ as pyo

from core.restricoes import FLAGS_HIDRO, create_hydro_constraints, tipos_hidro_habilitados


class RestricoesHidraulicas48h(unittest.TestCase):
    def setUp(self):
        self.horas = [datetime(2026, 1, 1) + timedelta(hours=i) for i in range(48)]
        self.m = pyo.ConcreteModel()
        self.m.T = pyo.Set(initialize=self.horas)
        self.m.qd = pyo.Var([1], self.m.T, bounds=(0, 100))

    def incluir(self, tipo, periodos, **dados):
        cadastro = {1: dict(TIPO=tipo, EXPR="QDEF(1)", **dados)}
        limites = {1: [(self.horas[a], self.horas[b], inf, sup) for a, b, inf, sup in periodos]}
        create_hydro_constraints(self.m, cadastro, limites)

    def otimizar(self, expr, sentido=pyo.maximize):
        self.m.obj = pyo.Objective(expr=expr, sense=sentido)
        resultado = pyo.SolverFactory("appsi_highs").solve(self.m)
        pyo.assert_optimal_termination(resultado)
        return pyo.value(self.m.obj)

    def q(self, i):
        return self.m.qd[1, self.horas[i]]

    def test_limite_em_cada_hora(self):
        self.incluir("LIMITE", [(0, 47, 4, 10)])
        self.assertEqual(len(self.m.RH_1), 48)
        self.assertAlmostEqual(self.otimizar(self.q(47) - self.q(0)), 6)

    def test_variacao_com_vi_zero(self):
        self.incluir("VARIACAO", [(0, 47, -2, 3)], VI=0)
        self.assertEqual(len(self.m.RH_1), 48)
        self.assertAlmostEqual(self.otimizar(self.q(1)), 6)

    def test_variacao_sem_vi_e_reinicio_da_vigencia(self):
        self.incluir("VARIACAO", [(0, 1, -2, 3), (24, 47, -2, 3)])
        self.assertEqual(len(self.m.RH_1), 25)
        self.assertAlmostEqual(self.otimizar(self.q(0) + self.q(23) - self.q(24)), 102)

    def test_media_por_vigencia(self):
        self.incluir("MEDIA", [(0, 23, None, 10), (24, 47, 20, None)])
        self.assertEqual(len(self.m.RH_1), 2)
        for i in range(3, 24):
            self.q(i).fix(0)
        primeira = sum(self.q(i) for i in range(24))
        segunda = sum(self.q(i) for i in range(24, 48))
        self.assertAlmostEqual(self.otimizar(primeira - segunda), 240 - 480)

    def test_flags_independentes(self):
        cadastro = {tipo: dict(TIPO=tipo, EXPR="QDEF(1)") for tipo in FLAGS_HIDRO}
        limites = {tipo: [(self.horas[0], self.horas[-1], 0, 10)] for tipo in cadastro}
        for tipo, flag in FLAGS_HIDRO.items():
            with self.subTest(tipo=tipo):
                m = self.m.clone()
                create_hydro_constraints(m, cadastro, limites, tipos_hidro_habilitados({flag: True}))
                self.assertEqual([c.name for c in m.component_objects(pyo.Constraint)], [f"RH_{tipo}"])
