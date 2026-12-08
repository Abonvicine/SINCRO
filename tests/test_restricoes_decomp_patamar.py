"""Regressão da representação cronológica das restrições DECOMP."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pyomo.environ as pyo
from core.restricoes import create_hydro_constraints, validar_cadastros_restricoes
from sincro.conversores.decomp import Caso


class TestRestricoesDecompPatamar(unittest.TestCase):
    def setUp(self):
        self.inicio = datetime(2026, 11, 28)
        self.horas = [(self.inicio + timedelta(hours=i), 1+i//168, 1+i%3)
                      for i in range(336)]
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.caso = Caso(Path(self.tmp.name), self.horas)

    def modelo(self, horas):
        m = pyo.ConcreteModel()
        m.T = pyo.Set(initialize=[t for t, _, _ in horas], ordered=True)
        m.qd = pyo.Var([1], m.T, initialize=0)
        m.v = pyo.Var([1], m.T, initialize=0)
        return m

    def dados(self):
        arq = "restricoes_hidraulicas"
        cad = self.caso.cad[arq]
        lim = {c: [] for c in cad}
        for c, a, b, lo, hi in self.caso.linhas[arq]:
            lim[c].append((a, b, lo, hi))
        return cad, lim

    def test_media_nao_contigua_e_semanas_independentes(self):
        self.caso.restricao("restricoes_hidraulicas", "HQ_1", "QDEF(1)",
            {(1,1):(10,20), (1,2):(10,20), (2,1):(10,20)}, por_patamar=True)
        cad, lim = self.dados()
        validar_cadastros_restricoes(dict(hidr_res=cad, hidr_res_limites=lim))
        m = self.modelo(self.horas)
        create_hydro_constraints(m, cad, lim)
        for i, (t,e,p) in enumerate(self.horas):
            m.qd[1,t].set_value((30 if i % 2 else 0) if (e,p)==(1,1) else 90)
        r = m.RH_HQ_1_S01_P1[1]
        self.assertAlmostEqual(pyo.value(r.body), 15)
        self.assertEqual(pyo.value(r.lower), 10)
        self.assertEqual(pyo.value(r.upper), 20)
        self.assertAlmostEqual(pyo.value(m.RH_HQ_1_S01_P2[1].body), 90)
        self.assertAlmostEqual(pyo.value(m.RH_HQ_1_S02_P1[1].body), 90)
        self.assertEqual(len(m.RH_HQ_1_S01_P1), 1)

    def test_rhv_terminal_e_semana_incompleta(self):
        self.caso.restricao("restricoes_hidraulicas", "HV_1", "VARM(1) - 2",
                            {(e,p):(3,None) for e in (1,2) for p in (1,2,3)}, finais=True)
        cad, lim = self.dados()
        m = self.modelo(self.horas[:168])
        create_hydro_constraints(m, cad, lim)
        self.assertEqual(len(m.RH_HV_1), 1)
        self.assertEqual(m.RH_HV_1.vigencias[1][0], self.horas[167][0])
        self.caso.restricao("restricoes_hidraulicas", "HQ_1", "QDEF(1)",
                            {(1,1):(10,None)}, por_patamar=True)
        cad, lim = self.dados()
        with self.assertRaisesRegex(ValueError, "semana completa"):
            create_hydro_constraints(self.modelo(self.horas[:24]), cad, lim)

    def test_media_dessem_contigua_preservada(self):
        m = self.modelo(self.horas[:24])
        cad = {"X":{"TIPO":"MEDIA", "EXPR":"QDEF(1)"}}
        lim = {"X":[(self.horas[0][0],self.horas[23][0],None,20)]}
        for i,t in enumerate(m.T):
            m.qd[1,t].set_value(i)
        create_hydro_constraints(m,cad,lim)
        self.assertAlmostEqual(pyo.value(m.RH_X[1].body),11.5)


if __name__ == "__main__":
    unittest.main()
