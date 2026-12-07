"""Testes com os decks descompactados, sem resolver o despacho."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

import pandas as pd
import yaml

from sincro.conversores import decomp, fontes_dessem as fontes, hibrido
from sincro.dados.read_data import carregar_sistema


class Hibrido(TestCase):
    raiz = Path(__file__).resolve().parent

    def test_fontes_e_carga_do_caso_publicado(self):
        from sincro.cli import main as executar
        projeto = hibrido.mapa_projeto(self.raiz)
        mapa, _, pasta, grade = projeto
        with TemporaryDirectory(dir=self.raiz) as tmp, patch.object(hibrido,"mapa_projeto",return_value=projeto):
            self.assertEqual(executar(["-converter","hibrido",tmp]),0)
            caso = Path(tmp)/"caso_sincro"
            self.assertEqual(mapa,yaml.safe_load((caso/"mapa_conversor.yaml").read_text("utf-8-sig")))
            config = json.loads((caso/"config.json").read_text("utf8"))
            sistema = carregar_sistema(caso,config,Path(tmp)/"auditoria")
            self.assertEqual(executar(["-converter","hibrido",tmp]),1)
        self.assertEqual(len(sistema["demanda"]),len(pd.read_excel(grade)))
        fonte = hibrido.Dessem(pasta).dad.usie(df=True)
        self.assertEqual({r.codigo_usina_montante:r.taxa_consumo for r in fonte.itertuples()},
                         {k:v["CONS"] for k,v in sistema["bomb"].items()})

    def test_recusa_horizonte_incompativel(self):
        mapa,dc,ds,grade = hibrido.mapa_projeto(self.raiz)
        mapa["etapas"]["demanda"] = "DESSEM"
        with TemporaryDirectory(dir=self.raiz) as tmp, patch.object(hibrido,"mapa_projeto",return_value=(mapa,dc,ds,grade)):
            with self.assertRaisesRegex(ValueError,"fora do horizonte DESSEM"):
                hibrido.converter(tmp)
            self.assertFalse((Path(tmp)/"caso_sincro").exists())

    def test_series_dessem_primeira_hora(self):
        _,_,pasta,_ = hibrido.mapa_projeto(self.raiz)
        ds = hibrido.Dessem(pasta)
        a,b = ds.horizonte
        with TemporaryDirectory(dir=self.raiz) as tmp:
            p = Path(tmp)
            grade,caso = p/"discretizacao.xlsx",p/"caso"
            decomp.planilha(grade,"Grade",["ESTAGIO","PER","DUR","PATAMAR"],[(1,a,1,1)])
            hibrido.iniciar_por_dessem(caso,ds,grade,a,b,ds.arquivo("CADUSIH"),792,ds.alteracoes())
            horas = [(pd.Timestamp(a),1,1)]
            hibrido.substituir_series(ds,caso,horas,{k:"DESSEM" for k in hibrido.ETAPAS})
            entradas = caso/"entradas"
            self.assertAlmostEqual(pd.read_excel(entradas/"demanda.xlsx").set_index("COD").at[1,"VALOR"],(43457.70+43257.25)/2)
            self.assertEqual(pd.read_excel(entradas/"vazoes.xlsx").set_index("COD").at[169,"TIPO_DADVAZ"],3)
            self.assertAlmostEqual(pd.read_excel(entradas/"usos_consultivos.xlsx").query("COD == 1 and ORIGEM == 'DA'").iloc[0].VAZAO,-0.2)
            eletricas = fontes.Eletricas(caso,horas)
            fontes.rede(ds,eletricas)
            self.assertIn("12>02",fontes.cadastro(caso,"interc")[12])
            fontes.renovaveis(ds,caso,horas)
            self.assertIn(1,fontes.cadastro(caso,"unsi"))
            fontes.termicas(ds,eletricas)
            self.assertEqual(len(fontes.cadastro(caso,"cadastro_ute")),97)
            with self.assertRaisesRegex(ValueError,"equivalencias.contratos"):
                fontes.restricoes_eletricas(ds,eletricas,{},dict(renovaveis="DESSEM"))
            # Somente para verificar a leitura dos segmentos. Estas expressões
            # sintéticas não são uma correspondência física dos contratos.
            fe = ds.dad.fe(df=True).codigo_contrato.unique()
            fontes.restricoes_eletricas(ds,eletricas,{"contratos":{int(c):"0" for c in fe}},dict(renovaveis="DESSEM"))
            lpp = fontes.cadastro(caso,"restricoes_lpp")
            self.assertEqual(len(lpp),9)
            self.assertEqual(lpp["LPP_101"]["CURVAS"][0]["CORTES"][0],[1,5000,0,0])


if __name__ == "__main__":
    main()

