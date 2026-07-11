import time
import os
import json
import pandas as pd
import read_data
import model
import utils
import logging
from datetime import timedelta
from pathlib import Path
from pyomo.environ import value as pyo_var
from pyomo.environ import Suffix, SolverFactory
from pyomo.opt import TerminationCondition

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
bomb = read_data.parse_yaml(os.path.join(this_path,"sistema","bomb.yaml"))
tviag = read_data.parse_yaml(os.path.join(this_path,"sistema","tviag.yaml"))
fcf = read_data.parse_yaml(os.path.join(this_path,"sistema","cortes_decomp.yaml"))
# Dados de cadastro das usinas Hidrelétricas e Térmicas
uhe_cad = read_data.uhe_data(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_uhe.xlsx")), print_uhe = False)
ute_cad = read_data.ute_data(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_ute.xlsx")), print_ute = False)
modifs = read_data.modif(pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "modifs.xlsx")))

# Mensagem de inclusão de modificações de cadastro
if config["HABILITA_MOD_HIDRO"]:
    print("")
    print(" Aplicando modificação de cadastro de UHE's.")
    print("")
    uhe_cad = utils.apply_modifs(uhe_cad, modifs, save_file = True)

# Dados de entrada ------------------------------------------------
uhe_init = read_data.uhe_init(os.path.join(this_path, "Dados de Entrada", "hidro_init.xlsx"))
ute_init = read_data.uhe_init(os.path.join(this_path, "Dados de Entrada", "term_init.xlsx"))
demanda = read_data.demanda(os.path.join(this_path, "Dados de Entrada", "demanda.xlsx"))
renovaveis = read_data.unsi(os.path.join(this_path,"Dados de Entrada", "renovaveis.xlsx"), sub = sub)
vazoes = read_data.vazoes(os.path.join(this_path,"Dados de Entrada", "vazoes.xlsx"))
defluencias = read_data.vazoes(os.path.join(this_path,"Dados de Entrada", "defluencias.xlsx"))
# vendo configuracao das cascatas

utils.draw_upstreams(uhe_cad, list(uhe_init.keys()),"./Saidas/cascatas.txt")
montantes = utils.upstream(uhe_cad, list(uhe_init.keys()))
utils.write_upstream_txt(montantes, "./Saidas/upstreams.txt")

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
    "montantes":montantes,
    "bomb":bomb,
    "tviag":tviag,
    "defluencias":defluencias,
    "cortes":fcf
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

# Configurando o Solver -------------------------
print("")
print(" Resolvendo PL. ")
print("")

opt = SolverFactory(config["SOLVER"])

opt.options["threads"] = config["NUMERO_THREADS"]
opt.options["presolve"] = "choose"

if config["HABILITA_CROSSOVER"]:
    opt.options["run_crossover"] = "choose"

opt.options["log_file"] = "./Saidas/highs.log"

# Resolvendo otimização -------------------------

m.dual = Suffix(direction= Suffix.IMPORT)
results = opt.solve(m,tee=False,load_solutions=False)

status = results.solver.status
termination = results.solver.termination_condition
print(f"Status da solução: {termination}")

if termination == TerminationCondition.optimal:
    m.solutions.load_from(results)
    obj_value = m.obj()
    print(f" Valor da função objetivo: {obj_value:.2f} 1000 R$")
    print("")
    print(" Processando relatórios de saida.")
    print("")
    read_data.report(m)
else:
    print(" Modelo não retornou solução viável.")
    print("")
    print(" Reconstruindo modelo com variáveis de folga.")
    print("")

    m = model.build(sist, add_slack=True)
    m.dual = Suffix(direction= Suffix.IMPORT)
    print(" Resolvendo PL relaxado. ")
    print("")
    results = opt.solve(m,tee=False,load_solutions=False)
    status = results.solver.status
    termination = results.solver.termination_condition
    print(f"Status da solução: {termination}")
    
    if termination == TerminationCondition.optimal:
        m.solutions.load_from(results)
        obj_value = m.obj()
        print(f"Valor da função objetivo (com folgas): {obj_value:.2f} 1000 R$")
        print("")
        print("Processando relatórios de saida.")
        print("")
        read_data.report(m,config)

        logger = logging.getLogger("infeasible_logger")
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            file_handler = logging.FileHandler("./Saidas/inviab.log", mode="w")
            formatter = logging.Formatter("%(message)s")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
            for k in m.slack_index:
                val = (pyo_var(m.slack_pos[k]) - pyo_var(m.slack_neg[k]))
                if abs(val) > 1e-4:
                    cod, t, di, df = k
                    logger.info(f"Restricao {cod} | {t} | violacao: {val:.2f}")
    else:
        print("Ainda não foi possível obter uma solução viável.")
        print("Falha na execução.")
# -----------------------------------------------
time_end_exec = time.perf_counter()
total_execution_time = int(time_end_exec - time_start_exec)
print(f"Tempo de execução {str(timedelta(seconds=total_execution_time))}")
print("")
print(" Concluido!")
print("")
print("--------------------------------------------------------------")    
    