"""Converte um deck DESSEM descompactado usando a grade do próprio estudo."""
from pathlib import Path
from tempfile import TemporaryDirectory

from sincro.conversores import decomp, hibrido


def grade_tm(ds, arquivo):
    inicio, fim = ds.horizonte
    instante = inicio
    patamares = {}
    for linha in ds.arquivo("DADGER").read_text("latin1").splitlines():
        if not linha.startswith("TM "):
            continue
        campos = linha.split()
        dur = float(campos[4])
        pat = {"PESADA":1,"MEDIA":2,"LEVE":3}.get(campos[-1].upper())
        if pat is None or not (2*dur).is_integer():
            raise ValueError(f"Patamar ou duração TM sem representação horária: {linha}")
        for _ in range(int(2*dur)):
            hora = instante.replace(minute=0)
            if patamares.setdefault(hora,pat) != pat:
                raise ValueError(f"Dois patamares TM na hora {hora}. Informe --discretizacao.")
            instante += decomp.HORA/2
    if instante != fim:
        raise ValueError("Horizonte da grade TM inconsistente")
    decomp.planilha(arquivo,"DISCRETIZACAO",["ESTAGIO","PER","DUR","PATAMAR"],
                    [(i,t,1,p) for i,(t,p) in enumerate(patamares.items(),1)])


def converter(deck, saida, discretizacao=None):
    ds = hibrido.Dessem(Path(deck).resolve())
    destino = Path(saida).resolve()
    if destino.exists():
        raise FileExistsError(f"Destino já existe: {destino}")
    destino.parent.mkdir(exist_ok=True, parents=True)
    mapa = {"etapas":dict.fromkeys(hibrido.ETAPAS,"DESSEM")}
    with TemporaryDirectory(dir=destino.parent) as tmp:
        if discretizacao is None:
            discretizacao = Path(tmp)/"discretizacao.xlsx"
            grade_tm(ds,discretizacao)
        return hibrido.converter_fontes(mapa,None,ds.pasta,discretizacao,destino,ds.pasta.name)
