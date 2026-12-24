"""Ponto de entrada da aplicação Qt."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow
from .theme import MONO_FONT


def main(argv: Sequence[str] | None = None) -> int:
    """Cria a aplicação, exibe a janela principal e roda o event loop."""
    app = QApplication(list(argv) if argv is not None else sys.argv[:1])
    app.setApplicationName("Git Graph Visualizer")
    app.setOrganizationName("git-graph-visualizer")
    app.setFont(QFont(MONO_FONT, 11))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
