import unittest
from unittest.mock import patch

import numpy as np

from core.fpha import reduzir_hiperplanos, _certificar


class ReducaoFPHATest(unittest.TestCase):
    def test_dominancia_mesma_inclinacao(self):
        planos = [[2, 1, 0, 0], [1, 1, 0, 0]]
        self.assertEqual(reduzir_hiperplanos(planos), [planos[1]])

    def test_combinacao_convexa(self):
        planos = [[1, 1, 1, 1], [0, 0, 0, 0], [0, 2, 2, 2]]
        self.assertEqual(reduzir_hiperplanos(planos), planos[1:])

    def test_planos_necessarios(self):
        planos = [[0, 1, 0, 0], [0, -1, 0, 0]]
        self.assertEqual(reduzir_hiperplanos(planos), planos)

    def test_duplicados_e_ultimo_plano(self):
        plano = [1, 0, 1, 0]
        self.assertEqual(reduzir_hiperplanos([plano] * 3), [plano])
        self.assertEqual(reduzir_hiperplanos([plano]), [plano])

    def test_inclinacao_quase_igual_nao_certifica(self):
        p = np.array([1, 0, 0, 0], dtype=float)
        outros = np.array([[0, 1e-12, 0, 0]], dtype=float)
        self.assertFalse(_certificar(p, outros, np.array([1.])))
        # Mesmo se o solver numérico indicar um candidato, não elimina.
        with patch('core.fpha._resolver_pesos', return_value=np.array([1.])):
            self.assertEqual(reduzir_hiperplanos([p.tolist(), outros[0].tolist()]),
                             [p.tolist(), outros[0].tolist()])

    def test_intercepto_sem_margem(self):
        self.assertFalse(_certificar(np.array([0., 1, 0, 0]),
                                    np.array([[1e-12, 1, 0, 0]]), np.array([1.])))

    def test_preserva_envoltoria(self):
        planos = [[0, 0, 0, 0], [0, 2, 2, 2], [1, 1, 1, 1],
                  [3, 2, 2, 2], [0, 1, -1, 0]]
        reduzidos = reduzir_hiperplanos(planos)
        self.assertLess(len(reduzidos), len(planos))
        x = np.random.default_rng(42).uniform(-1000, 1000, (1000, 3))
        x = np.column_stack((np.ones(len(x)), x))
        np.testing.assert_allclose((x @ np.array(planos).T).min(axis=1),
                                   (x @ np.array(reduzidos).T).min(axis=1),
                                   rtol=0, atol=1e-10)

    def test_entrada_invalida(self):
        for planos in ([], [[1, 2, 3]], [[1, 2, float('nan'), 4]]):
            with self.subTest(planos=planos), self.assertRaises(ValueError):
                reduzir_hiperplanos(planos)


if __name__ == '__main__':
    unittest.main()
