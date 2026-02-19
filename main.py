from pathlib import Path
import os
import json
import pandas as pd
import UHE
import UTE

this_path = Path(__file__).resolve().parent

# Configurações ------------------------------------------------
config = json.load(open(os.path.join(this_path,"config.json")))
for param, value in config.items():
    print(f" -> {param.ljust(15)}:{value}")
    
# Dados de cadastro das usinas Hidrelétricas e Térmicas
cad_uhe = pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_uhe.xlsx"))
cad_ute = pd.ExcelFile(os.path.join(this_path, "Dados de Entrada", "cadastro_ute.xlsx"))

uhe = UHE.read_data(cad_uhe, print_uhe = False)
ute = UTE.read_data(cad_ute, print_ute = False)


