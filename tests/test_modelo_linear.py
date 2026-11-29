import unittest

import pyomo.environ as pyo

from core.model import build
from core.restricoes import create_hydro_constraints


class ModeloLinearTest(unittest.TestCase):
    def test_modo_de_producao_retirado(self):
        with self.assertRaisesRegex(ValueError, "CONSTANTE ou FPHA"):
            build({"config": {"PROD_HIDR": "LINEARIZADA"}})

    def test_restricoes_cadastradas(self):
        for expr, linear in (("2 * VARM(1) - VARM(1) / 3", True),
                             ("VARM(1) ** 2", False), ("1 / VARM(1)", False)):
            with self.subTest(expr=expr):
                m = pyo.ConcreteModel()
                m.T = pyo.Set(initialize=[1])
                m.v = pyo.Var([1], m.T)
                regras = {8: {"EXPR": expr, "PERMITE_FOLGA": False}}
                limites = {8: [(1, 1, 0, 10)]}
                if linear:
                    create_hydro_constraints(m, regras, limites)
                    self.assertEqual(m.RH_8[1].body.polynomial_degree(), 1)
                else:
                    with self.assertRaisesRegex(ValueError, "RH 8: expressão não linear"):
                        create_hydro_constraints(m, regras, limites)
