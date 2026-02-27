import pandas as pd
from pathlib import Path

def read_data(datafile, print_uhe = False) -> dict:
    cad_uhe = pd.read_excel(datafile, index_col = 0)
    uhe = cad_uhe.to_dict("index")

    if print_uhe:
        for key, value in uhe.items():
            print(f"UHE ({key:>3.0f}) -> {value['NOME']}")
    return uhe