import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import highspy
import pyomo.environ as pyo
from modos_execucao import HighsDespacho, _criar_solver, _resolver_pl_inicial, _solucionar


class PartidaPLTest(unittest.TestCase):
    def test_pl_inicial_preserva_limites_e_restaura_somente_linhas_ativas(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(bounds=(2, 10))
        m.power_bal = pyo.Constraint(expr=m.x >= 3)
        m.hydro_target = pyo.Constraint(expr=m.x >= 4)
        m.regras = pyo.ConstraintList()
        piso = m.regras.add(m.x >= 5)
        desligada = m.regras.add(m.x >= 9)
        desligada.deactivate()
        m.geracao = pyo.Var([1, 2], bounds=(0, 20))
        m.gt_limits = pyo.Constraint([1, 2], rule=lambda m, i: (4, m.geracao[i], 8))
        m.obj = pyo.Objective(expr=m.x + m.geracao[1] - m.geracao[2])
        config = {"SOLVER": "appsi_highs", "NUMERO_THREADS": 0, "HABILITA_CROSSOVER": True}
        log = io.StringIO()
        _resolver_pl_inicial(m, config, "hipo", log, io.StringIO())
        self.assertEqual(m.x.value, 3)
        self.assertEqual([v.value for v in m.geracao.values()], [0, 8])
        self.assertTrue(m.tem_solucao_otima)
        self.assertTrue(piso.active)
        self.assertTrue(m.hydro_target.active)
        self.assertFalse(desligada.active)
        solver = _criar_solver(config, log)
        self.assertEqual(_solucionar(solver, m, "hipo", log), "optimal")
        self.assertEqual(solver._solver_model.getOptionValue("solver")[1], "hipo")
        self.assertEqual(solver._solver_model.getOptionValue("run_crossover")[1], "on")
        self.assertTrue(solver.config.warmstart)
        self.assertEqual(m.x.value, 5)
        self.assertEqual([v.value for v in m.geracao.values()], [4, 8])

    def test_partida_fisica_inconclusiva_preserva_metodo_e_restaura_restricoes(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var()
        m.power_bal = pyo.Constraint(expr=m.x >= 1)
        m.gt_limits = pyo.Constraint(expr=(2, m.x, 8))
        m.operativa = pyo.Constraint(expr=m.x >= 5)
        metodos = []

        def resolver(solver, modelo, metodo, log):
            metodos.append(metodo)
            modelo.metodo_ultimo_pl = metodo
            self.assertTrue(modelo.power_bal.active)
            self.assertFalse(modelo.operativa.active)
            self.assertIsNone(modelo.gt_limits.lower)
            return "unknown" if metodo == "hipo" else "infeasible"

        with patch("modos_execucao._criar_solver"), patch(
            "modos_execucao._resolver_com_engolimento", side_effect=resolver
        ):
            status = _resolver_pl_inicial(m, {}, "hipo", io.StringIO(), io.StringIO())
        self.assertEqual(metodos, ["hipo"])
        self.assertEqual(status, "unknown")
        self.assertTrue(m.operativa.active)
        self.assertEqual(pyo.value(m.gt_limits.lower), 2)

    def test_base_acompanha_reordenacao_das_linhas(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(domain=pyo.NonNegativeReals)
        m.y = pyo.Var(domain=pyo.NonNegativeReals)
        m.piso = pyo.Expression(expr=2)
        m.primeira = pyo.Constraint(expr=m.x >= m.piso)
        m.segunda = pyo.Constraint(expr=m.x + m.y >= 4)
        m.obj = pyo.Objective(expr=2*m.x + m.y)
        solver = HighsDespacho(only_child_vars=True)
        log = io.StringIO()
        self.assertEqual(_solucionar(solver, m, "simplex", log), "optimal")
        base = solver._solver_model.getBasis()
        indices = solver._pyomo_con_to_solver_con_map.copy()
        restauradas = []
        aplicar = highspy.Highs.setBasis

        def conferir(nativo, nova):
            for linha, i in solver._pyomo_con_to_solver_con_map.items():
                self.assertEqual(nova.row_status[i], base.row_status[indices[linha]])
            restauradas.append(True)
            return aplicar(nativo, nova)

        m.piso.set_value(3)
        with patch.object(highspy.Highs, "setBasis", conferir):
            self.assertEqual(_solucionar(solver, m, "simplex", log), "optimal")
        self.assertTrue(restauradas)
        self.assertNotEqual(indices[m.primeira], solver._pyomo_con_to_solver_con_map[m.primeira])
        self.assertEqual(pyo.value(m.obj), 7)

    def test_recupera_unknown_no_mesmo_pl(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(domain=pyo.NonNegativeReals)
        m.limite = pyo.Constraint(expr=m.x >= 3)
        m.obj = pyo.Objective(expr=m.x)
        solver = HighsDespacho(only_child_vars=True)
        log = io.StringIO()
        self.assertEqual(_solucionar(solver, m, "simplex", log), "optimal")
        m.limite.set_value(m.x >= 5)
        falha = SimpleNamespace(termination_condition=SimpleNamespace(name="unknown"))
        resolver = solver.solve

        def retomar(modelo):
            if solver.highs_options.get("simplex_strategy") != 4:
                return falha
            self.assertEqual(modelo.x.value, 3)
            self.assertTrue(solver.config.warmstart)
            return resolver(modelo)

        with patch.object(solver, "solve", side_effect=retomar) as chamadas:
            self.assertEqual(_solucionar(solver, m, "simplex", log), "optimal")
            self.assertEqual(chamadas.call_count, 2)
        self.assertEqual(m.x.value, 5)

    def test_hipo_repete_crossover_omitido_e_recusa_segunda_omissao(self):
        m = pyo.ConcreteModel()
        config = {"SOLVER": "appsi_highs", "NUMERO_THREADS": 0, "HABILITA_CROSSOVER": True}
        log = io.StringIO()
        solver = _criar_solver(config, log)
        opcoes = []

        def responder(modelo):
            opcoes.append((solver.highs_options["solver"], solver.highs_options["presolve"]))
            solver.config.solver_output_logger.info("Status Crossover:               Not run")
            return SimpleNamespace(termination_condition=SimpleNamespace(name="optimal"))

        with patch.object(solver, "solve", side_effect=responder), patch.object(solver, "set_instance"), \
             patch.object(solver, "load_vars") as carregar:
            self.assertEqual(_solucionar(solver, m, "hipo", log), "crossover_nao_executado")
            carregar.assert_not_called()
        self.assertEqual(opcoes, [("hipo", "choose"), ("hipo", "off")])
        self.assertEqual(solver.highs_options["presolve"], "choose")

    def test_transfere_ultimo_otimo_entre_etapas_e_apos_inviabilidade(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(domain=pyo.NonNegativeReals)
        m.folga = pyo.Var(domain=pyo.NonNegativeReals)
        m.limite = pyo.Constraint(expr=m.x + m.folga >= 3)
        m.obj = pyo.Objective(expr=m.x + 2 * m.folga)
        log = io.StringIO()
        solver = HighsDespacho(only_child_vars=True)
        set_solution = highspy.Highs.setSolution
        partidas = []

        def capturar(nativo, solucao):
            colunas = solver._pyomo_var_to_solver_var_map
            partidas.append({v.name: solucao.col_value[colunas[id(v)]]
                             for v in m.component_data_objects(pyo.Var)})
            retorno = set_solution(nativo, solucao)
            self.assertNotEqual(retorno, highspy.HighsStatus.kError)
            self.assertEqual(nativo.getSolution().col_value, solucao.col_value)
            return retorno

        with patch.object(highspy.Highs, "setSolution", capturar):
            self.assertEqual(_solucionar(solver, m, "hipo", log), "optimal")
            self.assertEqual(partidas, [])
            m.limite.set_value(m.x + m.folga >= 5)
            self.assertEqual(_solucionar(solver, m, "hipo", log), "optimal")
            self.assertEqual(partidas[-1], {"x": 3, "folga": 0})
            m.limite.set_value(m.x >= 5)
            m.obj.set_value(m.x)
            m.del_component(m.folga)
            m.x.setub(4)
            solver = HighsDespacho(only_child_vars=True)
            self.assertEqual(_solucionar(solver, m, "hipo", log), "infeasible")
            self.assertEqual(partidas[-1], {"x": 5})
            m.folga = pyo.Var(domain=pyo.NonNegativeReals)
            m.limite.set_value(m.x + m.folga >= 5)
            m.obj.set_value(m.x + 2 * m.folga)
            solver = HighsDespacho(only_child_vars=True)
            self.assertEqual(_solucionar(solver, m, "hipo", log), "optimal")
            self.assertEqual(partidas[-1], {"x": 5, "folga": 0})
            self.assertEqual(m.metodo_ultimo_pl, "hipo")
            self.assertEqual(pyo.value(m.obj), 6)
