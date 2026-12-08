import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pandas as pd

from sincro.conversores.decomp import Caso, planilha, termicas
from sincro.dados.alteracoes import Cadastro, COLUNAS


class AlteracoesCadastroTest(unittest.TestCase):
    def test_precedencia_e_retorno_ao_cadastro(self):
        horas = [datetime(2026, 12, 1) + timedelta(hours=i) for i in range(5)]
        base = {1: {"GTMIN": 0}}
        linhas = [(1,"GTMIN",horas[1],horas[3],10), (1,"GTMIN",horas[2],horas[2],30)]
        with TemporaryDirectory() as tmp:
            arquivo = Path(tmp) / "alterar_term.xlsx"
            planilha(arquivo, "UTE", COLUNAS, linhas)
            cadastro = Cadastro(base, arquivo, horas[0], horas[-1])
            self.assertEqual([cadastro.em(1,t)["GTMIN"] for t in horas], [0,10,30,10,0])
            self.assertEqual(base[1]["GTMIN"], 0)

    def test_ct_por_estagio_e_patamar(self):
        inicio = datetime(2026, 12, 1)
        horas = [(inicio + timedelta(hours=i), e, p) for i,(e,p) in enumerate([(1,1),(1,2),(2,2),(3,1)])]
        dad = Mock()
        registros = []
        for e in (1,2):
            linha = dict(codigo_usina=42,nome_usina="UTE",codigo_submercado=1,estagio=e)
            for p in (1,2,3):
                for nome,base in (("inflexibilidade",0),("disponibilidade",100),("cvu",200)):
                    linha[f"{nome}_{p}"] = base + 10*e + p
            registros.append(linha)
        dad.ct.return_value = pd.DataFrame(registros)
        with TemporaryDirectory() as tmp:
            caso = Caso(Path(tmp), horas)
            termicas(caso,dad)
            caso.salvar()
            original = caso.cad["cadastro_ute"]
            cad = Cadastro(original,caso.entradas/"alterar_term.xlsx",inicio,horas[-1][0])
            self.assertEqual([cad.em(42,t)["GTMIN"] for t,_,_ in horas], [11,12,22,21])
            self.assertEqual(cad.em(42,horas[-1][0])["CVU"],221)
            self.assertEqual(cad.em(42,horas[-1][0])["POT"],121)
            self.assertEqual(original[42]["GTMIN"],0)
            self.assertNotIn("GTMIN", pd.read_excel(caso.entradas/"term_init.xlsx"))
            self.assertFalse(caso.cad["restricoes_eletricas"])
