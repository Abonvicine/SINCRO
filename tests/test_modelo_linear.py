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


    def test_dominio_dos_fluxos_por_sentido_e_deficit(self):
        sist = dict(config=dict(PER_INI="01/01/2026 00:00", PER_FIM="01/01/2026 00:00",
                                HABILITA_UNSI=False, PROD_HIDR="CONSTANTE"),
                    tviag={}, uhe={}, uhe_init={}, ute_init={}, unsi={}, bomb={},
                    sub={1: {"TIPO": "REAL"}, 2: {"TIPO": "REAL"}},
                    interc={1: {"01>02": {"LIM": 0}}, 2: {"02>01": {"LIM": 125000}}})
        m = pyo.ConcreteModel()
        create_sets(m, sist)
        create_var(m, sist)
        hora = m.T.first()
        self.assertEqual(m.itc[1, 2, hora].bounds, (0, 0))
        self.assertEqual(m.itc[2, 1, hora].bounds, (0, 125000))
        self.assertEqual(m.df[1, hora].bounds, (0, None))

    def test_corte_fcf_exige_dimensao_e_coeficientes_finitos(self):
        for coef, erro in [
            ([1], "um coeficiente"),
            ([1, float("nan")], "reais finitos")
        ]:
            with self.subTest(coef=coef):

                m = pyo.ConcreteModel()
                m.T = pyo.RangeSet(1)
                m.uhe = [1, 2]

                m.volmin = {1: 0, 2: 0}
                m.volmax = {1: 100, 2: 100}

                cortes = {
                    "uhe": [1, 2],
                    "cuts": {
                        3: {
                            "rhs": 0,
                            "coef": coef
                        }
                    }
                }

                sist = {
                    "config": {
                        "HABILITA_FCF_ABATIMENTO_VIAGEM": False,
                        "HABILITA_FCF_AJUSTE_COEF": False
                    },
                    "cortes": cortes
                }

                with self.assertRaisesRegex(ValueError, erro):
                    create_future_cost_constraint(m, sist)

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
