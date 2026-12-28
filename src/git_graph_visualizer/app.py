"""Ponto de entrada da aplicação Qt."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow
from .theme import MONO_FONT


def _app_icon() -> QIcon:
    """Ícone do app: versão arredondada empacotada em ``assets/icon.png``."""
    path = Path(__file__).parent / "assets" / "icon.png"
    return QIcon(str(path)) if path.is_file() else QIcon()


def main(argv: Sequence[str] | None = None) -> int:
    """Cria a aplicação, exibe a janela principal e roda o event loop."""
    app = QApplication(list(argv) if argv is not None else sys.argv[:1])
    app.setApplicationName("Git Graph Visualizer")
    app.setOrganizationName("git-graph-visualizer")
    # Liga a janela ao atalho git-graph-visualizer.desktop (ícone no
    # dock/gestor de janelas) e usa o ícone arredondado em todas as janelas.
    app.setDesktopFileName("git-graph-visualizer")
    app.setWindowIcon(_app_icon())
    app.setFont(QFont(MONO_FONT, 11))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
