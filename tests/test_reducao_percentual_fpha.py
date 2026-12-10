import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from core.fpha import (
    reduzir_hiperplanos_semelhantes, obter_cortes,
    _limites_reducao_fpha, _validar_tolerancia_fpha,
)


class ReducaoPercentualFPHATest(unittest.TestCase):
    def setUp(self):
        self.caixa = [(0, 1), (0, 1), (0, 1)]

    def test_reduz_planos_proximos(self):
        planos = [[0, 1, 0, 0], [0.01, 1, 0, 0]]
        reduzidos = reduzir_hiperplanos_semelhantes(planos, self.caixa, 0.02)
        self.assertEqual(len(reduzidos), 1)

    def test_preserva_planos_distantes(self):
        planos = [[0, 1, 0, 0], [1, -1, 0, 0]]
        self.assertEqual(reduzir_hiperplanos_semelhantes(
            planos, self.caixa, 0.01), planos)

    def test_eixo_ilimitado(self):
        planos = [[0, 1, 0, 0], [1, 1 - 1e-12, 0, 0]]
        limites = [(0, None), (0, 1), (0, 1)]
        self.assertEqual(reduzir_hiperplanos_semelhantes(
            planos, limites, 0.1), planos)

    def test_dominancia_eixo_ilimitado(self):
        planos = [[1, 2, 0, 0], [1.01, 1, 0, 0]]
        limites = [(0, None), (0, 1), (0, 1)]
        self.assertEqual(reduzir_hiperplanos_semelhantes(
            planos, limites, 0.02), [planos[1]])

    def test_nao_acumula_erro(self):
        planos = [[0, 0, 0, 0], [0.09, 0, 0, 0], [0.18, 0, 0, 0]]
        reduzidos = reduzir_hiperplanos_semelhantes(planos, self.caixa, 0.1)
        self.assertLess(len(reduzidos), len(planos))
        self.assertLessEqual(min(p[0] for p in reduzidos), 0.1)

    def test_envoltoria_em_amostra(self):
        rng = np.random.default_rng(42)
        planos = rng.uniform(-1, 1, (40, 4))
        planos = np.vstack((planos, planos[:10] + 0.001))
        tol = 0.05
        reduzidos = reduzir_hiperplanos_semelhantes(planos, self.caixa, tol)
        x = np.column_stack((np.ones(2000), rng.uniform(0, 1, (2000, 3))))
        erro = (x @ np.array(reduzidos).T).min(axis=1) - (x @ planos.T).min(axis=1)
        self.assertLess(len(reduzidos), len(planos))
        self.assertGreaterEqual(erro.min(), -1e-12)
        self.assertLessEqual(erro.max(), tol + 1e-12)

    def test_tolerancia_zero_e_validacao(self):
        planos = [[0, 0, 0, 0], [0.1, 0, 0, 0]]
        self.assertEqual(reduzir_hiperplanos_semelhantes(planos, self.caixa, 0), planos)
        for valor in (-1, float("nan"), float("inf"), True, "0.1", 101):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                _validar_tolerancia_fpha(valor)
        with self.assertRaises(ValueError):
            reduzir_hiperplanos_semelhantes(planos, [(1, 0), (0, 1), (0, 1)], 0.1)

    def test_cache_flag_tolerancia_e_limites(self):
        dados = {"1": {"grupos": [(1, 10, 100, 100)]}}
        limites = {"1": self.caixa}
        planos = [[0, 0, 0, 0], [0.01, 0, 0, 0]]
        with TemporaryDirectory() as pasta, patch(
            "core.fpha.construir", side_effect=lambda d: {"planos": [p[:] for p in planos]}
        ) as construir, patch("core.fpha.reduzir_hiperplanos", side_effect=lambda p, **kw: p):
            arquivo = Path(pasta) / "cortes.json"
            obter_cortes(dados, arquivo, True, reduzir=False)
            obter_cortes(dados, arquivo, True, reduzir=True)
            reduzido = obter_cortes(dados, arquivo, True, reduzir=True,
                                    tolerancia_pct=0.1, limites=limites)
            self.assertEqual(len(reduzido["1"]["planos"]), 1)
            self.assertAlmostEqual(reduzido["1"]["tolerancia_reducao_mw"], 0.1)
            self.assertEqual(reduzido, obter_cortes(
                dados, arquivo, True, reduzir=True, tolerancia_pct=0.1, limites=limites))
            self.assertEqual(construir.call_count, 3)
            obter_cortes(dados, arquivo, True, reduzir=True,
                         tolerancia_pct=0.2, limites=limites)
            obter_cortes(dados, arquivo, True, reduzir=True, tolerancia_pct=0.2,
                         limites={"1": [(0, 2), (0, 1), (0, 1)]})
            self.assertEqual(construir.call_count, 5)
            self.assertEqual(json.loads(arquivo.read_text(encoding="utf8"))["versao"], 6)

    def test_limites_por_vigencia(self):
        import pyomo.environ as pyo
        m = pyo.ConcreteModel()
        m.uhe_fpha = [1]
        m.T = pyo.RangeSet(1, 3)
        m.v = pyo.Var(m.T, domain=pyo.NonNegativeReals)
        m.q = pyo.Var(m.T, bounds=lambda m, t: (0, 10*t))
        m.s = pyo.Var(m.T, bounds=(0, 100))
        m.volume_medio_fpha = pyo.Expression(
            m.uhe_fpha, m.T, rule=lambda m, u, t: m.v[t])
        m.u = pyo.Expression(m.uhe_fpha, m.T, rule=lambda m, u, t: m.q[t])
        m.qlat_fpha = pyo.Expression(
            m.uhe_fpha, m.T, rule=lambda m, u, t: m.s[t] + 2*t)
        m.chaves_fpha = {(1, 3): "1@mudanca"}
        limites = _limites_reducao_fpha(m)
        self.assertEqual(limites["1"], [[0, None], [0, 20], [2, 104]])
        self.assertEqual(limites["1@mudanca"], [[0, None], [0, 30], [6, 106]])


if __name__ == "__main__":
    unittest.main()
