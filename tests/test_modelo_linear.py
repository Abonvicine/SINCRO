import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pyomo.environ as pyo
import pandas as pd
from pyomo.contrib.appsi.solvers import Highs
from sincro.dados.read_data import report

from core.model import build
from core.conjuntos import create_sets
from core.custos import create_future_cost_constraint
from core.restricoes import create_hydro_constraints
from core.variaveis import create_var
from sincro.dados.utils import draw_upstreams


class ModeloLinearTest(unittest.TestCase):

    def test_duais_em_reais_nos_relatorios(self):
        m = pyo.ConcreteModel()
        m.T = pyo.RangeSet(1)

        m.uhe = m.sub = m.real = [1]
        m.ute = m.flux = []

        m.gt_sub = pyo.Var(m.sub, m.T)
        m.v = pyo.Var(m.uhe, m.T)
        m.q = pyo.Var(
            m.uhe, m.T,
            domain=pyo.NonNegativeReals
        )

        m.demanda = {(1, 1): 10}
        m.v_meta = {1: 3}
        m.volmin = {1: 0}
        m.volmax = {1: 5}

        m.power_bal = pyo.Constraint(
            m.sub, m.T,
            rule=lambda m, s, t:
                m.gt_sub[s, t] == m.demanda[s, t]
        )

        m.hydro_bal = pyo.Constraint(
            m.uhe, m.T,
            rule=lambda m, u, t:
                m.v[u, t] + m.q[u, t] == 5
        )

        m.hydro_target = pyo.Constraint(
            m.uhe,
            rule=lambda m, u:
                m.v[u, 1] >= m.v_meta[u] + m.volmin[u]
        )

        m.obj = pyo.Objective(
            expr=(
                80 * m.gt_sub[1, 1]
                - 12 * m.q[1, 1]
            ) / 1000
        )

        m.dual = pyo.Suffix(
            direction=pyo.Suffix.IMPORT
        )

        solver = Highs()
        resultado = solver.solve(m)

        self.assertEqual(
            resultado.termination_condition.name,
            "optimal"
        )

        m.dual.update(solver.get_duals())

        for nome in (
            "afl", "quso", "qevap", "qmont", "u", "s",
            "dv", "b", "gh", "gh_sub", "itc_net", "df",
            "ren_tot", "ren_max_tot"
        ):
            setattr(m, nome, {(1, 1): 0})

        m.u = {(1, 1): pyo.value(m.q[1, 1]) / 0.0036}

        with TemporaryDirectory() as pasta:

            report(m, {"HABILITA_META_VARM": True}, pasta)

            for arquivo in (
                "cmo.xlsx",
                "balanco_submercado.xlsx"
            ):
                dados = pd.read_excel(Path(pasta) / arquivo)
                self.assertAlmostEqual(dados.at[0, "cmo"], 80)

            agua = pd.read_excel(
                Path(pasta) / "valor_agua.xlsx",
                sheet_name="Horario"
            )

            terminal = pd.read_excel(
                Path(pasta) / "valor_agua.xlsx",
                sheet_name="Terminal"
            )

            self.assertAlmostEqual(
                agua.at[0, "dual_balanco"], -12
            )

            self.assertAlmostEqual(
                agua.at[0, "valor_agua"], 12
            )

            self.assertAlmostEqual(
                agua.at[0, "custo_oportunidade"], 12
            )

            self.assertAlmostEqual(
                terminal.at[0, "custo_marginal_meta"], 12
            )
