import time
import os
import json
import pandas as pd
import read_data
import model
import view
import logging
from datetime import timedelta
from pathlib import Path
from pyomo.environ import Suffix, SolverFactory
from pyomo.opt import TerminationCondition
from pyomo.util.infeasible import log_infeasible_constraints

this_path = Path(__file__).resolve().parent

print("")
print("--------------------------------------------------------------")    
print("SIRIUS - Modelo de Despacho Horario de usinas individualizadas")
print("versao 0.1.1 - Windows")
print("--------------------------------------------------------------")
print("")
print(" Configurações ")
print("")

# Configurações ------------------------------------------------
# Estudo
time_start_exec = time.perf_counter() 
config = json.load(open(os.path.join(this_path,"config.json")))
for param, value in config.items():
    print(f" -> {param.ljust(20)}:{value}")
print("")
# informações do Sistema
sub = read_data.parse_yaml(os.path.join(this_path,"sistema","sub.yaml"))
ree = read_data.parse_yaml(os.path.join(this_path,"sistema","ree.yaml"))
interc = read_data.parse_yaml(os.path.join(this_path,"sistema","interc.yaml"))
unsi = read_data.parse_yaml(os.path.join(this_path,"sistema","unsi.yaml"))
elec_res = read_data.parse_yaml(os.path.join(this_path,"sistema","restricoes_eletricas.yaml"))
hidr_res = read_data.parse_yaml(os.path.join(this_path,"sistema","restricoes_hidraulicas.yaml"))

# Dados de cadastro das usinas Hidrelétricas e Térmicas
uhe_cad = read_data.uhe_data(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_uhe.xlsx")), print_uhe = False)
ute_cad = read_data.ute_data(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_ute.xlsx")), print_ute = False)

# Dados de entrada ------------------------------------------------
uhe_init = read_data.uhe_init(os.path.join(this_path, "Dados de Entrada", "hidro_init.xlsx"))
ute_init = read_data.uhe_init(os.path.join(this_path, "Dados de Entrada", "term_init.xlsx"))
demanda = read_data.demanda(os.path.join(this_path, "Dados de Entrada", "demanda.xlsx"))
renovaveis = read_data.unsi(os.path.join(this_path,"Dados de Entrada", "renovaveis.xlsx"), sub = sub)
vazoes = read_data.vazoes(os.path.join(this_path,"Dados de Entrada", "vazoes.xlsx"))
# vendo configuracao das cascatas

view.draw_upstreams(uhe_cad, list(uhe_init.keys()),"./Saidas/cascatas.txt")
montantes = view.upstream(uhe_cad, list(uhe_init.keys()))
view.write_upstream_txt(montantes, "./Saidas/upstreams.txt")

sist = {
    "config":config,
    "sub":sub,
    "ree":ree,
    "interc":interc,
    "uhe":uhe_cad,
    "uhe_init":uhe_init,
    "ute":ute_cad,
    "ute_init":ute_init,
    "demanda":demanda,
    "unsi":unsi,
    "renovaveis":renovaveis,
    "vazoes":vazoes,
    "elec_res":elec_res,
    "hidr_res":hidr_res,
    "montantes":montantes
}

# Construindo o modelo --------------------------
print("")
print(" Construindo modelo. ")
print("")
m = model.build(sist)
if config["SALVAR_MODELO_TXT"]:
    with open("./Saidas/model.txt", "w") as f:
        m.pprint(ostream=f)
    print("template do modelo salvo em: model.txt")

# Configurando o Solver
print("")
print(" Resolvendo PL. ")
print("")
opt = SolverFactory(config["SOLVER"])
opt.options["threads"] = 8
opt.options["presolve"] = "choose"
opt.options["log_file"] = "./Saidas/highs.log"
# Resolvendo otimização


m.dual = Suffix(direction= Suffix.IMPORT)
results = opt.solve(m,tee=False,load_solutions=False)
time_end_exec = time.perf_counter()
elapsed =  time_end_exec - time_start_exec

status = results.solver.status
termination = results.solver.termination_condition
print(f"Status da solução: {status} ({termination})")

if termination == TerminationCondition.optimal:
    m.solutions.load_from(results)
    obj_value = m.obj()
    print(f"Valor da função objetivo: {obj_value:.2f} R$")
    print("")
    print("Processando relatórios de saida.")
    print("")
    read_data.report(m)
else:
    print("Modelo não retornou solução viável.")
    print("Salvando arquivo de inviabilidades: inviab.log")
    # cria logger
    logger = logging.getLogger("infeasible_logger")
    logger.setLevel(logging.INFO)

    # handler para arquivo
    file_handler = logging.FileHandler("./Saidas/inviab.log", mode="w")
    file_handler.setLevel(logging.INFO)

    formatter = logging.Formatter("%(message)s")
    file_handler.setFormatter(formatter)

    logger.addHandler(file_handler)

# escreve inviabilidades
log_infeasible_constraints(m, logger=logger)
m.write("./Saidas/modelo.lp", io_options={"symbolic_solver_labels": True})
total_execution_time = int(time_end_exec - time_start_exec)
print(f"Tempo de execução {str(timedelta(seconds=total_execution_time))}")
print("")
print(" Concluido!")
print("")
print("--------------------------------------------------------------")    
    