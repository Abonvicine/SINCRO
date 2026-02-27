import numpy as np
import pyomo.environ as pyo
from datetime import datetime, timedelta

def create_sets(model,sist):
    # calculando
    start = datetime.strptime(sist["config"]["PER_INI"],"%d/%m/%Y %H:%M")
    end = datetime.strptime(sist["config"]["PER_FIM"],"%d/%m/%Y %H:%M")

    hour_interval = int((end - start).total_seconds() / 3600)
    print(hour_interval)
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
    
def create(sist):
    model = pyo.ConcreteModel()
    
    model = create_sets(model,sist)
    """
    model = create_params(model, sist, sets)
    model = create_var(model,sets)
    model = create_constraints(model, params, variables, sets)
    model = create_object(model, params, variables)
    
    """

    return model