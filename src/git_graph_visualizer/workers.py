"""Execução de tarefas de leitura em segundo plano (QThreadPool).

A camada de Git (``git_service``) continua sem dependência de Qt: quem
define *o que* rodar é a janela, e este módulo apenas garante que a
chamada aconteça fora da thread da interface e que o resultado (ou a
exceção) volte para ela pelos sinais ``finished``/``failed``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QObject, QRunnable, Signal

T = TypeVar("T")


class TaskSignals(QObject):
    """Sinais de uma tarefa em segundo plano.

    Ambos carregam o número do pedido junto do resultado/exceção, para
    a janela descartar respostas de pedidos já substituídos.
    """

    finished = Signal(int, object)
    failed = Signal(int, object)


class FunctionTask(QRunnable):
    """QRunnable que executa ``function`` e emite o desfecho nos sinais."""

    def __init__(self, request_id: int, function: Callable[[], T]) -> None:
        super().__init__()
        self.signals = TaskSignals()
        self._request_id = request_id
        self._function = function

    def run(self) -> None:
        try:
            result = self._function()
        except Exception as exc:  # noqa: BLE001 - volta para a thread da UI tratar
            self.signals.failed.emit(self._request_id, exc)
        else:
            self.signals.finished.emit(self._request_id, result)
