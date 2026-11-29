import pyomo.environ as pyo

from .balancos import create_physical_constraints, create_operative_constraints
from .conjuntos import create_sets
from .custos import create_future_cost_constraint, create_objective
from .diagnostico import abrir_folgas
from .evaporacao import criar_evaporacao
from .parametros import create_params
from .restricoes import create_electrical_constraints, create_hydro_constraints
from .variaveis import create_var

"""Montagem do problema de despacho para um sistema já carregado."""

def build(sist, add_slack=False):
    """Monta o modelo. As folgas relaxam os limites declarados no estudo."""
    config = sist["config"]
    if config["PROD_HIDR"] not in ("CONSTANTE", "FPHA"):
        raise ValueError(f"PROD_HIDR={config['PROD_HIDR']!r} inválido. Use CONSTANTE ou FPHA.")
    model = pyo.ConcreteModel()
    create_sets(model, sist)
    create_params(model, sist)
    create_var(model, sist)
    if config.get("HABILITA_EVAPORACAO", True):
        criar_evaporacao(model, sist)
    else:
        model.qevap = pyo.Param(model.uhe, model.T, default=0.0)
    create_physical_constraints(model)
    create_operative_constraints(model, sist)

    if config["HABILITA_RES_HIDRO"]:
        create_hydro_constraints(model, sist["hidr_res"], sist["hidr_res_limites"])
    if config["HABILITA_RES_ELETR"]:
        create_electrical_constraints(model, sist["elec_res"], sist["elec_res_limites"])
    if config["HABILITA_FCF"]:
        create_future_cost_constraint(model, sist)

    create_objective(model, sist["penalidades"])
    if add_slack:
        abrir_folgas(model, sist)
    return model
