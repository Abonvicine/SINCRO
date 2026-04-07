import numpy as np
import pyomo.environ as pyo
from datetime import datetime, timedelta
import re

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
    bomb_uhe = []
    for _, i in sist["bomb"].items():
        bomb_uhe.append((int(i["MONTANTE"]),int(i["JUSANTE"])))
    
    tviag_uhe = {}
    for i, j in sist["tviag"].items():
        a, b = i.split(">")
        tviag_uhe[(int(a),int(b))] = int(j)

    # criando conjuntos ------------------------------------
    # estagios 
    model.T = pyo.Set(initialize = [start + timedelta(hours=i) for i in range(hour_interval+1)])
    # lista de usinas
    model.uhe = pyo.Set(initialize = list(sist["uhe_init"].keys()))
    model.ute = pyo.Set(initialize = list(sist["ute_init"].keys()))
    model.unsi = pyo.Set(initialize = list(sist["unsi"].keys()))
    model.unsi_cut = pyo.Set(initialize = [i for i, d in sist["unsi"].items() if d["HABILITA_CORTE"]])

    # usinas de bombeamento
    model.uhe_bomb = pyo.Set(initialize = bomb_uhe)
    # tempo de viagem
    model.uhe_tviag = pyo.Set(initialize = list(tviag_uhe.keys()))
    
    # Intercambios
    model.flux = pyo.Set(initialize = interc)
    # submercados/ree
    model.sub = pyo.Set(initialize = list(sist["sub"].keys())) 
    model.ree = pyo.Set(initialize = list(sist["ree"].keys()))
    # tamanho dos vetores
    model.len_vec = pyo.RangeSet(1,5)

    return model

def create_params(model, sist):

    # gerando dados nested -> flatten
    # Afluencias
    afl ={(i["COD"],i["PER"].to_pydatetime()):i["VAZ_INCR"] for i in sist["vazoes"]
          if i["COD"] in list(sist["uhe_init"].keys())}
    
    # Demanda e oferta dos Submercados
    sub_mne = {j["NOME"]:i for i, j in sist["sub"].items()}

    demanda = {}
    for date, i in sist["demanda"].items():
        for s in i.keys():
            demanda[(sub_mne[s], date.to_pydatetime())] = i[s]
    
    ren = {}
    for s, data in sist["renovaveis"].items():
        for i in data:
            for k, r in sist['unsi'].items():
                ren[(sub_mne[s],k,i["PER"].to_pydatetime())] = i[r['NOME']]

    # conjunto de usinas por submercado
    uhe_sub = {sub: [i for i, data in sist["uhe"].items() if (data["SUB"] == sub) and i in (list(sist["uhe_init"].keys()))] for sub in list(sist["sub"].keys())}
    ute_sub = {sub: [i for i, data in sist["ute"].items() if (data["SUB"] == sub) and i in (list(sist["ute_init"].keys()))] for sub in list(sist["sub"].keys())}
    
    #usinas de jusante
    cascata = {cod:[] for cod in list(sist["uhe"].keys())}
    for cod, data in sist["uhe"].items():
        if data["JUSANTE"] != 0 and data["JUSANTE"] in list(sist["uhe_init"].keys()):
            if cod in list(sist["uhe_init"].keys()):
                cascata[data["JUSANTE"]].append(cod)
    
    #usinas de desvio
    desvio = {cod:[] for cod in list(sist["uhe"].keys())}
    for cod, data in sist["uhe"].items():
        if data["DESVIO"] != 0 and data["DESVIO"] in list(sist["uhe_init"].keys()):
            if cod in list(sist["uhe_init"].keys()):
                desvio[data["DESVIO"]].append(cod)

    #parametros das UHE
    volmax = {cod:data["VOLMAX"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    volmin = {cod:data["VOLMIN"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    maq = {(cod,i):data[f"MAQ{i}"] for i in range(1,6) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    qef = {(cod,i):data[f"QEF{i}"] for i in range(1,6) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    hef = {(cod,i):data[f"HEF{i}"] for i in range(1,6) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    potef = {(cod,i):data[f"POTEF{i}"] for i in range(1,6) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    pcv = {cod:np.array([data[f"PCV{i}"] for i in range(0,5)]) for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}
    jusmed = {cod:data["CFUGAMED"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}      
    prod = {cod:data["PROD_ESP"] for cod, data in sist["uhe"].items() if cod in list(sist["uhe_init"].keys())}   
    v_util = {cod:(data["VUTIL"]/100)*(sist["uhe"][cod]["VUTIL"]) for cod, data in sist["uhe_init"].items()}
    uhe_mont = sist["montantes"]

    #parametros das UTE
    cvu = {cod:data["CUSTO"] for cod, data in sist["ute_init"].items()}
    disp = {cod:(data["POT"]*data["FCMAX"]/100) for cod, data in sist["ute"].items() if cod in list(sist["ute_init"].keys())}
    inflex = {cod:data["INIT"] for cod, data in sist["ute_init"].items() if cod in list(sist["ute_init"].keys())} 

    model.afl = pyo.Param(model.uhe,model.T, initialize = afl, domain=pyo.NonNegativeReals,default=0.0)
    model.demanda = pyo.Param(model.sub,model.T, initialize = demanda ,domain=pyo.NonNegativeReals,default=0.0)
    model.ren = pyo.Param(model.sub,model.unsi, model.T, initialize = ren ,domain=pyo.NonNegativeReals,default=0.0)
    model.volmax = pyo.Param(model.uhe,initialize = volmax ,domain=pyo.NonNegativeReals)
    model.volmin = pyo.Param(model.uhe,initialize = volmin ,domain=pyo.NonNegativeReals)
    model.uhe_sub = pyo.Param(model.sub,initialize = uhe_sub ,domain=pyo.Any)
    model.ute_sub = pyo.Param(model.sub,initialize = ute_sub ,domain=pyo.Any)
    model.maq = pyo.Param(model.uhe,model.len_vec,initialize = maq ,domain=pyo.Integers)
    model.qef = pyo.Param(model.uhe,model.len_vec,initialize = qef ,domain=pyo.NonNegativeReals)
    model.hef = pyo.Param(model.uhe,model.len_vec,initialize = hef, domain=pyo.NonNegativeReals)    
    model.potef = pyo.Param(model.uhe,model.len_vec,initialize = potef ,domain=pyo.NonNegativeReals)
    model.pcv = pyo.Param(model.uhe,initialize = pcv ,domain=pyo.Any)    
    model.jusmed = pyo.Param(model.uhe,initialize = jusmed ,domain=pyo.Reals)
    model.prod = pyo.Param(model.uhe,initialize = prod, domain = pyo.NonNegativeReals)
    model.v_util = pyo.Param(model.uhe,initialize = v_util, domain = pyo.NonNegativeReals)
    model.uhe_mont = pyo.Param(model.uhe, initialize = uhe_mont, domain=pyo.Any, default=None)
    model.uhe_just = pyo.Param(model.uhe, initialize = cascata, domain=pyo.Any, default=None)
    model.uhe_desv = pyo.Param(model.uhe, initialize = desvio, domain=pyo.Any, default=None)
    model.cvu = pyo.Param(model.ute,initialize = cvu ,domain=pyo.NonNegativeReals)
    model.disp_term = pyo.Param(model.ute, initialize = disp ,domain=pyo.NonNegativeReals)
    model.inflex_term = pyo.Param(model.ute, initialize = inflex ,domain=pyo.NonNegativeReals)
    return model

def create_var(model,sist):

    model.v = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals, bounds = (0,99999))
    model.q_maq = pyo.Var(model.uhe,model.len_vec, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.s = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.dv = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.b = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.gt = pyo.Var(model.ute, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.itc = pyo.Var(model.flux, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.df = pyo.Var(model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.curtail = pyo.Var(model.sub, model.unsi_cut, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    
    def u_rule(m,uhe,t):
        return sum(m.q_maq[uhe,i,t]*m.maq[uhe,i] for i in m.len_vec)
    model.u = pyo.Expression(model.uhe,model.T, rule = u_rule)
    
    def dfl_rule(m,i,t):
        return m.u[i,t] + m.s[i,t]
    model.qd = pyo.Expression(model.uhe,model.T,rule = dfl_rule)

    if sist["config"]["PROD_HIDR"] == "LINEARIZADA":
        # DEFINIR ELEMENTOS LINEARES POR PARTES
        def hmont_rule(m,i,t):
            return sum(m.pcv[i][x]*(m.v[i,t]**x) for x in range(0,5))
        model.hmont = pyo.Expression(model.uhe,model.T,rule = hmont_rule)

        def gh_rule(m,i,t):
            return m.prod[i]*(m.hmont[i,t] - m.jusmed[i])*m.u[i,t]
        model.gh = pyo.Expression(model.uhe, model.T, rule = gh_rule)
    else:
        def prod_const_rule(m,i):
            vi = m.v_util[i] + m.volmin[i]
            return max(m.prod[i]*(sum(m.pcv[i][x]*(vi**x) for x in range(0,5)) - m.jusmed[i]),0)
        model.prod_const = pyo.Expression(model.uhe,rule = prod_const_rule)

        def gh_rule(m,i,t):
            return m.prod_const[i]*m.u[i,t]
        model.gh = pyo.Expression(model.uhe, model.T, rule = gh_rule)

    return model       

def create_physical_constraints(model):

    def qmont_rule(m,uhe,t):
        if m.uhe_mont[uhe] == None:
            return 0.00
        else:
            return sum(m.qd[uhe_mont,t] for uhe_mont in m.uhe_mont[uhe])
    model.qmont = pyo.Expression(model.uhe,model.T, rule = qmont_rule)
    
    def hydro_bal_rule(m,i,t):
        if t == m.T.first():
            vi = m.v_util[i] + m.volmin[i]
            return m.v[i,t] == vi + 0.0036*(m.afl[i,t] + m.qmont[i,t] - m.qd[i,t])
        else:
            return m.v[i,t] == m.v[i,t-timedelta(hours=1)] + 0.0036*(m.afl[i,t] + m.qmont[i,t] - m.qd[i,t])
    model.hydro_bal = pyo.Constraint(model.uhe, model.T, rule=hydro_bal_rule)

    def interc_net_rule(m,s,t):
        exportation = sum(m.itc[(x,y),t] for x, y in m.flux if x == s)
        importation = sum(m.itc[(x,y),t] for x, y in m.flux if y == s)
        return importation - exportation
    model.itc_net = pyo.Expression(model.sub, model.T, rule = interc_net_rule)

    def gh_sub_rule(m,s,t):
        return sum(m.gh[i,t] for i in m.uhe_sub[s])
    model.gh_sub = pyo.Expression(model.sub,model.T,rule = gh_sub_rule)

    def gt_sub_rule(m,s,t):
        return sum(m.gt[i,t] for i in m.ute_sub[s])
    model.gt_sub = pyo.Expression(model.sub,model.T,rule = gt_sub_rule)
    
    def ren_sub_rule(m,s,t):
        return sum(m.ren[s,r,t] for r in m.unsi)
    model.ren_tot = pyo.Expression(model.sub,model.T,rule = ren_sub_rule)
    
    def cut_sub_rule(m,s,t):
        return sum(m.curtail[s,r,t] for r in m.unsi_cut)
    model.cut_tot = pyo.Expression(model.sub,model.T,rule = cut_sub_rule)

    def power_bal_rule(m,s,t):
            return m.gh_sub[s,t] + m.gt_sub[s,t] + m.itc_net[s,t] + m.df[t] == m.demanda[s,t] - (m.ren_tot[s,t] - m.cut_tot[s,t])
    model.power_bal = pyo.Constraint(model.sub,model.T, rule = power_bal_rule)

    return model

def create_operative_constraints(model):
    
    def vol_limits_rule(m, uhe, t):
        return pyo.inequality(m.volmin[uhe], m.v[uhe, t], m.volmax[uhe])
    model.vol_limits = pyo.Constraint(model.uhe, model.T, rule=vol_limits_rule)
    
    # Limites de turbinamento (baseado nas curvas QEF)
    def q_limits_rule(m, uhe, i, t):
        # Qmin é o primeiro ponto da curva, Qmax é o último
        return pyo.inequality(0.0 , m.q_maq[uhe,i,t] , m.qef[uhe,i])
    model.q_limits = pyo.Constraint(model.uhe,model.len_vec, model.T, rule=q_limits_rule)
    
    # Limites de geração térmica
    def gt_limits_rule(m, ute, t):
        return pyo.inequality(m.inflex_term[ute], m.gt[ute, t], m.disp_term[ute])
    model.gt_limits = pyo.Constraint(model.ute, model.T, rule=gt_limits_rule)
    
    return model    

def add_constraint(model,name,rule):
    return model.add_component(name, pyo.Constraint(rule=rule))

def create_hydro_constraints(model, constraints, add_slack=False):
    pattern = re.compile(r'([A-Z_]+)\((\d+)\)')
    
    def parse_expr(expr_str,model,t):

        VAR_MAP = {
            "VARM": "v",
            "QTUR": "u",
            "QVER": "s",
            "QDEF": "qd",
            "GHID": "gh",
        }

        def repl(match):
            var = match.group(1)
            idx = int(match.group(2))
            if var not in VAR_MAP:
                raise ValueError(f"Variavel desconhecida: {var}")
            pyomo_var = getattr(model, VAR_MAP[var])
            return f"model.{VAR_MAP[var]}[{idx},t]"
        
        expr = pattern.sub(repl, expr_str)
        return eval(expr)

    model.rh = pyo.ConstraintList()
    
    for cod, r in constraints.items():

        cname = f"RH_{cod}"
        model.add_component(cname, pyo.ConstraintList())
        rh = getattr(model, cname)
        expr_str = r["EXPR"]

        for lim in r["LIM"]:
            for t in model.T:
                try:
                    if lim["DATA_I"] <= t <= lim["DATA_F"]:
                        expr = parse_expr(expr_str, model, t)
                        if add_slack:
                            key = (cod, t, lim["DATA_I"], lim["DATA_F"])
                            model.slack_index.add(key)
                            rh.add((lim["LINF"], expr + model.slack_pos[key] - model.slack_neg[key], lim["LSUP"]))
                        else:
                            rh.add((lim["LINF"], expr, lim["LSUP"]))

                except TypeError as e:
                    print("Erro na restrição:", cod)
                    print("DATA_I:", lim["DATA_I"], type(lim["DATA_I"]))
                    print("DATA_F:", lim["DATA_F"], type(lim["DATA_F"]))
                    print("t:", t, type(t))
                    raise e
    return model

def create_electrical_constraints(model, constraints):
    return model

def create_slacks(model):
    model.slack_index = pyo.Set(dimen=4)
    model.slack_pos = pyo.Var(model.slack_index, within=pyo.NonNegativeReals)
    model.slack_neg = pyo.Var(model.slack_index, within=pyo.NonNegativeReals)
    return model

def create_objective(model,add_slack):
    
    def thermal_cost_rule(m):
        return sum((m.gt[ter,t] - m.inflex_term[ter])*m.cvu[ter] for ter in m.ute for t in m.T)
    model.ct = pyo.Expression(rule=thermal_cost_rule)
    def deficit_cost_rule(m):
        return sum(m.df[t]*9000 for t in m.T)
    model.cdef = pyo.Expression(rule=deficit_cost_rule)
    def pen_curtail_rule(m):
        return sum(m.cut_tot[s,t] for s in m.sub for t in m.T)*10
    model.pen_cut = pyo.Expression(rule=pen_curtail_rule)
    def pen_vert_rule(m):
        return sum(m.s[uhe,t] for uhe in m.uhe for t in m.T)*0.001
    model.pen_vert = pyo.Expression(rule=pen_vert_rule)
    def pen_slack_rule(m):
        if not hasattr(m,"slack_index"):
            return 0.000
        else:
            return sum((m.slack_pos[k]+m.slack_neg[k])*9000 for k in m.slack_index)
    model.pen_slack = pyo.Expression(rule=pen_slack_rule)
    def obj(m):
        return m.ct + m.cdef + m.pen_cut + m.pen_vert + m.pen_slack
    model.obj = pyo.Objective(rule=obj, sense=pyo.minimize)

    return model

def build(sist, add_slack=False):
    model = pyo.ConcreteModel()
    
    # Construindo elementos basicos no modelo
    model = create_sets(model,sist)
    model = create_params(model,sist)
    model = create_var(model,sist)
    model = create_physical_constraints(model)
    model = create_operative_constraints(model)        

    if add_slack:
        model = create_slacks(model)

    # Adicionando restricoes hidraulicas
    if sist["config"]["HABILITA_RES_HIDRO"]:
        model = create_hydro_constraints(model,sist["hidr_res"],add_slack)

    model = create_objective(model,add_slack) 

    return model