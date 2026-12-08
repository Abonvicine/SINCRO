import pyomo.environ as pyo

from .balancos import create_physical_constraints, create_operative_constraints
from .contratos import criar_contratos
from .conjuntos import create_sets
from .lpp import incluir_lpp, lpp_habilitada, vincular_series
from .custos import create_future_cost_constraint, create_objective
from .evaporacao import criar_evaporacao
from .parametros import create_params
from .restricoes import create_electrical_constraints, create_hydro_constraints, tipos_hidro_habilitados, validar_cadastros_restricoes
from .variaveis import create_var
from .sae import criar_sae, sae_habilitado

"""Montagem do problema de despacho para um sistema já carregado."""

def build(sist):
    """Monta as restrições originais. O despacho acrescenta as folgas por etapa."""
    config = sist["config"]
    if config["PROD_HIDR"] not in ("CONSTANTE", "FPHA"):
        raise ValueError(f"PROD_HIDR={config['PROD_HIDR']!r} inválido. Use CONSTANTE ou FPHA.")
    validar_cadastros_restricoes(sist)
    model = pyo.ConcreteModel()
    model.engolimento_por_cortes = config.get("ENGOLIMENTO_POR_CORTES_FPHA", False)
    if type(model.engolimento_por_cortes) is not bool:
        raise ValueError("ENGOLIMENTO_POR_CORTES_FPHA deve ser true ou false.")
    if model.engolimento_por_cortes and (config["PROD_HIDR"] != "FPHA" or not config.get("HABILITA_ENGOLIMENTO_MAXIMO")):
        raise ValueError("ENGOLIMENTO_POR_CORTES_FPHA requer PROD_HIDR=FPHA e HABILITA_ENGOLIMENTO_MAXIMO=true.")
    create_sets(model, sist)
    create_params(model, sist)
    create_var(model, sist)
    criar_contratos(model, sist.get('contratos', {}))
    if sae_habilitado(config):
        criar_sae(model, sist.get("sae", {}))
    else:
        criar_sae(model, {})
        model.sae_desligado = pyo.Expression(expr=0)
    if config.get("HABILITA_EVAPORACAO", True):
        criar_evaporacao(model, sist)
    else:
        model.qevap = pyo.Param(model.uhe, model.T, default=0.0)
    create_physical_constraints(model)
    create_operative_constraints(model, sist)

    tipos = tipos_hidro_habilitados(config)
    if tipos:
        create_hydro_constraints(model, sist["hidr_res"], sist["hidr_res_limites"], tipos,
                                 patamares=sist.get("patamares"))
    if config["HABILITA_RES_ELETR"]:
        vincular_series(model, sist.get("param_eletricos", {}))
        create_electrical_constraints(model, sist["elec_res"], sist["elec_res_limites"])
    if lpp_habilitada(config):
        incluir_lpp(model, sist.get("lpp", {}))
    if config["HABILITA_FCF"]:
        create_future_cost_constraint(model, sist)

    create_objective(model, sist["penalidades"])
    return model
