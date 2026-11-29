import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pyomo.environ as pyo

from core.model import build
from core.restricoes import create_hydro_constraints
from utils import draw_upstreams


class ModeloLinearTest(unittest.TestCase):
    def test_cascata_com_usina_intermediaria_fora_do_estudo(self):
        cadastro = {1: {"JUSANTE": 2}, 2: {"JUSANTE": 3}, 3: {"JUSANTE": 0}}
        with TemporaryDirectory() as pasta:
            destino = Path(pasta) / "cascatas.txt"
            draw_upstreams(cadastro, [1, 3], destino)
            self.assertEqual(destino.read_text(encoding="utf-8"), "1:\n1 (1) > 3 (3)\n\n")
            cadastro[3]["JUSANTE"] = 1
            with self.assertRaisesRegex(ValueError, "cabeceira"):
                draw_upstreams(cadastro, [1, 3], destino)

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
                regras = {8: {"EXPR": expr}}
                limites = {8: [(1, 1, 0, 10)]}
                if linear:
                    create_hydro_constraints(m, regras, limites)
                    self.assertEqual(m.RH_8[1].body.polynomial_degree(), 1)
                else:
                    with self.assertRaisesRegex(ValueError, "RH 8: expressão não linear"):
                        create_hydro_constraints(m, regras, limites)
