from unittest import TestCase

from sincro.dados.grupos_eletricos import expandir_grupos
from sincro.dados.read_data import cadastro_renovaveis
from core.restricoes import _expressao_horaria, ELETRICAS


class GruposEletricosTest(TestCase):
    def test_grupo_misto_em_re_e_lpp(self):
        sistema = dict(unsi={5:{"SUB":2}}, uhe_init={1,2}, uhe={2:{"CONJ_MAQ":1}}, ute_init={8},
                       elec_res={"R":{"EXPR":'2 * GRUPO("G")'}},
                       lpp={"L":{"EXPR":"GERH(1)","CONTROLES":['GRUPO("G")']}})
        expandir_grupos(sistema,{"G":{"RENOVAVEIS":[5],"GERT":[8],"GERH":[1],"GERH_GRUPO":[[2,1]]}})
        from types import SimpleNamespace
        m = SimpleNamespace(ren={(2,5,0):11},gt={(8,0):7},gh={(1,0):3},gh_maq={(2,1,0):2})
        self.assertEqual(_expressao_horaria(sistema["elec_res"]["R"]["EXPR"],m,ELETRICAS)(0),46)
        self.assertEqual(_expressao_horaria(sistema["lpp"]["L"]["CONTROLES"][0],m,ELETRICAS)(0),23)

    def test_renovavel_em_dois_submercados(self):
        fontes = {9:{"CONJUNTOS":{1:{"SUB":1},2:{"SUB":2}}}}
        with self.assertRaisesRegex(ValueError,"único SUB"):
            cadastro_renovaveis(fontes,{1:{"TIPO":"REAL"},2:{"TIPO":"REAL"}})
