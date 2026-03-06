from pathlib import Path
from pyomo.environ import Suffix, SolverFactory
from datetime import timedelta
import time
import os
import json
import pandas as pd
import UHE
import UTE
import read_data
import model
import view

this_path = Path(__file__).resolve().parent
print("")
print("--------------------------------------------------------------")    
print("SIRIUS - Modelo de Despacho Horario de usinas individualizadas")
print("versao BETA 0.0.1 - Windows")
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
uhe_cad = UHE.read_data(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_uhe.xlsx")), print_uhe = False)
ute_cad = UTE.read_data(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_ute.xlsx")), print_ute = False)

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
opt.options["threads"] = 4
opt.options["presolve"] = "choose"
opt.options["log_file"] = "./Saidas/highs.log"
# Resolvendo otimização


m.dual = Suffix(direction= Suffix.IMPORT)
results = opt.solve(m,tee=False)
time_end_exec = time.perf_counter()
elapsed =  time_end_exec - time_start_exec

status = results.solver.status
termination = results.solver.termination_condition
print(f"Status da solução: {status} ({termination})")

if str(termination).lower() in ["optimal", "optimal_termination", "feasible", "feasible_termination"]:
    obj_value = m.obj()
    print(f"Valor da função objetivo: {obj_value:.2f} R$")
    print("")
else:
    print("Modelo não retornou solução viável — objetivo não será exibido.")
    print("")

print("Processando relatórios de saida.")
print("")

m.write("./Saidas/modelo.lp", io_options={"symbolic_solver_labels": True})
read_data.report(m)
total_execution_time = int(time_end_exec - time_start_exec)
print(f"Tempo de execução {str(timedelta(seconds=total_execution_time))}")
print("")
print(" Concluido!")
print("")
print("--------------------------------------------------------------")    
    