from sincro.dados.alteracoes import hidro, vigente
import hashlib
import json
import os
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
from .regularizacao import volume_em
import pyomo.environ as pyo
from .jusante import cota_canal, nivel_reservatorio_jusante, volume_medio
from sincro.terminal import mensagem
from pyomo.common.tee import capture_output

"""Hiperplanos da função de produção hidrelétrica"""

TOL_COEF_FPHA = 1e-7

def preparar_laterais(m, sist):

    influencias = (sist["dados_fpha"].get("influencias") or {})
    m.fator_q_fpha = {u: influencias.get(u, {}).get("turbinamento", 1) for u in m.uhe_fpha}
    m.limite_lateral = {}

    for u in m.uhe_fpha:
        d = influencias.get(u, {})
        for origem in set(d.get("incrementais", {})) | set(d.get("defluencias", {})):
            if origem not in m.uhe:
                raise ValueError(f"FPHA UHE {u}: falta série da origem lateral {origem}")

    def lateral(m, u, t):
        d = influencias.get(u, {})
        ks = d.get("vertimento", int(vigente(sist["uhe"],u,t)["VERT_CFUGA"]))
        postos = sum(f * m.afl[j, t] for j, f in d.get("incrementais", {}).items())
        vizinhas = sum(f * m.qd[j, t] for j, f in d.get("defluencias", {}).items())
        return ks * m.s[u, t] + postos + vizinhas

    m.qlat_fpha = pyo.Expression(m.uhe_fpha, m.T, rule=lateral)

    # Limite para proteger a operação a turbinamento zero na extensão das secantes.
    for u in m.uhe_fpha:
        d = influencias.get(u, {})
        ks = d.get("vertimento", int(sist["uhe"][u]["VERT_CFUGA"]))
        limite = ks * m.s[u, m.T.first()].ub
        for j, fator in d.get("defluencias", {}).items():
            limite_turbinado = sum(m.maq[j, i] * m.q_maq[j, i, m.T.first()].ub
                                   for i in m.len_vec if m.maq[j, i])
            limite += fator * (limite_turbinado + m.s[j, m.T.first()].ub)
        for j, fator in d.get("incrementais", {}).items():
            limite += fator * max(m.afl[j, t] for t in m.T)
        m.limite_lateral[u] = limite


def dados_usina(m, sist, u, t=None):
    
    cad = vigente(sist["uhe"], u, m.T.first() if t is None else t)
    aux = sist["dados_fpha"]
    grupos = [tuple(cad[f"{campo}{i}"] for campo in ("MAQ","QEF","HEF","POTEF"))
              for i in m.len_vec if cad[f"MAQ{i}"]]
    posto = cad["POSTO"]
    meses = {t.month for t in m.T}
    serie = sist["mlt"].get(posto, [0] * 12)
    grade = aux["grade"].get(u)
    
    if grade is None:
        raise ValueError(f"FPHA UHE {u}: falta discretização em dados_fpha.yaml")
    nv, nq = grade.get("nv"), grade.get("nq")
    
    if type(nq) is not int or nq < 2 or type(nv) is not int or nv < 1:
        raise ValueError(f"FPHA UHE {u}: nv deve ser positivo e nq deve ser pelo menos 2")
    
    # Adequação da discretização ao cadastro operativo.
    grade = grade.copy()

    if cad["VOLMAX"] == cad["VOLMIN"]:
        grade["nv"] = 1
    else:
        grade["nv"] = max(2, nv)
    
    curva = getattr(m, "curvas_jus", {}).get(u)
    return dict(vmin=cad["VOLMIN"], vmax=cad["VOLMAX"], v0=m.volmin[u] + m.v_util[u],
                pcv=[cad[f"PCV{i}"] for i in range(5)], jusmed=cad["CFUGAMED"], curva=curva,
                nivel_jus=nivel_reservatorio_jusante(m, u, None) if curva else None,
                perda=cad["PERDAS"] if sist["config"].get("HABILITA_PERDAS_HIDRAULICAS",True) else 0, tipo_perda=cad["TIPO_PERDAS"], rho=cad["PROD_ESP"],
                grupos=grupos, expoente=cad["FATOR_ENG"] if sist["config"].get("HABILITA_ENGOLIMENTO_MAXIMO") and not m.engolimento_por_cortes else None, regul=cad["REGUL"],
                grade=grade, mlt=max(serie[i - 1] for i in meses),
                fator_q=m.fator_q_fpha[u], lateral_max=m.limite_lateral[u],
                eng=sist["config"].get("HABILITA_ENGOLIMENTO_MAXIMO", False) and not m.engolimento_por_cortes,
                **({"corte_efetivo": True} if m.engolimento_por_cortes else {}))


def potencia_efetiva(rho, qef, hef, potef):
    """MW por máquina no ponto de queda líquida e vazão efetivas."""
    if not all(np.isfinite(x) and x > 0 for x in (rho, qef, hef, potef)):
        raise ValueError("Corte efetivo da FPHA requer PROD_ESP, QEF, HEF e POTEF positivos e finitos")
    return min(potef, rho * hef * qef)

def produtividade(d, volume, q, lateral, nivel):
    hj = (cota_canal(d["curva"], d["fator_q"] * q + lateral, nivel)
          if d["curva"] else d["jusmed"])
    queda = np.polynomial.polynomial.polyval(volume, d["pcv"]) - hj
    liquida = queda * (1 - d["perda"] / 100) if d["tipo_perda"] == 1 else queda - d["perda"]
    return d["rho"] * np.maximum(0, liquida)

def envoltoria(v, q, gh):
    """Planos de suporte superiores em coordenadas normalizadas, inclusive grades planas."""
    pontos = np.array([(x, y, g) for x, linha in zip(v, gh) for y, g in zip(q, linha)])
    base = pontos.min(axis=0)
    escala = np.ptp(pontos, axis=0)
    escala[escala == 0] = 1
    p = (pontos - base) / escala
    # Com um volume fixo, pares de vazões definem retas. Com volume variável,
    # trios de pontos definem planos; faces verticais não limitam a geração.
    if len(v) == 1:
        i, j = np.array(list(combinations(range(len(q)), 2))).T
        b = (p[j, 2] - p[i, 2]) / (p[j, 1] - p[i, 1])
        planos = np.column_stack((p[i, 2] - b * p[i, 1], np.zeros_like(b), b))
    else:
        i, j, k = np.array(list(combinations(range(len(p)), 3))).T
        normal = np.cross(p[j] - p[i], p[k] - p[i])
        ok = abs(normal[:, 2]) > 1e-12
        ab = -normal[ok, :2] / normal[ok, 2, None]
        c = p[i[ok], 2] - np.sum(ab * p[i[ok], :2], axis=1)
        planos = np.column_stack((c, ab))
    altura = planos[:, :1] + planos[:, 1:2] * p[:, 0] + planos[:, 2:3] * p[:, 1]
    # Um corte superior precisa cobrir todos os pontos amostrados. Testamos em
    # coordenadas normalizadas e devolvemos os coeficientes em MW, hm³ e m³/s.
    suporte = planos[np.all(altura >= p[:, 2] - 1e-9, axis=1)]
    _, indices = np.unique(suporte.round(9), axis=0, return_index=True)
    planos = suporte[sorted(indices)].copy()
    planos[:, 1:] *= escala[2] / escala[:2]
    planos[:, 0] = base[2] + escala[2] * planos[:, 0] - planos[:, 1:] @ base[:2]
    return planos

def _resolver_pesos(diferencas, threads=None):

    """Resolve o PL auxiliar de redundância."""

    import highspy

    escala = np.max(np.abs(diferencas), axis=0)
    escala[escala == 0] = 1.0

    d = diferencas / escala
    n = len(d)

    indices = np.arange(n, dtype=np.int32)

    with capture_output(capture_fd=True):
        solver = highspy.Highs()
        solver.setOptionValue("output_flag", False)
        
    solver.setOptionValue("log_to_console", False)
    solver.setOptionValue("solver", "simplex")
    solver.setOptionValue("parallel", "off")
    solver.setOptionValue("primal_feasibility_tolerance", 1e-9)
    solver.setOptionValue("dual_feasibility_tolerance", 1e-9)

    if threads is not None:
        solver.setOptionValue("threads", int(threads))

    solver.addVars(
        n,
        np.zeros(n),
        np.full(n, highspy.kHighsInf)
    )

    solver.changeColsCost(
        n,
        indices,
        np.ascontiguousarray(d[:, 0])
    )

    solver.addRow(
        1.0, 1.0, n, indices, np.ones(n)
    )

    for i in range(1, 4):

        coef = d[:, i]
        nz = np.flatnonzero(coef).astype(np.int32)

        if len(nz):
            solver.addRow(
                0.0,
                0.0,
                len(nz),
                nz,
                np.ascontiguousarray(coef[nz])
            )

    status = solver.run()

    if (
        status == highspy.HighsStatus.kError
        or solver.getModelStatus()
        != highspy.HighsModelStatus.kOptimal
    ):
        return None

    if solver.getObjectiveValue() > 1e-8:
        return None

    return np.asarray(
        solver.getSolution().col_value,
        dtype=float
    )


def _certificar(plano, outros, pesos):

    """Certifica a redundância por aritmética racional."""

    ids = np.flatnonzero(pesos > 1e-10)
    n = len(ids)

    if not 1 <= n <= 4:
        return False

    F = Fraction

    matriz = [[F(1)] * n + [F(1)]]

    for i in range(1, 4):

        matriz.append(
            [F(float(outros[j, i])) for j in ids]
            + [F(float(plano[i]))]
        )

    # Eliminação de Gauss-Jordan.

    for c in range(n):

        pivo = next(
            (r for r in range(c, 4) if matriz[r][c]),
            None
        )

        if pivo is None:
            return False

        matriz[c], matriz[pivo] = matriz[pivo], matriz[c]

        p = matriz[c][c]

        matriz[c] = [x / p for x in matriz[c]]

        for r in range(4):

            if r != c:

                p = matriz[r][c]

                matriz[r] = [
                    x - p * y
                    for x, y in zip(matriz[r], matriz[c])
                ]

    if any(linha[-1] for linha in matriz[n:]):
        return False

    w = [matriz[i][-1] for i in range(n)]

    if any(x < 0 for x in w) or sum(w) != 1:
        return False

    # Verifica a igualdade exata das inclinações.

    for i in range(1, 4):

        coeficiente = sum(
            x * F(float(outros[j, i]))
            for x, j in zip(w, ids)
        )

        if coeficiente != F(float(plano[i])):
            return False

    # Verifica a dominância do intercepto.

    intercepto = sum(
        x * F(float(outros[j, 0]))
        for x, j in zip(w, ids)
    )

    return intercepto <= F(float(plano[0]))


def reduzir_hiperplanos(planos, *, threads=None):

    """Elimina hiperplanos comprovadamente redundantes."""

    p = np.asarray(planos, dtype=float)

    if (
        p.ndim != 2
        or p.shape[1] != 4
        or not len(p)
        or not np.all(np.isfinite(p))
    ):
        raise ValueError(
            "FPHA: esperados hiperplanos finitos "
            "com quatro coeficientes"
        )

    ativos = list(range(len(p)))

    for k in range(len(p)):

        if len(ativos) == 1:
            break

        outros = p[
            [j for j in ativos if j != k]
        ]

        pesos = _resolver_pesos(
            outros - p[k],
            threads
        )

        if (
            pesos is not None
            and _certificar(p[k], outros, pesos)
        ):
            ativos.remove(k)

    return p[ativos].tolist()

def reduzir_hiperplanos_semelhantes(planos, limites, tolerancia_mw):
    """Redução por dominância aproximada no domínio rígido (V, Q, L).

    Cada plano original deve possuir pelo menos um representante final
    cuja diferença máxima em MW não exceda a tolerância. None representa
    um extremo ilimitado. A certificação usa os coeficientes binários
    exatos, evitando aceitar diferenças de inclinação em eixos ilimitados.
    """
    p = np.asarray(planos, dtype=float)
    if (p.ndim != 2 or p.shape[1] != 4 or not len(p)
            or not np.all(np.isfinite(p))):
        raise ValueError("FPHA: esperados hiperplanos finitos com quatro coeficientes")
    if (isinstance(tolerancia_mw, (bool, np.bool_))
            or not isinstance(tolerancia_mw, (int, float, np.integer, np.floating))
            or not np.isfinite(tolerancia_mw) or tolerancia_mw < 0):
        raise ValueError("FPHA: tolerância em MW deve ser finita e não negativa")
    if len(limites) != 3:
        raise ValueError("FPHA: esperados limites de volume, turbinamento e lateral")
    F = Fraction
    caixa = []
    for inferior, superior in limites:
        if any(x is not None and not np.isfinite(x) for x in (inferior, superior)):
            raise ValueError("FPHA: use None para extremos ilimitados")
        if inferior is not None and superior is not None and inferior > superior:
            raise ValueError("FPHA: limites invertidos")
        caixa.append(tuple(None if x is None else F(float(x))
                           for x in (inferior, superior)))

    if tolerancia_mw == 0 or len(p) == 1:
        return p.tolist()

    tol = F(float(tolerancia_mw))
    exatos = [[F(float(x)) for x in plano] for plano in p]
    n = len(p)
    cobre = np.eye(n, dtype=bool)

    # cobre[i,j]: o plano j pode representar o plano original i.
    for i, a in enumerate(exatos):
        for j, b in enumerate(exatos):
            if i == j:
                continue
            maximo = b[0] - a[0]
            for ai, bi, (lo, hi) in zip(a[1:], b[1:], caixa):
                delta = bi - ai
                if delta == 0:
                    continue
                extremo = hi if delta > 0 else lo
                if extremo is None:
                    break
                maximo += delta * extremo
            else:
                cobre[i, j] = maximo <= tol

    # Nunca permite que uma cadeia de eliminações acumule erros:
    # toda linha original continua coberta por algum plano remanescente.
    ativos = np.ones(n, dtype=bool)
    cobertura = cobre.sum(axis=1)
    for j in range(n):
        if np.all(cobertura - cobre[:, j] >= 1):
            ativos[j] = False
            cobertura -= cobre[:, j]

    return p[ativos].tolist()


def _limites_reducao_fpha(m):
    """Caixa envolvente por vigência, a partir dos limites das variáveis."""
    from pyomo.contrib.fbbt.fbbt import compute_bounds_on_expr

    limites = {}

    def extremo(x):
        return None if x is None or not np.isfinite(x) else float(x)

    for u in m.uhe_fpha:
        for t in m.T:
            chave = m.chaves_fpha.get((u, t), str(u))
            atual = [[extremo(x) for x in compute_bounds_on_expr(expr, ignore_fixed=True)]
                     for expr in (m.volume_medio_fpha[u, t],
                                  m.u[u, t], m.qlat_fpha[u, t])]
            if chave not in limites:
                limites[chave] = atual
                continue
            anterior = limites[chave]
            for i, (lo, hi) in enumerate(atual):
                a, b = anterior[i]
                anterior[i] = [
                    None if a is None or lo is None else min(a, lo),
                    None if b is None or hi is None else max(b, hi),
                ]
    return limites


def _validar_tolerancia_fpha(tolerancia_pct):
    if (isinstance(tolerancia_pct, (bool, np.bool_))
            or not isinstance(tolerancia_pct, (int, float, np.integer, np.floating))
            or not np.isfinite(tolerancia_pct) or not 0 <= tolerancia_pct <= 100):
        raise ValueError("TOL_REDUCAO_FPHA_PCT deve estar entre 0 e 100.")
    return float(tolerancia_pct)


def construir(d):
    if not d["grupos"]:
        return {"planos":[[0,0,0,0]], "qmax_grade":0, "produtividade_max":0}
    if d.get("corte_efetivo"):
        teto_cadastro = sum(n * potencia_efetiva(d["rho"], q, h, p) for n, q, h, p in d["grupos"])
    nominal = sum(n * q for n, q, _, _ in d["grupos"])
    qmax = nominal
    if d["eng"]:
        # Máximo da interseção das curvas de capacidade da turbina e do gerador.
        hef = sum(n * h for n, _, h, _ in d["grupos"]) / sum(g[0] for g in d["grupos"])
        a = d["expoente"]
        qmax = sum(n * q * (pot / (q * d["rho"] * hef)) ** (a / (1 + a))
                   for n, q, _, pot in d["grupos"])
    diaria = d["regul"] == "D"
    grade = d["grade"]
    faixa = d["vmax"] - d["vmin"]
    largura = grade.get("janela_percentual", 100 if diaria else 2) / 100 * faixa
    inicio = max(d["vmin"], min(d["v0"] - largura / 2, d["vmax"] - largura))
    v = np.linspace(inicio, inicio + largura, grade["nv"])
    # As duas âncoras físicas já contam no número de pontos da grade.
    if len(v) > 1:
        v[0], v[-1] = d["vmin"], d["vmax"]
    q = np.linspace(0, qmax, grade["nq"])
    nivel = d["nivel_jus"]
    gh = np.column_stack([x * produtividade(d, v, x, 0, nivel) for x in q])
    planos = envoltoria(v, q, gh)
    # 30 pontos internos da janela para regressão multiplicativa e ajuste lateral.
    va, qa = np.meshgrid(np.linspace(inicio, inicio + largura, 5),
                         qmax * (np.arange(6) + 0.5) / 6)
    va, qa = va.ravel(), qa.ravel()
    exata = np.array([x * produtividade(d, y, x, 0, nivel) for y, x in zip(va, qa)])
    alturas = planos[:, :1] + planos[:, 1:2] * va + planos[:, 2:3] * qa
    estimada = alturas.min(axis=0)
    norma = estimada @ estimada
    alfa = float(estimada @ exata / norma) if norma > 0 else 1.0
    planos *= alfa
    faixa_lat = 2 * d["mlt"] if d["mlt"] > 0 else nominal
    laterais = np.linspace(0, faixa_lat, 7)[1:]
    cortes = [list(plano) + [0.0] for plano in planos]
    if d["curva"] and d["lateral_max"] > 0:
        for i, (c, cv, cq) in enumerate(planos):
            # Ponto interno mais próximo da face, também para faces fora da janela central.
            k = np.argmin(alturas[i] - estimada)
            y, x = va[k], qa[k]
            delta = np.array([x * produtividade(d, y, x, l, nivel) - exata[k] for l in laterais])
            crescente = np.flatnonzero(np.diff(np.r_[0, delta]) > 1e-8)
            n = crescente[0] if len(crescente) else len(delta)
            if n:
                eixo = laterais[:n]
                incl = min(0, eixo @ delta[:n] / (eixo @ eixo))
                if incl >= -1e-12:
                    continue
                # Preserva a secante no extremo de alta vazão. No outro extremo,
                # a extensão da face deve admitir GH=0 inclusive durante cheias.
                piso = min(c + cv * v[0], c + cv * v[-1])
                lmax = d["lateral_max"]
                incl = max(incl, -max(0, piso + cq * qmax) / lmax)
                ajuste = max(0, -piso - incl * lmax)
                cortes.append([c + ajuste, cv, cq - ajuste / qmax, incl])
                # Face complementar sem rotação na direção Q.
                incl_segura = max(incl, -max(0, min(piso, piso + cq * qmax)) / lmax)
                if incl_segura < -1e-12:
                    cortes[i][3] = incl_segura
    # Limite por grupo vincula potência à própria água, inclusive em UHEs em dois subsistemas.
    teto = max(float(produtividade(d, y, x, 0, nivel)) for y in v for x in q) * max(1, alfa)
    if not d["grupos"]:
        return {"planos":[[0,0,0,0]], "qmax_grade":0, "produtividade_max":0}
    if d.get("corte_efetivo"):
        cortes.append([teto_cadastro, 0.0, 0.0, 0.0])

    # Aplica tolerancia de coeficientes

    cortes = np.asarray(cortes, dtype=float)

    cortes[:, 1:] = np.where(np.abs(cortes[:, 1:]) < TOL_COEF_FPHA,0.0,cortes[:, 1:])
    
    return {"alfa": alfa, "rmse_grade_mw": float(np.sqrt(np.mean((alfa * estimada - exata)**2))),
            "janela_volume_hm3": [inicio, inicio + largura],
            "pontos_volume_hm3": v.tolist(), "pontos_vazao_m3s": q.tolist(),
            "nivel_jus_referencia_m": nivel, "mlt_m3s": d["mlt"],
            "qmax_grade": qmax, "produtividade_max": teto,
            "planos": np.unique(np.asarray(cortes), axis=0).tolist()}

def assinatura(obj):
    bruto = json.dumps(obj, ensure_ascii=True, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(bruto.encode()).hexdigest()

def obter_cortes(dados, caminho, reutilizar, *, gravar=True, reduzir=False,
                 threads=None, tolerancia_pct=0.0, limites=None):
    
    if type(reduzir) is not bool:
        raise ValueError("HABILITA_REDUCAO_FPHA deve ser 'true' ou 'false'.")
    
    tolerancia_pct = _validar_tolerancia_fpha(tolerancia_pct)
    aproximar = reduzir and tolerancia_pct > 0
    if aproximar and (limites is None or set(limites) != set(dados)):
        raise ValueError("FPHA: limites rígidos ausentes para uma ou mais vigências.")

    versao = 6
    chave = assinatura([versao, dados, reduzir, tolerancia_pct,
                        limites if aproximar else None])
    if reutilizar and caminho.exists():
        try:
            cache = json.loads(caminho.read_text(encoding="utf8"))
            if cache["entradas_sha256"] == chave and assinatura(cache["usinas"]) == cache["cortes_sha256"]:
                mensagem("ETAPA",f"FPHA: reutilizando {caminho.name}.")
                return cache["usinas"]
        except (ValueError, KeyError, TypeError):
            pass
    usinas = {u: construir(d) for u, d in dados.items()}

    if reduzir:

        mensagem("ETAPA","FPHA: eliminando hiperplanos redundantes.")

        originais = 0
        apos_exata = 0
        restantes = 0

        for chave_uhe, item in usinas.items():
            planos = item["planos"]
            originais += len(planos)
            planos = reduzir_hiperplanos(planos, threads=threads)
            apos_exata += len(planos)

            if aproximar:
                potencia_nominal = sum(n * p for n, q, h, p in dados[chave_uhe]["grupos"])
                tolerancia_mw = float(potencia_nominal * tolerancia_pct / 100)
                planos = reduzir_hiperplanos_semelhantes(
                    planos, limites[chave_uhe], tolerancia_mw)
                item["tolerancia_reducao_mw"] = tolerancia_mw
                item["limites_reducao"] = [list(par) for par in limites[chave_uhe]]

            item["planos"] = planos
            restantes += len(planos)

        eliminados = originais - restantes
        percentual = 100 * eliminados / originais if originais else 0.0
        mensagem("OK", f"FPHA: {eliminados} de {originais} hiperplanos eliminados "
                 f"({percentual:.2f}%; exatos: {originais - apos_exata}; "
                 f"aproximados: {apos_exata - restantes}).")

    if not gravar:
        return usinas
    cache = {"versao": versao, "entradas_sha256": chave, "cortes_sha256": assinatura(usinas),
             "coeficientes": ["constante_MW", "volume_MW_hm3", "turbinamento_MW_por_m3s", "lateral_MW_por_m3s"],
             "usinas": usinas}
    with NamedTemporaryFile("w", encoding="utf8", dir=caminho.parent, delete=False) as f:
        temporario = Path(f.name)
    try:
        temporario.write_text(json.dumps(cache, indent=2, allow_nan=False) + "\n", encoding="utf8")
        os.replace(temporario, caminho)
    finally:
        temporario.unlink(missing_ok=True)
    mensagem("ETAPA",f"FPHA: cortes recalculados em {caminho.name}.")
    return usinas

def criar_fpha(m, sist):
    m.dados_fph = {str(u): dados_usina(m, sist, u) for u in m.uhe_fpha}
    m.chaves_fpha = {}
    for u in m.uhe_fpha:
        datas = getattr(m,"vigencias_uhe",{}).get(u, ((), ()))[0]
        chave = str(u)
        for t in m.T:
            if t in datas and t != m.T.first():
                chave = f"{u}@{t.isoformat()}"
                m.dados_fph[chave] = dados_usina(m,sist,u,t)
            if datas:
                m.chaves_fpha[u,t] = chave

    def volume(m, u, t):
        anterior = m.v_util[u] + m.volmin[u] if t == m.T.first() else volume_em(m, u, m.T.prev(t))
        return (anterior + volume_em(m, u, t)) / 2
    m.volume_medio_fpha = pyo.Expression(m.uhe_fpha, m.T, rule=volume)

    reduzir = sist["config"].get("HABILITA_REDUCAO_FPHA", False)
    tolerancia_pct = _validar_tolerancia_fpha(
        sist["config"].get("TOL_REDUCAO_FPHA_PCT", 0.0))
    limites = (_limites_reducao_fpha(m)
               if reduzir and tolerancia_pct > 0 else None)

    cortes = obter_cortes(
        m.dados_fph,
        sist["arquivo_fpha"],
        sist["config"].get("REUTILIZAR_CORTES_FPHA", True),
        gravar=sist.get("gravar_cache_fpha", True),
        reduzir=reduzir,
        threads=sist["config"].get("NUMERO_THREADS"),
        tolerancia_pct=tolerancia_pct,
        limites=limites
    )

    m.cortes_fpha = cortes

    if m.engolimento_por_cortes:
        m.potencia_efetiva_maq = pyo.Param(m.grupos_fpha, m.T, initialize=lambda m,u,i,t:
            potencia_efetiva(hidro(m,"PROD_ESP",u,t,m.prod[u]), hidro(m,f"QEF{i}",u,t,m.qef[u,i]),
                             hidro(m,f"HEF{i}",u,t,m.hef[u,i]), hidro(m,f"POTEF{i}",u,t,m.potef[u,i]))
            if hidro(m,f"MAQ{i}",u,t,m.maq[u,i]) else 0)
        # Epígrafo horário por grupo para não compensar perda de um grupo com geração de outro.
        m.vert_turbina = pyo.Var(m.grupos_fpha, m.T, domain=pyo.NonNegativeReals)
        m.medicao_vert_turbina = pyo.Constraint(m.grupos_fpha, m.T, rule=lambda m, u, i, t:
            m.vert_turbina[u,i,t] >= hidro(m,f"MAQ{i}",u,t,m.maq[u,i]) * m.q_maq[u,i,t]
            - (hidro(m,f"QEF{i}",u,t,m.qef[u,i]) / m.potencia_efetiva_maq[u,i,t]) * m.geracao_fpha[u,i,t] if m.potencia_efetiva_maq[u,i,t] else m.vert_turbina[u,i,t] == 0)
    
    # Capacidade física dos grupos geradores.
    for u, i in m.grupos_fpha:

        for t in m.T:

            quantidade = hidro(
                m, f"MAQ{i}", u, t, m.maq[u, i]
            )

            potencia = (
                pyo.value(m.potencia_efetiva_maq[u, i, t])
                if m.engolimento_por_cortes
                else hidro(
                    m, f"POTEF{i}", u, t, m.potef[u, i]
                )
            )

            m.geracao_fpha[u, i, t].setub(
                quantidade * potencia
            )
    
    m.limite_grupo_fpha = pyo.Constraint(m.grupos_fpha, m.T, rule=lambda m, u, i, t:
        m.geracao_fpha[u, i, t] <= cortes[m.chaves_fpha.get((u,t),str(u))]["produtividade_max"] * hidro(m,f"MAQ{i}",u,t,m.maq[u,i]) * m.q_maq[u, i, t])

    def corte(m, u, k, t):
        planos = cortes[m.chaves_fpha.get((u,t),str(u))]["planos"]
        if k >= len(planos):
            return pyo.Constraint.Skip
        c, cv, cq, cl = planos[k]
        return m.gh[u, t] <= c + cv * m.volume_medio_fpha[u, t] + cq * m.u[u, t] + cl * m.qlat_fpha[u, t]

    faces = sorted({(int(chave.split("@")[0]), k) for chave,item in cortes.items() for k in range(len(item["planos"]))})
    m.faces_fpha = pyo.Set(dimen=2, initialize=faces)
    m.limites_fpha = pyo.Constraint(m.faces_fpha, m.T, rule=corte)

def diagnostico_fpha(m, u, t):
    chave = m.chaves_fpha.get((u,t),str(u))
    d = m.dados_fph[chave]
    lat = pyo.value(m.qlat_fpha[u, t])
    q = pyo.value(m.u[u, t])
    nivel = nivel_reservatorio_jusante(m, u, t) if d["curva"] else None
    vol = volume_medio(m, u, t)
    produtibilidade = float(produtividade(d, vol, q, lat, nivel))
    exata = q * produtibilidade
    teto = min(c + cv * vol + cq * q + cl * lat for c, cv, cq, cl in m.cortes_fpha[chave]["planos"])
    return {"qlateral_fpha_m3s": lat, "fph_exata_mw": exata, "fpha_envoltoria_mw": teto,
            "produtibilidade_mw_por_m3s": produtibilidade,
            "desvio_envoltoria_mw": teto - exata,
            "desvio_geracao_fpha_mw": pyo.value(m.gh[u, t]) - exata}
