from datetime import datetime, timedelta
import gc
from pathlib import Path

from pyomo.contrib.appsi.solvers import Highs
from pyomo.environ import Binary, SolverFactory, Suffix, UnitInterval, value

from core import model
from core.engolimento import atualizar_limites_locais, recalcular_limites
from core.diagnostico import abrir_folgas_balancos, faltas_em_cabeceiras
import read_data
from terminal import campo, mensagem
from logs_execucao import abrir_logs, configurar_log_solver, registrar, registrar_violacoes


def _reduzir_horizonte(sistema):
    """Seleciona o número configurado de horas e conserva o histórico de defluências."""
    config = sistema["config"]
    formato = "%d/%m/%Y %H:%M"
    inicio = datetime.strptime(config["PER_INI"], formato)
    horas = config.get("HORAS_VALIDACAO", 6)
    if type(horas) is not int or horas < 1:
        raise ValueError("HORAS_VALIDACAO deve ser um inteiro positivo")
    fim = min(datetime.strptime(config["PER_FIM"], formato), inicio + timedelta(hours=horas - 1))
    if fim < inicio:
        raise ValueError("PER_FIM deve ser igual ou posterior a PER_INI")
    campo("Período de validação", f"{inicio:{formato}} a {fim:{formato}}")
    return {
        **sistema,
        "config": {**config, "PER_FIM": fim.strftime(formato)},
        "demanda": {t: v for t, v in sistema["demanda"].items() if inicio <= t <= fim},
        "vazoes": [r for r in sistema["vazoes"] if inicio <= r["PER"] <= fim],
        "renovaveis": {
            sub: [r for r in registros if inicio <= r["PER"] <= fim]
            for sub, registros in sistema["renovaveis"].items()
        },
    }


def executar_estudo(pasta, config, saidas):
    with abrir_logs(saidas, config) as logs:
        mensagem("ETAPA", "Lendo cadastros e séries de entrada.")
        sistema = read_data.carregar_sistema(pasta, config, saidas=saidas)
        _resolver(sistema, saidas, *logs)


def executar_despacho(sistema, saidas=Path("Saidas")):
    """Executa um sistema já carregado, com logs próprios desta chamada."""
    with abrir_logs(saidas, sistema["config"]) as logs:
        _resolver(sistema, saidas, *logs)


def _opcoes(solver):
    return solver.highs_options if isinstance(solver, Highs) else solver.options


def _solucionar(solver, m):
    if isinstance(solver, Highs):
        # A interface nativa evita materializar uma segunda solução de mais de
        # um milhão de entradas em dicionários de nomes de variáveis e linhas.
        solver.config.load_solution = False
        resultado = solver.solve(m)
        status = resultado.termination_condition.name
        if status == "optimal":
            solver.load_vars()
            if hasattr(m, "dual"):
                linhas = list(m.power_bal.values())
                if hasattr(m, "hydro_target"):
                    linhas.extend(m.hydro_target.values())
                m.dual.update(solver.get_duals(linhas))
        return status
    resultado = solver.solve(m, tee=False, load_solutions=False)
    status = str(resultado.solver.termination_condition)
    if status == "optimal":
        m.solutions.load_from(resultado)
    return status


def _resolver_com_areas(solver, m, metodo_lp="choose"):
    """Usa o PL quando seu ótimo já respeita o piso de área; senão resolve os ramos inteiros."""
    ramos = getattr(m, "area_evap_positiva", {})
    opcoes = _opcoes(solver)
    opcoes["solver"] = metodo_lp
    if hasattr(m, "dual"):
        m.del_component(m.dual)
    if len(ramos):
        for ramo in ramos.values():
            ramo.unfix()
            ramo.domain = UnitInterval
        status = _solucionar(solver, m)
        if status != "optimal":
            return status
        tangentes = {k: value(expr) for k, expr in m.area_evap_tangente.items()}
        if all(abs(value(m.area_evap_recortada[k]) - max(0, a)) <= 1e-7
               for k, a in tangentes.items()):
            for k, ramo in ramos.items():
                ramo.fix(int(tangentes[k] > 0))
        else:
            for ramo in ramos.values():
                ramo.unfix()
                ramo.domain = Binary
            opcoes["solver"] = "choose"
            status = _solucionar(solver, m)
            if status != "optimal":
                return status
            for ramo in ramos.values():
                ramo.fix(round(ramo.value))
                ramo.domain = UnitInterval
    # Com os ramos ótimos fixados, o PL fornece também os duais usados nos relatórios.
    m.dual = Suffix(direction=Suffix.IMPORT)
    opcoes["solver"] = metodo_lp
    return _solucionar(solver, m)


def _resolver_com_engolimento(solver, m, metodo_lp, log):
    if not hasattr(m, "qmax_maq"):
        return _resolver_com_areas(solver, m, metodo_lp)
    usa_curvas = hasattr(m, "curvas_jus")
    max_iter = 100 if usa_curvas else 20
    for iteracao in range(1, max_iter + 1):
        status = _resolver_com_areas(solver, m, metodo_lp)
        if status != "optimal":
            return status
        novos, desvio = recalcular_limites(m)
        print(f"Engolimento {iteracao}: desvio máximo por UHE/hora {desvio:.6g} m³/s", file=log, flush=True)
        if desvio <= 0.1:
            return status
        if hasattr(m, "grad_eng"):
            atualizar_limites_locais(m)
            continue
        for chave, limite in novos.items():
            aplicado = m.qmax_maq[chave].value
            m.qmax_maq[chave] = (aplicado + limite) / 2 if usa_curvas else limite
    raise RuntimeError(f"Engolimento sem convergência em {max_iter} despachos (desvio {desvio:.6g} m³/s)")



def _resolver(sistema, saidas, highs, inviabilidades):
    """Resolve o despacho e tenta novamente com folgas se a primeira solução não for ótima."""
    validacao = sistema["config"].get("MODO_VALIDACAO", False)
    if validacao:
        sistema = _reduzir_horizonte(sistema)
    config = sistema["config"]
    metodo_lp = config.get("METODO_LP", "choose")
    if metodo_lp not in ("choose", "ipm", "simplex"):
        raise ValueError("METODO_LP deve ser choose, ipm ou simplex")
    print(f"Solver: {config['SOLVER']} | Horizonte: {config['PER_INI']} a {config['PER_FIM']}", file=highs)

    apenas_folgas = config.get("MODO_APENAS_FOLGAS", False)
    for com_folgas in ((True,) if apenas_folgas else (False, True)):
        tentativa = "com_folgas" if com_folgas else "sem_folgas"
        print(f"\n=== Despacho {tentativa.replace('_', ' ')} ===", file=highs)
        mensagem("ETAPA", "Montando o modelo com folgas nas restrições declaradas." if com_folgas else "Montando o modelo de despacho.")
        m = model.build(sistema, add_slack=com_folgas)
        solver = Highs() if config["SOLVER"] == "appsi_highs" else SolverFactory(config["SOLVER"])
        opcoes = _opcoes(solver)
        opcoes["threads"] = config["NUMERO_THREADS"]
        opcoes["presolve"] = "choose"
        if hasattr(solver, "update_config"):
            solver.update_config.treat_fixed_vars_as_params = False
        configurar_log_solver(solver, highs)
        opcoes["run_crossover"] = "choose" if config["HABILITA_CROSSOVER"] else "off"
        if config["SALVAR_MODELO_TXT"] and (apenas_folgas or not com_folgas):
            with (saidas / "model.txt").open("w") as arquivo:
                m.pprint(ostream=arquivo)

        mensagem("ETAPA", f"Otimizando o despacho de {len(m.T)} h com {config['SOLVER']}.")
        status = _resolver_com_engolimento(solver, m, metodo_lp, highs)
        if (apenas_folgas or not com_folgas) and status == "infeasible":
            if not com_folgas:
                mensagem("AVISO", "Despacho original inviável. Iniciando tentativa com folgas.")
            for uhe, hora, falta in faltas_em_cabeceiras(m):
                registrar(inviabilidades, "falta_minima_cabeceira", COD=uhe,
                          primeira_hora=hora.isoformat(), volume_minimo_faltante_hm3=round(falta, 6))
        if (com_folgas and config.get("HABILITA_FOLGAS_BALANCOS", False)
                and status == "infeasible"):
            registrar(inviabilidades, "tentativa", tentativa=tentativa, termino=str(status))
            tentativa = "diagnostico_balancos"
            mensagem("AVISO", "Despacho operativo inviável. Abrindo folgas físicas com penalidade econômica.")
            print("\n=== Despacho econômico com folgas físicas ===", file=highs)
            abrir_folgas_balancos(m, sistema["penalidades"])
            registrar(inviabilidades, "penalidade_fisica", custo_unitario_rs=m.custo_unitario_fisico)
            if hasattr(solver, "set_instance"):
                # Todos os balanços mudaram. Reimportar evita remover/reindexar
                # as linhas e colunas individualmente no adaptador persistente.
                solver.set_instance(m)
            status = _resolver_com_engolimento(solver, m, metodo_lp, highs)
        print(f"Término: {status}", file=highs)
        registrar(inviabilidades, "tentativa", tentativa=tentativa, termino=str(status))
        if status == "optimal":
            total = registrar_violacoes(inviabilidades, m, sistema) if com_folgas else 0
            registrar(inviabilidades, "parcelas_objetivo", unidade="R$",
                      termica=value(m.ct), deficit=value(m.cdef), vertimento=value(m.pen_vert),
                      folgas_operativas=value(m.pen_slack), folgas_fisicas=value(getattr(m, "pen_fisica", 0)),
                      custo_futuro=value(m.fcf), total=value(m.obj) * 1000)
            if hasattr(m, "pen_fisica"):
                registrar(inviabilidades, "custo_folgas_fisicas", valor_rs=value(m.pen_fisica))
            registrar(inviabilidades, "resumo", tentativa=tentativa, termino=str(status),
                      violacoes=total)
            objetivo = f"{m.obj():,.2f}".translate(str.maketrans(".,", ",.")) + " mil R$"
            print(f"Objetivo (mil R$): {m.obj():.12g} | Violações: {total}", file=highs)
            if not validacao or apenas_folgas:
                mensagem("ETAPA", "Gravando os relatórios de saída.")
                read_data.report(m, config, outpath=saidas)
            modo = "Validação" if validacao else "Despacho"
            if tentativa == "diagnostico_balancos":
                mensagem("AVISO", f"{modo}: solução ótima de diagnóstico com folgas físicas.")
            elif com_folgas:
                mensagem("AVISO", f"{modo}: solução ótima com relaxamento das restrições declaradas.")
            else:
                mensagem("OK", f"{modo}: solução ótima sem folgas.")
            campo("Horas de estudo", len(m.T))
            campo("Função objetivo", objetivo)
            campo("Violações", total)
            campo("Logs da execução", f"{saidas} (highs.log e inviab.log)")
            return
        if status != "infeasible":
            raise RuntimeError(f"Despacho {tentativa}: {status}. O solver não comprovou inviabilidade.")
        del solver, m
        gc.collect()

    registrar(inviabilidades, "resumo", tentativa=tentativa, termino=str(status), violacoes=None)
    if validacao:
        raise RuntimeError(f"Falha na validação. Término do solver: {status}")
    raise RuntimeError(f"Falha no despacho. Término do solver: {status}")
