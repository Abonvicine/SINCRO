"""Migração SINCRO a6cac86: médias por patamar consultam discretizacao.xlsx.
Execute na raiz do repositório. --check valida sem gravar.
"""
import argparse
import ast
from pathlib import Path


def trocar(s, a, b):
    if s.count(a) != 1:
        raise ValueError(f'Trecho esperado não encontrado exatamente uma vez: {a[:120]!r}')
    return s.replace(a, b, 1)


def converter(s):
    a = s.index('        if por_patamar:\n', s.index('    def restricao('))
    b = s.index('        if cod in self.cad[arquivo]:', a)
    s = s[:a] + '''        if por_patamar:
            if finais or arquivo != "restricoes_hidraulicas":
                raise ValueError("Média por patamar requer restrição hidráulica de vazão")
            if cod in self.cad[arquivo]:
                raise ValueError(f"Código repetido {cod}")
            inicio = self.horas[0][0]
            grupos = {(e, p) for _, e, p in self.horas}
            dados = {"TIPO": "MEDIA", "INTERVALO": "PATAMAR", "EXPR": expr}
            if custo is not None:
                dados["CUSTO_FOLGA"] = custo
            self.cad[arquivo][cod] = dados
            for (e, p), par in sorted(valores.items()):
                if par is None or par == (None, None):
                    continue
                if (e, p) not in grupos:
                    raise ValueError(f"{cod}: patamar {p} ausente no estágio {e}")
                a = inicio + timedelta(weeks=e - 1)
                b = inicio + timedelta(weeks=e) - HORA
                self.linhas[arquivo].append([cod, a, b, *par, p])
            return
''' + s[b:]
    return trocar(s, '            planilha(self.entradas / (nome+".xlsx"), "LIM", LIMITES, self.linhas[nome])', '''            linhas = self.linhas[nome]
            if nome == "restricoes_hidraulicas":
                linhas = [list(r) + [None] if len(r) == 5 else r for r in linhas]
                planilha(self.entradas / (nome+".xlsx"), "LIM", LIMITES + ["PATAMAR"], linhas)
            else:
                planilha(self.entradas / (nome+".xlsx"), "LIM", LIMITES, linhas)''')


GRADE = '''"""Classificação horária de patamares, independente do modelo de origem."""
from datetime import datetime, timedelta
from math import isfinite

import pandas as pd

HORA = timedelta(hours=1)


def hora_valida(t):
    return (isinstance(t, datetime) and pd.notna(t) and t.tzinfo is None
            and not (t.minute or t.second or t.microsecond or getattr(t, "nanosecond", 0)))


def inteiro_positivo(v):
    return (not isinstance(v, bool) and isinstance(v, (int, float))
            and isfinite(v) and v > 0 and v == int(v))


def ler_patamares(caminho, periodo):
    if not caminho.is_file():
        raise ValueError(f"Média por patamar requer {caminho}")
    tabela = pd.read_excel(caminho)
    campos = ["PER", "DUR", "PATAMAR"]
    if set(campos) - set(tabela) or tabela.empty:
        raise ValueError(f"{caminho.name}: informe PER, DUR e PATAMAR")
    inicio, fim = periodo
    if not hora_valida(inicio) or not hora_valida(fim) or fim < inicio:
        raise ValueError("Horizonte inválido para médias por patamar")
    mapa = {}
    anterior = None
    for linha, (t, dur, p) in enumerate(tabela[campos].itertuples(index=False, name=None), 2):
        if not hora_valida(t) or not inteiro_positivo(dur) or not inteiro_positivo(p):
            raise ValueError(f"{caminho.name}, linha {linha}: PER, DUR ou PATAMAR inválido")
        if anterior is not None and t != anterior:
            raise ValueError(f"{caminho.name}, linha {linha}: lacuna, duplicidade ou ordem temporal inválida")
        anterior = t + int(dur) * HORA
        # Expande apenas as horas do horizonte, inclusive se DUR > 1.
        h = max(t, inicio)
        while h < anterior and h <= fim:
            mapa[h] = int(p)
            h += HORA
    esperadas = int((fim-inicio)//HORA) + 1
    if len(mapa) != esperadas:
        raise ValueError(f"{caminho.name}: cobertura incompleta do horizonte para médias por patamar")
    return mapa
'''


def leitor(s):
    s = trocar(s, 'from .contratos import INATIVO, ler_contratos', 'from .contratos import INATIVO, ler_contratos\nfrom .patamares import ler_patamares, inteiro_positivo, hora_valida')
    s = trocar(s, '    linhas_lidas = {}\n    for linha, valores in enumerate(tabela[colunas].itertuples(index=False, name=None), 2):\n        codigo, inicio, fim, inferior, superior = valores', '''    linhas_lidas = {}
    if "PATAMAR" not in tabela:
        tabela["PATAMAR"] = ""
    for linha, valores in enumerate(tabela[colunas + ["PATAMAR"]].itertuples(index=False, name=None), 2):
        codigo, inicio, fim, inferior, superior, patamar = valores''')
    s = trocar(s, '        periodo = (inicio.to_pydatetime(), fim.to_pydatetime(), inferior, superior)\n        chave = (codigo, periodo)', '''        dados = declaracoes[codigo]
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
            chave = (codigo, periodo)''')
    return trocar(s, '    arquivo_contratos = pasta / "sistema" / "contratos.yaml"', '''    # A grade só é necessária para médias por patamar habilitadas e vigentes.
    if "MEDIA" in tipos_hidro_habilitados(config) and any(
        dados.get("TIPO") == "MEDIA" and dados.get("INTERVALO") == "PATAMAR"
        and any(a <= periodo[1] and b >= periodo[0]
                for a, b, *_ in sistema.get("hidr_res_limites", {}).get(c, ()))
        for c, dados in sistema["hidr_res"].items()
    ):
        sistema["patamares"] = ler_patamares(entradas / "discretizacao.xlsx", periodo)
    arquivo_contratos = pasta / "sistema" / "contratos.yaml"''')


def nucleo(s):
    s = trocar(s, 'from datetime import datetime', 'from datetime import timedelta')
    a = s.index('def _horas_selecionadas(')
    b = s.index('def validar_cadastros_restricoes(', a)
    s = s[:a] + '''def _intervalo(declaracao, tipo, hidraulica=True):
    if "HORAS" in declaracao:
        raise ValueError("HORAS legado: reconverta o deck para INTERVALO: PATAMAR")
    modo = declaracao.get("INTERVALO", "PERIODO")
    if modo not in ("PERIODO", "PATAMAR"):
        raise ValueError(f"INTERVALO inválido: {modo!r}")
    if modo == "PATAMAR" and (tipo != "MEDIA" or not hidraulica):
        raise ValueError("INTERVALO: PATAMAR requer média hidráulica")
    return modo


def _vigencia(registro, modo):
    if len(registro) != (5 if modo == "PATAMAR" else 4):
        raise ValueError("Vigência incompatível com INTERVALO/PATAMAR")
    inicio, fim, inferior, superior = registro[:4]
    patamar = registro[4] if modo == "PATAMAR" else None
    if modo == "PATAMAR" and (type(patamar) is not int or patamar <= 0):
        raise ValueError("PATAMAR deve ser inteiro positivo")
    return inicio, fim, inferior, superior, patamar


''' + s[b:]
    s = trocar(s, '''            selecionadas = _horas_selecionadas(dados, limites)
            if selecionadas is not None and origem != "hidr_res":
                raise ValueError(f"{local}: HORAS só é suportado em médias hidráulicas")
            for inicio, fim, inf, sup in limites:''', '''            modo = _intervalo(dados, tipo, origem == "hidr_res")
            for registro in limites:
                inicio, fim, inf, sup, patamar = _vigencia(registro, modo)''')
    s = trocar(s, '''                if tipo == "MEDIA" and selecionadas is not None:
                    chave += (selecionadas,)''', '''                if tipo == "MEDIA" and modo == "PATAMAR":
                    chave += ("PATAMAR", patamar)''')
    s = trocar(s, 'def _incluir_limites(model, declaracoes, limites, prefixo, componentes, tipos=None):', 'def _incluir_limites(model, declaracoes, limites, prefixo, componentes, tipos=None, patamares=None):')
    s = trocar(s, '''        selecionadas = _horas_selecionadas(declaracao, limites[codigo])
        for inicio, fim, inferior, superior in limites[codigo]:
            horas = [t for t in model.T if inicio <= t <= fim]
            if not horas:
                continue
            if selecionadas is not None:
                if (horas[0] != inicio or horas[-1] != fim
                        or not selecionadas.issubset(horas)):
                    raise ValueError(f"{prefixo} {codigo}: média por patamar requer semana completa; "
                                     "ajuste o horizonte ou desabilite conscientemente as médias")
                horas = [t for t in horas if t in selecionadas]''', '''        modo = _intervalo(declaracao, tipo, tipos is not None)
        for registro in limites[codigo]:
            inicio, fim, inferior, superior, patamar = _vigencia(registro, modo)
            horas = [t for t in model.T if inicio <= t <= fim]
            if not horas:
                continue
            if modo == "PATAMAR":
                if (horas[0] != inicio or horas[-1] != fim
                        or len(horas) != (fim-inicio)//timedelta(hours=1)+1):
                    raise ValueError(f"{prefixo} {codigo}: média por patamar requer vigência completa")
                if patamares is None or any(t not in patamares for t in horas):
                    raise ValueError(f"{prefixo} {codigo}: falta classificação em discretizacao.xlsx")
                horas = [t for t in horas if patamares[t] == patamar]
                if not horas:
                    raise ValueError(f"{prefixo} {codigo}: nenhuma hora do patamar {patamar} na vigência")''')
    return trocar(s, '''def create_hydro_constraints(model, declaracoes, limites, tipos=FLAGS_HIDRO):
    return _incluir_limites(model, declaracoes, limites, "RH", HIDRAULICAS, tipos)''', '''def create_hydro_constraints(model, declaracoes, limites, tipos=FLAGS_HIDRO, *, patamares=None):
    return _incluir_limites(model, declaracoes, limites, "RH", HIDRAULICAS, tipos, patamares)''')


def modelo(s):
    return trocar(s, '        create_hydro_constraints(model, sist["hidr_res"], sist["hidr_res_limites"], tipos)', '        create_hydro_constraints(model, sist["hidr_res"], sist["hidr_res_limites"], tipos,\n                                 patamares=sist.get("patamares"))')


def testes(s):
    s = trocar(s, 'from sincro.conversores.decomp import Caso', '''from sincro.conversores.decomp import Caso, planilha
from sincro.dados.patamares import ler_patamares
from sincro.dados.read_data import ler_limites''')
    s = trocar(s, '        self.caso = Caso(Path(self.tmp.name), self.horas)', '''        self.caso = Caso(Path(self.tmp.name), self.horas)
        self.patamares = {t: p for t, _, p in self.horas}''')
    s = trocar(s, '''        for c, a, b, lo, hi in self.caso.linhas[arq]:
            lim[c].append((a, b, lo, hi))''', '''        for c, *vigencia in self.caso.linhas[arq]:
            lim[c].append(tuple(vigencia))''')
    s = trocar(s, '        create_hydro_constraints(m, cad, lim)\n        for i, (t,e,p)', '        create_hydro_constraints(m, cad, lim, patamares=self.patamares)\n        self.assertEqual(list(cad), ["HQ_1"])\n        self.assertNotIn("HORAS", cad["HQ_1"])\n        for i, (t,e,p)')
    s = s.replace('m.RH_HQ_1_S01_P1[1]', 'm.RH_HQ_1[1]').replace('m.RH_HQ_1_S01_P2[1]', 'm.RH_HQ_1[2]').replace('m.RH_HQ_1_S02_P1[1]', 'm.RH_HQ_1[3]').replace('len(m.RH_HQ_1_S01_P1), 1', 'len(m.RH_HQ_1), 3')
    s = trocar(s, '''        with self.assertRaisesRegex(ValueError, "semana completa"):
            create_hydro_constraints(self.modelo(self.horas[:24]), cad, lim)''', '''        with self.assertRaisesRegex(ValueError, "vigência completa"):
            create_hydro_constraints(self.modelo(self.horas[:24]), cad, lim,
                                     patamares=self.patamares)''')
    return trocar(s, '    def test_media_dessem_contigua_preservada(self):', '''    def test_leitura_planilha_e_grade(self):
        raiz = Path(self.tmp.name)
        grade = raiz / "discretizacao.xlsx"
        limites = raiz / "restricoes_hidraulicas.xlsx"
        a, b = self.horas[0][0], self.horas[167][0]
        periodo = (a, b)
        with self.assertRaisesRegex(ValueError, "requer"):
            ler_patamares(grade, periodo)
        linhas = [(i, t, 1, p) for i, (t, e, p) in enumerate(self.horas[:168], 1)]
        planilha(grade, "DISCRETIZACAO", ["ESTAGIO", "PER", "DUR", "PATAMAR"], linhas)
        mapa = ler_patamares(grade, periodo)
        self.assertEqual(mapa, {t:p for t,e,p in self.horas[:168]})
        cad = {"HQ": {"TIPO":"MEDIA", "INTERVALO":"PATAMAR", "EXPR":"QDEF(1)"}}
        colunas = ["COD", "DATA_I", "DATA_F", "LINF", "LSUP", "PATAMAR"]
        planilha(limites, "LIM", colunas, [["HQ", a,b,10,20,1], ["HQ",a,b,10,20,2]])
        lim = ler_limites(limites, cad)
        validar_cadastros_restricoes(dict(hidr_res=cad, hidr_res_limites=lim))
        with self.assertRaisesRegex(ValueError, "falta classificação"):
            create_hydro_constraints(self.modelo(self.horas[:168]), cad, lim)
        create_hydro_constraints(self.modelo(self.horas[:168]), cad, lim, patamares=mapa)
        with self.assertRaisesRegex(ValueError, "nenhuma hora"):
            create_hydro_constraints(self.modelo(self.horas[:168]), cad,
                                     {"HQ":[(a,b,10,20,99)]}, patamares=mapa)
        planilha(limites, "LIM", colunas, [["HQ",a,b,10,20,None]])
        with self.assertRaisesRegex(ValueError, "PATAMAR"):
            ler_limites(limites, cad)
        for invalidas in (linhas[:-1], linhas[:1]+linhas, linhas[:1]+linhas[2:]):
            planilha(grade, "DISCRETIZACAO", ["ESTAGIO", "PER", "DUR", "PATAMAR"], invalidas)
            with self.assertRaises(ValueError):
                ler_patamares(grade, periodo)

    def test_media_dessem_contigua_preservada(self):''')


def readme(s):
    s = trocar(s, 'As restrições hidráulicas são do tipo `LIMITE`. Os limites HV de volume útil se aplicam ao encerramento dos estágios completos.', 'As restrições HQ, RQ e de vertimento UH são médias por patamar. Os limites HV de volume útil se aplicam ao encerramento dos estágios completos. Os registros VE não são convertidos.')
    return s + '''\n\n### Médias hidráulicas por patamar\n\nDeclare `TIPO: MEDIA`, `INTERVALO: PATAMAR` e `EXPR` no YAML.\nNa aba `LIM` de `restricoes_hidraulicas.xlsx`, informe `COD`, `DATA_I`,\n`DATA_F`, `LINF`, `LSUP` e `PATAMAR` (inteiro positivo). Cada linha\nlimita a média das horas daquele patamar na vigência inclusiva.\nA classificação horária vem exclusivamente de `entradas/discretizacao.xlsx`\n(`PER`, `DUR`, `PATAMAR`). A grade deve cobrir o horizonte sem lacunas ou\nsobreposições, e cada vigência ativa deve estar totalmente contida nele.\nPatamar ausente na vigência gera erro. `INTERVALO: PERIODO` (padrão)\npreserva a média convencional; deixe `PATAMAR` em branco nos demais tipos.\nDecks com o campo `HORAS` da implementação anterior devem ser reconvertidos.\n'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raiz', type=Path, default=Path.cwd())
    p.add_argument('--check', action='store_true')
    args = p.parse_args()
    funcoes = {'sincro/conversores/decomp.py': converter, 'core/restricoes.py': nucleo,
               'sincro/dados/read_data.py': leitor, 'core/model.py': modelo,
               'tests/test_restricoes_decomp_patamar.py': testes, 'README.md': readme}
    saidas = {}
    for nome, f in funcoes.items():
        caminho = args.raiz / nome
        novo = f(caminho.read_text(encoding='utf-8'))
        if caminho.suffix == '.py':
            ast.parse(novo, filename=str(caminho))
        saidas[caminho] = novo
    caminho = args.raiz / 'sincro/dados/patamares.py'
    if caminho.exists():
        raise FileExistsError(f'{caminho} já existe; não sobrescrito')
    ast.parse(GRADE)
    saidas[caminho] = GRADE
    for caminho, novo in saidas.items():
        if not args.check:
            caminho.write_text(novo, encoding='utf-8')
        print(f'[{"CHECK" if args.check else "OK"}] {caminho.relative_to(args.raiz)}')


if __name__ == '__main__':
    main()
