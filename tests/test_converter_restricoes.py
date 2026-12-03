import unittest
from datetime import datetime

from sincro.conversores.restricoes import horizonte, instante, ler_operuh


class ConversaoOperuhTest(unittest.TestCase):
    def test_vigencia_na_virada_do_mes(self):
        arquivos = {"VAZOES": ["00 31 12 2026"], "DADGER": [
            "TM  31    0   0     24", "TM  01    0   0     24",
            "USIE   7  1   Traicao        109  108       0.000   270.000"]}
        inicio, fim, bombas = horizonte(arquivos)
        self.assertEqual(bombas, {7: 109})
        self.assertEqual(fim, datetime(2027, 1, 2))
        self.assertEqual(instante("01 18 1", inicio, fim), datetime(2027, 1, 1, 18, 30))
        self.assertEqual(instante(" F", inicio, fim), fim)

    def test_condicao_nao_vira_limite_incondicional(self):
        registros = ["OPERUH REST   00066  L     RHQ",
                     "OPERUH ELEM   00066  14  CACONDE         6   1.0",
                     "OPERUH LIM    00066  I       F                      600.00",
                     "OPERUH COND   00066"]
        regras, fonte = ler_operuh(registros, datetime(2026, 2, 1), datetime(2026, 2, 3))
        self.assertTrue(regras["00066"].excluida)
        self.assertEqual(len(fonte), 4)

