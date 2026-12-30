"""Regressões para grupos, desvios e bombas com índices esparsos."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd
import pyomo.environ as pyo
import yaml

from core.model import build
from core.restricoes import HIDRAULICAS, _expressao_horaria
from sincro import DECK_PADRAO
from sincro.dados.alteracoes import Cadastro, COLUNAS
from sincro.dados.read_data import report


def caso():
    with (DECK_PADRAO / "sistema/cadastro_uhe.yaml").open(encoding="utf8") as arq:
        base = yaml.safe_load(arq)[1]
    horas = pd.date_range("2026-01-01", periods=3, freq="h")
    config = dict(PER_INI="01/01/2026 00:00", PER_FIM="01/01/2026 02:00",
                  HABILITA_META_VARM=False, HABILITA_RES_HIDRO_LIM=True,
                  HABILITA_UNSI=False, HABILITA_EVAPORACAO=False,
                  HABILITA_RES_ELETR=False, HABILITA_FCF=False, PROD_HIDR="CONSTANTE")
    # 1 gera, 2 bombeia e 3 recebe as transferências. Sem armazenamento útil.
    cad = {u: dict(base, VOLMIN=200, VOLMAX=200, JUSANTE=0, DESVIO=0,
                   MAQ1=int(u == 1), MAQ2=0, MAQ3=0, MAQ4=0, MAQ5=0)
           for u in (1, 2, 3)}
    cad[1].update(DESVIO=3, QDESMAX=5)
    return dict(config=config, uhe=cad, uhe_init={u: dict(VUTIL=0, VMETA=0) for u in cad},
                tviag={}, sub={1: dict(TIPO="REAL", NOME="SE")},
                vazoes=[dict(COD=u, PER=t, VAZ_INCR=q) for t in horas for u, q in [(1, 20), (2, 3)]],
                defluencias=[], demanda={}, renovaveis={}, interc={}, ute={}, ute_init={}, unsi={},
                bomb={2: dict(JUSANTE=3, SUB=1, CONS=0.2, QMIN=3, QMAX=3)},
                hidr_res={"soma": {"EXPR": "QDES(1) + QBOM(1) + QDES(2) + QBOM(2)"},
                          "zero": {"EXPR": "QDES(3) + QBOM(3)"}},
                hidr_res_limites={"soma": [(horas[0], horas[-1], 7, 7)],
                                  "zero": [(horas[0], horas[-1], 0, 0)]},
                penalidades=dict(DEFICIT=9000, VERTIMENTO=1))


class HidraulicaEsparsaTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = caso()

    def test_transferencias_balanco_e_relatorio(self):
        m = build(self.base)
        self.assertEqual(set(m.q_maq), {(1, 1, t) for t in m.T})
        self.assertEqual(set(m.dv), {(1, t) for t in m.T})
        self.assertEqual(set(m.b), {(2, t) for t in m.T})
        with self.assertRaises(KeyError):
            _expressao_horaria("QBOM(999)", m, HIDRAULICAS)(m.T.first())
        pyo.assert_optimal_termination(pyo.SolverFactory("appsi_highs").solve(m))
        for t in m.T:
            self.assertAlmostEqual(pyo.value(m.dv[1, t]), 4)
            self.assertAlmostEqual(pyo.value(m.b[2, t]), 3)
            self.assertAlmostEqual(pyo.value(m.demand_bomb_tot[1, t]), 0.6)
            self.assertAlmostEqual(pyo.value(m.qd[1, t]), 16)
            self.assertAlmostEqual(pyo.value(m.qd[3, t]), 7)
            self.assertEqual(pyo.value(m.u[3, t]), 0)
        with TemporaryDirectory() as pasta:
            report(m, self.base["config"], Path(pasta))
            df = pd.read_excel(Path(pasta) / "hidro.xlsx")
            self.assertEqual(len(df), 9)
            self.assertTrue((df.loc[df.uhe != 1, "qdesv"] == 0).all())
            self.assertTrue((df.loc[df.uhe != 2, "qbomb"] == 0).all())
        self.assertEqual((len(m.dv), len(m.b), len(m.q_maq)), (3, 3, 3))

    def test_vigencia_intermediaria(self):
        a, b, c = pd.date_range("2026-01-01", periods=3, freq="h")
        with TemporaryDirectory() as pasta:
            arq = Path(pasta) / "alterar_hidro.xlsx"
            pd.DataFrame([(2, "MAQ4", b, b, 2), (2, "QEF4", b, b, 9),
                          (2, "DESVIO", b, b, 3), (2, "QDESMAX", b, b, 5)],
                         columns=COLUNAS).to_excel(arq, index=False)
            cad = Cadastro(self.base["uhe"], arq, a, c)
            m = build(dict(self.base, uhe=cad))
        self.assertEqual(set(m.grupos_turbina), {(1, 1), (2, 4)})
        self.assertEqual([m.dv[2, t].ub for t in m.T], [0, 5, 0])
        self.assertEqual(m.q_limits[2, 4, b].ub, 9)
        for t in m.T:
            m.q_maq[2, 4, t].set_value(2)
        self.assertEqual([pyo.value(m.u[2, t]) for t in m.T], [0, 4, 0])
