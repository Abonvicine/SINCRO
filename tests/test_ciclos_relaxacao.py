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
        "config": {"SOLVER": "appsi_highs", "PER_INI": "", "PER_FIM": "", "SALVAR_MODELO_TXT": False},
        "penalidades": {"DEFICIT": 10, "FATOR_FOLGA_FISICA": 100, "FOLGA_OPERATIVA": 5},
        "elec_res": {7: {"CUSTO_FOLGA": 7}},
    }
    return m, sistema


class CicloRelaxacaoTest(unittest.TestCase):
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

    def test_reabre_com_limites_acumulados_e_respeita_maximo(self):
        for maximo in (1, 2):
            with self.subTest(maximo=maximo):
                m, sistema = caso()
                sistema["config"]["MAX_CICLOS_RELAXACAO"] = maximo
                fases = []
                def resolver(solver, modelo, metodo, log):
                    self.assertEqual(metodo, "hipo")
                    fases.append(hasattr(modelo, "folgas"))
                    if len(fases) == 2:
                        self.assertEqual(modelo.RE_7.lb, 1)
                        return "infeasible"
                    Highs().solve(modelo)
                    return "optimal"
                eventos = io.StringIO()
                with patch.object(execucao.model, "build", return_value=m), \
                     patch.object(execucao, "_criar_solver"), \
                     patch.object(execucao, "_resolver_com_engolimento", side_effect=resolver), \
                     patch.object(execucao.read_data, "report") as relatorio:
                    execucao._resolver(sistema, Path("."), io.StringIO(), eventos)
                    self.assertEqual(relatorio.call_count, 1 if maximo == 1 else 3)
                self.assertEqual(fases, [True, False] * maximo)
                resumo = json.loads(eventos.getvalue().splitlines()[-1])
                self.assertEqual(resumo["violacoes"], 3)
                self.assertEqual(resumo["ciclo"], maximo)
                self.assertEqual(resumo["tentativa"], "com_folgas" if maximo == 1 else "sem_folgas")
                parcelas = json.loads(eventos.getvalue().splitlines()[-2])
                self.assertEqual(parcelas["folgas_fisicas"], 3000 if maximo == 1 else 0)
                self.assertEqual(parcelas["folgas_operativas"], 7 if maximo == 1 else 0)
