import json
from datetime import datetime, timedelta

from sincro.dados.alteracoes import Cadastro
from sincro.dados.read_data import ligacoes_hidraulicas


INICIO = datetime(2026, 12, 1)
HORA = timedelta(hours=1)


def test_transferencias_opostas_e_filtro_de_usinas():
    base = {108: dict(DESVIO=109, VOLMIN=3, VOLMAX=12),
            109: dict(DESVIO=118), 118: dict(DESVIO=0)}
    bombas = {109: dict(JUSANTE=108, QMIN=0, QMAX=270, NOME="Traição"),
              118: dict(JUSANTE=109)}
    cadastro = Cadastro(base, None, INICIO, INICIO)
    rede = ligacoes_hidraulicas(cadastro, [108, 109], bombas, INICIO, INICIO)
    dados = json.loads(json.dumps(rede, allow_nan=False))
    assert dados["volumes"]["108"] == [3, 12]
    assert set(dados["bombas"]) == {"109"}
    assert dados["bombas"]["109"]["JUSANTE"] == 108
    assert dados["bombas"]["109"]["QMAX"] == 270
    assert dados["desvios"] == {"108": [["2026-12-01T00:00", 109, None]]}


def test_vigencias_do_canal_e_horizonte_de_validacao():
    cadastro = Cadastro({1: {}, 2: {}}, None, INICIO, INICIO+4*HORA)
    cadastro.vigencias[1] = (
        [INICIO+i*HORA for i in range(5)],
        [{}, dict(DESVIO=2, QDESMAX=50), dict(DESVIO=2, QDESMAX=50, VOLMAX=9),
         dict(DESVIO=0), dict(DESVIO=2, QDESMAX=10)],
    )
    rede = ligacoes_hidraulicas(cadastro, [1, 2], {}, INICIO, INICIO+3*HORA)
    assert rede["bombas"] == {}
    assert rede["desvios"][1] == [["2026-12-01T01:00", 2, 50], ["2026-12-01T03:00", 0, None]]
