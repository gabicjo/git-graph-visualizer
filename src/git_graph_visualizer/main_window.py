"""Janela principal do Git Graph Visualizer.

Layout (design aprovado): topo com nome do repositório e branch
atual, abaixo cards empilhados — arquivos alterados (git status) e
tabela de commits com grafo. Nenhum repositório selecionado mostra
um estado vazio com o botão de seleção de pasta.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .git_service import GitError, GitService
from .theme import stylesheet


class MainWindow(QMainWindow):
    """Janela principal do visualizador."""

    def __init__(self, service: GitService | None = None) -> None:
        super().__init__()
        self._service = service or GitService()
        self._current_path: Path | None = None

        self.setWindowTitle("Git Graph Visualizer")
        self.resize(980, 700)
        self.setMinimumSize(760, 560)
        self.setStyleSheet(stylesheet())

        central = QWidget(self)
        central.setObjectName("Central")
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(20, 18, 20, 20)
        root_layout.setSpacing(16)

        root_layout.addLayout(self._build_header())
        root_layout.addWidget(self._build_empty_state(), stretch=1)
        root_layout.addWidget(self._build_content(), stretch=1)

    # ------------------------------------------------------------------
    # Construção da interface
    # ------------------------------------------------------------------
    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(10)

        self._repo_name_label = QLabel("Nenhum repositório", self)
        self._repo_name_label.setObjectName("RepoName")

        self._branch_label = QLabel(self)
        self._branch_label.setObjectName("BranchPill")
        self._branch_label.setVisible(False)

        self._refresh_button = QPushButton("↻  Atualizar", self)
        self._refresh_button.setToolTip("Recarrega status e commits")
        self._refresh_button.setEnabled(False)
        # Ligado no commit de refresh/tratamento de erros.

        self._select_button = QPushButton("Selecionar pasta…", self)
        self._select_button.setObjectName("PrimaryButton")
        self._select_button.clicked.connect(self._select_repository)

        layout.addWidget(self._repo_name_label)
        layout.addWidget(self._branch_label)
        layout.addStretch(1)
        layout.addWidget(self._refresh_button)
        layout.addWidget(self._select_button)
        return layout

    def _build_empty_state(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("Card")
        self._empty_state = card

        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Nenhum repositório selecionado", card)
        title.setObjectName("EmptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel(
            "Selecione a pasta de um repositório Git local para ver "
            "os arquivos alterados e o histórico de commits.",
            card,
        )
        subtitle.setObjectName("Muted")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)

        button = QPushButton("Selecionar repositório…", card)
        button.setObjectName("PrimaryButton")
        button.clicked.connect(self._select_repository)

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
        return card

    def _build_content(self) -> QWidget:
        content = QWidget(self)
        self._content = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        layout.addWidget(self._build_status_card(), stretch=0)
        layout.addWidget(self._build_commits_card(), stretch=1)

        content.setVisible(False)
        return content

    @staticmethod
    def _make_card(title_text: str, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(parent)
        card.setObjectName("Card")
        card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        title = QLabel(title_text, card)
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        return card, layout

    def _build_status_card(self) -> QFrame:
        card, layout = self._make_card("Arquivos alterados", self)
        self._status_placeholder = QLabel(
            "Working tree em relação ao último commit aparecerá aqui.", card
        )
        self._status_placeholder.setObjectName("Muted")
        layout.addWidget(self._status_placeholder)
        return card

    def _build_commits_card(self) -> QFrame:
        card, layout = self._make_card("Commits", self)
        self._commits_placeholder = QLabel(
            "O histórico de commits aparecerá aqui.", card
        )
        self._commits_placeholder.setObjectName("Muted")
        layout.addWidget(self._commits_placeholder)
        return card

    # ------------------------------------------------------------------
    # Ações
    # ------------------------------------------------------------------
    def _select_repository(self) -> None:
        start = str(self._current_path or Path.home())
        selected = QFileDialog.getExistingDirectory(
            self, "Selecionar repositório Git", start
        )
        if not selected:
            return
        path = Path(selected)
        try:
            info = self._service.resolve_repository(path)
        except GitError as exc:
            QMessageBox.warning(self, "Repositório inválido", str(exc))
            return

        self._current_path = path
        self._repo_name_label.setText(info.name)
        self._branch_label.setText(info.branch_label)
        self._branch_label.setVisible(True)
        self._empty_state.setVisible(False)
        self._content.setVisible(True)
