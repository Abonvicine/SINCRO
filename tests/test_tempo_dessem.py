from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from sincro.conversores.dessem import grade_tm
from sincro.conversores.hibrido import Dessem
from sincro.conversores.tempo_dessem import JanelaTM, ler_tm


class GradeDessemTest(unittest.TestCase):
    def setUp(self):
        self.inicio = datetime(2026, 12, 31, 23)
        self.blocos = ler_tm({"VAZOES":["23 31 12 2026"], "DADGER":[
            "TM 31 23 0 0.5 0 LEVE", "TM 31 23 1 0.5 0 MEDIA",
            "TM 01 0 0 3 0 PESADA"]})

    def test_grade_e_parametros_na_virada_do_ano(self):
        ds = object.__new__(Dessem)
        ds.estagios_tm = self.blocos
        with TemporaryDirectory() as tmp:
            arquivo = Path(tmp)/"grade.xlsx"
            grade_tm(ds,arquivo)
            grade = pd.read_excel(arquivo)
        self.assertEqual(list(grade.PER), list(pd.date_range(self.inicio,periods=4,freq="h")))
        self.assertEqual(list(grade.DUR), [1,1,1,1])
        self.assertEqual(list(grade.PATAMAR), [3,1,1,1])
        janela = ds.janela_tm(list(grade[["PER","ESTAGIO","PATAMAR"]].itertuples(index=False,name=None)))
        valores = [2,6,10,10,20,20,30,30]
        self.assertEqual(list(janela.medias_horarias(valores)), [4,20,20,20])
        self.assertEqual(janela.limites_horarios([(None,v) for v in valores]),
                         [(None,4),(None,20),(None,20),(None,20)])
        # Uma execução que recorta o bloco ainda usa o valor do estágio completo.
        janela = JanelaTM(self.blocos, grade.PER[2], grade.PER[3])
        self.assertEqual(list(janela.medias_horarias(valores[2:])), [20])

    def test_blocos_que_cruzam_hora(self):
        blocos = ler_tm({"VAZOES":["0 1 1 2026"],"DADGER":["TM 1 0 0 0.5 0 LEVE","TM 1 0 1 1.5 0 LEVE"]})
        janela = JanelaTM(blocos,blocos[0].inicio,blocos[-1].fim)
        self.assertEqual(list(janela.medias_horarias([10,20,20,20])),[15,20])

    def test_rejeita_hora_incompleta_e_lacuna(self):
        for linhas in (["TM 31 23 0 0.5"], ["TM 31 23 0 0.5","TM 1 0 0 1"]):
            with self.subTest(linhas=linhas), self.assertRaises(ValueError):
                ler_tm({"VAZOES":["23 31 12 2026"],"DADGER":linhas})
