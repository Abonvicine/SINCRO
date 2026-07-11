import numpy as np
import pyomo.environ as pyo
from datetime import datetime, timedelta
import re

def create_sets(model,sist):

    # calculando discretização do estudo
    start = datetime.strptime(sist["config"]["PER_INI"],"%d/%m/%Y %H:%M")
    end = datetime.strptime(sist["config"]["PER_FIM"],"%d/%m/%Y %H:%M")

    hour_interval = int((end - start).total_seconds() / 3600)
    model.T = pyo.Set(initialize = [start + timedelta(hours=i) for i in range(hour_interval+1)])
    
    # criando conjuntos ------------------------------------

    # tamanho dos vetores
    model.len_vec = pyo.RangeSet(1,5)
    
    # lista de usinas
    model.uhe = pyo.Set(initialize = list(sist["uhe_init"].keys()))
    model.ute = pyo.Set(initialize = list(sist["ute_init"].keys()))
    model.unsi = pyo.Set(initialize = list(sist["unsi"].keys()))
    model.unsi_cut = pyo.Set(initialize = [i for i, d in sist["unsi"].items() if d["HABILITA_CORTE"]])
    
    # cortes da função de custo
    model.cuts = pyo.Set(initialize=list(sist["cortes"]["cuts"].keys()))
    
    # Intercambios
    interc = []
    for _, i in sist["interc"].items():
        for j in list(i.keys()):
            a, b = j.split(">")
            interc.append((int(a),int(b)))
    model.flux = pyo.Set(initialize = interc)

    # submercados/ree
    model.sub = pyo.Set(initialize = list(sist["sub"].keys())) 
    model.ree = pyo.Set(initialize = list(sist["ree"].keys()))
    # reais e ficticios
    model.real = pyo.Set(initialize = list(i for i,j in sist["sub"].items() if j["TIPO"] == "REAL"))
    model.fict = pyo.Set(initialize = list(i for i,j in sist["sub"].items() if j["TIPO"] == "FICT")) 
    model.sub_mne = pyo.Set(initialize = list(j["NOME"] for _, j in sist["sub"].items()))

    # usinas com desvio e bombeamento
    conj_uhe_desv = [i for i,j in sist["uhe"].items() if (j["DESVIO"] != 0 and i in list(sist["uhe_init"].keys()))]
    conj_uhe_bomb = [i for i,j in sist["bomb"].items()]
    model.conj_uhe_desv = pyo.Set(initialize = conj_uhe_desv)
    model.conj_uhe_bomb = pyo.Set(initialize = conj_uhe_bomb)

    # usinas com tempo de viagem da água
    uhe_tviag = []
    for i,j in sist["uhe"].items():
        if i in list(sist["uhe_init"].keys()):
            uhe_tviag.append((int(i),int(j["JUSANTE"]))) 
    model.uhe_tviag = pyo.Set(initialize = uhe_tviag)

    #intervalo de tempo de viagem
    tx = start - timedelta(hours=max(sist["tviag"].values()))
    dur_tviag_interval = int((start - tx).total_seconds() / 3600)
    model.T_ant = pyo.Set(initialize = [tx + timedelta(hours=i) for i in range(dur_tviag_interval+1)])

    #intervalo de tempo completo (Anterior + estudo)
    tx = start - timedelta(hours=max(sist["tviag"].values()))
    dur_tviag_interval = int((end - tx).total_seconds() / 3600)
    model.T_ext = pyo.Set(initialize = [tx + timedelta(hours=i) for i in range(dur_tviag_interval+1)])

    return model

def create_params(model, sist):

    # Afluencias incrementais e defluencias anteriores ao inicio do estudo
    afl ={(i["COD"],i["PER"].to_pydatetime()):i["VAZ_INCR"] for i in sist["vazoes"]
          if i["COD"] in list(sist["uhe_init"].keys())}
    qd_ant ={(i["COD"],i["PER"].to_pydatetime()):i["VAZ_DFL"] for i in sist["defluencias"]
          if i["COD"] in list(sist["uhe_init"].keys())}
     
    # Demanda dos Submercados
    sub_mne = {j["NOME"]:i for i, j in sist["sub"].items()}

    demanda = {}
    for date, i in sist["demanda"].items():
        for s in i.keys():
            demanda[(sub_mne[s], date.to_pydatetime())] = i[s]
    
    # Oferta Renovável   
    gen_ren_max = {}
    for s, data in sist["renovaveis"].items():
        for i in data:
            for k, r in sist['unsi'].items():
                gen_ren_max[(sub_mne[s],k,i["PER"].to_pydatetime())] = i[r['NOME']]

    # conjunto de usinas por submercado
    uhe_sub = {sub: [i for i, data in sist["uhe"].items() if (data["SUB"] == sub) and i in (list(sist["uhe_init"].keys()))] for sub in model.sub}
    ute_sub = {sub: [i for i, data in sist["ute"].items() if (data["SUB"] == sub) and i in (list(sist["ute_init"].keys()))] for sub in model.sub}
    # conjunto de máquina por submercado
    
    maq_sub = {s: [] for s in model.sub}
    for cod, data in sist["uhe"].items():
        if cod not in list(sist["uhe_init"].keys()):
            continue
        for i in range(1,6):
            sub = data[f"SUB_MAQ{i}"]
            # ignora grupos inexistentes
            if data[f"SUB_MAQ{i}"] > 0:
                maq_sub[sub].append((cod,i))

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
    v_util = {cod:(data["VUTIL"]/100)*(sist["uhe"][cod]["VOLMAX"]-sist["uhe"][cod]["VOLMIN"]) for cod, data in sist["uhe_init"].items()}
    v_meta = {cod:(data["VMETA"]/100)*(sist["uhe"][cod]["VOLMAX"]-sist["uhe"][cod]["VOLMIN"]) for cod, data in sist["uhe_init"].items()}
    sub_names = {j["NOME"]:i for i, j in sist["sub"].items()}
    # conjuntos de desvios, jusantes e montantes
    uhe_desv = {cod:[] for cod in list(sist["uhe"].keys()) if cod in list(sist["uhe_init"].keys())}
    uhe_mont = {cod:[] for cod in list(sist["uhe"].keys()) if cod in list(sist["uhe_init"].keys())}
    uhe_just = {cod:[] for cod in list(sist["uhe"].keys()) if cod in list(sist["uhe_init"].keys())}

    for cod, data in sist["uhe"].items():
        if data["DESVIO"] in list(sist["uhe_init"].keys()) and cod in list(sist["uhe_init"].keys()):
            if data["DESVIO"] != 0: 
                uhe_desv[data["DESVIO"]].append(cod)
        if data["JUSANTE"] in list(sist["uhe_init"].keys()) and cod in list(sist["uhe_init"].keys()):
            if data["JUSANTE"] != 0:
                uhe_mont[data["JUSANTE"]].append(cod)   
        if cod in list(sist["uhe_init"].keys()) and cod in list(sist["uhe_init"].keys()):
            if data["JUSANTE"] != 0:
                uhe_just[cod].append(data["JUSANTE"])
       
    #usinas de bombeamento
    uhe_bomb = {cod:[] for cod in list(sist["uhe"].keys()) if cod in list(sist["uhe_init"].keys())}
    for cod, data in sist["bomb"].items():
        uhe_bomb[data["JUSANTE"]].append(cod)  

    bomb_demand = {cod:data["CONS"] for cod, data in sist["bomb"].items()}
    bomb_sub = {cod:data["SUB"] for cod, data in sist["bomb"].items()} 
    
    # tempos de viagem da água

    tviag = {i:0 for i in model.uhe_tviag}
    for i, j in sist["tviag"].items():
        a, b = i.split(">")
        tviag[(int(a),int(b))] = int(j)

    #parametros das UTE
    cvu = {cod:data["CVU"] for cod, data in sist["ute"].items() if cod in list(sist["ute_init"].keys())}
    disp = {cod:(data["POT"]*data["FCMAX"]/100) for cod, data in sist["ute"].items() if cod in list(sist["ute_init"].keys())}
    inflex = {cod:data["GTMIN"] for cod, data in sist["ute_init"].items() if cod in list(sist["ute_init"].keys())} 

    model.afl = pyo.Param(model.uhe,model.T, initialize = afl, domain=pyo.NonNegativeReals,default=0.0)
    model.qd_ant = pyo.Param(model.uhe,model.T_ant, initialize = qd_ant, domain=pyo.NonNegativeReals,default=0.0)
    model.s_cod = pyo.Param(model.sub_mne, initialize = sub_names, domain=pyo.NonNegativeReals)
    model.demanda = pyo.Param(model.real,model.T, initialize = demanda ,domain=pyo.NonNegativeReals,default=0.0)
    model.gen_ren_max = pyo.Param(model.real,model.unsi, model.T, initialize = gen_ren_max ,domain=pyo.NonNegativeReals,default=0.0)
    model.volmax = pyo.Param(model.uhe,initialize = volmax ,domain=pyo.NonNegativeReals)
    model.volmin = pyo.Param(model.uhe,initialize = volmin ,domain=pyo.NonNegativeReals)
    model.uhe_sub = pyo.Param(model.sub,initialize = uhe_sub ,domain=pyo.Any, default=[])
    model.maq_sub = pyo.Param(model.sub,initialize = maq_sub, domain=pyo.Any, default=[])
    model.ute_sub = pyo.Param(model.sub,initialize = ute_sub ,domain=pyo.Any, default=[])
    model.maq = pyo.Param(model.uhe,model.len_vec,initialize = maq ,domain=pyo.Integers)
    model.qef = pyo.Param(model.uhe,model.len_vec,initialize = qef ,domain=pyo.NonNegativeReals)
    model.hef = pyo.Param(model.uhe,model.len_vec,initialize = hef, domain=pyo.NonNegativeReals)    
    model.potef = pyo.Param(model.uhe,model.len_vec,initialize = potef ,domain=pyo.NonNegativeReals)
    model.pcv = pyo.Param(model.uhe,initialize = pcv ,domain=pyo.Any)    
    model.jusmed = pyo.Param(model.uhe,initialize = jusmed ,domain=pyo.Reals)
    model.prod = pyo.Param(model.uhe,initialize = prod, domain = pyo.NonNegativeReals)
    model.v_util = pyo.Param(model.uhe,initialize = v_util, domain = pyo.NonNegativeReals)
    model.v_meta = pyo.Param(model.uhe,initialize = v_meta, domain = pyo.NonNegativeReals)
    model.uhe_mont = pyo.Param(model.uhe, initialize = uhe_mont, domain=pyo.Any, default=[])
    model.uhe_just = pyo.Param(model.uhe, initialize = uhe_just, domain=pyo.Any, default=[])
    model.uhe_desv = pyo.Param(model.uhe, initialize = uhe_desv, domain=pyo.Any, default=[])
    model.uhe_bomb = pyo.Param(model.uhe, initialize = uhe_bomb, domain=pyo.Any, default=[])
    model.cvu = pyo.Param(model.ute,initialize = cvu ,domain=pyo.NonNegativeReals)
    model.disp_term = pyo.Param(model.ute, initialize = disp ,domain=pyo.NonNegativeReals)
    model.inflex_term = pyo.Param(model.ute, initialize = inflex ,domain=pyo.NonNegativeReals)
    model.bomb_demand = pyo.Param(model.conj_uhe_bomb, initialize = bomb_demand ,domain=pyo.NonNegativeReals, default = 0)
    model.bomb_sub = pyo.Param(model.conj_uhe_bomb, initialize = bomb_sub ,domain=pyo.NonNegativeReals)
    model.tviag = pyo.Param(model.uhe_tviag, initialize=tviag, default=0, domain=pyo.Integers)
    return model

def create_var(model,sist):

    model.v = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals, bounds = (0,99999))
    model.q_maq = pyo.Var(model.uhe,model.len_vec, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.s = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.dv = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals,bounds = (0,0))
    model.b = pyo.Var(model.uhe, model.T, domain = pyo.NonNegativeReals,bounds = (0,0))
    model.gt = pyo.Var(model.ute, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.itc = pyo.Var(model.flux, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.df = pyo.Var(model.real,model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.curtail = pyo.Var(model.sub, model.unsi_cut, model.T, domain = pyo.NonNegativeReals,bounds = (0,99999))
    model.ren = pyo.Var(model.sub, model.unsi, model.T, domain = pyo.NonNegativeReals,bounds = (0,0))
    model.fcf = pyo.Var(domain=pyo.NonNegativeReals)

    # aplicando limites de geração para usinas renovaveis
    
    for s in model.real:
        for r in model.unsi:
            for t in model.T:
                if sist["config"]["HABILITA_UNSI"]:
                    if r in model.unsi_cut:
                        model.ren[s,r,t].setub(model.gen_ren_max[s,r,t])
                        model.ren[s,r,t].setlb(0.0)
                    else:
                        model.ren[s,r,t].setub(model.gen_ren_max[s,r,t])
                        model.ren[s,r,t].setlb(model.gen_ren_max[s,r,t])
                else:
                    model.ren[s,r,t].setub(0.0)
                    model.ren[s,r,t].setlb(0.0) 

    # aplicando limites para usinas de desvio
    for i in model.conj_uhe_desv:
        for t in model.T:
            model.dv[i,t].setub(99999)

    # aplicando limites para usinas de bombeamento
    for i in model.conj_uhe_bomb:
        for t in model.T:
            model.b[i,t].setub(sist["bomb"][i]["QMAX"])
            model.b[i,t].setlb(sist["bomb"][i]["QMIN"])
    
    def u_rule(m,uhe,t):
        return sum(m.q_maq[uhe,i,t] * m.maq[uhe,i] for i in m.len_vec)
    model.u = pyo.Expression(model.uhe,model.T, rule = u_rule)
    
    def dfl_rule(m,uhe,t):
        if t < m.T.first():
            return m.qd_ant[uhe,t]
        else:
            return m.u[uhe,t] + m.s[uhe,t]
    model.qd = pyo.Expression(model.uhe,model.T_ext,rule = dfl_rule)

    if sist["config"]["PROD_HIDR"] == "LINEARIZADA":
        
        def hmont_rule(m,i,t):
            return sum(m.pcv[i][x]*(m.v[i,t]**x) for x in range(0,5))
        model.hmont = pyo.Expression(model.uhe,model.T,rule = hmont_rule)

        def gh_rule(m,i,t):
            return m.prod[i]*(m.hmont[i,t] - m.jusmed[i])*m.u[i,t]
        model.gh = pyo.Expression(model.uhe, model.T, rule = gh_rule)
    else:
        def prod_const_rule(m,uhe):
            vi = m.v_util[uhe] + m.volmin[uhe]
            return max(m.prod[uhe]*(sum(m.pcv[uhe][x]*(vi**x) for x in range(0,5)) - m.jusmed[uhe]),0)
        model.prod_const = pyo.Expression(model.uhe,rule = prod_const_rule)

        def gh_maq_rule(m,uhe,i,t):
            return m.prod_const[uhe] * m.q_maq[uhe,i,t] * m.maq[uhe,i]
        model.gh_maq = pyo.Expression(model.uhe,model.len_vec, model.T, rule = gh_maq_rule)

        def gh_rule(m,uhe,t):
            return sum(m.gh_maq[uhe,i,t] for i in m.len_vec)
        model.gh = pyo.Expression(model.uhe, model.T, rule = gh_rule)

    return model       

def create_physical_constraints(model):

    def qmont_rule(m,uhe,t):
        qmont = 0.00
        qmont += sum(m.qd[uhe_mont,t - timedelta(hours = m.tviag[(uhe_mont,uhe)])] for uhe_mont in m.uhe_mont[uhe])
        return qmont
    model.qmont = pyo.Expression(model.uhe,model.T, rule = qmont_rule)

    def qadic_rule(m,uhe,t):
        qadic = 0.00
        qadic += sum(m.dv[uhe_desv,t] for uhe_desv in m.uhe_desv[uhe])
        qadic += sum(m.dv[uhe_bomb,t] for uhe_bomb in m.uhe_bomb[uhe])
        return qadic
    model.qadic = pyo.Expression(model.uhe,model.T, rule = qadic_rule)

    def hydro_bal_rule(m,i,t):
        delta_vol = 0.0036*(m.afl[i,t] - m.qd[i,t] - m.dv[i,t] - m.b[i,t] + m.qmont[i,t] + m.qadic[i,t])
        if t == m.T.first():
            return m.v[i,t] == (m.v_util[i]+m.volmin[i]) + delta_vol
        else:
            return m.v[i,t] == m.v[i,t-timedelta(hours=1)] + delta_vol
    model.hydro_bal = pyo.Constraint(model.uhe, model.T, rule=hydro_bal_rule)
    
    def interc_net_rule(m,s,t):
        exportation = sum(m.itc[(x,y),t] for x, y in m.flux if x == s)
        importation = sum(m.itc[(x,y),t] for x, y in m.flux if y == s)
        return importation - exportation
    model.itc_net = pyo.Expression(model.sub,model.T,rule = interc_net_rule)

    def gh_sub_rule(m,s,t):
        return sum(m.gh_maq[uhe,i,t] for uhe, i  in m.maq_sub[s])
    model.gh_sub = pyo.Expression(model.sub,model.T,rule = gh_sub_rule)

    def gt_sub_rule(m,s,t):
        return sum(m.gt[i,t] for i in m.ute_sub[s])
    model.gt_sub = pyo.Expression(model.sub,model.T,rule = gt_sub_rule)
    
    def ren_sub_rule(m,s,t):
        return sum(m.ren[s,r,t] for r in m.unsi)
    model.ren_tot = pyo.Expression(model.real,model.T,rule = ren_sub_rule)

    def ren_max_tot_rule(m,s,t):
        return sum(m.gen_ren_max[s,r,t] for r in m.unsi)
    model.ren_max_tot = pyo.Expression(model.real,model.T,rule = ren_max_tot_rule)

    def demand_bomb_rule(m,s,t):
        return sum(m.b[i,t]*m.bomb_demand[i] for i in m.conj_uhe_bomb if m.bomb_sub[i] == s)
    model.demand_bomb_tot = pyo.Expression(model.sub,model.T,rule = demand_bomb_rule)

    def power_bal_rule(m,s,t):
            if s in m.real:
                lhs = m.gh_sub[s,t] + m.gt_sub[s,t] + m.itc_net[s,t] + m.ren_tot[s,t] + m.df[s,t] - m.demand_bomb_tot[s,t]
                rhs = m.demanda[s,t] 
                return  lhs == rhs
            else:
                lhs = m.gh_sub[s,t] + m.gt_sub[s,t] + m.itc_net[s,t] 
                rhs = 0
                return  lhs == rhs               
    model.power_bal = pyo.Constraint(model.sub,model.T, rule = power_bal_rule)

    return model

def create_operative_constraints(model,sist):
    
    def vol_limits_rule(m, uhe, t):
        return pyo.inequality(m.volmin[uhe], m.v[uhe, t],m.volmax[uhe])
    model.vol_limits = pyo.Constraint(model.uhe, model.T, rule=vol_limits_rule)

    #Restrição de meta de volume
    if sist["config"]["HABILITA_META_VARM"]:
        def hydro_target_rule(m,uhe):
            return m.v[uhe,m.T.last()] >= m.v_meta[uhe] + m.volmin[uhe]
        model.hydro_target = pyo.Constraint(model.uhe, rule=hydro_target_rule)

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
            "QDES": "dv",
            "QBOM": "b",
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

def create_electrical_constraints(model, constraints, add_slack=False):
    pattern = re.compile(r'([A-Z_]+)\((\d+)(?:,(\d+))?\)')

    def parse_expr(expr_str, model, t):

        VAR_MAP = {
            "GERH": "gh",     # geração hidráulica
            "GERT": "gt",     # geração térmica
            "INT":  "itc",    # intercâmbio entre subsistemas
        }

        def repl(match):
            var = match.group(1)
            idx1 = int(match.group(2))
            idx2 = match.group(3)

            if var not in VAR_MAP:
                raise ValueError(f"Variável desconhecida: {var}")

            pyomo_name = VAR_MAP[var]

            # variáveis com 1 índice (ex: GERH(i))
            if idx2 is None:
                return f"model.{pyomo_name}[{idx1},t]"

            # variáveis com 2 índices (ex: INT(i,j))
            idx2 = int(idx2)
            return f"model.{pyomo_name}[({idx1},{idx2}),t]"

        expr = pattern.sub(repl, expr_str)
        return eval(expr)

    model.re = pyo.ConstraintList()

    for cod, r in constraints.items():

        cname = f"RE_{cod}"
        model.add_component(cname, pyo.ConstraintList())
        re_ele = getattr(model, cname)

        expr_str = r["EXPR"]

        for lim in r["LIM"]:
            for t in model.T:
                try:
                    if lim["DATA_I"] <= t <= lim["DATA_F"]:

                        expr = parse_expr(expr_str, model, t)

                        if add_slack:
                            key = (cod, t, lim["DATA_I"], lim["DATA_F"])
                            model.slack_index.add(key)

                            re_ele.add(
                                (
                                    lim["LINF"],
                                    expr + model.slack_pos[key] - model.slack_neg[key],
                                    lim["LSUP"],
                                )
                            )
                        else:
                            re_ele.add(
                                (
                                    lim["LINF"],
                                    expr,
                                    lim["LSUP"],
                                )
                            )

                except TypeError as e:
                    print("Erro na restrição:", cod)
                    print("DATA_I:", lim["DATA_I"], type(lim["DATA_I"]))
                    print("DATA_F:", lim["DATA_F"], type(lim["DATA_F"]))
                    print("t:", t, type(t))
                    raise e

    return model

def create_slacks(model):
    model.slack_index = pyo.Set(dimen=4)
    model.slack_pos = pyo.Var(model.slack_index, within=pyo.NonNegativeReals)
    model.slack_neg = pyo.Var(model.slack_index, within=pyo.NonNegativeReals)
    return model

def create_future_cost_constraint(model,sist):
    
    cortes = sist["cortes"]["cuts"]
    uhe_cut = sist["cortes"]["uhe"]

    model.future_cost = pyo.ConstraintList()

    for corte in cortes.values():

        expr = corte["rhs"] * 1000

        expr += sum(
            coef * 1000 * (model.v[uhe, model.T.last()] - model.volmin[uhe])
            for coef, uhe in zip(corte["coef"], uhe_cut)
        )

        model.future_cost.add(model.fcf >= expr)

    return model    

def create_objective(model,add_slack):
    
    def thermal_cost_rule(m):
        return sum((m.gt[ter,t])*m.cvu[ter] for ter in m.ute for t in m.T)
    model.ct = pyo.Expression(rule=thermal_cost_rule)

    def deficit_cost_rule(m):
        return sum(m.df[s,t]*9000 for s in m.real for t in m.T )
    model.cdef = pyo.Expression(rule=deficit_cost_rule)

    def pen_vert_rule(m):
        return sum(m.s[uhe,t] for uhe in m.uhe for t in m.T)*(0.000072)
    model.pen_vert = pyo.Expression(rule=pen_vert_rule)
    
    def pen_slack_rule(m):
        if not hasattr(m,"slack_index"):
            return 0.000
        else:
            return sum((m.slack_pos[k]+m.slack_neg[k])*9000 for k in m.slack_index)
    model.pen_slack = pyo.Expression(rule=pen_slack_rule)
    
    def obj(m):
        return (m.ct + m.cdef + m.fcf + m.pen_vert + m.pen_slack)/1000
    model.obj = pyo.Objective(rule=obj, sense=pyo.minimize)

    return model

def build(sist, add_slack=False):
    model = pyo.ConcreteModel()
    
    # Construindo elementos basicos no modelo
    model = create_sets(model,sist)
    model = create_params(model,sist)
    model = create_var(model,sist)
    model = create_physical_constraints(model)
    model = create_operative_constraints(model,sist)        

    if add_slack:
        model = create_slacks(model)

    # Adicionando restricoes hidraulicas
    if sist["config"]["HABILITA_RES_HIDRO"]:
        model = create_hydro_constraints(model,sist["hidr_res"],add_slack)
    
    # Adicionando restricoes eletricas
    if sist["config"]["HABILITA_RES_ELETR"]:
        model = create_electrical_constraints(model,sist["elec_res"],add_slack)

    # Adicionando acoplamento via FCF:
    if sist["config"]["HABILITA_FCF"]:
        model = create_future_cost_constraint(model,sist)

    model = create_objective(model,add_slack) 

    return model