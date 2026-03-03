from pathlib import Path
import os
import json
import pandas as pd
import UHE
import UTE
import read_data
import model

this_path = Path(__file__).resolve().parent

# Configurações ------------------------------------------------
# Estudo
config = json.load(open(os.path.join(this_path,"config.json")))
for param, value in config.items():
    print(f" -> {param.ljust(15)}:{value}")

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
    "hidr_res":hidr_res
}

m = model.build(sist)

with open("./model.txt", "w") as f:
    m.pprint(ostream=f)