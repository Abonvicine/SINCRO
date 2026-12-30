"""Converte um deck DESSEM descompactado usando a grade do próprio estudo."""
import yaml
from pathlib import Path
from tempfile import TemporaryDirectory

from sincro.conversores import decomp, hibrido


def grade_tm(ds, arquivo):
    patamares = {}
    for estagio in ds.estagios_tm:
        try:
            patamar = {"PESADA":1, "MEDIA":2, "LEVE":3}[estagio.patamar]
        except KeyError:
            raise ValueError(f"Patamar TM desconhecido em {estagio.inicio}: {estagio.patamar}") from None
        instante = estagio.inicio
        while instante < estagio.fim:
            # Cada hora contém duas meias-horas. Em empate, prevalece a primeira.
            patamares.setdefault(instante.replace(minute=0), patamar)
            instante += decomp.HORA/2
    decomp.planilha(arquivo,"DISCRETIZACAO",["ESTAGIO","PER","DUR","PATAMAR"],
                    [(i,t,1,p) for i,(t,p) in enumerate(patamares.items(),1)])


def converter(deck, saida, discretizacao=None, mapa_barras=None, **opcoes):
    ds = hibrido.Dessem(Path(deck).resolve())
    destino = Path(saida).resolve()
    if destino.exists():
        raise FileExistsError(f"Destino já existe: {destino}")
    destino.parent.mkdir(exist_ok=True, parents=True)
    mapa = {"etapas":dict.fromkeys(hibrido.ETAPAS,"DESSEM")}
    if mapa_barras is not None:
        barras = yaml.load(Path(mapa_barras).read_text("utf8"), Loader=hibrido.LeitorMapa)
        hibrido.validar_barras(barras)
        mapa["equivalencias"] = {"barras_submercados": barras}
    with TemporaryDirectory(dir=destino.parent) as tmp:
        if discretizacao is None:
            discretizacao = Path(tmp)/"discretizacao.xlsx"
            grade_tm(ds,discretizacao)
        return hibrido.converter_fontes(mapa,None,ds.pasta,discretizacao,destino,ds.pasta.name, **opcoes)
