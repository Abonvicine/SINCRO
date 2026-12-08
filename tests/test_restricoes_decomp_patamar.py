"""Regressão da representação cronológica das restrições DECOMP."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pyomo.environ as pyo
from core.restricoes import create_hydro_constraints, validar_cadastros_restricoes
from sincro.conversores.decomp import Caso, planilha
from sincro.dados.patamares import ler_patamares
from sincro.dados.read_data import ler_limites


class TestRestricoesDecompPatamar(unittest.TestCase):
    def setUp(self):
        self.inicio = datetime(2026, 11, 28)
        self.horas = [(self.inicio + timedelta(hours=i), 1+i//168, 1+i%3)
                      for i in range(336)]
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.caso = Caso(Path(self.tmp.name), self.horas)
        self.patamares = {t: p for t, _, p in self.horas}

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
        for c, *vigencia in self.caso.linhas[arq]:
            lim[c].append(tuple(vigencia))
        return cad, lim

    def test_media_nao_contigua_e_semanas_independentes(self):
        self.caso.restricao("restricoes_hidraulicas", "HQ_1", "QDEF(1)",
            {(1,1):(10,20), (1,2):(10,20), (2,1):(10,20)}, por_patamar=True)
        cad, lim = self.dados()
        validar_cadastros_restricoes(dict(hidr_res=cad, hidr_res_limites=lim))
        m = self.modelo(self.horas)
        create_hydro_constraints(m, cad, lim, patamares=self.patamares)
        self.assertEqual(list(cad), ["HQ_1"])
        self.assertNotIn("HORAS", cad["HQ_1"])
        for i, (t,e,p) in enumerate(self.horas):
            m.qd[1,t].set_value((30 if i % 2 else 0) if (e,p)==(1,1) else 90)
        r = m.RH_HQ_1[1]
        self.assertAlmostEqual(pyo.value(r.body), 15)
        self.assertEqual(pyo.value(r.lower), 10)
        self.assertEqual(pyo.value(r.upper), 20)
        self.assertAlmostEqual(pyo.value(m.RH_HQ_1[2].body), 90)
        self.assertAlmostEqual(pyo.value(m.RH_HQ_1[3].body), 90)
        self.assertEqual(len(m.RH_HQ_1), 3)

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
        with self.assertRaisesRegex(ValueError, "vigência completa"):
            create_hydro_constraints(self.modelo(self.horas[:24]), cad, lim,
                                     patamares=self.patamares)

    def test_leitura_planilha_e_grade(self):
        raiz = Path(self.tmp.name)
        grade = raiz / "discretizacao.xlsx"
        limites = raiz / "restricoes_hidraulicas.xlsx"
        a, b = self.horas[0][0], self.horas[167][0]
        periodo = (a, b)
        with self.assertRaisesRegex(ValueError, "requer"):
            ler_patamares(grade, periodo)
        linhas = [(i, t, 1, p) for i, (t, e, p) in enumerate(self.horas[:168], 1)]
        planilha(grade, "DISCRETIZACAO", ["ESTAGIO", "PER", "DUR", "PATAMAR"], linhas)
        mapa = ler_patamares(grade, periodo)
        self.assertEqual(mapa, {t:p for t,e,p in self.horas[:168]})
        cad = {"HQ": {"TIPO":"MEDIA", "INTERVALO":"PATAMAR", "EXPR":"QDEF(1)"}}
        colunas = ["COD", "DATA_I", "DATA_F", "LINF", "LSUP", "PATAMAR"]
        planilha(limites, "LIM", colunas, [["HQ", a,b,10,20,1], ["HQ",a,b,10,20,2]])
        lim = ler_limites(limites, cad)
        validar_cadastros_restricoes(dict(hidr_res=cad, hidr_res_limites=lim))
        with self.assertRaisesRegex(ValueError, "falta classificação"):
            create_hydro_constraints(self.modelo(self.horas[:168]), cad, lim)
        create_hydro_constraints(self.modelo(self.horas[:168]), cad, lim, patamares=mapa)
        with self.assertRaisesRegex(ValueError, "nenhuma hora"):
            create_hydro_constraints(self.modelo(self.horas[:168]), cad,
                                     {"HQ":[(a,b,10,20,99)]}, patamares=mapa)
        planilha(limites, "LIM", colunas, [["HQ",a,b,10,20,None]])
        with self.assertRaisesRegex(ValueError, "PATAMAR"):
            ler_limites(limites, cad)
        for invalidas in (linhas[:-1], linhas[:1]+linhas, linhas[:1]+linhas[2:]):
            planilha(grade, "DISCRETIZACAO", ["ESTAGIO", "PER", "DUR", "PATAMAR"], invalidas)
            with self.assertRaises(ValueError):
                ler_patamares(grade, periodo)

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
