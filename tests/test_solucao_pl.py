import io
import unittest
from unittest.mock import patch

import pyomo.environ as pyo

from sincro.execucao.modos_execucao import (
    HighsDespacho,
    _solucionar
)


def problema():

    m = pyo.ConcreteModel()

    m.teto = pyo.Param(initialize=1, mutable=True)

    m.x = pyo.Var(bounds=(0, m.teto), initialize=.5)
    m.y = pyo.Var(domain=pyo.NonNegativeReals, initialize=5)

    m.power_bal = pyo.Constraint(
        expr=100 * m.x + 10 * m.y == 150
    )

    m.limite = pyo.Constraint(
        expr=(0, m.x + 10 * m.y, 300)
    )

    m.obj = pyo.Objective(expr=.1 * m.x + m.y + 7)

    m.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    m.rc = pyo.Suffix(direction=pyo.Suffix.IMPORT)

    return m


class SolucaoPLTest(unittest.TestCase):

    def test_resultados_e_partida_entre_pls(self):

        m = problema()

        solver = HighsDespacho(only_child_vars=True)

        for teto in (1., .8):

            m.teto.set_value(teto)

            self.assertEqual(
                _solucionar(solver, m, "simplex", io.StringIO()),
                "optimal"
            )

            self.assertAlmostEqual(m.x.value, teto)
            self.assertAlmostEqual(m.y.value, 15 - 10 * teto)
            self.assertAlmostEqual(pyo.value(m.obj), 22 - 9.9 * teto)
            self.assertAlmostEqual(m.dual[m.power_bal], .1)
            self.assertAlmostEqual(m.rc[m.x], -9.9)

    def test_falha_preserva_modelo(self):

        m = problema()
        m.dual[m.power_bal] = 3

        with patch.object(
            HighsDespacho,
            "solve",
            side_effect=RuntimeError("falha")
        ):
            with self.assertRaisesRegex(RuntimeError, "falha"):

                _solucionar(
                    HighsDespacho(),
                    m,
                    "simplex",
                    io.StringIO()
                )

        self.assertAlmostEqual(m.x.value, .5)
        self.assertEqual(m.dual[m.power_bal], 3)
        self.assertEqual(m.power_bal.lb, 150)

    def test_custo_futuro_em_unidades_monetarias(self):

        m = pyo.ConcreteModel()

        m.armazenamento = pyo.Var(bounds=(0, 4))
        m.fcf_mil = pyo.Var(domain=pyo.NonNegativeReals)

        m.future_cost = pyo.Constraint(
            expr=m.fcf_mil >= 60 - 2 * m.armazenamento
        )

        m.obj = pyo.Objective(
            expr=m.armazenamento + m.fcf_mil
        )

        self.assertEqual(
            _solucionar(
                HighsDespacho(),
                m,
                "simplex",
                io.StringIO()
            ),
            "optimal"
        )

        self.assertAlmostEqual(m.armazenamento.value, 4)
        self.assertAlmostEqual(m.fcf_mil.value, 52)
        self.assertAlmostEqual(pyo.value(m.obj), 56)