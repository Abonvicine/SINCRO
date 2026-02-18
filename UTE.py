import pandas as pd
from pathlib import Path

def read_data(datafile, print_ute = False) -> dict:
    cad_ute = pd.read_excel(datafile, index_col = 0)
    ute = cad_ute.to_dict("index")

    if print_ute:
        for key, value in ute.items():
            print(f"UTE ({key:>3.0f}) -> {value["NOME"]}")
    return ute