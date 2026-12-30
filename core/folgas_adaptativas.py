"""Recuperação progressiva sem flexibilizar preventivamente as capacidades físicas."""

from pyomo.environ import value

from .diagnostico import FISICAS, abrir_folgas, _definir_linha


MINIMOS = {"minimo_termico", "minimo_bomba"}
BALANCOS = {"hydro_bal", "power_bal"}


def estrategia_folgas(config):
    estrategia = config.get("ESTRATEGIA_FOLGAS", "COMPLETA")
    if estrategia not in ("COMPLETA", "ADAPTATIVA"):
        raise ValueError("ESTRATEGIA_FOLGAS deve ser COMPLETA ou ADAPTATIVA")
    return estrategia


class FolgasAdaptativas:
    """Mantém o nível alcançado entre etapas. Um novo nível reavalia os dois
    lados das linhas, pois os bounds usados para provar redundância mudaram.
    """

    def __init__(self, modelo, sistema):
        self.m = modelo
        self.sistema = sistema
        self.nivel = 1
        self.componentes = []
        self.transferidas = []
        self.conflitos = 0
        self.sequencial = sistema["config"].get("SEQUENCIA_EXECUCAO", "SEQUENCIAL") == "SEQUENCIAL"

    @property
    def tentativa(self):
        return "2_local" if self.nivel == 1 and self.conflitos else str(self.nivel)

    def _transferir(self, componente):
        """Substitui apenas linhas univariadas por bounds. Guarda os limites
        originais para recuperação, inclusive tetos de potência por máquina.
        """
        nome = componente.local_name
        for r in componente.values():
            if not r.active:
                continue
            if nome == "q_limits" and (
                r.index() in getattr(self.m, "limite_eng_local", ())
                or (self.sequencial and hasattr(self.m, "qmax_maq"))
            ):
                # Expressões locais e limites recalculados não podem ser congelados.
                continue
            lo, var, hi = r.to_bounded_expression()
            if not var.is_variable_type():
                continue
            lb, ub = var.bounds
            novo_lb, novo_ub = lb, ub
            if lo is not None and (lb is None or value(lo) > lb):
                novo_lb = value(lo)
            if hi is not None and (ub is None or value(hi) < ub):
                novo_ub = value(hi)
            if novo_lb is not None and novo_ub is not None and novo_lb > novo_ub:
                if nome in MINIMOS:
                    self.conflitos += 1
                continue  # Nunca enviar bounds invertidos ao solver.
            if nome in ("vol_limits", "q_limits"):
                self.m.limites_hidraulicos_transferidos = True
            self.transferidas.append((r, lb, ub))
            var.setlb(novo_lb)
            var.setub(novo_ub)
            r.deactivate()

    def incluir(self, componentes):
        self.componentes.extend(componentes)
        self._abrir(componentes)

    def _abrir(self, componentes):
        elegiveis = []
        for comp in componentes:
            nome = comp.local_name
            if self.nivel < 3 and nome in ("vol_limits", "q_limits"):
                self._transferir(comp)
            if nome in MINIMOS and self.nivel == 1:
                # Só os mínimos incompatíveis com a capacidade permanecem ativos.
                self._transferir(comp)
            if nome in FISICAS and self.nivel < (2 if nome in BALANCOS else 3):
                continue
            elegiveis.append(comp)
        abrir_folgas(self.m, self.sistema, elegiveis, nivel=self.nivel)

    def avancar(self):
        """Descarta a tentativa inviável sem registrar desvios nem ajustar RHS."""
        if self.nivel >= 3:
            raise RuntimeError("Nível emergencial já atingido")
        m = self.m
        for r, lo, corpo, hi, _, _ in m.linhas_com_folga:
            _definir_linha(r, lo, corpo, hi)
        m.pen_slack.set_value(0)
        m.pen_fisica.set_value(0)
        del m.linhas_com_folga
        m.del_component(m.folgas)
        for r, lb, ub in self.transferidas:
            var = r.body
            var.setlb(lb)
            var.setub(ub)
            r.activate()
        self.transferidas.clear()
        m.limites_hidraulicos_transferidos = False
        self.nivel += 1
        self._abrir(self.componentes)
