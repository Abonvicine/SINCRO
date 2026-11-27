from datetime import datetime, timedelta
from pathlib import Path

from pyomo.environ import Binary, SolverFactory, Suffix, UnitInterval, value
from pyomo.opt import TerminationCondition

from core import model
import read_data
from logs_execucao import abrir_logs, configurar_log_solver, registrar, registrar_violacoes


def _reduzir_horizonte(sistema):
    """Seleciona as primeiras seis horas e conserva as defluências anteriores ao estudo."""
    config = sistema["config"]
    formato = "%d/%m/%Y %H:%M"
    inicio = datetime.strptime(config["PER_INI"], formato)
    fim = min(datetime.strptime(config["PER_FIM"], formato), inicio + timedelta(hours=5))
    if fim < inicio:
        raise ValueError("PER_FIM deve ser igual ou posterior a PER_INI")
    print(f"Validação de {inicio:{formato}} a {fim:{formato}}")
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
        sistema = read_data.carregar_sistema(pasta, config, saidas=saidas)
        _resolver(sistema, saidas, *logs)


def executar_despacho(sistema, saidas=Path("Saidas")):
    """Executa um sistema já carregado, com logs próprios desta chamada."""
    with abrir_logs(saidas, sistema["config"]) as logs:
        _resolver(sistema, saidas, *logs)


def _resolver_com_areas(solver, m):
    """Usa o PL quando seu ótimo já respeita o piso de área; senão resolve os ramos inteiros."""
    ramos = m.area_evap_positiva
    if len(ramos):
        for ramo in ramos.values():
            ramo.domain = UnitInterval
        resultado = solver.solve(m, tee=False, load_solutions=False)
        if resultado.solver.termination_condition != TerminationCondition.optimal:
            return resultado
        m.solutions.load_from(resultado)
        tangentes = {k: value(expr) for k, expr in m.area_evap_tangente.items()}
        if all(abs(value(m.area_evap_recortada[k]) - max(0, a)) <= 1e-7
               for k, a in tangentes.items()):
            for k, ramo in ramos.items():
                ramo.fix(int(tangentes[k] > 0))
        else:
            for ramo in ramos.values():
                ramo.domain = Binary
            resultado = solver.solve(m, tee=False, load_solutions=False)
            if resultado.solver.termination_condition != TerminationCondition.optimal:
                return resultado
            m.solutions.load_from(resultado)
            for ramo in ramos.values():
                ramo.fix(round(ramo.value))
                ramo.domain = UnitInterval
    # Com os ramos ótimos fixados, o PL fornece também os duais usados nos relatórios.
    m.dual = Suffix(direction=Suffix.IMPORT)
    return solver.solve(m, tee=False, load_solutions=False)


def _resolver(sistema, saidas, highs, inviabilidades):
    """Resolve o despacho e tenta novamente com folgas se a primeira solução não for ótima."""
    validacao = sistema["config"].get("MODO_VALIDACAO", False)
    if validacao:
        sistema = _reduzir_horizonte(sistema)
    config = sistema["config"]
    solver = SolverFactory(config["SOLVER"])
    solver.options["threads"] = config["NUMERO_THREADS"]
    solver.options["presolve"] = "choose"
    configurar_log_solver(solver, highs)
    print(f"Solver: {config['SOLVER']} | Horizonte: {config['PER_INI']} a {config['PER_FIM']}", file=highs)
    if config["HABILITA_CROSSOVER"]:
        solver.options["run_crossover"] = "choose"

    for com_folgas in (False, True):
        tentativa = "com_folgas" if com_folgas else "sem_folgas"
        print(f"\n=== Despacho {tentativa.replace('_', ' ')} ===", file=highs)
        print("Reconstruindo modelo com folgas." if com_folgas else "Construindo modelo.")
        m = model.build(sistema, add_slack=com_folgas)
        if config["SALVAR_MODELO_TXT"] and not com_folgas:
            with (saidas / "model.txt").open("w") as arquivo:
                m.pprint(ostream=arquivo)

        print("Resolvendo despacho com folgas." if com_folgas else "Resolvendo despacho.")
        resultado = _resolver_com_areas(solver, m)
        status = resultado.solver.termination_condition
        print(f"Término: {status}", file=highs)
        registrar(inviabilidades, "tentativa", tentativa=tentativa, termino=str(status))
        print(f"Status da solução: {status}")
        if status == TerminationCondition.optimal:
            m.solutions.load_from(resultado)
            total = registrar_violacoes(inviabilidades, m, sistema) if com_folgas else 0
            registrar(inviabilidades, "resumo", tentativa=tentativa, termino=str(status),
                      violacoes=total)
            print(f"Objetivo (mil R$): {m.obj():.12g} | Violações: {total}", file=highs)
            print(f"Valor da função objetivo: {m.obj():.2f} 1000 R$")
            if validacao:
                tipo = "com folgas" if com_folgas else "sem folgas"
                print(f"Validação concluída: solução ótima {tipo} em {len(m.T)} hora(s) de estudo.")
            else:
                read_data.report(m, config, outpath=saidas)
            return

    registrar(inviabilidades, "resumo", tentativa=tentativa, termino=str(status), violacoes=None)
    if validacao:
        raise RuntimeError(f"Falha na validação. Término do solver: {status}")
    raise RuntimeError(f"Falha no despacho. Término do solver: {status}")
