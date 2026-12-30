from datetime import datetime
from struct import pack_into
from types import SimpleNamespace

import pandas as pd
import pytest

from sincro import cli
from sincro.conversores import decomp, dessem, fontes_dessem, hibrido


INICIO = datetime(2026, 12, 1)


def registros(pasta, tamanho, fonte):
    from idecomp.decomp import Dadger
    from idessem.dessem.entdados import Entdados

    dados = bytearray(320 * tamanho)
    linhas = []
    for i, valor in enumerate(("", "0", "35.5", ""), 1):
        base = (i - 1) * tamanho
        dados[base:base+12] = b"USINA       "
        pack_into("<ff", dados, base+40, 10, 50 if i != 4 else 10)
        pack_into("<fc", dados, base+tamanho-5, 30, b"D")
        if fonte == "DECOMP":
            linhas.append(f"UH  {i:3d}   1   {valor:>10}               1")
        else:
            linhas.append(f"UH  {i:3d}  TESTE           1   {valor:>10}1 I  0 0")
    (pasta/"hidr.dat").write_bytes(dados)
    arquivo = pasta/"uh.dat"
    arquivo.write_text("\n".join(linhas)+"\n")
    leitor = Dadger if fonte == "DECOMP" else Entdados
    return leitor.read(str(arquivo))


@pytest.mark.parametrize("tamanho", [792, 832])
@pytest.mark.parametrize("fluxo", ["DECOMP", "DESSEM", "HIBRIDO"])
def test_estado_inicial(tmp_path, tamanho, fluxo, monkeypatch):
    dad = registros(tmp_path, tamanho, fluxo)
    ac = ["AC    1 VOLMIN 20"]
    destino = tmp_path/"caso"
    if fluxo == "DESSEM":
        grade = tmp_path/"grade.xlsx"
        decomp.planilha(grade, "GRADE", ["ESTAGIO", "PER", "DUR", "PATAMAR"], [[1, INICIO, 1, 1]])
        monkeypatch.setattr(fontes_dessem, "cadastro", lambda *args: {})
        hibrido.iniciar_por_dessem(destino, SimpleNamespace(dad=dad), grade, INICIO,
                                   INICIO+decomp.HORA, tmp_path/"hidr.dat", tamanho, ac)
    else:
        destino.mkdir()
        caso = decomp.Caso(destino, [(INICIO, 1, 1)])
        uh = dad.uh(df=True) if fluxo == "HIBRIDO" else None
        dc = registros(tmp_path, tamanho, "DECOMP") if uh is not None else dad
        decomp.agua(caso, dc, tmp_path, ac, None, (2026, 12),
                    uh_selecionadas=uh, converter_afluencias=False)
        assert caso.cad["cadastro_uhe"][1]["VOLMIN"] == 10
    tabela = pd.read_excel(destino/"entradas/hidro_init.xlsx")
    assert tabela.VUTIL.tolist() == pytest.approx([100/3, 0, 35.5, 0])
    assert tabela.HABILITA_EVAPORACAO.all()
    assert tabela.NOME.iloc[0] == ("USINA" if fluxo == "DECOMP" else "TESTE")


def test_referencia_incompativel(tmp_path):
    uh = registros(tmp_path, 832, "DECOMP").uh(df=True).iloc[:1]
    with pytest.raises(ValueError, match="UHE 1.*VOLREF"):
        decomp.salvar_estado_hidraulico(tmp_path, uh, {1: dict(VOLMIN=40, VOLMAX=50, VOLREF=30)})
    assert not (tmp_path/"hidro_init.xlsx").exists()


@pytest.mark.parametrize("modulo, argumentos", [
    (decomp, ["decomp", "dc", "--discretizacao", "grade.xlsx", "-o", "saida"]),
    (dessem, ["dessem", "ds", "-o", "saida"]),
    (hibrido, ["hibrido", "projeto"]),
])
def test_opcoes_cli(monkeypatch, modulo, argumentos):
    config = dict(LIMITE_HORAS_REGULARIZACAO=24, ESTRATEGIA_FOLGAS="ADAPTATIVA")
    def converter(*args, **kwargs):
        decomp.configurar_modelo(config, **kwargs)
        return "saida"
    monkeypatch.setattr(modulo, "converter", converter)
    assert cli.main(["-converter", *argumentos]) == 0
    assert config == dict(LIMITE_HORAS_REGULARIZACAO=24, ESTRATEGIA_FOLGAS="ADAPTATIVA")
    assert cli.main(["-converter", *argumentos, "--limite-horas-regularizacao", "0",
                     "--estrategia-folgas", "completa"]) == 0
    assert config == dict(LIMITE_HORAS_REGULARIZACAO=0, ESTRATEGIA_FOLGAS="COMPLETA")


@pytest.mark.parametrize("valor", [-1, float("nan"), float("inf")])
def test_limite_invalido(valor):
    with pytest.raises(ValueError, match="LIMITE_HORAS"):
        decomp.configurar_modelo({}, valor)


def test_referencias_esparsas():
    sistema = dict(uhe_init={1: {}}, sub={}, unsi={}, ute_init={}, interc={}, bomb={},
                   config={"HABILITA_FCF": False}, hidr_res={"R": {"EXPR": "QBOM(1) + QDES(1)"}})
    fontes_dessem.validar_referencias(sistema)
    sistema["hidr_res"]["R"]["EXPR"] = "QBOM(2)"
    with pytest.raises(ValueError, match="ausente"):
        fontes_dessem.validar_referencias(sistema)


def test_grade_fpha_considera_vigencias(tmp_path):
    from sincro.conversores import fpha_dessem

    caso = decomp.Caso(tmp_path, [(INICIO, 1, 1), (INICIO+decomp.HORA, 2, 1)])
    base = dict(VOLMIN=10, VOLMAX=10, **{f"MAQ{i}": 0 for i in range(1, 6)})
    caso.cad["cadastro_uhe"] = {1: base, 2: dict(base, MAQ1=1), 3: base}
    final = caso.cad["cadastro_uhe"].copy()
    final[1] = dict(base, MAQ2=1, VOLMAX=20)
    caso.alteracoes_hidro(caso.cad["cadastro_uhe"], {1: caso.cad["cadastro_uhe"], 2: final})
    caso.salvar()
    mlt = tmp_path/"mlt.dat"
    mlt.write_bytes(bytes(12*320*4))
    ds = SimpleNamespace(indice={"MLT"}, arquivo=lambda nome: mlt, dad=SimpleNamespace(fp=lambda df: None))
    config = dict(PER_INI="01/12/2026 00:00", PER_FIM="01/12/2026 01:00")
    fpha_dessem.converter(ds, tmp_path, config)
    grade = fontes_dessem.cadastro(tmp_path, "dados_fpha")["grade"]
    assert grade == {1: {"nv": 5, "nq": 5}, 2: {"nv": 1, "nq": 5}}
