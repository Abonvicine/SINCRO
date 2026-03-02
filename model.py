import numpy as np
import pyomo.environ as pyo
from datetime import datetime, timedelta

def create_sets(model,sist):

    # calculando discretização do estudo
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
    model.flux = pyo.Set(initialize = interc)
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
    prod = {cod:data["PROD_ESP"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}   
    v_init = {cod:data["VUTIL"] for cod, data in sist["uhe_init"].items()}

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
    model.pcv = pyo.Param(model.uhe,initialize = pcv ,domain=pyo.Any)    
    model.jusmed = pyo.Param(model.uhe,initialize = jusmed ,domain=pyo.Reals)
    model.prod = pyo.Param(model.uhe,initialize = prod, domain = pyo.NonNegativeReals)
    model.v_init = pyo.Param(model.uhe,initialize = v_init, domain = pyo.NonNegativeReals)
    model.cvu = pyo.Param(model.ute,initialize = cvu ,domain=pyo.NonNegativeReals)
    model.disp_term = pyo.Param(model.ute, initialize = disp ,domain=pyo.NonNegativeReals)
    model.inflex_term = pyo.Param(model.ute, initialize = inflex ,domain=pyo.NonNegativeReals)
    return model

def create_var(model):

    model.v = pyo.Var(model.uhe, model.T, domain = pyo.NonPositiveReals)
    model.q = pyo.Var(model.uhe, model.T, domain = pyo.NonPositiveReals)
    model.s = pyo.Var(model.uhe, model.T, domain = pyo.NonPositiveReals)
    model.gt = pyo.Var(model.ute, model.T, domain = pyo.NonPositiveReals)
    model.itc = pyo.Var(model.flux, model.T, domain = pyo.NonPositiveReals)
    model.df = pyo.Var(model.T, domain = pyo.NonNegativeReals)

    def dfl_rule(m,i,t):
        return m.q[i,t] + m.s[i,t]
    model.qd = pyo.Expression(model.uhe,model.T,rule = dfl_rule)

    def hmont_rule(m,i,t):
        return np.polyval(m.pcv[i],m.v[i,t])
    model.hmont = pyo.Expression(model.uhe,model.T,rule = hmont_rule)

    def gh_rule(m,i,t):
        return m.prod[i]*(m.hmont[i,t] - m.jusmed[i])*m.q[i,t]
    model.gh = pyo.Expression(model.uhe, model.T, rule = gh_rule)
    return model

def create_constraints(model):

    def hydro_bal_rule(m,i,t):
        if t == m.T.first():
            vi = (m.v_init[i]/100)*(m.volmax[i] - m.volmin[i]) + m.volmin[i]
            return m.v[i,t] == vi - 0.0036*(m.qd[i,t] - m.afl[i,t])
        else:
            return m.v[i,t] == m.v[i,t-timedelta(hours=1)] - 0.0036*(m.qd[i,t] - m.afl[i,t])
    model.hydro_bal = pyo.Constraint(model.uhe, model.T, rule=hydro_bal_rule)

    def interc_net_rule(m,s,t):
        exportation = sum(m.itc[(x,y),t] for x, y in m.flux if x == s)
        importation = sum(m.itc[(x,y),t] for x, y in m.flux if y == s)
        return importation - exportation
     
    model.itc_net = pyo.Expression(model.sub, model.T, rule = interc_net_rule)

    def power_bal_rule(m,hdr,ter,s,t):
        if s in [1,2,3,4]:
            return m.gh[hdr,t] + m.gt[ter,t] + m.itc_net[s,t] + m.df[t] == m.demanda[s,t]
        else:
            return m.gh[hdr,t] + m.gt[ter,t] + m.itc_net[s,t] + m.df[t] == 0.0  
    model.power_bal = pyo.Constraint(model.uhe,model.ute,model.sub,model.T, rule = power_bal_rule)

    return model

def create_objective(model):
    
    def thermal_cost_rule(m):
        return sum(m.gt[ter,t]*m.cvu[ter] for ter in m.ute for t in m.T)
    model.ct = pyo.Expression(rule=thermal_cost_rule)
    def defict_cost_rule(m):
        return sum(m.df[t]*9000 for t in m.T)
    model.cdef = pyo.Expression(rule=defict_cost_rule)
    def obj(m):
        return m.ct + m.df
    model.obj = pyo.Objective(rule=obj, sense=pyo.minimize)

    return model

def build(sist):
    model = pyo.ConcreteModel()
    
    model = create_sets(model,sist)
    model = create_params(model,sist)
    model = create_var(model)
    model = create_constraints(model)        
    model = create_objective(model)

    return model