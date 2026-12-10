import io
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pyomo.environ as pyo

from core.diagnostico import abrir_folgas, aplicar_relaxacoes
from core.restricoes import (create_electrical_constraints, create_hydro_constraints,
                             validar_cadastros_restricoes)
from sincro.execucao.modos_execucao import HighsDespacho, _etapa_componente, _solucionar
from sincro.dados.read_data import ler_cadastro_restricoes, ler_limites


class CadastroEPartidaTest(unittest.TestCase):
    def test_dois_pls_48h(self):
        for metodo in ("simplex", "hipo"):
            with self.subTest(metodo=metodo):
                self.dois_pls(metodo)

    def dois_pls(self, metodo):
        m = pyo.ConcreteModel()
        horas = [datetime(2026, 11, 1) + timedelta(hours=i) for i in range(48)]
        m.T = pyo.Set(initialize=horas)
        m.gh = pyo.Var([1], m.T, bounds=(1, 1))
        hid = "RE_hidráulica"
        ele = "OPERUH rede.2"
        periodo = (horas[0], horas[-1])
        create_hydro_constraints(m, {hid: {"EXPR": "GHID(1)", "CUSTO_FOLGA": 8}},
                                 {hid: [(*periodo, 2, None)]})
        create_electrical_constraints(m, {ele: {"EXPR": "GERH(1)"}}, {ele: [(*periodo, None, 0)]})
        self.assertEqual({c.codigo: _etapa_componente(c) for c in m.component_objects(pyo.Constraint)},
                         {hid: 3, ele: 2})
        m.pen_fisica = pyo.Expression(expr=0)
        m.pen_slack = pyo.Expression(expr=0)
        m.obj = pyo.Objective(expr=(m.pen_slack + m.pen_fisica)/1000)
        abrir_folgas(m, {"penalidades": {"DEFICIT": 11, "FOLGA_OPERATIVA": 5}})
        solver = HighsDespacho(only_child_vars=True)
        log = io.StringIO()
        self.assertEqual(_solucionar(solver, m, metodo, log), "optimal")
        self.assertAlmostEqual(pyo.value(m.obj)*1000, (8+11)*48)
        base_disponivel = solver._solver_model.getBasis().valid
        if metodo == "simplex":
            self.assertTrue(base_disponivel)
        ajustes = []
        self.assertEqual(aplicar_relaxacoes(m, lambda *args: ajustes.append(args)), 96)
        self.assertEqual({(r.parent_component().origem, round(d), custo) for r,d,custo,_,_ in ajustes},
                         {("hidr_res", -1, 8), ("elec_res", 1, 11)})
        self.assertFalse(hasattr(m, "folgas"))
        self.assertEqual(_solucionar(solver, m, metodo, log), "optimal")
        self.assertEqual(solver.base_recuperada, base_disponivel)
        self.assertAlmostEqual(pyo.value(m.obj), 0)
        for r in m.component_data_objects(pyo.Constraint):
            self.assertGreaterEqual(r.lslack(), -1e-8)
            self.assertGreaterEqual(r.uslack(), -1e-8)

    def test_folgas_especificas_e_conversao_de_unidades(self):

        from core.penalidades import calcular_referencias

        m = pyo.ConcreteModel()
        m.x = pyo.Var(bounds=(0, 0))
        m.fcf_mil = pyo.Var(domain=pyo.NonNegativeReals)
        m.hydro_bal = pyo.Constraint(expr=m.x == 0.0036)
        m.hydro_target = pyo.Constraint(expr=m.x >= 2)
        m.limites_fpha = pyo.Constraint(expr=m.x <= -3)
        m.future_cost = pyo.Constraint(
            [1], rule=lambda m, i: m.fcf_mil >= 4 + m.x
        )
        m.pen_slack = pyo.Expression(expr=0)
        m.pen_fisica = pyo.Expression(expr=0)
        m.obj = pyo.Objective(
            expr=m.fcf_mil + (m.pen_slack + m.pen_fisica) / 1000
        )

        penalidades = dict(
            DEFICIT=10,
            FOLGA_OPERATIVA=5,
            VIOLACAO_FPHA=85000,
            VIOLACAO_META_VOLUME=6000
        )

        referencias = calcular_referencias(penalidades, 1.0)

        abrir_folgas(m, {"penalidades": penalidades}, referencias=referencias)

        # Duas folgas no balanço hídrico,
        # uma na meta e uma na FPHA.
        self.assertEqual(len(m.folgas), 4)

        # Nenhum corte da FCF recebe folga.
        self.assertTrue(
            all(
                r.parent_component() is not m.future_cost
                for r, *_ in m.linhas_com_folga
            )
        )

        solver = HighsDespacho()

        self.assertEqual(
            _solucionar(solver, m, "simplex", io.StringIO()),
            "optimal"
        )

        self.assertAlmostEqual(pyo.value(m.pen_fisica),300 + 3 * 85000)
        self.assertAlmostEqual(pyo.value(m.pen_slack), 2 * 6000)
        self.assertAlmostEqual(pyo.value(m.fcf_mil), 4)

        ajustes = []

        quantidade = aplicar_relaxacoes(
            m, lambda *args: ajustes.append(args)
        )

        self.assertEqual(quantidade, 3)

        self.assertEqual(
            _solucionar(solver, m, "simplex", io.StringIO()),
            "optimal"
        )

        self.assertAlmostEqual(pyo.value(m.fcf_mil), 4)
        self.assertAlmostEqual(pyo.value(m.obj), 4)

    def test_colisoes(self):
        with TemporaryDirectory() as temp:
            pasta = Path(temp)
            cadastro = pasta / "restricoes_hidraulicas.yaml"
            cadastro.write_text("A: {}\nA: {}\n", encoding="utf8")

            with self.assertRaisesRegex(ValueError, "linha 2"):
                ler_cadastro_restricoes(cadastro)

            xlsx = pasta / "restricoes_eletricas.xlsx"

            linha = dict(
                COD="001",
                DATA_I=datetime(2026, 1, 1),
                DATA_F=datetime(2026, 1, 2),
                LINF=1,
                LSUP=None
            )

            pd.DataFrame([linha, linha]).to_excel(
                xlsx, sheet_name="LIM", index=False
            )

            with self.assertRaisesRegex(ValueError, "vigência duplicada"):
                ler_limites(xlsx, {"001": {}})

        sistema = {
            "hidr_res": {"A": {"EXPR": "GHID(1)"}},
            "elec_res": {"A": {"EXPR": "GERH(1)"}}
        }

        with self.assertRaisesRegex(ValueError, "COD.*repetido"):
            validar_cadastros_restricoes(sistema)

        sistema["elec_res"] = {"B": {"EXPR": "GERH(1)"}}

        sistema.update(
            hidr_res_limites={"A": [(1, 48, None, 3)]},
            elec_res_limites={"B": [(1, 48, None, 3)]}
        )

        with self.assertRaisesRegex(ValueError, "Restrição duplicada"):
            validar_cadastros_restricoes(sistema)

        sistema["elec_res_limites"]["B"] = [(49, 96, None, 3)]

        validar_cadastros_restricoes(sistema)