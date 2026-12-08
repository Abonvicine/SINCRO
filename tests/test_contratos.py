from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd
import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

from core.contratos import criar_contratos
from sincro.conversores.decomp import planilha
from sincro.conversores.hibrido import Dessem
from sincro.conversores.contratos_dessem import converter
from sincro.dados.contratos import COLUNAS, ler_contratos


class ContratosTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.arquivo = Path(tmp.name) / "contratos.xlsx"
        self.horas = list(pd.date_range("2026-01-01", periods=3, freq="h"))
        self.cadastro = {1: dict(TIPO="CI", SUB=1, INICIAL=1), 2: dict(TIPO="CE", SUB=1)}

    def carregar(self, linhas):
        planilha(self.arquivo, "LIM", COLUNAS, linhas)
        return ler_contratos(self.cadastro, self.arquivo, {1}, (self.horas[0], self.horas[-1]))

    def test_despacho_saldo_receita_rampa_e_fim_inclusivo(self):
        a, b, c = self.horas
        cadastro = self.carregar([[1, a, b, 0, 10, 20, None, 3],
                                  [2, a, b, 0, 9, 60, None, None]])
        m = pyo.ConcreteModel()
        m.sub = pyo.Set(initialize=[1])
        m.T = pyo.Set(initialize=self.horas)
        criar_contratos(m, cadastro)
        m.balanco = pyo.Constraint(m.T, rule=lambda m, t: m.saldo_contratos[1,t] == 0)
        m.obj = pyo.Objective(expr=m.custo_contratos)
        Highs().solve(m)
        for codigo in cadastro:
            self.assertEqual([pyo.value(m.contrato[codigo,t]) for t in self.horas], [4,7,0])
        self.assertEqual(pyo.value(m.obj), -440)

    def test_rejeita_sobreposicao(self):
        a, b, c = self.horas
        with self.assertRaisesRegex(ValueError, "sobreposta"):
            self.carregar([[1,a,b,0,10,0,None,None], [1,b,c,0,20,0,None,None]])

    def test_conversao_barra_percentual_e_meia_hora(self):
        caso = self.arquivo.parent
        (caso/"sistema").mkdir()
        (caso/"entradas").mkdir()
        (caso/"dessem.arq").write_text("DADGER".ljust(49)+"entdados.dat\n"+"VAZOES".ljust(49)+"dadvaz.dat")
        (caso/"dadvaz.dat").write_text("0 1 1 2026")
        def registro(modalidade, unidade, inferior, superior, preco, inicial):
            return (f"CI {65:3} {'TESTE':10} {100:5}{modalidade} {' 1  0 1':7} {' F':7} "
                    f"{unidade} {inferior:10}{superior:10}{preco:>10}{inicial:>10}")
        linhas = ["TM  01    0   0      0.5     1    MEDIA", "TM  01    0   1      0.5     1    MEDIA",
                  registro(2,0,10,100,"200",""), registro(1,1,4,8,"","")]
        (caso/"entdados.dat").write_text("\n".join(linhas))
        ds = Dessem(caso)
        horas = [(self.horas[0],1,1)]
        cadastro = converter(ds, caso, horas, {"barras_submercados": {100:1}})
        self.assertEqual(cadastro[65]["SUB"],1)
        linha = pd.read_excel(caso/"entradas/contratos.xlsx").iloc[0]
        self.assertEqual((linha.LINF, linha.LSUP, linha.PRECO), (5,50,200))
        linhas[2:] = [r[:25]+" I     "+r[32:] for r in linhas[2:]]
        (caso/"entdados.dat").write_text("\n".join(linhas))
        converter(ds, caso, horas, {"barras_submercados": {100:1}})
        linha = pd.read_excel(caso/"entradas/contratos.xlsx").iloc[0]
        self.assertEqual((linha.RAMPA_DESCIDA, linha.RAMPA_SUBIDA), (4,8))
