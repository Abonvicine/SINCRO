from datetime import datetime
import json
from pathlib import Path
from math import isfinite

import yaml
import pandas as pd
import pyomo.environ as pyo

import utils
from core.jusante import diagnostico_canal
from core.fpha import diagnostico_fpha
from core.engolimento import limite_aplicado

def parse_yaml(yaml_file):
    with open(yaml_file, "r") as f:
        yaml_dict = yaml.safe_load(f)
    return yaml_dict

def disc(path, format = "Excel"):
    if format=="Excel":
        return pd.read_excel(path, index_col="PER").to_dict("Records")
    else:
        return None   

def demanda(path, format = "Excel", sub=None):
    if format=="Excel":
        tabela = pd.read_excel(path, index_col="PER")
        for mercado in (sub or {}).values():
            arquivo = mercado.get("ARQUIVO_DEMANDA")
            if mercado["TIPO"] != "REAL":
                continue
            nome = mercado["NOME"]
            if arquivo:
                serie = pd.read_excel(path.parent / arquivo, usecols=["PER", nome], index_col="PER")[nome]
            else:
                arquivo = Path(path).name
                if nome not in tabela:
                    raise ValueError(f"{arquivo}: coluna de demanda ausente para {nome}")
                serie = tabela[nome]
            if not serie.index.is_unique:
                raise ValueError(f"{arquivo}: horário duplicado na demanda de {nome}")
            carga = pd.to_numeric(serie.reindex(tabela.index), errors="coerce")
            invalidos = carga.isna() | (carga < 0) | (carga == float("inf"))
            if invalidos.any():
                raise ValueError(f"{arquivo}: demanda ausente ou inválida para {nome} em {carga.index[invalidos][0]}")
            tabela[nome] = carga
        return tabela.to_dict("Index")
    else:
        return None

def uhe_data(datafile, print_uhe = False) -> dict:
    cad_uhe = pd.read_excel(datafile, index_col = 0)
    uhe = cad_uhe.to_dict("index")

    if print_uhe:
        for key, value in uhe.items():
            print(f"UHE ({key:>3.0f}) -> {value['NOME']}")
    return uhe

def modif(datafile) -> dict:
    modif = pd.read_excel(datafile).to_dict("records")
    return modif

def ute_data(datafile, print_ute = False) -> dict:
    cad_ute = pd.read_excel(datafile, index_col = 0)
    ute = cad_ute.to_dict("index")

    if print_ute:
        for key, value in ute.items():
            print(f"UTE ({key:>3.0f}) -> {value['NOME']}")
    return ute

def unsi(path,format = "Excel",sub = {}):
    sub_list = []
    for _, s in sub.items():
        if s["TIPO"] == "REAL" and s.get("HABILITA_UNSI", True):
            sub_list.append(s["NOME"])
    data = {}
    for s in sub_list:    
        if format=="Excel":
            data[s] = pd.read_excel(path, sheet_name=s).to_dict("Records")
        else:
            return None
    return data

def uhe_init(path, format = "Excel"):
    if format=="Excel":
        campo = "HABILITA_EVAPORACAO"
        tabela = pd.read_excel(path, index_col="COD", dtype={campo: object})
        if campo in tabela:
            flags = {"true": True, "verdadeiro": True, "1": True,
                     "false": False, "falso": False, "0": False}
            for codigo, valor in tabela[campo].items():
                chave = str(valor).strip().lower()
                if chave not in flags:
                    raise ValueError(f"hidro_init.xlsx, UHE {codigo}: informe VERDADEIRO ou FALSO em {campo}")
                tabela.at[codigo, campo] = flags[chave]
        return tabela.to_dict("index")
    else:
        return None

def ute_init(path, format = "Excel"):
    if format=="Excel":
        return pd.read_excel(path, index_col="COD").to_dict("Index")
    else:
        return None

def vazoes(path, format = "Excel"):
    if format == "Excel":
        return pd.read_excel(path).to_dict("Records")
    else:
        return None  

def report(m,config, outpath = "./Saidas"):
    ajustes = dict(getattr(m, "ajustes_balancos", {}))
    for linha, inferior, corpo, _, _, _ in getattr(m, "linhas_com_folga", ()):
        familia = linha.parent_component().local_name
        if familia in ("hydro_bal", "power_bal"):
            chave = (familia, linha.index())
            ajustes[chave] = ajustes.get(chave, 0) + pyo.value(corpo) - pyo.value(inferior)
    # Relatorio de hidros
    hidro_rows = []

    for i in m.uhe:
        for t in m.T:
            agua = ajustes.get(("hydro_bal", (i, t)), 0) / 0.0036
            hidro_rows.append({
                "uhe": i,
                "hora": t,
                "volume": pyo.value(m.v[i,t]),
                "qinc": pyo.value(m.afl[i,t]),
                "quso": pyo.value(m.quso[i, t]),
                "qevap": pyo.value(m.qevap[i, t]),
                "qmont": pyo.value(m.qmont[i,t]),
                "qtur": pyo.value(m.u[i,t]),
                **(diagnostico_canal(m, i, t) if hasattr(m, "curvas_jus") else {}),
                **({"qmax_eng": sum(m.maq[i, g] * limite_aplicado(m, (i, g, t))
                                     for g in m.len_vec if (i, g) in m.grupos_eng)}
                   if hasattr(m, "qmax_maq") else {}),
                "qvert": pyo.value(m.s[i,t]),
                "qdesv": pyo.value(m.dv[i,t]),
                "qbomb": pyo.value(m.b[i,t]),
                "ghidro": pyo.value(m.gh[i,t]),
                **(diagnostico_fpha(m, i, t) if hasattr(m, "cortes_fpha") else {}),
                "folga_agua_adicionada": max(agua, 0),
                "folga_agua_retirada": max(-agua, 0),
                **({"qevap_calculada": pyo.value(m.qevap_calculada[i, t]),
                    "folga_evaporacao": abs(pyo.value(m.qevap[i, t] - m.qevap_calculada[i, t]))}
                   if hasattr(m, "qevap_calculada") else {}),
            })
    
    df_hidro = pd.DataFrame(hidro_rows)
    df_hidro.to_excel(f"{outpath}/hidro.xlsx", index=False)
    if hasattr(m, "cortes_fpha"):
        (Path(outpath) / "cortes_fpha_estudo.json").write_text(
            json.dumps(m.cortes_fpha, ensure_ascii=False, allow_nan=False), encoding="utf8")

    # Relatorio de termicas
    term_rows = []

    for i in m.ute:
        for t in m.T:
            term_rows.append({
                "ute": i,
                "hora": t,
                "cvu": pyo.value(m.cvu[i]),
                "inflexibilidade": pyo.value(m.inflex_term[i]),
                "geracao": pyo.value(m.gt[i,t]),
                "disponibilidade": pyo.value(m.disp_term[i])
            })

    df_term = pd.DataFrame(term_rows)
    df_term.to_excel(f"{outpath}/termicas.xlsx", index=False)
    
    # Relatorio de termicas
    itc_rows = []

    for f in m.flux:
        for t in m.T:
            itc_rows.append({
                "fluxo": f,
                "hora": t,
                "valor": pyo.value(m.itc[f,t])
            })

    df_itc = pd.DataFrame(itc_rows)
    df_itc.to_excel(f"{outpath}/intercambio.xlsx", index=False)
    
    # Relatorio de cmo    
    cmo_rows = []

    for s in m.sub:
        for t in m.T:
            cmo_rows.append({
                "submercado": s,
                "hora": t,
                "cmo": m.dual[m.power_bal[s,t]] * 1000 if hasattr(m, "dual") else None
            })

    df_cmo = pd.DataFrame(cmo_rows)
    df_cmo.to_excel(f"{outpath}/cmo.xlsx", index=False)

    # Relatorio de valor da agua
    va_rows = []

    if config["HABILITA_META_VARM"]:
        for i in m.uhe:

            dual = (
                m.dual[m.hydro_target[i]]
                if hasattr(m, "dual")
                else None
            )

            valor_agua = -dual if dual is not None else None

            va_rows.append({
                "uhe": i,
                "volume_final": pyo.value(m.v[i, m.T.last()]),
                "volume_meta": pyo.value(m.v_meta[i]),
                "dual_meta": dual,
                "valor_agua": valor_agua
            })

        df_va = pd.DataFrame(va_rows)

        df_va.to_excel(
            f"{outpath}/valor_agua.xlsx",
            index=False
        )

    # Relatorio de balanço
    rows = []

    for s in m.real:
        for t in m.T:

            energia = ajustes.get(("power_bal", (s, t)), 0)
            gh = pyo.value(m.gh_sub[s,t])
            gt = pyo.value(m.gt_sub[s,t])
            interc = pyo.value(m.itc_net[s,t])
            deficit = pyo.value(m.df[s,t])
            ren = pyo.value(m.ren_tot[s,t])
            curtail = pyo.value(m.ren_max_tot[s,t]) - ren
            demanda = pyo.value(m.demanda[s,t])
            demanda_liq = demanda - ren

            cmo = m.dual[m.power_bal[s,t]] if hasattr(m, "dual") else None

            rows.append({
                "submercado": s,
                "hora": t,
                "cmo": cmo,
                "gh": gh,
                "gt": gt,
                "ren": ren,
                "interc_net": interc,
                "deficit": deficit,
                "demanda": demanda,
                "curtail": curtail,
                "demanda_liq": demanda_liq,
                "folga_energia_adicionada": max(-energia, 0),
                "folga_energia_retirada": max(energia, 0),
            })

    df = pd.DataFrame(rows)

    df.to_excel(f"{outpath}/balanco_submercado.xlsx", index=False)   
    return None         


def ler_limites(caminho, declaracoes):
    """Agrupa as vigências por código. Uma declaração sem vigência fica inativa."""
    tabela = pd.read_excel(caminho, sheet_name="LIM")
    colunas = ["COD", "DATA_I", "DATA_F", "LINF", "LSUP"]
    faltantes = set(colunas) - set(tabela.columns)
    if faltantes:
        raise ValueError(f"{caminho.name}: faltam as colunas {sorted(faltantes)}")

    limites = {codigo: [] for codigo in declaracoes}
    for linha, valores in enumerate(tabela[colunas].itertuples(index=False, name=None), 2):
        codigo, inicio, fim, inferior, superior = valores
        origem = f"{caminho.name}, linha {linha} ({codigo})"
        if codigo not in declaracoes:
            raise ValueError(f"{origem}: código ausente no YAML")
        if not all(isinstance(d, datetime) and pd.notna(d) for d in (inicio, fim)):
            raise ValueError(f"{origem}: DATA_I e DATA_F devem ser datas do Excel")
        if inicio > fim:
            raise ValueError(f"{origem}: DATA_I posterior a DATA_F")
        inferior = None if pd.isna(inferior) else inferior
        superior = None if pd.isna(superior) else superior
        definidos = [v for v in (inferior, superior) if v is not None]
        if not definidos or not all(isinstance(v, (int, float)) and isfinite(v) for v in definidos):
            raise ValueError(f"{origem}: preencha LINF ou LSUP com um valor numérico")
        if inferior is not None and superior is not None and inferior > superior:
            raise ValueError(f"{origem}: LINF maior que LSUP")
        limites[codigo].append((inicio.to_pydatetime(), fim.to_pydatetime(), inferior, superior))
    return limites


def ler_usos_consultivos(caminho, usinas):
    """Lê vazões em m³/s por intervalo inclusivo: positivas entram e negativas saem."""
    tabela = pd.read_excel(caminho, sheet_name="USOS")
    colunas = ["COD", "DATA_I", "DATA_F", "VAZAO"]
    faltantes = set(colunas) - set(tabela.columns)
    if faltantes:
        raise ValueError(f"{caminho.name}: faltam as colunas {sorted(faltantes)}")

    registros = []
    for indice, linha in tabela[colunas].dropna(how="all").iterrows():
        codigo, inicio, fim, vazao = linha
        origem = f"{caminho.name}, linha {indice + 2} (UHE {codigo})"
        if codigo not in usinas:
            raise ValueError(f"{origem}: código de UHE não simulada")
        if not all(isinstance(d, datetime) and pd.notna(d) for d in (inicio, fim)):
            raise ValueError(f"{origem}: DATA_I e DATA_F devem ser datas do Excel")
        if inicio > fim:
            raise ValueError(f"{origem}: DATA_I posterior a DATA_F")
        if isinstance(vazao, bool) or not isinstance(vazao, (int, float)) or not isfinite(vazao):
            raise ValueError(f"{origem}: informe uma VAZAO numérica finita em m³/s")
        registros.append((codigo, inicio, fim, vazao))
    return registros


def ler_penalidades(caminho):
    with caminho.open(encoding="utf-8") as arquivo:
        valores = yaml.safe_load(arquivo)
    if isinstance(valores, dict):
        valores.setdefault("FOLGA_OPERATIVA", valores.get("DEFICIT"))
    for chave in ("FOLGA_OPERATIVA", "DEFICIT", "VERTIMENTO", "FATOR_FOLGA_FISICA"):
        if not isinstance(valores, dict) or chave not in valores:
            raise ValueError(f"{caminho.name}: chave obrigatória ausente: {chave}")
        valor = valores[chave]
        if type(valor) not in (int, float) or not isfinite(valor) or valor < 0:
            raise ValueError(f"{caminho.name}: {chave} deve ser um número finito maior ou igual a zero")
    if valores["FOLGA_OPERATIVA"] <= 0:
        raise ValueError(f"{caminho.name}: FOLGA_OPERATIVA deve ser positiva")
    if valores["FATOR_FOLGA_FISICA"] <= 1:
        raise ValueError(f"{caminho.name}: FATOR_FOLGA_FISICA deve ser maior que 1")
    return valores


def carregar_sistema(pasta, config, saidas=Path("Saidas")):
    """Reúne os dados do estudo e identifica as ligações entre usinas simuladas."""
    entradas = pasta / "Dados de Entrada"
    arquivos_yaml = {
        "sub": "sub", "ree": "ree", "interc": "interc", "unsi": "unsi",
        "elec_res": "restricoes_eletricas", "hidr_res": "restricoes_hidraulicas",
        "bomb": "bomb", "tviag": "tviag", "cortes": "cortes_decomp",
    }
    sistema = {
        chave: parse_yaml(pasta / "sistema" / f"{nome}.yaml")
        for chave, nome in arquivos_yaml.items()
    }
    sistema["penalidades"] = ler_penalidades(pasta / "sistema" / "penalidades.yaml")
    if config.get("HABILITA_POLI_JUSANTE", False):
        sistema["poli_jusante"] = parse_yaml(pasta / "sistema" / "poli_jusante.yaml")
    if config["PROD_HIDR"] == "FPHA":
        sistema["dados_fpha"] = parse_yaml(pasta / "sistema" / "dados_fpha.yaml")
        sistema["mlt"] = parse_yaml(pasta / "sistema" / "mlt.yaml")["mlt"]
        sistema["arquivo_fpha"] = pasta / "sistema" / "cortes_fpha.json"
    for chave, habilitada in (("hidr_res", "HABILITA_RES_HIDRO"), ("elec_res", "HABILITA_RES_ELETR")):
        if config[habilitada]:
            caminho = entradas / f"{arquivos_yaml[chave]}.xlsx"
            sistema[f"{chave}_limites"] = ler_limites(caminho, sistema[chave])
    cadastro = uhe_data(entradas / "cadastro_uhe.xlsx")
    if config["HABILITA_MOD_HIDRO"]:
        alteracoes = modif(entradas / "modifs.xlsx")
        cadastro = utils.apply_modifs(cadastro, alteracoes, save_file=True, filepath=saidas / "uhe_modif.xlsx")

    hidro_init = uhe_init(entradas / "hidro_init.xlsx")
    simuladas = list(hidro_init)
    montantes = utils.upstream(cadastro, simuladas)
    utils.draw_upstreams(cadastro, simuladas, saidas / "cascatas.txt")
    utils.write_upstream_txt(montantes, saidas / "upstreams.txt")

    sistema.update({
        "config": config,
        "uhe": cadastro,
        "uhe_init": hidro_init,
        "usos_consultivos": (ler_usos_consultivos(entradas / "usos_consultivos.xlsx", hidro_init)
                             if config.get("HABILITA_USOS_CONSULTIVOS", True) else []),
        "montantes": montantes,
        "ute": ute_data(entradas / "cadastro_ute.xlsx"),
        "ute_init": ute_init(entradas / "term_init.xlsx"),
        "demanda": demanda(entradas / "demanda.xlsx", sub=sistema["sub"]),
        "renovaveis": unsi(entradas / "renovaveis.xlsx", sub=sistema["sub"]),
        "vazoes": vazoes(entradas / "vazoes.xlsx"),
        "defluencias": vazoes(entradas / "defluencias.xlsx"),
    })
    if "dados_fpha" in sistema:
        origens = {j for d in sistema["dados_fpha"]["influencias"].values()
                   for j in d.get("incrementais", {})}
        sistema["max_incremental_fpha"] = {
            j: max((r["VAZ_INCR"] for r in sistema["vazoes"] if r["COD"] == j), default=0)
            for j in origens
        }
    return sistema
