import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

import modos_execucao as execucao
from core.diagnostico import abrir_folgas, aplicar_relaxacoes


def caso():
    m = pyo.ConcreteModel()
    m.uhe = pyo.Set(initialize=[])
    m.x = pyo.Var(bounds=(1, 1))
    m.power_bal = pyo.Constraint(expr=m.x == 3)
    m.limites_fpha = pyo.Constraint(expr=m.x <= 0)
    m.RE_7 = pyo.Constraint(expr=(2, m.x, 4))
    m.pen_fisica = pyo.Expression(expr=0)
    m.pen_slack = pyo.Expression(expr=0)
    m.ct = m.cdef = m.pen_vert = m.fcf = 0
    m.obj = pyo.Objective(expr=(m.pen_fisica + m.pen_slack) / 1000)
    sistema = {
        "config": {"SOLVER": "appsi_highs", "PER_INI": "01/01/2026 00:00",
                   "PER_FIM": "01/01/2026 00:00", "SALVAR_MODELO_TXT": False},
        "demanda": {}, "vazoes": [], "defluencias": [], "renovaveis": {}, "tviag": {},
        "penalidades": {"DEFICIT": 10, "FATOR_FOLGA_FISICA": 100, "FOLGA_OPERATIVA": 5},
        "elec_res": {7: {"CUSTO_FOLGA": 7}},
    }
    return m, sistema


class CicloRelaxacaoTest(unittest.TestCase):
    def test_folgas_no_ultimo_pl_penalizam_apenas_desvio_adicional(self):
        m, sistema = caso()
        sistema["config"].update(HABILITA_FOLGAS_ULTIMO_PL=True, NUMERO_THREADS=0)
        m.teto = pyo.Param(initialize=16, mutable=True)
        m.RH_8 = pyo.Constraint(expr=32*m.x <= m.teto)
        m.qmax_maq = pyo.Param(initialize=1, mutable=True)
        eventos = io.StringIO()
        with patch.object(execucao.model, "build", return_value=m), \
             patch.object(execucao, "recalcular_limites", return_value=({}, 0)), \
             patch.object(execucao, "_atualizar_engolimento",
                          side_effect=lambda *_: m.teto.set_value(8) if hasattr(m, "ajustes_balancos") else None), \
             patch.object(execucao.read_data, "report"):
            execucao._resolver(sistema, Path("."), io.StringIO(), eventos)
        registros = list(map(json.loads, eventos.getvalue().splitlines()))
        self.assertEqual([e["etapa"] for e in registros if e["evento"] == "etapa"],
                         ["fisicas", "eletricas", "hidraulicas", "com_folgas"])
        self.assertAlmostEqual(registros[-2]["folgas_operativas"], 8 * 5, places=4)
        self.assertAlmostEqual(registros[-2]["folgas_fisicas"], 0, places=4)

    def test_transfere_apenas_desvios_e_remove_variaveis(self):
        m, sistema = caso()
        abrir_folgas(m, sistema)
        Highs().solve(m)
        self.assertEqual(pyo.value(m.pen_fisica), 3000)
        self.assertEqual(pyo.value(m.pen_slack), 7)
        aplicar_relaxacoes(m, lambda *args: None)
        self.assertEqual(m.power_bal.lb, 1)
        self.assertEqual(m.limites_fpha.ub, 1)
        self.assertEqual((m.RE_7.lb, m.RE_7.ub), (1, 4))
        self.assertEqual(list(m.component_objects(pyo.Var)), [m.x])
        Highs().solve(m)
        self.assertEqual(pyo.value(m.obj), 0)

    def test_quatro_etapas_e_atualizacoes_entre_pls(self):
        m, sistema = caso()
        m.RH_8 = pyo.Constraint(expr=32*m.x <= 16)
        m.RH_9 = pyo.Constraint(expr=m.x <= 4)
        m.qmax_maq = pyo.Param(initialize=2, mutable=True)
        sistema["config"]["NUMERO_THREADS"] = 0
        fases = []
        original = execucao._solucionar

        def resolver(solver, modelo, metodo, log):
            fases.append((m.RE_7.active, m.RH_8.active, hasattr(m, "folgas")))
            return original(solver, modelo, metodo, log)

        eventos = io.StringIO()
        with patch.object(execucao.model, "build", return_value=m), \
             patch.object(execucao, "_solucionar", side_effect=resolver), \
             patch.object(execucao, "recalcular_limites", return_value=({}, 0)) as recalcular, \
             patch.object(execucao.read_data, "report") as relatorio:
            execucao._resolver(sistema, Path("."), io.StringIO(), eventos)
            relatorio.assert_called_once()
        self.assertEqual(fases, [(False, False, True), (True, False, True),
                                 (True, True, True), (True, True, False)])
        self.assertEqual(recalcular.call_count, 3)
        registros = list(map(json.loads, eventos.getvalue().splitlines()))
        self.assertEqual(registros[-1]["violacoes"], 4)
        rh = next(e for e in registros if e.get("restricao") == "RH_8")
        self.assertAlmostEqual(rh["ajuste"], 16)
        self.assertEqual(m.RH_8.ub, 1)
        self.assertEqual(m.RH_9.ub, 4)
        self.assertEqual(pyo.value(m.obj), 0)
