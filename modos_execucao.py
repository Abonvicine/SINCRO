from pathlib import Path

from pyomo.environ import SolverFactory, Suffix, value
from pyomo.opt import TerminationCondition

import model
import read_data


def _registrar_folgas(m, caminho):
    with caminho.open("w", encoding="utf-8") as arquivo:
        for chave in m.slack_index:
            violacao = value(m.slack_pos[chave]) - value(m.slack_neg[chave])
            if abs(violacao) > 1e-4:
                codigo, hora, _, _ = chave
                print(f"Restricao {codigo} | {hora} | violacao: {violacao:.2f}", file=arquivo)


def executar_despacho(sistema):
    """Resolve o despacho e tenta novamente com folgas se a primeira solução não for ótima."""
    config = sistema["config"]
    saidas = Path("Saidas")
    solver = SolverFactory(config["SOLVER"])
    solver.options["threads"] = config["NUMERO_THREADS"]
    solver.options["presolve"] = "choose"
    solver.options["log_file"] = str(saidas / "highs.log")
    if config["HABILITA_CROSSOVER"]:
        solver.options["run_crossover"] = "choose"

    for com_folgas in (False, True):
        print("Reconstruindo modelo com folgas." if com_folgas else "Construindo modelo.")
        m = model.build(sistema, add_slack=com_folgas)
        if config["SALVAR_MODELO_TXT"] and not com_folgas:
            with (saidas / "model.txt").open("w") as arquivo:
                m.pprint(ostream=arquivo)

        m.dual = Suffix(direction=Suffix.IMPORT)
        print("Resolvendo PL relaxado." if com_folgas else "Resolvendo PL.")
        resultado = solver.solve(m, tee=False, load_solutions=False)
        status = resultado.solver.termination_condition
        print(f"Status da solução: {status}")
        if status == TerminationCondition.optimal:
            m.solutions.load_from(resultado)
            print(f"Valor da função objetivo: {m.obj():.2f} 1000 R$")
            read_data.report(m, config)
            if com_folgas:
                _registrar_folgas(m, saidas / "inviab.log")
            return

    print("Falha na execução. O solver não retornou solução ótima.")
