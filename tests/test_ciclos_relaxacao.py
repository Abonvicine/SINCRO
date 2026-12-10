import io
import json
from math import inf, nextafter
from pathlib import Path
import unittest
from core.variaveis import criar_renovaveis
from unittest.mock import patch

import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

from sincro.execucao import modos_execucao as execucao
from core.diagnostico import abrir_folgas, aplicar_relaxacoes, arredondar_linha
from core.custos import create_objective
from core.penalidades import calcular_referencias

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
    m.pen_turb = m.pen_desvio = m.pen_interc = m.pen_corte = 0
    m.pen_vert_turbina = m.pen_sae = 0
    m.hydro_bal = pyo.Constraint([])
    m.RE_7.origem = "elec_res"
    m.RE_7.custo_folga = 7
    m.obj = pyo.Objective(expr=(m.pen_fisica + m.pen_slack) / 1000)
    sistema = {
        "config": {"SOLVER": "appsi_highs", "PER_INI": "01/01/2026 00:00",
                   "PER_FIM": "01/01/2026 00:00", "SALVAR_MODELO_TXT": False, 
                   "HABILITA_CROSSOVER": True,
                   "TOL_RELAXACAO": 1e-7, 
                   "TOL_VIABILIDADE_PRIMAL": 1e-7},
        "demanda": {}, "vazoes": [], "defluencias": [], "renovaveis": {}, "tviag": {},
        "penalidades": {
            "DEFICIT": 10,
            "FOLGA_OPERATIVA": 5,
            "FATOR_BALANCO_ELETRICO": 50,
            "FATOR_BALANCO_HIDRICO": 30,
            "FATOR_CAPACIDADE_FISICA": 10,
            "FATOR_RESTRICAO_OPERATIVA": 1,
        },
        "elec_res": {7: {"CUSTO_FOLGA": 7}},
    }
    return m, sistema


class CicloRelaxacaoTest(unittest.TestCase):

    def test_deficit_substitui_folga_eletrica(self):

        cenarios = [
            # Geracao, demanda, fator, deficit,
            # folgas esperadas, penalidade fisica.

            (5, 10, 50, 5, 3, 0),
            (15, 10, 50, 0, 3, 2500),
            (15, 10, 1, 0, 4, 50),
        ]

        for (
            geracao,
            demanda,
            fator,
            deficit,
            numero_folgas,
            penalidade
        ) in cenarios:

            with self.subTest(
                geracao=geracao,
                demanda=demanda,
                fator=fator
            ):

                m = pyo.ConcreteModel()

                m.df = pyo.Var(
                    [(1, 1)],
                    domain=pyo.NonNegativeReals
                )

                m.x = pyo.Var(
                    bounds=(geracao, geracao)
                )

                m.power_bal = pyo.Constraint(
                    [(1, 1), (11, 1)],
                    rule=lambda m, s, t:
                        m.x + m.df[s, t] == demanda
                        if s == 1
                        else m.x == geracao
                )

                m.pen_fisica = pyo.Expression(expr=0)
                m.pen_slack = pyo.Expression(expr=0)

                m.obj = pyo.Objective(
                    expr=(
                        10 * m.df[1, 1]
                        + m.pen_fisica
                        + m.pen_slack
                    ) / 1000
                )

                sistema = {
                    "penalidades": {
                        "DEFICIT": 10,
                        "FATOR_BALANCO_ELETRICO": fator,
                    }
                }

                abrir_folgas(m, sistema)

                self.assertEqual(
                    len(m.folgas),
                    numero_folgas
                )

                resultado = Highs().solve(m)

                self.assertEqual(
                    resultado.termination_condition.name,
                    "optimal"
                )

                self.assertAlmostEqual(
                    pyo.value(m.df[1, 1]),
                    deficit
                )

                self.assertAlmostEqual(
                    pyo.value(m.pen_fisica),
                    penalidade
                )

                ajustes = []

                quantidade = aplicar_relaxacoes(
                    m,
                    lambda *args: ajustes.append(args)
                )

                self.assertEqual(
                    quantidade,
                    int(penalidade > 0)
                )

                self.assertFalse(
                    hasattr(m, "folgas")
                )

                resultado = Highs().solve(m)

                self.assertEqual(
                    resultado.termination_condition.name,
                    "optimal"
                )

    def test_folgas_inferiores_volume_redundantes(self):

        m = pyo.ConcreteModel()

        m.v = pyo.Var(
            [1, 2],
            domain=pyo.NonNegativeReals
        )

        m.v[1].setub(0)
        m.v[2].setub(4)

        minimos = {
            1: 0,
            2: 10,
        }

        m.vol_limits = pyo.Constraint(
            [1, 2],
            rule=lambda m, u: (
                minimos[u],
                m.v[u],
                100
            )
        )

        m.pen_fisica = pyo.Expression(expr=0)
        m.pen_slack = pyo.Expression(expr=0)

        m.obj = pyo.Objective(
            expr=(
                m.pen_fisica
                + m.pen_slack
            ) / 1000
        )

        sistema = {
            "penalidades": {
                "DEFICIT": 10,
            }
        }

        referencias = calcular_referencias(
            sistema["penalidades"],
            1.0
        )

        abrir_folgas(
            m,
            sistema,
            referencias=referencias
        )

        # UHE 1: somente folga superior.
        # UHE 2: folgas inferior e superior.

        self.assertEqual(len(m.folgas), 3)

        resultado = Highs().solve(m)

        self.assertEqual(
            resultado.termination_condition.name,
            "optimal"
        )

        self.assertAlmostEqual(
            pyo.value(m.v[1]),
            0
        )

        self.assertAlmostEqual(
            pyo.value(m.v[2]),
            4
        )

        self.assertEqual(
            sorted(
                round(pyo.value(v), 6)
                for v in m.folgas.values()
            ),
            [0, 0, 6]
        )

        penalidade_esperada = (
            6 * referencias["volume"] * 10
        )

        self.assertAlmostEqual(
            pyo.value(m.pen_fisica),
            penalidade_esperada,
            places=5
        )

        ajustes = []

        quantidade = aplicar_relaxacoes(
            m,
            lambda *args: ajustes.append(args)
        )

        self.assertEqual(quantidade, 1)

        self.assertEqual(len(ajustes), 1)

        self.assertAlmostEqual(
            m.vol_limits[1].lb,
            0
        )

        self.assertAlmostEqual(
            m.vol_limits[2].lb,
            4
        )

        self.assertFalse(hasattr(m, "folgas"))

        resultado = Highs().solve(m)

        self.assertEqual(
            resultado.termination_condition.name,
            "optimal"
        )

    def test_capacidade_rigida_geracao_grupo(self):

        m = pyo.ConcreteModel()

        indice = (1, 1, 1)

        m.geracao_fpha = pyo.Var(
            [indice],
            bounds=(0, 7)
        )

        m.q_maq = pyo.Var(
            [indice],
            bounds=(2, 2)
        )

        m.limite_grupo_fpha = pyo.Constraint(
            [indice],
            rule=lambda m, u, i, t:
                m.geracao_fpha[u, i, t]
                <= 2 * m.q_maq[u, i, t]
        )

        m.pen_fisica = pyo.Expression(expr=0)
        m.pen_slack = pyo.Expression(expr=0)

        m.obj = pyo.Objective(
            expr=(
                -1000 * m.geracao_fpha[indice]
                + m.pen_fisica
                + m.pen_slack
            ) / 1000
        )

        sistema = {
            "penalidades": {
                "DEFICIT": 10,
                "FOLGA_OPERATIVA": 5,
            }
        }

        abrir_folgas(m, sistema)

        self.assertEqual(len(m.folgas), 1)

        solver = Highs()

        resultado = solver.solve(m)

        self.assertEqual(
            resultado.termination_condition.name,
            "optimal"
        )

        self.assertAlmostEqual(
            pyo.value(m.geracao_fpha[indice]),
            7
        )

        self.assertAlmostEqual(
            pyo.value(m.pen_fisica),
            300
        )

        self.assertAlmostEqual(
            pyo.value(m.folgas[1]),
            3
        )

        ajustes = []

        quantidade = aplicar_relaxacoes(
            m,
            lambda *args: ajustes.append(args)
        )

        self.assertEqual(quantidade, 1)

        self.assertEqual(len(ajustes), 1)

        self.assertEqual(
            m.geracao_fpha[indice].ub,
            7
        )

        self.assertFalse(hasattr(m, "folgas"))

        resultado = solver.solve(m)

        self.assertEqual(
            resultado.termination_condition.name,
            "optimal"
        )

        self.assertAlmostEqual(
            pyo.value(m.geracao_fpha[indice]),
            7
        )

        self.assertAlmostEqual(
            pyo.value(m.pen_fisica),
            0
        )

    def test_folgas_compartilhadas_engolimento(self):


        m = pyo.ConcreteModel()

        indices = [
            (1, 1, 1),
            (1, 1, 2),
            (1, 2, 1),
        ]

        m.q_maq = pyo.Var(
            indices,
            bounds=(10, 10)
        )

        turbina = {
            (1, 1, 1): 7,
            (1, 1, 2): 9,
            (1, 2, 1): 8,
        }

        gerador = {
            (1, 1, 1): 8,
            (1, 1, 2): 12,
            (1, 2, 1): 6,
        }

        m.q_limits = pyo.Constraint(
            indices,
            rule=lambda m, u, i, t:
                m.q_maq[u, i, t] <= turbina[u, i, t]
        )

        m.limite_ger_eng = pyo.Constraint(
            indices,
            rule=lambda m, u, i, t:
                m.q_maq[u, i, t] <= gerador[u, i, t]
        )

        m.pen_fisica = pyo.Expression(expr=0)
        m.pen_slack = pyo.Expression(expr=0)

        m.obj = pyo.Objective(
            expr=(m.pen_fisica + m.pen_slack) / 1000
        )

        sistema = {
            "penalidades": {
                "DEFICIT": 10,
                "FOLGA_OPERATIVA": 5,
            }
        }

        abrir_folgas(m, sistema, referencias=calcular_referencias(sistema["penalidades"], 1.0) )

        # Seis restrições e apenas três folgas.
        self.assertEqual(len(m.folgas), 3)

        solver = execucao.HighsDespacho()

        self.assertEqual(
            execucao._solucionar(
                solver, m, "simplex", io.StringIO()
            ),
            "optimal"
        )

        # Violações máximas: 3, 1 e 4 m³/s.
        self.assertAlmostEqual(
            pyo.value(m.pen_fisica), 800
        )

        self.assertEqual(
            sorted(pyo.value(v) for v in m.folgas.values()),
            [1, 3, 4]
        )

        ajustes = []

        quantidade = aplicar_relaxacoes(
            m,
            lambda r, d, c, lim, ajustado:
                ajustes.append((d, c))
        )

        # Cinco restrições efetivamente violadas.
        self.assertEqual(quantidade, 5)

        # Penalização sem dupla contagem.
        self.assertAlmostEqual(
            sum(abs(d) * c for d, c in ajustes),
            800
        )

        self.assertFalse(hasattr(m, "folgas"))

        self.assertEqual(
            execucao._solucionar(
                solver, m, "simplex", io.StringIO()
            ),
            "optimal"
        )

        self.assertAlmostEqual(pyo.value(m.obj), 0)

    def test_folgas_compartilhadas_fpha(self):

        m = pyo.ConcreteModel()

        m.x = pyo.Var(bounds=(10, 10))

        limites = {
            (1, 0, 1): 7,
            (1, 1, 1): 8,
            (1, 2, 1): 12,
            (1, 0, 2): 9,
            (1, 1, 2): 12,
            (2, 0, 1): 6,
            (2, 1, 1): 12,
        }

        m.limites_fpha = pyo.Constraint(
            list(limites),
            rule=lambda m, u, k, t:
                m.x <= limites[u, k, t]
        )

        m.pen_fisica = pyo.Expression(expr=0)
        m.pen_slack = pyo.Expression(expr=0)

        m.obj = pyo.Objective(
            expr=(m.pen_fisica + m.pen_slack) / 1000
        )

        sistema = {
            "penalidades": {
                "DEFICIT": 10,
                "FOLGA_OPERATIVA": 5,
                "VIOLACAO_FPHA": 1000,
            }
        }

        abrir_folgas(m, sistema)

        # Sete hiperplanos e apenas três folgas.
        self.assertEqual(len(m.folgas), 3)

        solver = execucao.HighsDespacho()

        self.assertEqual(
            execucao._solucionar(
                solver, m, "simplex", io.StringIO()
            ),
            "optimal"
        )

        # Violações máximas: 3, 1 e 4 MW.
        self.assertAlmostEqual(pyo.value(m.pen_fisica), 8000)

        self.assertEqual(
            sorted(pyo.value(v) for v in m.folgas.values()),
            [1, 3, 4]
        )

        ajustes = []

        quantidade = aplicar_relaxacoes(
            m,
            lambda r, d, c, lim, ajustado:
                ajustes.append((d, c))
        )

        # Quatro hiperplanos efetivamente violados.
        self.assertEqual(quantidade, 4)

        # Penalização sem dupla contagem.
        self.assertAlmostEqual(
            sum(abs(d) * c for d, c in ajustes),
            8000
        )

        self.assertFalse(hasattr(m, "folgas"))

        self.assertEqual(
            execucao._solucionar(
                solver, m, "simplex", io.StringIO()
            ),
            "optimal"
        )

        self.assertAlmostEqual(pyo.value(m.obj), 0)
    
    def test_direto_dois_pls_completos_e_arredondamento_externo(self):
        m, sistema = caso()
        sistema["config"].update(SEQUENCIA_EXECUCAO="DIRETO", HABILITA_FOLGAS_ULTIMO_PL=False, NUMERO_THREADS=0)
        m.x.setlb(1.123456789)
        m.x.setub(1.123456789)
        m.RH_8 = pyo.Constraint(expr=(-4, -m.x, -2))
        m.RH_9 = pyo.Constraint(expr=(0, m.x, 4))
        m.RH_8.unidade_folga = "energia"
        m.RH_9.unidade_folga = "energia"
        m.qmax_maq = pyo.Param(initialize=2, mutable=True)
        m.RH_10 = pyo.Constraint(expr=m.x <= 0)
        m.RH_10.deactivate()
        fases = []
        solucionar = execucao._solucionar

        def conferir(solver, modelo, metodo, log):
            self.assertTrue(all(r.active for r in (m.power_bal, m.RE_7, m.RH_8, m.RH_9)))
            self.assertFalse(m.RH_10.active)
            fases.append(hasattr(m, "folgas"))
            return solucionar(solver, modelo, metodo, log)

        eventos = io.StringIO()
        with patch.object(execucao.model, "build", return_value=m), \
             patch.object(execucao, "_solucionar", side_effect=conferir), \
             patch.object(execucao, "recalcular_limites") as recalcular, \
             patch.object(execucao.read_data, "report") as relatorio:
            execucao._resolver(sistema, Path("."), io.StringIO(), eventos)
        recalcular.assert_not_called()
        relatorio.assert_called_once()
        self.assertEqual(fases, [True, False])
        inferior = nextafter(1.123456, -inf)
        self.assertEqual((m.RE_7.lb, m.RE_7.ub), (inferior, 4))
        self.assertEqual((m.RH_8.lb, m.RH_8.ub), (-4, nextafter(-1.123456, inf)))
        self.assertEqual((m.RH_9.lb, m.RH_9.ub), (0, 4))
        self.assertEqual(m.limites_fpha.ub, nextafter(1.123457, inf))
        self.assertEqual(m.power_bal.lb, 1.123456789)
        self.assertEqual(m.power_bal.ub, 1.123456789)
        registros = list(map(json.loads, eventos.getvalue().splitlines()))
        self.assertEqual([e["etapa"] for e in registros if e["evento"] == "etapa"],
                         ["completo_com_folgas", "sem_folgas"])

    def test_arredonda_apos_agregar_e_escalar_preservando_fronteira(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(range(6), initialize=0)
        linha = (4e-7 + 1.8e-5*m.x[0] - 1.8e-5*m.x[1] + 2e-5*m.x[2]
                 - 2e-5*m.x[3] + 1.2e-5*m.x[4] + 1.2e-5*m.x[4] - 3e-5*m.x[5])
        corpo = arredondar_linha(linha, 2)
        self.assertEqual(pyo.value(corpo), 4e-7)
        for i, coef in enumerate([1.8e-5, -1.8e-5, 2e-5, -2e-5, 2.4e-5, -3e-5]):
            m.x[i].value = 1
            self.assertAlmostEqual(pyo.value(corpo), 4e-7 + coef, places=16)
            m.x[i].value = 0
        linha = m.x[0] + (0.1 + 0.2 - 0.3)*m.x[1] + 1e-10*m.x[2]
        m.x[1].value = 1
        m.x[2].value = 1
        self.assertEqual(pyo.value(arredondar_linha(linha, 1)), 1e-10)
        self.assertEqual(pyo.value(arredondar_linha(1e-18*m.x[1], 1)), 1e-18)

    def test_folga_preserva_desvio_e_custo_fisicos(self):
        m, sistema = caso()
        m.RE_7.deactivate()
        m.power_bal.deactivate()
        sistema["penalidades"]["VIOLACAO_FPHA"] = 85_000_000
        m.limites_fpha.set_value(32 * m.x <= 0)
        abrir_folgas(m, sistema, [m.limites_fpha])
        Highs().solve(m)
        self.assertAlmostEqual(pyo.value(m.pen_fisica), 32 * 85_000_000)
        self.assertAlmostEqual(pyo.value(m.folgas[1]), 32)
        ajustes = []
        aplicar_relaxacoes(m, lambda r, d, c, lim, ajustado: ajustes.append((d, c, lim)))
        self.assertEqual(ajustes, [(32, 85_000_000, 0)])

    def test_limite_liquido_pequeno_preserva_despacho_e_dual(self):
        m, sistema = caso()
        m.RE_7.deactivate()
        m.limites_fpha.deactivate()
        m.x.setlb(0)
        m.x.setub(None)
        m.power_bal.set_value(m.x + 1 == 1.000001)
        m.obj.set_value(5e-6 * m.x + (m.pen_fisica + m.pen_slack) / 1000)
        abrir_folgas(m, sistema, [m.power_bal])
        solver = execucao.HighsDespacho()
        for com_folgas in (True, False):
            if not com_folgas:
                aplicar_relaxacoes(m, self.fail)
            solver.solve(m)
            self.assertNotIn("user_objective_scale", solver.highs_options)
            self.assertAlmostEqual(m.x.value, 1e-6, places=12)
            dual = solver.get_duals([m.power_bal])[m.power_bal]
            self.assertAlmostEqual(dual, 5e-6, places=12)

    def test_custos_de_fluxo_e_corte_horarios(self):
        m = pyo.ConcreteModel()
        m.T = m.real = m.uhe = m.conj_uhe_desv = [1]
        m.sae_carga = {1: 5}
        m.sae_descarga = {1: 7}
        m.ute = []
        m.df = {(1, 1): 2}
        m.s = {(1, 1): 3}
        m.vert_turbina = {1: 4}
        m.u = {(1, 1): 3}
        m.dv = {(1, 1): 4}
        m.itc = {(1, 2, 1): 5}
        m.fcf = 0
        m.unsi_cut = ["vento"]
        chave = (1, "vento", 1)
        m.pares_unsi = pyo.Set(
            dimen=2,
            initialize=[(1, "vento")]
        )

        m.gen_ren_max = {chave: 20}

        criar_renovaveis(m, True)
        create_objective(m, dict(DEFICIT=100, VERTIMENTO=1, TURBINAMENTO=2,
                                 DESVIO=3, INTERCAMBIO=4, CORTE_RENOVAVEL=5, MOVIMENTACAO_SAE=3))
        for geracao, corte in [(0, 20), (18, 2), (20, 0)]:
            m.ren[chave].fix(geracao)
            Highs().solve(m)
            self.assertAlmostEqual(pyo.value(m.obj) * 1000, 200 + 3 + 4*0.05 + 3*2 + 4*3 + 5*4 + corte*5 + 12*3)

    def test_limites_rigidos_renovaveis(self):

        for habilita in (True, False):

            with self.subTest(habilita=habilita):

                m = pyo.ConcreteModel()

                m.T = pyo.Set(initialize=[1])

                m.pares_unsi = pyo.Set(
                    dimen=2,
                    initialize=[
                        (1, "vento"),
                        (1, "biomassa"),
                        (1, "solar")
                    ]
                )

                m.unsi_cut = pyo.Set(
                    initialize=["vento", "solar"]
                )

                m.gen_ren_max = pyo.Param(
                    m.pares_unsi,
                    m.T,
                    initialize={
                        (1, "vento", 1): 100,
                        (1, "biomassa", 1): 50,
                        (1, "solar", 1): 0
                    }
                )

                criar_renovaveis(m, habilita)

                self.assertEqual(
                    m.ren[1, "vento", 1].bounds,
                    (0, 100 if habilita else 0)
                )

                self.assertEqual(
                    m.ren[1, "biomassa", 1].bounds,
                    (50, 50) if habilita else (0, 0)
                )

                self.assertEqual(
                    m.ren[1, "solar", 1].bounds,
                    (0, 0)
                )

                self.assertFalse(
                    hasattr(m, "oferta_renovavel")
                )

                self.assertFalse(
                    hasattr(m, "minimo_renovavel")
                )

                self.assertFalse(
                    hasattr(m, "medicao_corte")
                )

                self.assertEqual(
                    len(m.corte_renovavel),
                    2 if habilita else 0
                )

                if habilita:

                    m.ren[1, "vento", 1].value = 80

                    self.assertAlmostEqual(
                        pyo.value(
                            m.corte_renovavel[
                                1, "vento", 1
                            ]
                        ),
                        20
                    )

    def test_resultados_no_primeiro_otimo_completo_com_folgas(self):
        for sequencia, etapas in [("DIRETO", ["completo_com_folgas"]),
                                  ("SEQUENCIAL", ["fisicas", "eletricas", "hidraulicas"])]:
            with self.subTest(sequencia=sequencia):
                m, sistema = caso()
                sistema["config"].update(SEQUENCIA_EXECUCAO=sequencia, HABILITA_FOLGAS_ULTIMO_PL=True,
                                         NUMERO_THREADS=0)
                m.qmax_maq = pyo.Param(initialize=2, mutable=True)
                eventos = io.StringIO()
                with patch.object(execucao.model, "build", return_value=m), \
                     patch.object(execucao, "recalcular_limites", return_value=({}, 0)) as recalcular, \
                     patch.object(execucao.read_data, "report") as relatorio:
                    execucao._resolver(sistema, Path("."), io.StringIO(), eventos)
                registros = list(map(json.loads, eventos.getvalue().splitlines()))
                self.assertEqual([e["etapa"] for e in registros if e["evento"] == "etapa"], etapas)
                self.assertEqual(recalcular.call_count, len(etapas) - 1)
                relatorio.assert_called_once()
                self.assertTrue(hasattr(m, "folgas"))
                self.assertEqual(m.power_bal.lb, 3)
                self.assertAlmostEqual(registros[-2]["folgas_fisicas"], 1100, places=4)
                self.assertAlmostEqual(registros[-2]["folgas_operativas"], 7, places=4)
                self.assertTrue(registros[-1]["com_folgas"])
                self.assertEqual(registros[-1]["violacoes"], 3)
                self.assertTrue(all(e["ajuste"] == 0 for e in registros if e["evento"] == "violacao"))

    def test_transfere_apenas_desvios_e_remove_variaveis(self):
        m, sistema = caso()
        abrir_folgas(m, sistema)
        Highs().solve(m)
        self.assertEqual(pyo.value(m.pen_fisica), 1100)
        self.assertEqual(pyo.value(m.pen_slack), 7)
        aplicar_relaxacoes(m, lambda *args: None)
        self.assertEqual(m.power_bal.lb, 1)
        self.assertAlmostEqual(m.limites_fpha.ub, 1)
        self.assertEqual((m.RE_7.lb, m.RE_7.ub), (nextafter(1, -inf), 4))
        self.assertEqual(list(m.component_objects(pyo.Var)), [m.x])
        Highs().solve(m)
        self.assertEqual(pyo.value(m.obj), 0)

    def test_quatro_etapas_e_atualizacoes_entre_pls(self):
        m, sistema = caso()
        m.RH_8 = pyo.Constraint(expr=32*m.x <= 16)
        m.RH_9 = pyo.Constraint(expr=m.x <= 4)
        m.RH_8.origem = m.RH_9.origem = "hidr_res"

        m.RH_8.unidade_folga = "energia"
        m.RH_9.unidade_folga = "energia"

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
        self.assertAlmostEqual(m.RH_8.ub, 32)
        self.assertEqual(m.RH_9.ub, 4)
        self.assertEqual(pyo.value(m.obj), 0)
