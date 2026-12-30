from datetime import datetime, timedelta
import json
from pathlib import Path

from math import isfinite

import yaml
import pandas as pd
from core.regularizacao import volume_em
import pyomo.environ as pyo

from .contratos import INATIVO, ler_contratos
from .cheias import limites_volume_espera
from .patamares import ler_patamares, inteiro_positivo, hora_valida
from sincro import DECK_PADRAO
from sincro.dados.alteracoes import Cadastro, hidro
from sincro.dados import utils
from core.jusante import diagnostico_canal
from core.fpha import diagnostico_fpha
from core.engolimento import limite_aplicado
from core.restricoes import tipos_hidro_habilitados, validar_cadastros_restricoes
from core.sae import sae_habilitado
from core.lpp import lpp_habilitada
from core.penalidades import FATORES_PADRAO
from sincro.dados.series import ler_series
from sincro.dados.grupos_eletricos import expandir_grupos

def parse_yaml(yaml_file):
    with open(yaml_file, encoding="utf-8") as f:
        yaml_dict = yaml.safe_load(f)
    return yaml_dict

class _CadastroRestricoesLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        vistos = set()
        for chave, _ in node.value:
            nome = self.construct_object(chave)
            if nome in vistos:
                marca = chave.start_mark
                raise ValueError(f"{marca.name}, linha {marca.line + 1}: chave repetida {nome!r}")
            vistos.add(nome)
        return super().construct_mapping(node, deep=deep)


def ler_cadastro_restricoes(caminho):
    with caminho.open(encoding="utf-8") as arquivo:
        return yaml.load(arquivo, Loader=_CadastroRestricoesLoader) or {}


def _tabela_horaria(path, cadastro, periodo):
    series = ler_series(path, cadastro, horaria=True)
    if not series:
        return pd.DataFrame()
    hora = pd.Timedelta(hours=1)
    inicio = min(rs[0][0] for rs in series.values())
    fim = max(rs[-1][1] for rs in series.values())
    if periodo:
        inicio, ultima = periodo
        fim = ultima + hora
    indice = pd.date_range(inicio, fim, inclusive="left", freq="h", name="PER")
    tabela = pd.DataFrame(index=indice, columns=list(series), dtype=float)
    for codigo, registros in series.items():
        for a, b, valor in registros:
            tabela.loc[a:b - hora, codigo] = valor
        faltas = tabela[codigo].isna()
        if faltas.any():
            raise ValueError(f"{path}: falta valor para COD {codigo} em {indice[faltas][0]}")
    return tabela


def demanda(path, sub=None, periodo=None):
    with pd.ExcelFile(path) as livro:
        if "Series" in livro.sheet_names:
            if sub is None:
                raise ValueError(f"{path}: informe o cadastro de submercados")
            nomes = {c: s["NOME"] for c, s in sub.items() if s["TIPO"] == "REAL"}
            return _tabela_horaria(path, nomes, periodo).rename(columns=nomes).to_dict("index")
        tabela = pd.read_excel(livro, index_col="PER")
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
    return tabela.to_dict("index")


def ler_cadastro(datafile):
    """Lê o cadastro por código de usina."""
    if Path(datafile).suffix.lower() == ".yaml":
        return parse_yaml(datafile)
    return pd.read_excel(datafile, index_col=0).to_dict("index")


def abas_renovaveis(sub):
    return tuple(mercado["NOME"] for mercado in sub.values()
                 if mercado["TIPO"] == "REAL" and mercado.get("HABILITA_UNSI", True))


def cadastro_renovaveis(fontes, sub):
    cadastro, series = {}, {}
    for cod, dados in fontes.items():
        fonte = dict(dados)
        anteriores = fonte.pop("CONJUNTOS", None)
        if anteriores is not None:
            mercados = {g["SUB"] for g in anteriores.values()}
            if len(mercados) != 1 or "SUB" in fonte:
                raise ValueError(f"unsi.yaml: informe um único SUB para a usina {cod}. Separe usinas de submercados distintos.")
            fonte["SUB"] = mercados.pop()
        mercado = sub.get(fonte["SUB"], {}) if type(fonte.get("SUB")) is int else {}
        if mercado.get("TIPO") != "REAL" or not mercado.get("HABILITA_UNSI",True):
            raise ValueError(f"unsi.yaml: SUB ausente ou inválido para a usina {cod}")
        for codigo in anteriores if anteriores is not None else (cod,):
            if codigo in series:
                raise ValueError(f"unsi.yaml: série duplicada para o código {codigo}")
            series[codigo] = cod
        cadastro[cod] = fonte
    return cadastro, series


def unsi(path, sub, fontes=None, periodo=None, *, series=None):
    if series is None:
        fontes, series = cadastro_renovaveis(fontes or {},sub)
    with pd.ExcelFile(path) as livro:
        if "Series" in livro.sheet_names:
            tabela = _tabela_horaria(path, series, periodo)
            resultado = {}
            for s, mercado in sub.items():
                colunas = {c: cod for c,cod in series.items() if fontes[cod]["SUB"] == s}
                if colunas:
                    oferta = tabela[list(colunas)].rename(columns=colunas)
                    por_fonte = oferta.T.groupby(level=0, sort=False).sum().T
                    resultado[mercado["NOME"]] = por_fonte.reset_index().to_dict("records")
            return resultado
    return {
        nome: pd.read_excel(path, sheet_name=nome).to_dict("records")
        for nome in abas_renovaveis(sub)
    }


def uhe_init(path):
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


def ute_init(path):
    return pd.read_excel(path, index_col="COD").to_dict("index")


def vazoes(path, campo=None):
    """Expande vigências inclusivas por UHE; PER identifica uma única hora."""
    tabela = pd.read_excel(path, dtype=object).dropna(how="all")
    if campo is None:
        campos = {"VAZ_INCR", "VAZ_DFL"}.intersection(tabela.columns)
        if len(campos) != 1:
            raise ValueError(f"{path}: informe uma coluna de vazão VAZ_INCR ou VAZ_DFL.")
        campo = campos.pop()
    datas = {"DATA_I", "DATA_F"}
    if "PER" in tabela and not datas.intersection(tabela.columns):
        tabela["DATA_I"] = tabela["DATA_F"] = tabela["PER"]
    elif "PER" in tabela or not datas.issubset(tabela.columns):
        raise ValueError(f"{path}: informe DATA_I e DATA_F juntas, ou apenas PER.")
    faltantes = {"COD", campo}.difference(tabela.columns)
    if faltantes:
        raise ValueError(f"{path}: faltam as colunas {sorted(faltantes)}.")

    intervalos = []
    for indice, registro in zip(tabela.index, tabela.to_dict("records")):
        inicio, fim = registro.pop("DATA_I"), registro.pop("DATA_F")
        codigo = registro["COD"]
        linha = indice + 2
        origem = f"{Path(path).name}, linha {linha}, UHE {codigo}"
        if type(codigo) not in (int, float) or not isfinite(codigo) or int(codigo) != codigo:
            raise ValueError(f"{origem}: COD deve ser um código inteiro.")
        for data in (inicio, fim):
            if (not isinstance(data, datetime) or pd.isna(data)
                    or data.minute or data.second or data.microsecond):
                raise ValueError(f"{origem}: informe datas do Excel em horas inteiras.")
        if inicio > fim:
            raise ValueError(f"{origem}: DATA_I é posterior a DATA_F.")
        valor = registro[campo]
        if type(valor) not in (int, float) or not isfinite(valor) or valor < 0:
            raise ValueError(f"{origem}: {campo} deve ser uma vazão numérica finita e não negativa.")
        intervalos.append((codigo, inicio, fim, linha, registro))

    anterior = None
    horarios = []
    for codigo, inicio, fim, linha, registro in sorted(intervalos):
        if anterior and codigo == anterior[0] and inicio <= anterior[1]:
            raise ValueError(f"{Path(path).name}: sobreposição de vigências para a UHE {codigo} "
                             f"nas linhas {anterior[2]} e {linha} em {inicio:%d/%m/%Y %H:%M}.")
        anterior = codigo, fim, linha
        horas = (pd.Timestamp(inicio),) if inicio == fim else pd.date_range(inicio, fim, freq="h")
        horarios.extend(dict(registro, PER=hora) for hora in horas)
    return horarios


def report(m,config, outpath=DECK_PADRAO / "saidas"):

    def produtibilidade_marginal(uhe, t, rho, fpha):

        from math import isfinite

        if not fpha:
            return rho

        numerador = 0.0
        denominador = 0.0

        cortes = m.cortes_fpha[getattr(m,"chaves_fpha",{}).get((uhe,t),str(uhe))]["planos"]

        for k, (_, _, cq, _) in enumerate(cortes):

            linha = m.limites_fpha[uhe, k, t]

            if not linha.active:
                continue

            dual = m.dual.get(linha)

            if dual is None or not isfinite(dual):
                return None

            peso = -1000.0 * dual

            if peso < -1e-7:
                return None

            if peso > 1e-7:
                numerador += peso * cq
                denominador += peso

        if denominador <= 0:
            return None

        return numerador / denominador

    ajustes = dict(getattr(m, "ajustes_balancos", {}))
    for chave, (corpo, limite) in getattr(m, "balancos_relaxados", {}).items():
        ajustes[chave] = pyo.value(corpo) - limite
    for linha, inferior, corpo, *_ in getattr(m, "linhas_com_folga", ()):
        familia = linha.parent_component().local_name
        if familia in ("hydro_bal", "power_bal"):
            chave = (familia, linha.index())
            ajustes[chave] = ajustes.get(chave, 0) + pyo.value(corpo) - pyo.value(inferior)
    # Relatorio de hidros
    hidro_rows = []

    jusantes = {origem: destino for destino in m.uhe
                for origem in (m.uhe_mont[destino] if hasattr(m, "uhe_mont") else ())}
    mercado_grupo = {(u, g): s for s, grupos in getattr(m, "maq_sub", {}).items()
                     for u, g in grupos if m.maq[u, g]}
    mercado_ute = {u: s for s, usinas in getattr(m, "ute_sub", {}).items() for u in usinas}
    mercados_uhe = {}
    for (u, _), s in mercado_grupo.items():
        mercados_uhe.setdefault(u, set()).add(s)
    
    def dual_em_reais(linha):
        dual = getattr(m, "dual", {}).get(linha)
        return None if dual is None else 1000 * getattr(m, "fatores_duais", {}).get(linha, 1) * dual

    def valor_agua(uhe, t):
        dual = dual_em_reais(m.hydro_bal[uhe, t])
        return -dual if dual is not None else None

    def valor_agua_transito(uhe):
        if hasattr(m, "limite_volume_fcf"):
            if uhe in m.limite_volume_fcf:
                dual = dual_em_reais(m.limite_volume_fcf[uhe])
                return -dual if dual is not None else None
        return 0.0

    def oportunidade_agua(uhe, t):

        origem = valor_agua(uhe, t)
        destino = hidro(m,"JUSANTE",uhe,t,jusantes.get(uhe))
        jusante = 0.0

        if destino in m.uhe:

            chegada = t + timedelta(hours=m.tviag[uhe, destino])

            if chegada in m.T:
                jusante = valor_agua(destino, chegada)
            else:
                jusante = valor_agua_transito(destino)

        if origem is None or jusante is None:
            return None

        return origem - jusante

    for i in m.uhe:
        mercados = mercados_uhe.get(i, set())
        for t in m.T:
            if i in getattr(m,"vigencias_uhe",{}):
                cad = m.cadastro_uhe.em(i,t)
                mercados = {cad[f"SUB_MAQ{g}"] for g in m.len_vec if cad[f"MAQ{g}"] and cad[f"SUB_MAQ{g}"] > 0}
            agua = ajustes.get(("hydro_bal", (i, t)), 0) / 0.0036
            fpha = diagnostico_fpha(m, i, t) if i in getattr(m, "uhe_fpha", ()) else {}
            oferta = {}
            if hasattr(m, "prod_const"):
                rho = (fpha["produtibilidade_mw_por_m3s"] if fpha else pyo.value(m.prod_const_horaria[i, t]))
                capacidade = 0.0
                for g in m.len_vec:
                    quantidade = hidro(m,f"MAQ{g}",i,t,m.maq[i,g])
                    if quantidade:
                        qmax = limite_aplicado(m, (i,g,t)) if hasattr(m,"qmax_maq") else hidro(m,f"QEF{g}",i,t,m.qef[i,g])
                        if hasattr(m, "potencia_efetiva_maq") and (i,g) in m.grupos_fpha:
                            cap_grupo = quantidade * m.potencia_efetiva_maq[i,g,t]
                        else:
                            cap_grupo = quantidade * min(hidro(m,f"POTEF{g}",i,t,m.potef[i,g]), rho * max(0, qmax))
                        capacidade += cap_grupo
                        if len(mercados) > 1:
                            sub = hidro(m,f"SUB_MAQ{g}",i,t,mercado_grupo.get((i,g)))
                            for campo, mw in ((f"capacidade_sub_{sub}", cap_grupo),
                                              (f"geracao_sub_{sub}", pyo.value(m.gh_maq[i,g,t]))):
                                oferta[campo] = oferta.get(campo, 0) + mw
                
                # Dual do balanço mede a variação de custo por hm³ adicional.
                # O uso local perde água na origem e a entrega à próxima UHE.
                
                oferta.update(
                                produtibilidade_mw_por_m3s=rho,
                                produtibilidade_marginal_fpha=produtibilidade_marginal(i, t, rho, fpha),
                                capacidade_hidro_mw=capacidade,
                                valor_agua_rs_hm3=valor_agua(i, t),
                                agua_oportunidade_rs_hm3=oportunidade_agua(i, t)
                )

            hidro_rows.append({
                "uhe": i,
                "submercado": next(iter(mercados)) if len(mercados) == 1 else None,
                "hora": t,
                "volume": pyo.value(volume_em(m, i, t)),
                "qinc": pyo.value(m.afl[i,t]),
                "quso": pyo.value(m.quso[i, t]),
                "qevap": pyo.value(m.qevap[i, t]),
                "qmont": pyo.value(m.qmont[i,t]),
                "qtur": pyo.value(m.u[i,t]),
                **({"vert_turbina_m3s": sum(pyo.value(m.vert_turbina[i,g,t]) for g in m.len_vec
                                             if (i,g) in m.grupos_fpha)} if hasattr(m, "vert_turbina") else {}),
                **(diagnostico_canal(m, i, t) if hasattr(m, "curvas_jus") else {}),
                **({"qmax_eng": sum(hidro(m,f"MAQ{g}",i,t,m.maq[i,g]) * limite_aplicado(m, (i, g, t))
                                     for g in m.len_vec if (i, g) in m.grupos_eng)}
                   if hasattr(m, "qmax_maq") else {}),
                "qvert": pyo.value(m.s[i,t]),
                "qdesv": pyo.value(m.dv[i, t]) if (i, t) in m.dv else 0.0,
                "qbomb": pyo.value(m.b[i, t]) if (i, t) in m.b else 0.0,
                "ghidro": pyo.value(m.gh[i,t]),
                **fpha, **oferta,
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
                "submercado": next((s for s,us in m.redes_horarias[t]["ute_sub"].items() if i in us),None)
                    if t in getattr(m,"redes_horarias",{}) else mercado_ute.get(i),
                "hora": t,
                "cvu": pyo.value(m.cvu[i, t]),
                "inflexibilidade": pyo.value(m.inflex_term[i, t]),
                "geracao": pyo.value(m.gt[i,t]),
                "disponibilidade": pyo.value(m.disp_term[i, t])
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
                "cmo": dual_em_reais(m.power_bal[s,t])
            })

    df_cmo = pd.DataFrame(cmo_rows)
    df_cmo.to_excel(f"{outpath}/cmo.xlsx", index=False)

    # Relatório de valor da água

    va_rows = []

    for i in m.uhe:
        for t in m.T:

            dual = dual_em_reais(m.hydro_bal[i, t])

            va_rows.append({
                "uhe": i,
                "hora": t,
                "volume": pyo.value(volume_em(m, i, t)),
                "volume_util": pyo.value(volume_em(m, i, t) - hidro(m,"VOLMIN",i,t,m.volmin[i])),
                "volume_minimo": pyo.value(hidro(m,"VOLMIN",i,t,m.volmin[i])),
                "volume_maximo": pyo.value(hidro(m,"VOLMAX",i,t,m.volmax[i])),
                "dual_balanco": dual,
                "valor_agua": valor_agua(i, t),
                "custo_oportunidade": oportunidade_agua(i, t),
                "unidade_marginal": "R$/hm³"
            })
    
    df_va = pd.DataFrame(va_rows)

    # Relatório das condições terminais.

    terminal_rows = []
    ultima_hora = m.T.last()

    for i in m.uhe:

        volume_final = pyo.value(volume_em(m, i, ultima_hora))

        volume_transito = (
            pyo.value(m.v_transito[i])
            if hasattr(m, "v_transito") else 0.0
        )

        volume_fcf = (
            pyo.value(m.v_fcf[i])
            if hasattr(m, "v_fcf") and i in m.v_fcf
            else None
        )

        dual_meta = (
            dual_em_reais(m.hydro_target[i])
            if i in getattr(m, "hydro_target", ()) else None
        )

        volume_meta = (
            pyo.value(m.hydro_target[i].lower)
            if i in getattr(m, "hydro_target", ()) else None
        )

        terminal_rows.append({
            "uhe": i,
            "volume_final": volume_final,
            "volume_minimo": pyo.value(hidro(m,"VOLMIN",i,ultima_hora,m.volmin[i])),
            "volume_maximo": pyo.value(hidro(m,"VOLMAX",i,ultima_hora,m.volmax[i])),
            "volume_transito": volume_transito,
            "volume_fcf": volume_fcf,
            "volume_meta": volume_meta,
            "valor_agua_final": valor_agua(i, ultima_hora),
            "valor_agua_transito": valor_agua_transito(i),
            "custo_marginal_meta": dual_meta,
            "unidade_marginal": "R$/hm³",
            "horas_regularizacao": getattr(m, "horas_regularizacao", {}).get(i),
            "volume_fixo": i in getattr(m, "volume_fixo", {}),
        })

    df_terminal = pd.DataFrame(terminal_rows)

    with pd.ExcelWriter(f"{outpath}/valor_agua.xlsx") as writer:

        df_va.to_excel(writer, sheet_name="Horario", index=False)

        df_terminal.to_excel(
            writer, sheet_name="Terminal", index=False
        )

    # Estoque no fim do estágio e potências nos dois lados das perdas de descarga.
    colunas_sae = ["sae", "submercado", "hora", "energia_inicial", "energia_final", "carga_sae",
                   "descarga_bruta", "injecao_sae", "despacho_sae"]
    registros_sae = []
    for sub in m.real:
        for i in m.sae_sub[sub] if hasattr(m, "sae_sub") else ():
            anterior = pyo.value(m.sae_inicial[i])
            for t in m.T:
                final = pyo.value(m.sae_energia[i, t])
                registros_sae.append((i, sub, t, anterior, final, pyo.value(m.sae_carga[i, t]),
                                      pyo.value(m.sae_descarga[i, t]), pyo.value(m.sae_injecao[i, t]),
                                      pyo.value(m.sae_liquido[i, t])))
                anterior = final
    pd.DataFrame(registros_sae, columns=colunas_sae).to_excel(Path(outpath) / "sae.xlsx", index=False)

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
            unidades = m.sae_sub[s] if hasattr(m, "sae_sub") else ()
            carga_sae = sum(pyo.value(m.sae_carga[i, t]) for i in unidades)
            injecao_sae = sum(pyo.value(m.sae_injecao[i, t]) for i in unidades)

            cmo = dual_em_reais(m.power_bal[s,t])

            rows.append({
                "submercado": s,
                "hora": t,
                "cmo": cmo,
                "gh": gh,
                "gt": gt,
                "ren": ren,
                "interc_net": interc,
                "contratos_liquidos": pyo.value(m.saldo_contratos[s, t]) if hasattr(m, 'saldo_contratos') else 0,
                "deficit": deficit,
                "demanda": demanda,
                "carga_sae": carga_sae,
                "injecao_sae": injecao_sae,
                "despacho_sae": injecao_sae - carga_sae,
                "consumo_bombas": pyo.value(m.demand_bomb_tot[s,t]) if hasattr(m,"demand_bomb_tot") else 0,
                "curtail": curtail,
                "demanda_liq": demanda_liq,
                "folga_energia_adicionada": max(-energia, 0),
                "folga_energia_retirada": max(energia, 0),
            })

    df = pd.DataFrame(rows)

    if getattr(m, 'contratos', ()):
        despachos = []
        for c in m.contratos:
            dados = m.dados_contratos[c]
            for t in m.T:
                potencia = pyo.value(m.contrato[c, t])
                preco = dados["HORAS"].get(t, INATIVO)[2]
                despachos.append(dict(COD=c, SUB=dados["SUB"], TIPO=dados["TIPO"], PER=t, MW=potencia,
                                      PRECO=preco, CUSTO=(1 if dados["TIPO"] == "CI" else -1)*preco*potencia))
        pd.DataFrame(despachos).to_excel(f"{outpath}/contratos.xlsx", index=False)
    df.to_excel(f"{outpath}/balanco_submercado.xlsx", index=False)   
    return None         


def ler_limites(caminho, declaracoes):
    """Agrupa as vigências por código. Uma declaração sem vigência fica inativa."""
    tabela = pd.read_excel(caminho, sheet_name="LIM", dtype={"COD": object}, keep_default_na=False, na_values={"LINF": [""], "LSUP": [""]})
    colunas = ["COD", "DATA_I", "DATA_F", "LINF", "LSUP"]
    faltantes = set(colunas) - set(tabela.columns)
    if faltantes:
        raise ValueError(f"{caminho.name}: faltam as colunas {sorted(faltantes)}")

    limites = {codigo: [] for codigo in declaracoes}
    linhas_lidas = {}
    if "PATAMAR" not in tabela:
        tabela["PATAMAR"] = ""
    for linha, valores in enumerate(tabela[colunas + ["PATAMAR"]].itertuples(index=False, name=None), 2):
        codigo, inicio, fim, inferior, superior, patamar = valores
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
        dados = declaracoes[codigo]
        modo = dados.get("INTERVALO", "PERIODO")
        vazio = pd.isna(patamar) or patamar == ""
        periodo = (inicio.to_pydatetime(), fim.to_pydatetime(), inferior, superior)
        if modo == "PATAMAR":
            if dados.get("TIPO") != "MEDIA" or not inteiro_positivo(patamar):
                raise ValueError(f"{origem}: média por patamar requer PATAMAR inteiro positivo")
            if not hora_valida(inicio) or not hora_valida(fim):
                raise ValueError(f"{origem}: vigência por patamar requer horas inteiras")
            periodo += (int(patamar),)
            chave = (codigo, periodo[0], periodo[1], int(patamar))
        else:
            if not vazio:
                raise ValueError(f"{origem}: PATAMAR requer INTERVALO: PATAMAR e TIPO: MEDIA")
            chave = (codigo, periodo)
        if chave in linhas_lidas:
            raise ValueError(f"{origem}: vigência duplicada na linha {linhas_lidas[chave]}")
        linhas_lidas[chave] = linha
        limites[codigo].append(periodo)
    return limites


def ler_limites_sae(caminho, cadastro):
    """Lê os limites do estoque ao fim de cada hora da vigência."""
    colunas = ["COD", "DATA_I", "DATA_F", "UNIDADE", "LINF", "LSUP"]
    tabela = pd.read_excel(caminho, sheet_name="LIM", usecols=colunas).dropna(how="all")
    limites = {codigo: [] for codigo in cadastro}
    for indice, linha in tabela.iterrows():
        codigo = linha["COD"]
        origem = f"{caminho.name}, linha {indice + 2}"
        if isinstance(codigo, bool) or codigo not in cadastro:
            raise ValueError(f"{origem}: código SAE desconhecido ({codigo}).")
        inicio, fim = linha["DATA_I"], linha["DATA_F"]
        if not all(isinstance(d, datetime) and pd.notna(d) for d in (inicio, fim)):
            raise ValueError(f"{origem}: DATA_I e DATA_F devem ser datas do Excel.")
        limites[codigo].append(dict(INICIO=inicio, FIM=fim, UNIDADE=linha["UNIDADE"],
                                    MIN=linha["LINF"], MAX=linha["LSUP"]))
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
    
    obrigatorias = ("FOLGA_OPERATIVA", "DEFICIT", "VERTIMENTO")
    
    opcionais = ("TURBINAMENTO", "VERTIMENTO_TURBINA", "DESVIO", "INTERCAMBIO", "CORTE_RENOVAVEL",
                 "VIOLACAO_FPHA", "VIOLACAO_EVAPORACAO", "VIOLACAO_META_VOLUME", "MOVIMENTACAO_SAE")
    
    for chave in obrigatorias + opcionais:
        if chave in opcionais and chave not in valores:
            continue
        if not isinstance(valores, dict) or chave not in valores:
            raise ValueError(f"{caminho.name}: chave obrigatória ausente: {chave}")
        valor = valores[chave]
        if type(valor) not in (int, float) or not isfinite(valor) or valor < 0:
            raise ValueError(f"{caminho.name}: {chave} deve ser um número finito maior ou igual a zero")
        if chave.startswith("VIOLACAO_") and valor == 0:
            raise ValueError(f"{caminho.name}: {chave} deve ser positiva")
    
    if valores["FOLGA_OPERATIVA"] <= 0:
        raise ValueError(f"{caminho.name}: FOLGA_OPERATIVA deve ser positiva")

    # Multiplicadores da hierarquia de penalidades.
    for chave, padrao in FATORES_PADRAO.items():

        valor = valores.setdefault(chave, padrao)

        if (
            type(valor) not in (int, float)
            or not isfinite(valor)
            or valor < 1
        ):

            raise ValueError(
                f"{caminho.name}: {chave} deve ser "
                "finito e maior ou igual a 1"
            )
    
    return valores


def ligacoes_hidraulicas(cadastro, simuladas, bombas, inicio, fim):
    """Preserva na saída as transferências e mudanças de canal do próprio estudo."""
    ativas = set(simuladas)
    rede = {"inicio": inicio.isoformat(timespec="minutes"), "bombas": {}, "desvios": {}}
    for origem, bomba in (bombas or {}).items():
        if origem in ativas and bomba["JUSANTE"] in ativas:
            rede["bombas"][origem] = {k: bomba.get(k) for k in ("JUSANTE", "NOME", "QMIN", "QMAX", "CONS")}
    rede["volumes"] = {u: [cadastro[u].get("VOLMIN"), cadastro[u].get("VOLMAX")] for u in simuladas}
    for origem in simuladas:
        datas, estados = cadastro.vigencias.get(origem, ([inicio], [cadastro[origem]]))
        anterior = (0, None)
        for data, dados in zip(datas, estados):
            if data > fim:
                break
            destino = dados.get("DESVIO")
            atual = (destino, dados.get("QDESMAX")) if destino in ativas else (0, None)
            if atual != anterior:
                rede["desvios"].setdefault(origem, []).append(
                    [data.isoformat(timespec="minutes"), *atual])
                anterior = atual
    return rede


def carregar_sistema(pasta, config, saidas=None, *, gravar_saidas=True):
    """Reúne os dados do estudo e identifica as ligações entre usinas simuladas."""
    saidas = pasta / "saidas" if saidas is None else saidas
    if gravar_saidas:
        saidas.mkdir(parents=True, exist_ok=True)
    entradas = pasta / "entradas"
    arquivos_yaml = {
        "sub": "sub", "interc": "interc", "unsi": "unsi",
        "elec_res": "restricoes_eletricas", "hidr_res": "restricoes_hidraulicas",
        "bomb": "bomb", "tviag": "tviag", "cortes": "cortes_decomp",
    }
    sistema = {
        chave: (ler_cadastro_restricoes if chave in ("hidr_res", "elec_res") else parse_yaml)(
            pasta / "sistema" / f"{nome}.yaml")
        for chave, nome in arquivos_yaml.items()
    }
    arquivo_lpp = pasta / "sistema" / "restricoes_lpp.yaml"
    if lpp_habilitada(config) and arquivo_lpp.exists():
        sistema["lpp"] = ler_cadastro_restricoes(arquivo_lpp)
    arquivo_parametros = pasta / "sistema" / "param_eletricos.yaml"
    if config["HABILITA_RES_ELETR"] and arquivo_parametros.exists():
        parametros = ler_cadastro_restricoes(arquivo_parametros)
        if parametros:
            sistema["param_eletricos"] = ler_series(entradas / "param_eletricos.xlsx", parametros)
    sistema["penalidades"] = ler_penalidades(pasta / "sistema" / "penalidades.yaml")
    arquivo_sae = pasta / "sistema" / "sae.yaml"
    cadastro_sae = parse_yaml(arquivo_sae) if sae_habilitado(config) and arquivo_sae.exists() else None
    sistema["sae"] = {} if cadastro_sae is None else cadastro_sae
    if sistema["sae"]:
        arquivo_limites = entradas / "limites_sae.xlsx"
        if arquivo_limites.exists() or not all("LIMITES" in d for d in sistema["sae"].values()):
            limites = ler_limites_sae(arquivo_limites, sistema["sae"])
            for codigo, dados in sistema["sae"].items():
                dados["LIMITES"] = limites[codigo]
    if config.get("HABILITA_POLI_JUSANTE", False):
        sistema["poli_jusante"] = parse_yaml(pasta / "sistema" / "poli_jusante.yaml")
    if config["PROD_HIDR"] == "FPHA":
        sistema["dados_fpha"] = parse_yaml(pasta / "sistema" / "dados_fpha.yaml")
        sistema["mlt"] = parse_yaml(pasta / "sistema" / "mlt.yaml")["mlt"]
        sistema["arquivo_fpha"] = pasta / "sistema" / "cortes_fpha.json"
    for chave, habilitada in (("hidr_res", tipos_hidro_habilitados(config)), ("elec_res", config["HABILITA_RES_ELETR"])):
        if habilitada:
            caminho = entradas / f"{arquivos_yaml[chave]}.xlsx"
            sistema[f"{chave}_limites"] = ler_limites(caminho, sistema[chave])
    periodo = tuple(datetime.strptime(config[k], "%d/%m/%Y %H:%M") for k in ("PER_INI", "PER_FIM"))
    # A grade só é necessária para médias por patamar habilitadas e vigentes.
    if "MEDIA" in tipos_hidro_habilitados(config) and any(
        dados.get("TIPO") == "MEDIA" and dados.get("INTERVALO") == "PATAMAR"
        and any(a <= periodo[1] and b >= periodo[0]
                for a, b, *_ in sistema.get("hidr_res_limites", {}).get(c, ()))
        for c, dados in sistema["hidr_res"].items()
    ):
        sistema["patamares"] = ler_patamares(entradas / "discretizacao.xlsx", periodo)
    arquivo_contratos = pasta / "sistema" / "contratos.yaml"
    sistema["contratos"] = ler_contratos(
        ler_cadastro_restricoes(arquivo_contratos) if arquivo_contratos.exists() else {},
        entradas / "contratos.xlsx", sistema["sub"], periodo)
    arquivo_hidro = entradas / "alterar_hidro.xlsx" if config.get("HABILITA_MOD_HIDRO", True) else None
    cadastro = Cadastro(ler_cadastro(pasta / "sistema/cadastro_uhe.yaml"), arquivo_hidro, *periodo)
    iniciais_term = ute_init(entradas / "term_init.xlsx")
    base_term = ler_cadastro(pasta / "sistema/cadastro_ute.yaml")
    for cod, dados in base_term.items():
        dados.setdefault("GTMIN", iniciais_term.get(cod, {}).get("GTMIN", 0))
    termicas = Cadastro(base_term, entradas / "alterar_term.xlsx", *periodo)

    hidro_init = uhe_init(entradas / "hidro_init.xlsx")
    controle = pasta / "sistema" / "controle_cheias.yaml"
    sistema["volume_espera"] = limites_volume_espera(
        ler_cadastro_restricoes(controle) if controle.exists() else {},
        entradas / "volume_espera.xlsx", cadastro, hidro_init, periodo)
    simuladas = list(hidro_init)
    montantes = utils.upstream(cadastro, simuladas)
    utils.draw_upstreams(cadastro, simuladas, saidas / "cascatas.txt" if gravar_saidas else None, montantes=montantes)
    if gravar_saidas:
        utils.write_upstream_txt(montantes, saidas / "upstreams.txt")

    if config.get("MODO_VALIDACAO"):
        periodo = (periodo[0], min(periodo[1], periodo[0] + timedelta(hours=11)))
    if gravar_saidas:
        rede = ligacoes_hidraulicas(cadastro, simuladas, sistema["bomb"], *periodo)
        (saidas / "ligacoes_hidraulicas.json").write_text(
            json.dumps(rede, ensure_ascii=False), encoding="utf8")
    sistema["unsi"], series_unsi = cadastro_renovaveis(sistema["unsi"], sistema["sub"])
    sistema.update({
        "config": config,
        "saidas": saidas,
        "uhe": cadastro,
        "uhe_init": hidro_init,
        "usos_consultivos": (ler_usos_consultivos(entradas / "usos_consultivos.xlsx", hidro_init)
                             if config.get("HABILITA_USOS_CONSULTIVOS", True) else []),
        "ute": termicas,
        "ute_init": iniciais_term,
        "demanda": demanda(entradas / "demanda.xlsx", sistema["sub"], periodo),
        "renovaveis": unsi(entradas / "renovaveis.xlsx", sistema["sub"], sistema["unsi"], periodo,series=series_unsi),
        "vazoes": vazoes(entradas / "vazoes.xlsx", "VAZ_INCR"),
        "defluencias": vazoes(entradas / "defluencias.xlsx", "VAZ_DFL"),
    })
    if config["HABILITA_RES_ELETR"]:
        arquivo = pasta/"sistema/grupos_eletricos.yaml"
        expandir_grupos(sistema, ler_cadastro_restricoes(arquivo) if arquivo.exists() else {})
    validar_cadastros_restricoes(sistema)
    return sistema
