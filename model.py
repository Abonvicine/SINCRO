import numpy as np
import pyomo.environ as pyo
from datetime import datetime, timedelta

def create_sets(model,sist):
    # calculando
    start = datetime.strptime(sist["config"]["PER_INI"],"%d/%m/%Y %H:%M")
    end = datetime.strptime(sist["config"]["PER_FIM"],"%d/%m/%Y %H:%M")

    hour_interval = int((end - start).total_seconds() / 3600)
    interc = []
    for _, i in sist["interc"].items():
        for j in list(i.keys()):
            a, b = j.split(">")
            interc.append((int(a),int(b)))

    # criando conjuntos ------------------------------------
    # estagios 
    model.T = pyo.Set(initialize = [start + timedelta(hours=i) for i in range(hour_interval+1)])
    # lista de usinas
    model.uhe = pyo.Set(initialize = list(sist["uhe_init"].keys()))
    model.ute = pyo.Set(initialize = list(sist["ute_init"].keys()))
    # Intercambios
    model.interc = pyo.Set(initialize = interc)
    # submercados/ree
    model.sub = pyo.Set(initialize = list(sist["sub"].keys())) 
    model.ree = pyo.Set(initialize = list(sist["ree"].keys()))

    return model

def create_params(model, sist):

    # gerando dados nested -> flatten
    # Afluencias
    afl ={(i["COD"],i["PER"].to_pydatetime()):i["VAZ_INCR"] for i in sist["vazoes"]
          if i["COD"] in list(sist["uhe_init"].keys())}
    
    # Demanda dos Submercados
    sub_mne = {j["NOME"]:i for i, j in sist["sub"].items()}
    for date, i in sist["demanda"].items():
        demanda = {(sub_mne[s],date.to_pydatetime()):i[s] for s in list(i.keys())}

    #parametros das UHE
    volmax = {cod:data["VOLMAX"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    volmin = {cod:data["VOLMIN"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    maq = {cod:np.array([data[f"MAQ{i}"] for i in range(1,6)]) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    qef = {cod:np.array([data[f"QEF{i}"] for i in range(1,6)]) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    hef = {cod:np.array([data[f"HEF{i}"] for i in range(1,6)]) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    potef = {cod:np.array([data[f"POTEF{i}"] for i in range(1,6)]) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    pcv = {cod:np.array([data[f"PCV{i}"] for i in range(0,5)]) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    jusmed = {cod:data["CFUGAMED"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}      
    
    #parametros das UTE
    cvu = {cod:data["CUSTO"] for cod, data in sist["ute_init"].items()}
    disp = {cod:(data["POT"]*data["FCMAX"]) for cod, data in sist["ute"].items() if cod in list(sist["ute_init"].keys())}
    inflex = {cod:data["INIT"] for cod, data in sist["ute_init"].items()} 

    model.afl = pyo.Param(model.uhe,model.T, initialize = afl, domain=pyo.NonNegativeReals)
    model.demanda = pyo.Param(model.sub,model.T, initialize = demanda ,domain=pyo.NonNegativeReals)

    model.volmax = pyo.Param(model.uhe,initialize = volmax ,domain=pyo.NonNegativeReals)
    model.volmin = pyo.Param(model.uhe,initialize = volmin ,domain=pyo.NonNegativeReals)
    model.maq = pyo.Param(model.uhe,initialize = maq ,domain=pyo.Any)
    model.qef = pyo.Param(model.uhe,initialize = qef ,domain=pyo.Any)
    model.hef = pyo.Param(model.uhe,initialize = hef, domain=pyo.Any)    
    model.potef = pyo.Param(model.uhe,initialize = potef ,domain=pyo.Any)
    model.pvc = pyo.Param(model.uhe,initialize = pcv ,domain=pyo.Any)    
    model.jusmed = pyo.Param(model.uhe,initialize = jusmed ,domain=pyo.Reals)

    model.cvu = pyo.Param(model.ute,initialize = cvu ,domain=pyo.NonNegativeReals)
    model.disp_term = pyo.Param(model.ute, initialize = disp ,domain=pyo.NonNegativeReals)
    model.inflex_term = pyo.Param(model.ute, initialize = inflex ,domain=pyo.NonNegativeReals)
    return model

def create(sist):
    model = pyo.ConcreteModel()
    
    model = create_sets(model,sist)
    model = create_params(model,sist)
        
    """
    model = create_var(model,sets)
    model = create_constraints(model, params, variables, sets)
    model = create_object(model, params, variables)
    
    """

    return model