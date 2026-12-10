import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import highspy
import pyomo.environ as pyo
from sincro.execucao.modos_execucao import HighsDespacho, _criar_solver, _parametros_execucao, _solucionar, _verificar_gpu_nvidia, _configurar_crossover

class PartidaPLTest(unittest.TestCase):

    def test_crossover_por_pl(self):

        config = {
            "SEQUENCIA_EXECUCAO": "DIRETO",
            "HABILITA_CROSSOVER": [False, True]
        }

        self.assertEqual(
            _configurar_crossover(config),
            [False, True]
        )

        config["SEQUENCIA_EXECUCAO"] = "SEQUENCIAL"
        config["HABILITA_CROSSOVER"] = [
            False, False, False, True
        ]

        self.assertEqual(
            _configurar_crossover(config),
            [False, False, False, True]
        )


    def test_crossover_booleano(self):

        for ativo in (True, False):

            config = {
                "SEQUENCIA_EXECUCAO": "DIRETO",
                "HABILITA_CROSSOVER": ativo
            }

            self.assertEqual(
                _configurar_crossover(config),
                [ativo, ativo]
            )


    def test_crossover_com_folgas(self):

        config = {
            "SEQUENCIA_EXECUCAO": "DIRETO",
            "HABILITA_FOLGAS_ULTIMO_PL": True,
            "HABILITA_CROSSOVER": [False]
        }

        self.assertEqual(
            _configurar_crossover(config),
            [False]
        )


    def test_crossover_invalido(self):

        for crossover in (
            [],
            [True],
            [False, True, True],
            [0, 1],
            "true"
        ):

            with self.subTest(crossover=crossover):

                config = {
                    "SEQUENCIA_EXECUCAO": "DIRETO",
                    "HABILITA_CROSSOVER": crossover
                }

                with self.assertRaises(ValueError):
                    _configurar_crossover(config)
    def test_selecao_gpu_nvidia(self):
        config = {"SOLVER": "appsi_highs", "METODO_LP": "gpu_nvidia", "NUMERO_THREADS": 0, "HABILITA_CROSSOVER": True,
                  "TOL_VIABILIDADE_PRIMAL": 1e-7, "TOL_VIABILIDADE_DUAL": 1e-7, "GAP_CONVERGENCIA": 0.001}
        metodo = _parametros_execucao(config)
        log = io.StringIO()
        solver = _criar_solver(config, log)
        with patch.object(solver, "solve", return_value=SimpleNamespace(
                termination_condition=SimpleNamespace(name="unknown"))):
            _solucionar(solver, pyo.ConcreteModel(), metodo, log)
        self.assertEqual(solver.highs_options["solver"], "hipdlp")
        self.assertEqual(solver.highs_options["pdlp_optimality_tolerance"], 1e-7)
        config["GAP_CONVERGENCIA"] = 1e-9
        self.assertEqual(_criar_solver(config, log).highs_options["pdlp_optimality_tolerance"], 1e-9)

    def test_verifica_dispositivo_informado_pelo_highs(self):
        for dispositivo in ("CPU", "GPU", "GPU\nCUDA device: NVIDIA", "GPU\nHIP device: AMD"):
            with self.subTest(dispositivo=dispositivo), patch("highspy.Highs") as highs:
                teste = highs.return_value
                teste.addVariable.return_value = 1
                teste.setOptionValue.return_value = teste.run.return_value = highspy.HighsStatus.kOk
                teste.getModelStatus.return_value = highspy.HighsModelStatus.kOptimal
                teste.cbLogging.subscribe.side_effect = lambda cb: cb(SimpleNamespace(
                    message=f"Using HiPDLP first order PDLP solver on a {dispositivo}"))
                if "CUDA device:" in dispositivo:
                    _verificar_gpu_nvidia(0, io.StringIO())
                else:
                    with self.assertRaisesRegex(RuntimeError, "CUDA"):
                        _verificar_gpu_nvidia(0, io.StringIO())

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

    def test_termino_inconclusivo_nao_repete_pl(self):
        m = pyo.ConcreteModel()
        log = io.StringIO()
        solver = _criar_solver({"SOLVER": "appsi_highs", "NUMERO_THREADS": 0, "HABILITA_CROSSOVER": True}, log)
        self.assertEqual(solver.highs_options["run_crossover"], "on")
        falha = SimpleNamespace(termination_condition=SimpleNamespace(name="unknown"))
        with patch.object(solver, "solve", return_value=falha) as resolver:
            self.assertEqual(_solucionar(solver, m, "hipo", log), "unknown")
            resolver.assert_called_once_with(m)

    def test_unknown_nativo_reavalia_mesmo_pl_com_simplex(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(bounds=(2, 5))
        m.obj = pyo.Objective(expr=m.x)
        solver = HighsDespacho()
        log = io.StringIO()
        status_real = highspy.Highs.getModelStatus

        def simular_unknown(nativo):
            if solver.highs_options["solver"] == "hipo":
                return highspy.HighsModelStatus.kUnknown
            return status_real(nativo)

        with patch.object(highspy.Highs, "getModelStatus", simular_unknown):
            self.assertEqual(_solucionar(solver, m, "hipo", log), "optimal")
        self.assertEqual(m.metodo_ultimo_pl, "simplex")
        self.assertEqual(m.x.value, 2)
        self.assertIn("kUnknown", log.getvalue())
        self.assertIn("kOptimal", log.getvalue())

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
