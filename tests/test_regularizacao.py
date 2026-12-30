from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta
from unittest import TestCase

import pandas as pd
import pyomo.environ as pyo
import yaml

from core.model import build
from core.regularizacao import horas_regularizacao, volume_em
from sincro import DECK_PADRAO
from sincro.dados.read_data import report


def sistema(horas=4):
    with (DECK_PADRAO / "sistema/cadastro_uhe.yaml").open(encoding="utf8") as arq:
        cadastro = yaml.safe_load(arq)
    datas = pd.date_range("2026-01-01", periods=horas, freq="h")
    config = dict(PER_INI="01/01/2026 00:00", PER_FIM=datas[-1].strftime("%d/%m/%Y %H:%M"),
                  PROD_HIDR="CONSTANTE", HABILITA_META_VARM=True, HABILITA_UNSI=False,
                  HABILITA_RES_ELETR=False, HABILITA_FCF=False, HABILITA_EVAPORACAO=False)
    # Cascata sintética com uma hora de viagem e três capacidades de regularização.
    uhe = {u: dict(cadastro[1], VOLMIN=100, VOLMAX=v, MAQ1=2, QEF1=50, CONJ_MAQ=1,
                   JUSANTE=u+1, DESVIO=0, MAQ2=0, MAQ3=0, MAQ4=0, MAQ5=0)
           for u, v in enumerate((110, 101, 100), 1)}
    return dict(config=config, uhe=uhe, uhe_init={u: dict(VUTIL=50, VMETA=0) for u in uhe},
                tviag={"1>2": 1}, sub={1: dict(TIPO="REAL", NOME="SE")},
                vazoes=[dict(COD=1, PER=t, VAZ_INCR=20) for t in datas],
                defluencias=[dict(COD=1, PER=datas[0]-timedelta(hours=1), VAZ_DFL=15)],
                demanda={}, renovaveis={}, interc={}, bomb={}, ute={}, ute_init={}, unsi={},
                penalidades=dict(DEFICIT=9000, VERTIMENTO=1))


class RegularizacaoTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = sistema()

    def caso(self, **opcoes):
        return dict(self.base, config=dict(self.base["config"], **opcoes))

    def test_dimensao_e_cascata(self):
        original = build(self.caso())
        self.assertEqual(set(original.volume_fixo), {3})
        m = build(self.caso(LIMITE_HORAS_REGULARIZACAO=6))
        self.assertEqual(m.volume_fixo, {2: 100.5, 3: 100})
        self.assertEqual(len(m.v), len(m.T))
        self.assertEqual(len(original.v) - len(m.v), len(m.T))
        self.assertEqual(len(m.vol_limits), len(m.T))
        self.assertEqual(list(m.hydro_target), [1])
        self.assertEqual(len(m.hydro_bal), 3*len(m.T))
        pyo.assert_optimal_termination(pyo.SolverFactory("appsi_highs").solve(m))
        for t in m.T:
            montante = 15 if t == m.T.first() else pyo.value(m.qd[1, m.T.prev(t)])
            self.assertAlmostEqual(pyo.value(m.qd[2, t]), montante)
            self.assertAlmostEqual(pyo.value(m.qd[3, t]), montante)
            self.assertEqual(volume_em(m, 2, t), 100.5)

    def test_limite_e_sem_maquinas(self):
        cad = self.base["uhe"][2]
        self.assertAlmostEqual(horas_regularizacao(cad), 1/(.0036*100))
        self.assertEqual(horas_regularizacao(dict(cad, MAQ1=0)), float("inf"))
        m = build(self.caso(LIMITE_HORAS_REGULARIZACAO=horas_regularizacao(cad)))
        self.assertIn(2, m.volume_fixo)
        for valor in (-1, float("nan"), float("inf"), True, "6"):
            with self.assertRaisesRegex(ValueError, "LIMITE_HORAS"):
                build(self.caso(LIMITE_HORAS_REGULARIZACAO=valor))

    def test_protecoes(self):
        s = self.caso(LIMITE_HORAS_REGULARIZACAO=6)
        ini = dict(s["uhe_init"])
        ini[2] = dict(ini[2], VMETA=60)
        self.assertIn(2, build(dict(s, uhe_init=ini)).uhe_estado)
        t = pd.Timestamp("2026-01-01")
        self.assertIn(2, build(dict(s, volume_espera={(2, t): 100.4})).uhe_estado)
        s["config"]["HABILITA_RES_HIDRO_LIM"] = True
        s.update(hidr_res={"a": {"EXPR": "VARM(2) + VARM(1)"}},
                 hidr_res_limites={"a": [(t, t, 201, 210)]})
        self.assertIn(2, build(s).uhe_estado)

    def test_fpha_fcf_e_relatorio(self):
        s = self.caso(LIMITE_HORAS_REGULARIZACAO=6, PROD_HIDR="FPHA",
                      HABILITA_EVAPORACAO=True, HABILITA_FCF=True,
                      HABILITA_FCF_ABATIMENTO_VIAGEM=True)
        with TemporaryDirectory() as pasta:
            s.update(cortes={"uhe": [1, 2, 3], "cuts": {1: {"coef": [-1, -1, -1], "rhs": 100}}},
                     dados_fpha={"grade": {2: dict(nv=2, nq=5)}}, mlt={},
                     arquivo_fpha=Path(pasta)/"cortes.json", gravar_cache_fpha=False)
            m = build(s)
            m.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
            pyo.assert_optimal_termination(pyo.SolverFactory("appsi_highs").solve(m))
            self.assertAlmostEqual(pyo.value(m.volume_medio_fpha[2, m.T.last()]), 100.5)
            self.assertAlmostEqual(pyo.value(m.v_fcf[2]), 100.5 + pyo.value(m.v_transito[2]))
            report(m, s["config"], Path(pasta))
            terminal = pd.read_excel(Path(pasta)/"valor_agua.xlsx", "Terminal").set_index("uhe")
            self.assertTrue(terminal.loc[2, "volume_fixo"])
            self.assertFalse(terminal.loc[1, "volume_fixo"])
            self.assertTrue(pd.isna(terminal.loc[2, "custo_marginal_meta"]))
            self.assertEqual(terminal.loc[2, "volume_final"], 100.5)
