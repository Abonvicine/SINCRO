"""Ensaios com o solver persistente e modelos pequenos, sem depender de decks."""
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import pyomo.environ as pyo

from core.folgas_adaptativas import FolgasAdaptativas, estrategia_folgas
from sincro.execucao import modos_execucao as execucao


def exemplo(oferta=10, demanda=10, minimo=0, capacidade=20, bomba=0):
    m = pyo.ConcreteModel()
    m.uhe = []
    m.pen_fisica = pyo.Expression(expr=0)
    m.pen_slack = pyo.Expression(expr=0)
    m.gt = pyo.Var([1], bounds=(0, capacidade))
    m.b = pyo.Var([1], bounds=(0, 10))
    m.v = pyo.Var([1], domain=pyo.NonNegativeReals)
    m.q_maq = pyo.Var([1], bounds=(0, 15))
    m.df = pyo.Var([1], domain=pyo.NonNegativeReals)
    m.minimo_termico = pyo.Constraint([1], rule=lambda m,i: m.gt[i] >= minimo)
    m.minimo_bomba = pyo.Constraint([1], rule=lambda m,i: m.b[i] >= bomba)
    m.vol_limits = pyo.Constraint([1], rule=lambda m,i: (5, m.v[i], 10))
    m.q_limits = pyo.Constraint([1], rule=lambda m,i: m.q_maq[i] <= 12)
    m.hydro_bal = pyo.Constraint([1], rule=lambda m,i: m.v[i] + m.q_maq[i] == oferta)
    m.power_bal = pyo.Constraint([1], rule=lambda m,i: m.gt[i] + m.df[i] == demanda)
    m.obj = pyo.Objective(expr=(m.gt[1] + m.b[1] + 10*m.df[1] + m.pen_fisica + m.pen_slack) / 1000)
    for comp in (m.hydro_bal, m.vol_limits, m.q_limits, m.minimo_bomba):
        comp.custo_folga = 50
    s = dict(config=dict(SOLVER="appsi_highs", METODO_LP="simplex", NUMERO_THREADS=0,
                         PER_INI="01/01/2026 00:00", PER_FIM="01/01/2026 00:00",
                         ESTRATEGIA_FOLGAS="ADAPTATIVA", SEQUENCIA_EXECUCAO="DIRETO",
                         TOL_RELAXACAO=1e-7, TOL_VIABILIDADE_PRIMAL=1e-7),
             penalidades={"DEFICIT": 10}, tviag={}, vazoes=[], defluencias=[], demanda={}, renovaveis={})
    return m, s


def executar(m, s):
    eventos = io.StringIO()
    with patch.object(execucao.model, "build", return_value=m):
        resultado = execucao._resolver(s, Path("."), io.StringIO(), eventos, apenas_checkout=True)
    tentativas = [e for e in map(json.loads, eventos.getvalue().splitlines()) if e["evento"] == "tentativa_folgas"]
    return tentativas, resultado


class FolgasAdaptativasTest(unittest.TestCase):
    def test_configuracao(self):
        self.assertEqual(estrategia_folgas({}), "COMPLETA")
        with self.assertRaisesRegex(ValueError, "ESTRATEGIA_FOLGAS"):
            estrategia_folgas({"ESTRATEGIA_FOLGAS": "invalida"})

    def test_rigido_sem_folgas(self):
        m, s = exemplo(minimo=4, bomba=2)
        tentativas, resultado = executar(m, s)
        self.assertEqual([e["folgas"] for e in tentativas], [0])
        self.assertEqual(m.gt[1].bounds, (4, 20))
        self.assertEqual(m.b[1].bounds, (2, 10))
        self.assertEqual(m.v[1].bounds, (5, 10))
        self.assertEqual(m.q_maq[1].bounds, (0, 12))
        self.assertFalse(m.vol_limits[1].active)
        self.assertFalse(hasattr(m, "folgas"))
        self.assertFalse(resultado["ocorrencias"])

    def test_minimo_incompativel_local(self):
        m, s = exemplo(minimo=12, capacidade=10, bomba=1)
        tentativas, resultado = executar(m, s)
        self.assertEqual([e["nivel"] for e in tentativas], ["2_local"])
        self.assertEqual(tentativas[0]["folgas"], 1)
        self.assertEqual(m.b[1].lb, 1)
        self.assertAlmostEqual(m.gt[1].value, 10)
        self.assertAlmostEqual(resultado["ocorrencias"]["Térmicas"][0]["desvio"], 2)

    def test_recupera_minimo_e_falta_de_agua(self):
        m, s = exemplo(oferta=3, minimo=14)
        tentativas, resultado = executar(m, s)
        self.assertEqual([e["nivel"] for e in tentativas], ["1", "2"])
        self.assertEqual(tentativas[1]["folgas"], 3)
        self.assertAlmostEqual(m.gt[1].value, 10, places=5)
        self.assertAlmostEqual(m.ajustes_balancos["hydro_bal", 1], 2)
        self.assertTrue(resultado["ocorrencias"])

    def test_excesso_hidrico_exige_emergencia(self):
        m, s = exemplo(oferta=30)
        tentativas, _ = executar(m, s)
        self.assertEqual([e["termino"] for e in tentativas], ["infeasible", "infeasible", "optimal"])
        self.assertEqual(m.q_maq[1].bounds, (0, 15))
        self.assertEqual(m.v[1].bounds, (0, None))
        self.assertTrue(m.vol_limits[1].active)
        self.assertFalse(hasattr(m, "folgas"))

    def test_excesso_eletrico_e_folgas_no_ultimo_pl(self):
        m, s = exemplo(demanda=-2)
        s["config"]["HABILITA_FOLGAS_ULTIMO_PL"] = True
        tentativas, _ = executar(m, s)
        self.assertEqual([e["nivel"] for e in tentativas], ["1", "2"])
        self.assertAlmostEqual(pyo.value(m.pen_fisica), 1000)
        self.assertTrue(hasattr(m, "folgas"))

    def test_sequencial(self):
        m, s = exemplo(minimo=12)
        s["config"]["SEQUENCIA_EXECUCAO"] = "SEQUENCIAL"
        tentativas, _ = executar(m, s)
        self.assertEqual([e["nivel"] for e in tentativas], ["1", "1", "2", "2"])
        self.assertFalse(hasattr(m, "folgas"))

    def test_lados_reavaliados_apos_recuperacao(self):
        m, s = exemplo(minimo=5)
        m.rh = pyo.Constraint(expr=(-20, -m.gt[1], -3))
        m.rh.custo_folga = 1
        p = FolgasAdaptativas(m,s)
        p.incluir([m.minimo_termico, m.rh])
        self.assertEqual(len(m.folgas), 0)
        p.avancar()
        self.assertEqual(len(m.folgas), 2)

    def test_erro_numerico_nao_flexibiliza(self):
        m, s = exemplo()
        m.metodo_ultimo_pl = "simplex"
        with patch.object(execucao, "_solucionar", return_value="unknown") as chamada:
            with self.assertRaisesRegex(RuntimeError, "unknown"):
                executar(m,s)
        chamada.assert_called_once()

    def test_bomba_incompativel_local(self):
        m, s = exemplo(minimo=4, bomba=13)
        tentativas, resultado = executar(m, s)
        self.assertEqual([e["nivel"] for e in tentativas], ["2_local"])
        self.assertEqual(tentativas[0]["minimos_incompativeis"], 1)
        self.assertAlmostEqual(m.b[1].value, 10, places=5)
        self.assertEqual(m.gt[1].lb, 4)
        self.assertTrue(resultado["ocorrencias"])

    def test_limite_mutavel_e_teto_nominal(self):
        m, s = exemplo()
        s["config"]["SEQUENCIA_EXECUCAO"] = "SEQUENCIAL"
        m.qmax_maq = pyo.Param([1], initialize=11, mutable=True)
        m.q_limits[1].set_value(m.q_maq[1] <= m.qmax_maq[1])
        p = FolgasAdaptativas(m, s)
        p.incluir([m.q_limits])
        self.assertTrue(m.q_limits[1].active)
        m.qmax_maq[1] = 9
        self.assertEqual(m.q_limits[1].ub, 9)
        self.assertEqual(m.q_maq[1].ub, 15)
        p.avancar()
        p.avancar()
        self.assertEqual(len(m.folgas), 1)
        self.assertEqual(m.q_limits[1].ub, 9)

    def test_final_inviavel_nao_reabre_folgas(self):
        m, s = exemplo()
        original = execucao._solucionar

        def resolver(solver, modelo, metodo, log):
            if modelo.ultimo_pl:
                return "infeasible"
            return original(solver, modelo, metodo, log)

        with patch.object(execucao, "_solucionar", side_effect=resolver) as chamada:
            with self.assertRaisesRegex(RuntimeError, "sem_folgas.*infeasible"):
                executar(m, s)
        self.assertEqual(chamada.call_count, 2)

    def test_esgotamento_nivel_emergencial(self):
        m, s = exemplo()
        m.metodo_ultimo_pl = "simplex"
        with patch.object(execucao, "_solucionar", return_value="infeasible") as chamada:
            with self.assertRaisesRegex(RuntimeError, "infeasible"):
                executar(m, s)
        self.assertEqual(chamada.call_count, 3)
