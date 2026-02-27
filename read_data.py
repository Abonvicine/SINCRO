import yaml
import pandas as pd

def parse_yaml(yaml_file):
    with open(yaml_file, "r") as f:
        yaml_dict = yaml.safe_load(f)
    return yaml_dict

def disc(path, format = "Excel"):
    if format=="Excel":
        return pd.read_excel(path, index_col="PER").to_dict("Records")
    else:
        return None   

def demanda(path, format = "Excel"):
    if format=="Excel":
        return pd.read_excel(path, index_col="PER").to_dict("Index")
    else:
        return None

def unsi(path,format = "Excel",sub = {}):
    sub_list = []
    for idx, s in sub.items():
        if s["TIPO"] == "REAL":
            sub_list.append(s["NOME"])
    data = {}
    for s in sub_list:    
        if format=="Excel":
            data[s] = pd.read_excel(path, index_col="PER").to_dict("Records")
        else:
            return None
    return data

def uhe_init(path, format = "Excel"):
    if format=="Excel":
        return pd.read_excel(path, index_col="COD").to_dict("Index")
    else:
        return None

def ute_init(path, format = "Excel"):
    if format=="Excel":
        return pd.read_excel(path, index_col="COD").to_dict("Index")
    else:
        return None

def vazoes(path, format = "Excel"):
    if format == "Excel":
        return pd.read_excel(path).to_dict("Records")
    else:
        return None           