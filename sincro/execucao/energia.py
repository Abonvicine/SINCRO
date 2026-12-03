"""Solicitações temporárias de desempenho e energia do despacho no Windows."""
import ctypes
import sys
from contextlib import ExitStack, contextmanager
from ctypes import wintypes

from sincro.terminal import mensagem


class _PoliticaEnergia(ctypes.Structure):
    _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG),
                ("StateMask", wintypes.ULONG)]


@contextmanager
def manter_processamento():
    if sys.platform != "win32":
        yield
        return

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    execucao = kernel.SetThreadExecutionState
    execucao.argtypes = [wintypes.DWORD]
    execucao.restype = wintypes.DWORD
    continuo, sistema_ativo = 0x80000000, 0x1
    with ExitStack() as restaurar:
        def restaurar_execucao(estado):
            if not execucao(estado | continuo):
                mensagem("AVISO", "Windows não restaurou o estado de suspensão anterior.")

        anterior = execucao(continuo | sistema_ativo)
        if anterior:
            restaurar.callback(restaurar_execucao, anterior)
        else:
            mensagem("AVISO", "Windows não aceitou o pedido para impedir a suspensão por inatividade.")

        try:
            ler = kernel.GetProcessInformation
            gravar = kernel.SetProcessInformation
        except AttributeError:
            mensagem("AVISO", "Esta versão do Windows não oferece controle de desempenho por processo.")
        else:
            argumentos = [wintypes.HANDLE, ctypes.c_int, ctypes.POINTER(_PoliticaEnergia), wintypes.DWORD]
            ler.argtypes = gravar.argtypes = argumentos
            ler.restype = gravar.restype = wintypes.BOOL
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            processo = kernel.GetCurrentProcess()
            process_power_throttling, execution_speed = 4, 1
            original = _PoliticaEnergia(1, 0, 0)

            def aplicar(politica):
                return gravar(processo, process_power_throttling, ctypes.byref(politica), ctypes.sizeof(politica))

            def restaurar_politica():
                if not aplicar(original):
                    mensagem("AVISO", "Windows não restaurou a política de desempenho anterior.")

            if ler(processo, process_power_throttling, ctypes.byref(original), ctypes.sizeof(original)):
                # ControlMask assume o controle da velocidade; o bit desligado
                # em StateMask solicita HighQoS e preserva as demais políticas.
                desempenho = _PoliticaEnergia(1, original.ControlMask | execution_speed,
                                              original.StateMask & ~execution_speed)
                if aplicar(desempenho):
                    restaurar.callback(restaurar_politica)
                else:
                    mensagem("AVISO", "Windows não aceitou HighQoS para o despacho.")
            else:
                mensagem("AVISO", "Windows não permitiu consultar a política de desempenho do processo.")
        yield
