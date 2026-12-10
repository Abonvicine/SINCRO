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
            self.assertEqual(config["PROD_HIDR"], "FPHA")
            for flag in ("HABILITA_RES_HIDRO_VAR", "HABILITA_RES_HIDRO_MED",
                         "HABILITA_ENGOLIMENTO_MAXIMO", "HABILITA_AFOGAMENTO_EXPLICITO",
                         "ENGOLIMENTO_POR_CORTES_FPHA"):
                self.assertIs(config[flag], True, flag)
            self.assertEqual(config["PER_FIM"],"02/01/2026 23:00")
            grade = pd.read_excel(destino/"entradas/discretizacao.xlsx")
            self.assertEqual(grade.PATAMAR.value_counts().to_dict(),{3:23,2:19,1:6})
            self.assertEqual(list(grade.DUR), [1]*48)
            self.assertEqual(list(grade.PER), list(pd.date_range("2026-01-01",periods=48,freq="h")))
            demanda = pd.read_excel(destino/"entradas/demanda.xlsx")
            def carga(cod, hora):
                t = pd.Timestamp(hora)
                valores = demanda.loc[(demanda.COD == cod) & (demanda.DATA_I <= t)
                                      & (t < demanda.DATA_F), "VALOR"]
                return valores.item()
            self.assertAlmostEqual(carga(1,"2026-01-01"), (43457.70 + 43257.25)/2)
            for t in pd.date_range("2026-01-02 02:00", periods=6, freq="h"):
                self.assertEqual(carga(4,t),7032)
            self.assertEqual(carga(4,"2026-01-02 08:00"),8017)
            hist = pd.read_excel(destino/"entradas/defluencias.xlsx")
            self.assertFalse(hist.COD.eq(174).any())
            self.assertTrue(hist.COD.eq(175).any())
            sistema = destino/"sistema"
            cheias = yaml.safe_load((sistema/"controle_cheias.yaml").read_text("utf8"))
            espera = pd.read_excel(destino/"entradas/volume_espera.xlsx", sheet_name="Series")
            self.assertEqual(len(cheias), 27)
            self.assertEqual(set(cheias), set(espera.COD))
            camargos = espera[espera.COD == 1].iloc[0]
            self.assertEqual((camargos.DATA_I, camargos.DATA_F, camargos.VALOR),
                             (pd.Timestamp("2026-01-01 23:00"), pd.Timestamp("2026-01-02"), 80.60))
            lpp = yaml.safe_load((sistema/"restricoes_lpp.yaml").read_text("utf8"))
            self.assertEqual(len(lpp),9)
            re = yaml.safe_load((sistema/"restricoes_eletricas.yaml").read_text("utf8"))
            self.assertIn("CONTRATO(",re["RE_815_1"]["EXPR"])
            contratos = yaml.safe_load((sistema/"contratos.yaml").read_text("utf8"))
            self.assertEqual(len(contratos),19)
            self.assertEqual(contratos[65],dict(NOME="TKUTA2-I", TIPO="CI", SUB=1))
            limites = pd.read_excel(destino/"entradas/contratos.xlsx").set_index("COD")
            self.assertEqual(tuple(limites.loc[65, ["LINF", "LSUP", "PRECO"]]), (159,177.61,0))
            self.assertIn("RE_861_1",re)


if __name__ == "__main__":
    main()
