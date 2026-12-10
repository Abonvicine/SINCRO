import unittest
from types import SimpleNamespace

from core.penalidades import (
    produtibilidades_acumuladas,
    calcular_referencias,
    inferir_unidade_expressao,
    unidade_restricao_declarada,
    unidade_restricao,
    fator_restricao,
    custo_folga
)

from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from core.penalidades import FATORES_PADRAO
from sincro.dados.read_data import ler_penalidades

class PenalidadesTest(unittest.TestCase):

    def test_referencias_penalidades(self):

        penalidades = {
            "DEFICIT": 8291.25,
            "FOLGA_OPERATIVA": 9000,
        }

        refs = calcular_referencias(
            penalidades, 2.5
        )

        self.assertAlmostEqual(
            refs["energia"], 9000
        )

        self.assertAlmostEqual(
            refs["vazao"], 22500
        )

        self.assertAlmostEqual(
            refs["volume"], 6250000
        )

        # Consistência da conversão hidráulica.
        self.assertAlmostEqual(
            refs["volume"] * 0.0036,
            refs["vazao"]
        )

    def test_referencia_energetica_deficit(self):

        penalidades = {
            "DEFICIT": 10000,
            "FOLGA_OPERATIVA": 8000,
        }

        refs = calcular_referencias(
            penalidades, 1.8
        )

        self.assertAlmostEqual(
            refs["energia"], 10000
        )

        self.assertAlmostEqual(
            refs["vazao"], 18000
        )

        self.assertAlmostEqual(
            refs["volume"], 5000000
        )

    def test_referencias_invalidas(self):

        penalidades = {
            "DEFICIT": 9000,
            "FOLGA_OPERATIVA": 9000,
        }

        for rho in (0, -1, float("inf"), float("nan")):

            with self.subTest(rho=rho):

                with self.assertRaises(ValueError):

                    calcular_referencias(
                        penalidades, rho
                    )

    def test_produtibilidade_acumulada(self):

        prod_max = {
            1: 0.8,
            2: 0.6,
            3: 0.4,
            4: 0.5,
        }

        jusantes = {
            1: 2,
            2: 3,
            4: 2,
        }

        resultado = produtibilidades_acumuladas(
            prod_max,
            jusantes
        )

        self.assertAlmostEqual(resultado[1], 1.8)
        self.assertAlmostEqual(resultado[2], 1.0)
        self.assertAlmostEqual(resultado[3], 0.4)
        self.assertAlmostEqual(resultado[4], 1.5)

        self.assertAlmostEqual(
            max(resultado.values()),
            1.8
        )

    def test_ciclo_na_cascata(self):

        prod_max = {
            1: 0.8,
            2: 0.6,
        }

        jusantes = {
            1: 2,
            2: 1,
        }

        with self.assertRaisesRegex(
            ValueError, "Ciclo"
        ):

            produtibilidades_acumuladas(
                prod_max,
                jusantes
            )
    def test_unidades_expressoes(self):

        expressoes = {
            "VARM(1) + VARM(2)": "volume",
            "QTUR(1) + QVER(1)": "vazao",
            "QDEF(66) - QDEF(67)": "vazao",
            "GHID(1) + GHID(2)": "energia",
            "GERH(1) + GERT(2)": "energia",
            "INT(1,2) - INT(2,1)": "energia",
            "2 * QTUR(1)": "vazao",
        }

        for expressao, unidade in expressoes.items():

            with self.subTest(expressao=expressao):

                self.assertEqual(
                    inferir_unidade_expressao(expressao),
                    unidade
                )

    def test_unidades_indeterminadas(self):

        self.assertIsNone(
            inferir_unidade_expressao(
                "VARM(1) + QTUR(1)"
            )
        )

        self.assertIsNone(
            inferir_unidade_expressao(
                'PARAM("LIMITE")'
            )
        )

        self.assertIsNone(
            inferir_unidade_expressao("10")
        )

    def test_unidade_declarada(self):

        declaracao = {
            "EXPR": "VARM(1) + 0.0036 * QTUR(1)",
            "UNIDADE_FOLGA": "volume",
        }

        self.assertEqual(
            unidade_restricao_declarada(declaracao),
            "volume"
        )

        declaracao["UNIDADE_FOLGA"] = "invalida"

        with self.assertRaises(ValueError):

            unidade_restricao_declarada(declaracao)

    def test_unidades_restricoes(self):

        componentes = {
            "hydro_bal": "volume",
            "power_bal": "energia",
            "vol_limits": "volume",
            "q_limits": "vazao",
            "limite_ger_eng": "vazao",
            "limites_fpha": "energia",
            "limite_grupo_fpha": "energia",
            "hydro_target": "volume",
            "minimo_termico": "energia",
            "minimo_bomba": "vazao",
        }

        for nome, unidade in componentes.items():

            with self.subTest(nome=nome):

                componente = SimpleNamespace(
                    local_name=nome
                )

                self.assertEqual(
                    unidade_restricao(componente),
                    unidade
                )

        declarada = SimpleNamespace(
            local_name="RH_100",
            unidade_folga="vazao"
        )

        self.assertEqual(
            unidade_restricao(declarada),
            "vazao"
        )

    def test_hierarquia_penalidades(self):

        penalidades = {
            "DEFICIT": 8291.25,
            "FOLGA_OPERATIVA": 9000,
        }

        refs = calcular_referencias(
            penalidades, 2.5
        )

        esperados = {
            "power_bal": 450000,
            "hydro_bal": 187500000,
            "vol_limits": 62500000,
            "q_limits": 225000,
            "limite_ger_eng": 225000,
            "limites_fpha": 90000,
            "limite_grupo_fpha": 90000,
            "minimo_termico": 9000,
            "minimo_bomba": 22500,
        }

        for nome, esperado in esperados.items():

            with self.subTest(nome=nome):

                componente = SimpleNamespace(
                    local_name=nome
                )

                self.assertAlmostEqual(
                    custo_folga(
                        componente,
                        penalidades,
                        refs
                    ),
                    esperado
                )

    def test_penalidade_especifica(self):

        penalidades = {
            "DEFICIT": 9000,
            "VIOLACAO_FPHA": 85000,
            "VIOLACAO_META_VOLUME": 6000,
        }

        refs = calcular_referencias(
            penalidades, 2.5
        )

        for nome, esperado in (
            ("limites_fpha", 85000),
            ("hydro_target", 6000),
        ):

            componente = SimpleNamespace(
                local_name=nome
            )

            self.assertAlmostEqual(
                custo_folga(
                    componente,
                    penalidades,
                    refs
                ),
                esperado
            )

    def test_penalidade_individual(self):

        penalidades = {
            "DEFICIT": 9000,
        }

        refs = calcular_referencias(
            penalidades, 2.5
        )

        componente = SimpleNamespace(
            local_name="RH_100",
            unidade_folga=None,
            custo_folga=12345,
        )

        self.assertAlmostEqual(
            custo_folga(
                componente,
                penalidades,
                refs
            ),
            12345
        )

    def test_fatores_configuraveis(self):

        penalidades = {
            "DEFICIT": 9000,
            "FATOR_BALANCO_HIDRICO": 5,
            "FATOR_CAPACIDADE_FISICA": 3,
        }

        refs = calcular_referencias(
            penalidades, 2.5
        )

        componente = SimpleNamespace(
            local_name="hydro_bal"
        )

        self.assertEqual(
            fator_restricao(
                componente,
                penalidades
            ),
            5
        )

        self.assertAlmostEqual(
            custo_folga(
                componente,
                penalidades,
                refs
            ),
            refs["volume"] * 5
        )

    def test_penalidade_sem_unidade(self):

        componente = SimpleNamespace(
            local_name="RH_100"
        )

        penalidades = {"DEFICIT": 9000}

        refs = calcular_referencias(
            penalidades, 2.5
        )

        with self.assertRaisesRegex(
            ValueError, "Unidade"
        ):

            custo_folga(
                componente,
                penalidades,
                refs
            )

    def test_leitura_fatores_padrao(self):

        dados = {
            "DEFICIT": 9000,
            "VERTIMENTO": 0.01,
            "FATOR_FOLGA_FISICA": 1.1,
            "FOLGA_OPERATIVA": 9000,
        }

        with TemporaryDirectory() as temp:

            caminho = Path(temp) / "penalidades.yaml"

            caminho.write_text(
                yaml.safe_dump(dados),
                encoding="utf-8"
            )

            resultado = ler_penalidades(caminho)

        for chave, esperado in FATORES_PADRAO.items():

            self.assertEqual(
                resultado[chave],
                esperado
            )

    def test_leitura_fatores_personalizados(self):

        dados = {
            "DEFICIT": 9000,
            "VERTIMENTO": 0.01,
            "FATOR_FOLGA_FISICA": 1.1,
            "FOLGA_OPERATIVA": 9000,

            "FATOR_BALANCO_ELETRICO": 20,
            "FATOR_BALANCO_HIDRICO": 15,
            "FATOR_CAPACIDADE_FISICA": 5,
            "FATOR_RESTRICAO_OPERATIVA": 1,
        }

        with TemporaryDirectory() as temp:

            caminho = Path(temp) / "penalidades.yaml"

            caminho.write_text(
                yaml.safe_dump(dados),
                encoding="utf-8"
            )

            resultado = ler_penalidades(caminho)

        for chave in FATORES_PADRAO:

            self.assertEqual(
                resultado[chave],
                dados[chave]
            )

    def test_leitura_fatores_invalidos(self):

        dados = {
            "DEFICIT": 9000,
            "VERTIMENTO": 0.01,
            "FATOR_FOLGA_FISICA": 1.1,
            "FOLGA_OPERATIVA": 9000,
        }

        with TemporaryDirectory() as temp:

            caminho = Path(temp) / "penalidades.yaml"

            for valor in (
                0, -1, 0.5, float("inf"),
                float("nan"), True, "10"
            ):

                with self.subTest(valor=valor):

                    dados["FATOR_BALANCO_HIDRICO"] = valor

                    caminho.write_text(
                        yaml.safe_dump(dados),
                        encoding="utf-8"
                    )

                    with self.assertRaisesRegex(
                        ValueError,
                        "FATOR_BALANCO_HIDRICO"
                    ):

                        ler_penalidades(caminho)

    def test_referencias_sem_hidreletricas(self):

        refs = calcular_referencias(
            {"DEFICIT": 9000},
            None
        )

        self.assertEqual(
            refs,
            {"energia": 9000}
        )

    def test_unidade_restricao_lpp(self):

        componente = SimpleNamespace(
            local_name="LPP_100",
            origem="elec_res"
        )

        self.assertEqual(
            unidade_restricao(componente),
            "energia"
        )

    def test_referencia_hidraulica_ausente(self):

        penalidades = {"DEFICIT": 9000}

        refs = calcular_referencias(
            penalidades, None
        )

        componente = SimpleNamespace(
            local_name="hydro_bal"
        )

        with self.assertRaisesRegex(
            ValueError, "indisponível"
        ):

            custo_folga(
                componente,
                penalidades,
                refs
            )