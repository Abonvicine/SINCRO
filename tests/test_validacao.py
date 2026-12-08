import io
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory

import pyomo.environ as pyo

from sincro.cli import main
from sincro.validacao import Diagnosticos, verificar_modelo


class ValidacaoTest(unittest.TestCase):
    def test_limites_implicitos_e_escala(self):
        m = pyo.ConcreteModel()
        m.x = pyo.Var(bounds=(0, 5))
        m.y = pyo.Var(bounds=(0, 4))
        m.minimo = pyo.Constraint(expr=-2*m.x <= -6)
        m.soma = pyo.Constraint(expr=m.x + m.y <= 2)
        m.custo = pyo.Objective(expr=m.x + 1e9*m.y)
        diagnosticos = Diagnosticos()
        verificar_modelo(m, diagnosticos, 1e-7)
        self.assertEqual(diagnosticos.contagens, {("ERRO", "soma"): 1, ("AVISO","custo"): 1})
        m.soma.set_value(m.x + m.y <= 3)
        diagnosticos = Diagnosticos()
        verificar_modelo(m, diagnosticos, 1e-7)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(diagnosticos.concluir(), 0)

    def test_cli_deck_ausente_nao_cria_saidas(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as erros:
            self.assertEqual(main(["-validar", tmp]), 1)
            self.assertIn("config.json", erros.getvalue())
            self.assertEqual(list(Path(tmp).iterdir()), [])
