from functools import partial
from datetime import datetime, timedelta
from math import isfinite


from pyomo.contrib.appsi.solvers import Highs
from pyomo.environ import Constraint, SolverFactory, Suffix, value

from core import model
from core.folgas_adaptativas import FolgasAdaptativas, estrategia_folgas
from core.engolimento import atualizar_limites_locais, recalcular_limites
from core.diagnostico import FISICAS, abrir_folgas, aplicar_relaxacoes, verificar_viabilidade, faltas_em_cabeceiras
from sincro import DECK_PADRAO
from sincro.checkout import avaliar, declaracoes
from sincro.dados import read_data
from sincro.execucao.energia import manter_processamento
from sincro.terminal import campo, mensagem
from sincro.execucao.logs_execucao import abrir_logs, configurar_log_solver, registrar, registrar_ajuste

from pyomo.common.tee import capture_output
from pyomo.common.log import LogStream

class HighsDespacho(Highs):
    
    def update(self, timer=None):

        with capture_output(
            output=LogStream(
                level=self.config.log_level,
                logger=self.config.solver_output_logger
            ),
            capture_fd=True
        ):
            return self._update_modelo(timer=timer)
        
    def _update_modelo(self, timer=None):
        from highspy import HighsBasisStatus as Estado

        self._base_anterior = None
        base = self._solver_model.getBasis() if self.config.warmstart else None
        if base is None or not base.valid:
            return super().update(timer=timer)

        linhas = self._pyomo_con_to_solver_con_map.copy()
        colunas = self._pyomo_var_to_solver_var_map.copy()
        estados_col = base.col_status
        estados_lin = base.row_status
        # Cada folga básica retirada no PL final é uma coluna de uma única linha.
        # A variável lógica dessa linha pode ocupar a mesma posição na base.
        substitutas = {}
        for var, i in colunas.items():
            if estados_col[i] == Estado.kBasic:
                refs = self._referenced_variables[var][0]
                if len(refs) == 1:
                    substitutas[var] = next(iter(refs))
        super().update(timer=timer)
        novas_linhas = self._pyomo_con_to_solver_con_map
        novas_colunas = self._pyomo_var_to_solver_var_map
        if linhas.keys() - novas_linhas.keys():
            return
        linhas_basicas = set()
        for var in colunas.keys() - novas_colunas.keys():
            if estados_col[colunas[var]] == Estado.kBasic:
                if var not in substitutas:
                    return
                linhas_basicas.add(substitutas[var])

        status = [Estado.kBasic] * len(novas_linhas)
        for linha, i in novas_linhas.items():
            if linha in linhas and linha not in linhas_basicas:
                status[i] = estados_lin[linhas[linha]]
        base.row_status = status
        status = [Estado.kNonbasic] * len(novas_colunas)
        for var, i in novas_colunas.items():
            if var in colunas:
                status[i] = estados_col[colunas[var]]
        base.col_status = status
        self._base_anterior = base

    def _warm_start(self):
        from highspy import HighsStatus

        super()._warm_start()
        if not self._solver_model.getSolution().value_valid:
            raise RuntimeError("O HiGHS não carregou o último ótimo como partida do PL.")
        self.base_recuperada = False
        base = getattr(self, "_base_anterior", None)
        if base is not None:
            self.base_recuperada = self._solver_model.setBasis(base) == HighsStatus.kOk
            self._base_anterior = None


def _reduzir_horizonte(sistema):
    """Recorta as séries horárias ao período do despacho e à janela de defluências."""
    config = sistema["config"]
    formato = "%d/%m/%Y %H:%M"
    inicio = datetime.strptime(config["PER_INI"], formato)
    fim = datetime.strptime(config["PER_FIM"], formato)
    if fim < inicio:
        raise ValueError("PER_FIM deve ser igual ou posterior a PER_INI")
    if config.get("MODO_VALIDACAO"):
        # A hora inicial já conta como a primeira das 12 horas de validação.
        fim = min(fim, inicio + timedelta(hours=11))
        campo("Período de validação", f"{inicio:{formato}} a {fim:{formato}}")
    historico = inicio - timedelta(hours=max(sistema["tviag"].values(), default=0))
    return {
        **sistema,
        "config": {**config, "PER_FIM": fim.strftime(formato)},
        "demanda": {t: v for t, v in sistema["demanda"].items() if inicio <= t <= fim},
        "vazoes": [r for r in sistema["vazoes"] if inicio <= r["PER"] <= fim],
        "defluencias": [r for r in sistema["defluencias"] if historico <= r["PER"] <= inicio],
        "renovaveis": {
            sub: [r for r in registros if inicio <= r["PER"] <= fim]
            for sub, registros in sistema["renovaveis"].items()
        },
    }

def executar_estudo(pasta, config, saidas):
    with manter_processamento(), abrir_logs(saidas, config) as logs:
        mensagem("ETAPA", "Lendo cadastros e séries de entrada.")
        sistema = read_data.carregar_sistema(pasta, config, saidas=saidas)
        _resolver(sistema, saidas, *logs)


def executar_despacho(sistema, saidas=None):
    """Executa um sistema já carregado, com logs próprios desta chamada."""
    if saidas is None:
        saidas = sistema.get("saidas", DECK_PADRAO / "saidas")
    with manter_processamento(), abrir_logs(saidas, sistema["config"]) as logs:
        _resolver(sistema, saidas, *logs)


def _opcoes(solver):
    return solver.highs_options if isinstance(solver, Highs) else solver.options


def _solucionar(solver, m, metodo, log):
    return _resolver_pl(solver, m, metodo, log)


def _resolver_pl(solver, m, metodo, log):
    reiniciar = getattr(m, "tem_solucao_otima", False)
   
    _opcoes(solver)["solver"] = "hipdlp" if metodo == "gpu_nvidia" else metodo
    m.metodo_ultimo_pl = metodo
    
    if reiniciar:
        print(f"Partida do PL: último ótimo, método {metodo}.", file=log, flush=True)
    
    if isinstance(solver, Highs):
        
        # A interface nativa evita materializar uma segunda solução de mais de
        # um milhão de entradas em dicionários de nomes de variáveis e linhas.
        
        solver.config.load_solution = False
        solver.config.warmstart = reiniciar
        resultado = solver.solve(m)
        status = resultado.termination_condition.name
        if reiniciar:
            partida = "base recuperada" if getattr(solver, "base_recuperada", False) else "solução primal"
            print(f"Partida enviada ao HiGHS: {partida}.", file=log, flush=True)
        
        if status != "optimal" and solver._solver_model is not None:
            from highspy import HighsModelStatus
            nativo = solver._solver_model
            motivo = nativo.getModelStatus()
            
            print(f"HiGHS ({metodo}): {nativo.modelStatusToString(motivo)} ({motivo.name}).",
                  file=log, flush=True)
           
            if motivo == HighsModelStatus.kUnknown and metodo in ("hipo", "ipm", "ipx", "choose"):
                
                mensagem("AVISO", "HiGHS terminou sem diagnóstico conclusivo. Reavaliando o mesmo PL com simplex.")
                print("Nova tentativa do mesmo PL com simplex.", file=log, flush=True)

                _opcoes(solver)["solver"] = "simplex"
                m.metodo_ultimo_pl = "simplex"
                
                resultado = solver.solve(m)

                status = resultado.termination_condition.name
                motivo = nativo.getModelStatus()
                
                print(f"HiGHS (simplex): {nativo.modelStatusToString(motivo)} ({motivo.name}).", file=log, flush=True)
        
        if status == "optimal":
            solver.load_vars()
            m.tem_solucao_otima = True
            if hasattr(m, "dual"):
                familias = ["power_bal", "hydro_target", "hydro_bal", "limite_volume_fcf"]
                if getattr(m, "ultimo_pl", False):
                    familias.append("limites_fpha")
                linhas = [r for nome in familias for r in getattr(m, nome, {}).values() if r.active]
                m.dual.update(solver.get_duals(linhas))
            if hasattr(m, "rc"):
                m.rc.update(solver.get_reduced_costs())
        return status
    opcoes_partida = {}
    if reiniciar:
        if not solver.warm_start_capable():
            raise RuntimeError("O solver selecionado não aceita a partida pelo último ótimo.")
        opcoes_partida["warmstart"] = True
    resultado = solver.solve(m, tee=getattr(getattr(solver, "config", None), "tee", False),
                             load_solutions=False, **opcoes_partida)
    status = str(resultado.solver.termination_condition)
    if status == "optimal":
        m.solutions.load_from(resultado)
        m.tem_solucao_otima = True
    return status


def _atualizar_engolimento(m, novos):
    if hasattr(m, "limite_eng_local"):
        atualizar_limites_locais(m, novos)
    usa_curvas = hasattr(m, "curvas_jus")
    for chave, limite in novos.items():
        if hasattr(m, "limite_eng_local") and chave in m.limite_eng_local:
            continue
        if usa_curvas:
            limite = (m.qmax_maq[chave].value + limite) / 2
        m.qmax_maq[chave] = limite

def _configurar_crossover(config):

    direto = (
        config.get("SEQUENCIA_EXECUCAO", "SEQUENCIAL")
        == "DIRETO"
    )

    manter_folgas = config.get(
        "HABILITA_FOLGAS_ULTIMO_PL", False
    )

    numero_pls = 1 if direto else 3

    if not manter_folgas:
        numero_pls += 1

    crossover = config.get("HABILITA_CROSSOVER", True)

    # Compatibilidade com decks antigos.
    if type(crossover) is bool:
        return [crossover] * numero_pls

    if (
        not isinstance(crossover, list)
        or len(crossover) != numero_pls
        or any(type(v) is not bool for v in crossover)
    ):
        raise ValueError(
            "HABILITA_CROSSOVER deve ser um booleano "
            f"ou uma lista de {numero_pls} booleanos."
        )

    return crossover.copy()

def _criar_solver(config, highs):
    
    # Todas as variáveis pertencem ao modelo. Preservar as colunas na troca
    # das linhas de engolimento evita reindexar a matriz a cada linha removida.
    
    if config["SOLVER"] in ("appsi_highs", "highs"):
        solver = HighsDespacho(only_child_vars=True)
    else:
        solver = SolverFactory(config["SOLVER"])
    
    opcoes = _opcoes(solver)
    
    if "GAP_CONVERGENCIA" in config:
        gap = config["GAP_CONVERGENCIA"]
        tol_primal = config["TOL_VIABILIDADE_PRIMAL"]
        tol_dual = config["TOL_VIABILIDADE_DUAL"]

        opcoes["ipm_optimality_tolerance"] = gap
        opcoes["optimality_tolerance"] = gap

        opcoes["primal_feasibility_tolerance"] = tol_primal
        opcoes["dual_feasibility_tolerance"] = tol_dual

        opcoes["primal_residual_tolerance"] = tol_primal
        opcoes["dual_residual_tolerance"] = tol_dual

        if config.get("METODO_LP") == "gpu_nvidia":
            # O HiGHS também verifica os resíduos primais e duais a 1e-7.
            opcoes["pdlp_optimality_tolerance"] = min(gap, 1e-7)
         
    opcoes["threads"] = config["NUMERO_THREADS"]
    opcoes["presolve"] = "choose"
    opcoes["parallel"] = "choose"
    opcoes["run_crossover"] = ("on" if _configurar_crossover(config)[0] else "off")
    
    if hasattr(solver, "update_config"):
        solver.update_config.treat_fixed_vars_as_params = False
    configurar_log_solver(solver, highs)

    return solver

def _verificar_gpu_nvidia(threads, log):

    import highspy

    # O mesmo nome de solver também é aceito em builds para CPU. O PL mínimo
    # força a inicialização do backend que o próprio highspy usará no despacho.
    teste = highspy.Highs()
    registros = []
    teste.cbLogging.subscribe(lambda evento: registros.append(evento.message))
    teste.setOptionValue("log_to_console", False)
    teste.setOptionValue("threads", threads)
    teste.setOptionValue("presolve", "off")
    if teste.setOptionValue("solver", "hipdlp") != highspy.HighsStatus.kOk:
        raise RuntimeError("O highspy instalado não oferece o método hipdlp.")
    x = teste.addVariable(obj=1)
    teste.addConstr(x >= 1)
    resultado = teste.run()
    saida = "".join(registros)
    print(saida, file=log, flush=True)
    if "on a cpu" in saida.lower():
        raise RuntimeError(f"O highspy {teste.version()} carregado de {highspy.__file__} usa CPU. "
                           "O modo gpu_nvidia requer esse pacote Python compilado com CUDA (-DCUPDLP_GPU=ON).")
    if (resultado == highspy.HighsStatus.kError or teste.getModelStatus() != highspy.HighsModelStatus.kOptimal
            or "cuda device:" not in saida.lower()):
        raise RuntimeError("HiPDLP não confirmou execução em GPU NVIDIA. Verifique o driver e use "
                           "highspy compilado com CUDA (-DCUPDLP_GPU=ON). Consulte highs.log.")

def _parametros_execucao(config):
    estrategia_folgas(config)

    if config.get("SEQUENCIA_EXECUCAO", "SEQUENCIAL") not in ("SEQUENCIAL", "DIRETO"):
        raise ValueError("SEQUENCIA_EXECUCAO deve ser SEQUENCIAL ou DIRETO")
    
    if type(config.get("HABILITA_FOLGAS_ULTIMO_PL", False)) is not bool:
        raise ValueError("HABILITA_FOLGAS_ULTIMO_PL deve ser true ou false")

    _configurar_crossover(config)

    metodo = config.get("METODO_LP", "hipo")

    if metodo not in ("choose", "ipm","ipx", "simplex", "hipo", "gpu_nvidia"):
        raise ValueError("METODO_LP deve ser choose, ipm, ipx, hipo, simplex ou gpu_nvidia")
    
    if metodo == "gpu_nvidia" and config["SOLVER"] not in ("appsi_highs", "highs"):
        raise ValueError("METODO_LP=gpu_nvidia requer SOLVER=appsi_highs ou highs")
    
    if "GAP_CONVERGENCIA" in config:

        gap = config["GAP_CONVERGENCIA"]

        if type(gap) not in (int, float) or not isfinite(gap) or gap < 1e-10:
            raise ValueError("GAP_CONVERGENCIA deve ser um número finito maior ou igual a 1e-10")
        
    return metodo

def _etapa_componente(componente):
    nome = componente.local_name
    origem = getattr(componente, "origem", None)

    if origem == "elec_res" or nome in ("minimo_termico", "rampas_contratos"):
        return 2
    
    if origem == "hidr_res" or nome in ("hydro_target", "minimo_bomba", "future_cost"):
        return 3
    
    if nome in FISICAS:
        return 1
    
    raise ValueError(f"Restrição sem etapa de entrada: {nome}")

def _gerar_relatorios(m, config, saidas):

    if config["SALVAR_MODELO_TXT"]:
        with (saidas / "model.txt").open("w") as arquivo:
            m.pprint(ostream=arquivo)

    read_data.report(m, config, outpath=saidas)

    return dict(unidade="R$", termica=value(m.ct), contratos=value(getattr(m, 'custo_contratos', 0)), deficit=value(m.cdef), vertimento=value(m.pen_vert),
                turbinamento=value(m.pen_turb), vertimento_turbina=value(m.pen_vert_turbina), desvio=value(m.pen_desvio),
                movimentacao_sae=value(m.pen_sae), intercambio=value(m.pen_interc), corte_renovavel=value(m.pen_corte),
                folgas_operativas=value(m.pen_slack), folgas_fisicas=value(m.pen_fisica),
                custo_futuro=value(m.fcf), total=value(m.obj) * 1000)

def _resolver(sistema, saidas, highs, inviabilidades, *, apenas_checkout=False):

    def formatar_numero(valor, casas=2):
        return f"{valor:,.{casas}f}".translate(
            str.maketrans(",.", ".,")
        )

    sistema = _reduzir_horizonte(sistema)

    config = sistema["config"]
    metodo = _parametros_execucao(config)
    direto = config.get("SEQUENCIA_EXECUCAO", "SEQUENCIAL") == "DIRETO"

    if metodo == "gpu_nvidia":
        _verificar_gpu_nvidia(config["NUMERO_THREADS"], highs)

    print(f"Solver: {config['SOLVER']} | Horizonte: {config['PER_INI']} a {config['PER_FIM']}", file=highs)
    mensagem("ETAPA", "Montando o problema de despacho.")
    
    m = model.build(sistema)
    fixas = len(getattr(m, "volume_fixo", {}))
    if fixas:
        resumo = f"Volume fixo em {fixas} UHEs. Variáveis de volume eliminadas: {fixas * len(m.T)}."
        mensagem("ETAPA", resumo)
        print(resumo, file=highs)
    originais = declaracoes(m)
    adaptativa = FolgasAdaptativas(m, sistema) if estrategia_folgas(config) == "ADAPTATIVA" else None
    m.dual = Suffix(direction=Suffix.IMPORT)
   
    for uhe, hora, falta in faltas_em_cabeceiras(m):
        registrar(inviabilidades, "falta_minima_cabeceira", COD=uhe, primeira_hora=hora.isoformat(),
                  volume_minimo_faltante_hm3=round(falta, 6))

    # Guardamos as linhas individualmente inativas porque activate() no componente
    # indexado também reativa suas linhas. Cada etapa abre folgas só nas novas famílias.

    grupos = {1: [], 2: [], 3: []}
    inativas = []

    for componente in list(m.component_objects(Constraint, active=True)):

        if componente.local_name in ( "medicao_vert_turbina", "limite_volume_fcf", "sae_balanco"):
            continue  # Definições de custo e conservação do estoque SAE ficam ativas e sem folga.

        numero = 1 if direto else _etapa_componente(componente)
        grupos[numero].append(componente)

        if numero > 1:
            inativas.extend(r for r in componente.values() if not r.active)
            componente.deactivate()

    solver = _criar_solver(config, highs)
    crossover = _configurar_crossover(config)
    ajustes = 0
    manter_folgas = config.get("HABILITA_FOLGAS_ULTIMO_PL", False)
    etapas = ("completo_com_folgas",) if direto else ("fisicas", "eletricas", "hidraulicas")
    etapa_completa = len(etapas)

    descricoes = {
    "fisicas": "Otimização preliminar com restrições físicas",
    "eletricas": "Otimização com restrições elétricas",
    "hidraulicas": "Otimização com restrições hidráulicas",
    "completo_com_folgas": "Otimização com variáveis de folga penalizadas",
    "sem_folgas": "Otimização do despacho com restrições ajustadas"}

    if not manter_folgas:
        etapas += ("sem_folgas",)

    for numero, etapa in enumerate(etapas, start=1):

        titulo = f"PL ({numero}/{len(etapas)}) — {descricoes[etapa]}"
        
        mensagem("ETAPA", titulo)

        print(f"\n=== {titulo} ===", file=highs, flush=True)

        if numero <= etapa_completa:

            print("Preparando restrições e folgas.", file=highs, flush=True)

            for componente in grupos[numero]:
                if not componente.active:
                    componente.activate()

            for r in inativas:
                r.deactivate()

            if adaptativa is None:
                abrir_folgas(m, sistema, grupos[numero])
            else:
                adaptativa.incluir(grupos[numero])

        habilita_crossover = crossover[numero - 1]

        _opcoes(solver)["run_crossover"] = (
            "on" if habilita_crossover else "off"
        )

        print(
            f"Iniciando solução com {metodo}. "
            f"Crossover: "
            f"{'habilitado' if habilita_crossover else 'desabilitado'}.",
            file=highs,
            flush=True
        )
        
        m.ultimo_pl = numero == len(etapas)
        while True:
            recuperar = adaptativa is not None and numero <= etapa_completa
            if recuperar:
                nivel = adaptativa.tentativa
                resumo = f"Nível de folgas {nivel} | {len(m.folgas)} variáveis de folga"
                mensagem("ETAPA", resumo)
                print(resumo, file=highs, flush=True)
            status = _solucionar(solver, m, metodo, highs)
            if not recuperar:
                break
            registrar(inviabilidades, "tentativa_folgas", etapa=etapa, nivel=nivel,
                      folgas=len(m.folgas), limites_transferidos=len(adaptativa.transferidas),
                      minimos_incompativeis=adaptativa.conflitos, termino=status)
            if status != "infeasible" or adaptativa.nivel == 3:
                break
            print("Inviabilidade confirmada. Ampliando as folgas.", file=highs, flush=True)
            adaptativa.avancar()
        
        print(f"Término: {status}", file=highs, flush=True)
        
        registrar(inviabilidades, "etapa", numero=numero, etapa=etapa, termino=status,
                  metodo_lp=m.metodo_ultimo_pl, gap_convergencia=config.get("GAP_CONVERGENCIA"))
        
        if status != "optimal":
            registrar(inviabilidades, "resumo", etapa=etapa, termino=status, violacoes=ajustes)
            raise RuntimeError(f"Etapa {numero} ({etapa}) terminou com {status}.")
       
        if numero == etapa_completa:

            registrar(inviabilidades, "penalidades_relaxacao", etapa=etapa,
                      folgas_operativas=value(m.pen_slack), folgas_fisicas=value(m.pen_fisica),
                      objetivo_rs=value(m.obj) * 1000)
            
            ajustes = aplicar_relaxacoes(
                m, 
                partial(registrar_ajuste, inviabilidades, numero), 
                manter_folgas=manter_folgas,
                tolerancia=config["TOL_RELAXACAO"]
            )

            verificar_viabilidade(m,tolerancia=config["TOL_VIABILIDADE_PRIMAL"])
        
        if not direto and numero < len(etapas) and hasattr(m, "qmax_maq"):
            novos, desvio = recalcular_limites(m)
            _atualizar_engolimento(m, novos)
            print(f"Engolimento após etapa {numero}: desvio máximo {desvio:.6g} m³/s, "
                  f"{len(novos)} limites atualizados.", file=highs, flush=True)

    resultado_checkout = avaliar(m, originais, config["TOL_RELAXACAO"])
    if apenas_checkout:
        return resultado_checkout
    parcelas = _gerar_relatorios(m, config, saidas)
    
    registrar(inviabilidades, "checkout_final", **resultado_checkout)
    registrar(inviabilidades, "parcelas_objetivo", **parcelas)
    registrar(inviabilidades, "resumo", etapa=etapa, termino=status, violacoes=ajustes, com_folgas=manter_folgas)
    
    custo_imediato = (parcelas["termica"] + parcelas.get("contratos", 0) + parcelas["deficit"]) / 1000
    custo_futuro = parcelas["custo_futuro"] / 1000
    objetivo = parcelas["total"] / 1000
    penalidades = objetivo - custo_imediato - custo_futuro

    rotulo = "Violações com folga" if manter_folgas else "Ajustes aplicados"
   
    print(f"Objetivo (x1000 R$): {objetivo:.12g} | {rotulo}: {ajustes}", file=highs)
    mensagem("OK", "Despacho ótimo com folgas." if manter_folgas else "Despacho ótimo sem folgas.")
    campo(rotulo, ajustes)
    campo("Custo imediato", f"{formatar_numero(custo_imediato):>18} mil R$")
    campo("Custo futuro", f"{formatar_numero(custo_futuro):>18} mil R$")
    campo("Penalidades", f"{formatar_numero(penalidades):>18} mil R$")
    campo("Função objetivo", f"{formatar_numero(objetivo):>18} mil R$")
