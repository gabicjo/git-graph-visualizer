"""Janela principal do Git Graph Visualizer."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMainWindow, QVBoxLayout, QWidget


class MainWindow(QMainWindow):
    """Janela principal — estado vazio até um repositório ser selecionado."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Git Graph Visualizer")
        self.resize(980, 700)
        self.setMinimumSize(760, 560)

        placeholder = QLabel("Selecione um repositório Git para começar.")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.addWidget(placeholder)
        self.setCentralWidget(central)
