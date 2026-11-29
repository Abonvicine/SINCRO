from functools import partial
from datetime import datetime, timedelta
from math import isfinite
from time import perf_counter
from pathlib import Path
from tempfile import TemporaryDirectory

from pyomo.contrib.appsi.solvers import Highs
from pyomo.environ import Constraint, SolverFactory, Suffix, value

from core import model
from core.engolimento import atualizar_limites_locais, recalcular_limites
from core.diagnostico import FISICAS, abrir_folgas, aplicar_relaxacoes, faltas_em_cabeceiras
import read_data
from terminal import campo, mensagem
from logs_execucao import abrir_logs, configurar_log_solver, registrar, registrar_ajuste


class HighsDespacho(Highs):
    crossover_omitido = False

    def observar_crossover(self, registro):
        # A API não expõe o status do crossover. Zero iterações também pode
        # significar que uma base já estava pronta para ser aceita.
        if registro.getMessage().strip().startswith("Status Crossover:"):
            self.crossover_omitido = registro.getMessage().split(":", 1)[1].strip().lower() == "not run"
        return True

    def update(self, timer=None):
        # APPSI remove e reinsere linhas ao atualizar o engolimento. A base
        # anterior ainda usa a ordem da matriz antes dessa atualização.
        if self.highs_options.get("solver") == "hipo":
            return super().update(timer=timer)
        base = self._solver_model.getBasis() if self.config.warmstart else None
        if base is not None and base.valid:
            linhas = self._pyomo_con_to_solver_con_map.copy()
            colunas = self._pyomo_var_to_solver_var_map.copy()
        super().update(timer=timer)
        self._base_anterior = None
        if base is None or not base.valid:
            return
        indices = self._pyomo_con_to_solver_con_map
        if colunas != self._pyomo_var_to_solver_var_map or linhas.keys() != indices.keys():
            return
        if linhas != indices:
            antigos = base.row_status
            novos = antigos.copy()
            for linha, indice in indices.items():
                novos[indice] = antigos[linhas[linha]]
            base.row_status = novos
        self._base_anterior = base

    def _warm_start(self):
        if self.highs_options.get("solver") == "hipo":
            # Descartar a base do crossover antes de enviar o ponto primal anterior.
            self._solver_model.clearSolver()
            self._base_anterior = None
        super()._warm_start()
        if not self._solver_model.getSolution().value_valid:
            raise RuntimeError("O HiGHS não carregou o último ótimo como partida do PL.")
        base = getattr(self, "_base_anterior", None)
        if base is not None:
            self._solver_model.setBasis(base)
            self._base_anterior = None


def _reduzir_horizonte(sistema):
    """Seleciona o número configurado de horas e conserva o histórico de defluências."""
    config = sistema["config"]
    formato = "%d/%m/%Y %H:%M"
    inicio = datetime.strptime(config["PER_INI"], formato)
    horas = config.get("HORAS_VALIDACAO", 6)
    if type(horas) is not int or horas < 1:
        raise ValueError("HORAS_VALIDACAO deve ser um inteiro positivo")
    fim = min(datetime.strptime(config["PER_FIM"], formato), inicio + timedelta(hours=horas - 1))
    if fim < inicio:
        raise ValueError("PER_FIM deve ser igual ou posterior a PER_INI")
    campo("Período de validação", f"{inicio:{formato}} a {fim:{formato}}")
    return {
        **sistema,
        "config": {**config, "PER_FIM": fim.strftime(formato)},
        "demanda": {t: v for t, v in sistema["demanda"].items() if inicio <= t <= fim},
        "vazoes": [r for r in sistema["vazoes"] if inicio <= r["PER"] <= fim],
        "renovaveis": {
            sub: [r for r in registros if inicio <= r["PER"] <= fim]
            for sub, registros in sistema["renovaveis"].items()
        },
    }


def executar_estudo(pasta, config, saidas):
    with abrir_logs(saidas, config) as logs:
        mensagem("ETAPA", "Lendo cadastros e séries de entrada.")
        sistema = read_data.carregar_sistema(pasta, config, saidas=saidas)
        _resolver(sistema, saidas, *logs)


def executar_despacho(sistema, saidas=Path("Saidas")):
    """Executa um sistema já carregado, com logs próprios desta chamada."""
    with abrir_logs(saidas, sistema["config"]) as logs:
        _resolver(sistema, saidas, *logs)


def _opcoes(solver):
    return solver.highs_options if isinstance(solver, Highs) else solver.options


def _solucionar(solver, m, metodo, log):
    reiniciar = getattr(m, "tem_solucao_otima", False)
    _opcoes(solver)["solver"] = metodo
    m.metodo_ultimo_pl = metodo
    if reiniciar:
        print(f"Partida do PL: último ótimo, método {metodo}.", file=log, flush=True)
    if isinstance(solver, Highs):
        # A interface nativa evita materializar uma segunda solução de mais de
        # um milhão de entradas em dicionários de nomes de variáveis e linhas.
        solver.config.load_solution = False
        solver.config.warmstart = reiniciar
        solver.crossover_omitido = False
        resultado = solver.solve(m)
        status = resultado.termination_condition.name
        if (status == "optimal" and metodo == "hipo" and solver.highs_options.get("run_crossover") == "on"
                and solver.crossover_omitido):
            aviso = "Crossover omitido pelo HiPO. Repetindo o PL original sem presolve."
            print(aviso, file=log, flush=True)
            presolve = solver.highs_options.get("presolve", "choose")
            try:
                solver.highs_options["presolve"] = "off"
                solver.set_instance(m)
                solver.crossover_omitido = False
                resultado = solver.solve(m)
                status = resultado.termination_condition.name
                if status == "optimal" and solver.crossover_omitido:
                    status = "crossover_nao_executado"
            finally:
                solver.highs_options["presolve"] = presolve
        if status == "unknown" and metodo == "simplex" and solver.highs_options.get("simplex_strategy") != 4:
            aviso = "Simplex sem conclusão numérica. Repetindo o mesmo PL com simplex primal e uma nova base."
            mensagem("AVISO", aviso)
            print(aviso, file=log, flush=True)
            # O modelo Pyomo ainda guarda o último ótimo. Reimportar descarta
            # a base problemática; o warm start reapresenta os valores primais.
            solver.highs_options["simplex_strategy"] = 4
            solver.set_instance(m)
            resultado = solver.solve(m)
            status = resultado.termination_condition.name
        if status == "optimal":
            solver.load_vars()
            m.tem_solucao_otima = True
            if hasattr(m, "dual"):
                linhas = [linha for linha in m.power_bal.values() if linha.active]
                if hasattr(m, "hydro_target"):
                    linhas.extend(linha for linha in m.hydro_target.values() if linha.active)
                m.dual.update(solver.get_duals(linhas))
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
        return
    usa_curvas = hasattr(m, "curvas_jus")
    for chave, limite in novos.items():
        if usa_curvas:
            limite = (m.qmax_maq[chave].value + limite) / 2
        m.qmax_maq[chave] = limite


def _anunciar_calibracao(m):
    if hasattr(m, "qmax_maq"):
        mensagem("ETAPA", "Realizando processo de calibração de engolimento máximo")


def _resolver_com_engolimento(solver, m, metodo_lp, log):
    if not hasattr(m, "dual"):
        m.dual = Suffix(direction=Suffix.IMPORT)
    if not hasattr(m, "qmax_maq"):
        return _solucionar(solver, m, metodo_lp, log)

    max_iter = 100 if hasattr(m, "curvas_jus") else 20
    for iteracao in range(1, max_iter + 1):
        inicio = perf_counter()
        status = _solucionar(solver, m, metodo_lp, log)
        tempo_pl = perf_counter() - inicio
        if status != "optimal":
            return status
        novos, desvio = recalcular_limites(m)
        print(f"Engolimento {iteracao}: desvio máximo por UHE/hora {desvio:.6g} m³/s | "
              f"PL com interface: {tempo_pl:.2f} s", file=log, flush=True)
        if not novos:
            return status
        inicio = perf_counter()
        _atualizar_engolimento(m, novos)
        print(f"Limites atualizados em {perf_counter() - inicio:.2f} s.", file=log, flush=True)
    return "engolimento_sem_convergencia"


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
        opcoes["optimality_tolerance"] = gap
        opcoes["ipm_optimality_tolerance"] = gap
    opcoes["threads"] = config["NUMERO_THREADS"]
    opcoes["presolve"] = "choose"
    opcoes["parallel"] = "choose"
    if hasattr(solver, "update_config"):
        solver.update_config.treat_fixed_vars_as_params = False
    configurar_log_solver(solver, highs)
    if isinstance(solver, HighsDespacho):
        solver.config.solver_output_logger.addFilter(solver.observar_crossover)
    opcoes["run_crossover"] = "on" if config.get("HABILITA_CROSSOVER", True) else "off"
    return solver


def _parametros_execucao(config):
    if type(config.get("HABILITA_PL_INICIAL", False)) is not bool:
        raise ValueError("HABILITA_PL_INICIAL deve ser true ou false")
    exclusivo = config.get("AJUSTAR_ENGOLIMENTO_APENAS_NO_PL_INICIAL", False)
    if type(exclusivo) is not bool:
        raise ValueError("AJUSTAR_ENGOLIMENTO_APENAS_NO_PL_INICIAL deve ser true ou false")
    if exclusivo and config.get("HABILITA_ENGOLIMENTO_MAXIMO") and not config.get("HABILITA_PL_INICIAL"):
        raise ValueError("O ajuste exclusivo do engolimento requer HABILITA_PL_INICIAL: true")
    ciclos = config.get("MAX_CICLOS_RELAXACAO", 3)
    if type(ciclos) is not int or ciclos < 1:
        raise ValueError("MAX_CICLOS_RELAXACAO deve ser um inteiro positivo (inclui a primeira tentativa de convergência)")
    metodo = config.get("METODO_LP", "hipo")
    if metodo not in ("choose", "ipm", "simplex", "hipo"):
        raise ValueError("METODO_LP deve ser choose, ipm, hipo ou simplex")
    if "GAP_CONVERGENCIA" in config:
        gap = config["GAP_CONVERGENCIA"]
        if type(gap) not in (int, float) or not isfinite(gap) or gap < 1e-10:
            raise ValueError("GAP_CONVERGENCIA deve ser um número finito maior ou igual a 1e-10")
    return ciclos, metodo


def _resolver_pl_inicial(m, config, metodo, highs, inviabilidades):
    titulo = "PL inicial com restrições físicas"
    mensagem("ETAPA", titulo)
    print(f"\n=== {titulo} ===", file=highs, flush=True)
    solver = _criar_solver(config, highs)
    # Guardar apenas as linhas originalmente ativas preserva desativações do estudo.
    linhas = []
    capacidades = []
    try:
        for componente in m.component_objects(Constraint, active=True):
            if componente.local_name in FISICAS and componente.local_name != "hydro_target":
                continue
            for linha in componente.values():
                if not linha.active:
                    continue
                if componente.local_name in ("gt_limits", "oferta_renovavel", "limites_bomba"):
                    # Manter a disponibilidade física, liberando o mínimo operativo.
                    capacidades.append((linha, linha.expr))
                    linha.set_value((None, linha.body, linha.upper))
                else:
                    linhas.append(linha)
                    linha.deactivate()
        _anunciar_calibracao(m)
        status = _resolver_com_engolimento(solver, m, metodo, highs)
    finally:
        for linha, original in capacidades:
            linha.set_value(original)
        for linha in linhas:
            linha.activate()
    registrar(inviabilidades, "tentativa", tentativa="pl_inicial_fisico", termino=status,
              metodo_lp=m.metodo_ultimo_pl, gap_convergencia=config.get("GAP_CONVERGENCIA"))
    print(f"Término: {status}", file=highs, flush=True)
    if status != "optimal":
        mensagem("AVISO", f"PL físico inicial terminou com {status}.")
    return status


def _executar_etapa(m, config, etapa, ciclo, ciclos, metodo, highs, inviabilidades, ajustar_engolimento=True):
    titulo = f"Tentativa de convergência {ciclo}/{ciclos} — despacho {etapa.replace('_', ' ')}"
    mensagem("ETAPA", titulo)
    print(f"\n=== {titulo} ===", file=highs, flush=True)
    solver = _criar_solver(config, highs)
    if ajustar_engolimento:
        _anunciar_calibracao(m)
        status = _resolver_com_engolimento(solver, m, metodo, highs)
    else:
        status = _solucionar(solver, m, metodo, highs)
    print(f"Término: {status}", file=highs, flush=True)
    registrar(inviabilidades, "tentativa", ciclo=ciclo, tentativa=etapa, termino=status,
              metodo_lp=getattr(m, "metodo_ultimo_pl", metodo), gap_convergencia=config.get("GAP_CONVERGENCIA"))
    return status


def _transferir_folgas(m, ciclo, inviabilidades):
    registrar(inviabilidades, "penalidades_relaxacao", ciclo=ciclo,
              folgas_operativas=value(m.pen_slack), folgas_fisicas=value(m.pen_fisica),
              objetivo_rs=value(m.obj) * 1000)
    return aplicar_relaxacoes(m, partial(registrar_ajuste, inviabilidades, ciclo),
                              tolerancia=1e-7 if ciclo == 1 else 0.0)


def _gerar_relatorios(m, config, saidas):
    if config["SALVAR_MODELO_TXT"]:
        with (saidas / "model.txt").open("w") as arquivo:
            m.pprint(ostream=arquivo)
    read_data.report(m, config, outpath=saidas)
    return dict(unidade="R$", termica=value(m.ct), deficit=value(m.cdef), vertimento=value(m.pen_vert),
                folgas_operativas=value(m.pen_slack), folgas_fisicas=value(m.pen_fisica),
                custo_futuro=value(m.fcf), total=value(m.obj) * 1000)


def _concluir_despacho(parcelas, etapa, ciclo, ajustes, highs, inviabilidades):
    objetivo = parcelas["total"] / 1000
    registrar(inviabilidades, "parcelas_objetivo", **parcelas)
    registrar(inviabilidades, "resumo", ciclo=ciclo, tentativa=etapa, termino="optimal", violacoes=ajustes)
    print(f"Objetivo (mil R$): {objetivo:.12g} | Ajustes: {ajustes}", file=highs)
    if etapa == "com_folgas":
        aviso = f"Tentativas esgotadas. Relatórios do despacho com folgas da tentativa de convergência {ciclo}."
        mensagem("AVISO", aviso)
        print(aviso, file=highs)
    else:
        mensagem("OK", f"Despacho ótimo sem folgas na tentativa de convergência {ciclo}.")
    campo("Ajustes aplicados", ajustes)
    campo("Função objetivo", f"{objetivo:,.2f} mil R$")


def _resolver(sistema, saidas, highs, inviabilidades):
    if sistema["config"].get("MODO_VALIDACAO"):
        sistema = _reduzir_horizonte(sistema)
    config = sistema["config"]
    ciclos, metodo = _parametros_execucao(config)
    print(f"Solver: {config['SOLVER']} | Horizonte: {config['PER_INI']} a {config['PER_FIM']}", file=highs)
    if "GAP_CONVERGENCIA" in config:
        print(f"Gap de convergência do PL: {config['GAP_CONVERGENCIA']:g}", file=highs)
    mensagem("ETAPA", "Montando o despacho.")
    m = model.build(sistema)
    exclusivo = (config.get("AJUSTAR_ENGOLIMENTO_APENAS_NO_PL_INICIAL", False)
                 and config.get("HABILITA_ENGOLIMENTO_MAXIMO", False))
    partida_fisica = (config.get("HABILITA_PL_INICIAL", False)
                      and _resolver_pl_inicial(m, config, metodo, highs, inviabilidades) == "optimal")
    if exclusivo:
        if not partida_fisica:
            aviso = "Engolimento sem convergência inicial. O despacho seguirá com os limites vigentes."
            mensagem("AVISO", aviso)
            print(aviso, file=highs)
        print("Ajuste de engolimento restrito ao PL inicial. Etapas seguintes sem recálculo.", file=highs, flush=True)
    for uhe, hora, falta in faltas_em_cabeceiras(m):
        registrar(inviabilidades, "falta_minima_cabeceira", COD=uhe, primeira_hora=hora.isoformat(),
                  volume_minimo_faltante_hm3=round(falta, 6))
    with TemporaryDirectory(dir=saidas) as pasta:
        _resolver_tentativas(m, sistema, ciclos, metodo, partida_fisica, exclusivo, saidas,
                            Path(pasta), highs, inviabilidades)


def _resolver_tentativas(m, sistema, ciclos, metodo, partida_fisica, exclusivo, saidas,
                        reserva, highs, inviabilidades):
    config = sistema["config"]
    total = 0
    ultimo_com_folgas = None
    for ciclo in range(1, ciclos + 1):
        if not hasattr(m, "folgas"):
            abrir_folgas(m, sistema)
        etapa = "com_folgas"
        status = _executar_etapa(m, config, etapa, ciclo, ciclos, metodo, highs, inviabilidades,
                                 ajustar_engolimento=not (partida_fisica or exclusivo))
        if status != "optimal":
            continue
        parcelas = _gerar_relatorios(m, config, reserva)
        total += _transferir_folgas(m, ciclo, inviabilidades)
        ultimo_com_folgas = parcelas, ciclo, total
        etapa = "sem_folgas"
        status = _executar_etapa(m, config, etapa, ciclo, ciclos, metodo, highs, inviabilidades,
                                 ajustar_engolimento=not exclusivo)
        if status == "optimal":
            parcelas = _gerar_relatorios(m, config, saidas)
            _concluir_despacho(parcelas, etapa, ciclo, total, highs, inviabilidades)
            return
    if ultimo_com_folgas is not None:
        parcelas, origem, ajustes = ultimo_com_folgas
        for arquivo in reserva.iterdir():
            arquivo.replace(saidas / arquivo.name)
        _concluir_despacho(parcelas, "com_folgas", origem, ajustes, highs, inviabilidades)
        return
    registrar(inviabilidades, "resumo", ciclo=ciclos, tentativa=etapa, termino=status, violacoes=total)
    unidade = "tentativa de convergência" if ciclos == 1 else "tentativas de convergência"
    raise RuntimeError(f"Despacho sem solução final após {ciclos} {unidade}. Última etapa: {etapa} ({status}).")
