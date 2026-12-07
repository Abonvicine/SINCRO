"""Converte o deck de referência e verifica os limites de vigência e as omissões."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

import pandas as pd
import yaml

from sincro.cli import main as executar


class ConversaoDessem(TestCase):
    def test_caso_de_referencia(self):
        raiz = Path(__file__).resolve().parent
        fonte = raiz / "DS_CCEE_012026_SEMREDE_RV0D01"
        with TemporaryDirectory(dir=raiz) as tmp:
            destino = Path(tmp) / "convertido"
            mensagens = io.StringIO()
            with redirect_stdout(mensagens):
                self.assertEqual(executar(["-converter","dessem",str(fonte),"-o",str(destino)]),0)
            self.assertIn("DEFANT 174>178: 6/6",mensagens.getvalue())
            config = json.loads((destino/"config.json").read_text("utf8"))
            self.assertEqual(config["PER_FIM"],"02/01/2026 23:00")
            grade = pd.read_excel(destino/"entradas/discretizacao.xlsx")
            self.assertEqual(grade.PATAMAR.value_counts().to_dict(),{3:23,2:19,1:6})
            hist = pd.read_excel(destino/"entradas/defluencias.xlsx")
            self.assertFalse(hist.COD.eq(174).any())
            self.assertTrue(hist.COD.eq(175).any())
            sistema = destino/"sistema"
            lpp = yaml.safe_load((sistema/"restricoes_lpp.yaml").read_text("utf8"))
            self.assertEqual(set(lpp),{"LPP_103","LPP_111","LPP_114"})
            re = yaml.safe_load((sistema/"restricoes_eletricas.yaml").read_text("utf8"))
            self.assertNotIn("RE_815_1",re)
            self.assertIn("RE_861_1",re)


if __name__ == "__main__":
    main()
