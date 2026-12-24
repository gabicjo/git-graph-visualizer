"""Janela principal do Git Graph Visualizer.

Layout (design aprovado): topo com nome do repositório e branch
atual, abaixo cards empilhados — arquivos alterados (git status) e
tabela de commits com grafo. Nenhum repositório selecionado mostra
um estado vazio com o botão de seleção de pasta.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .git_service import GitError, GitService
from .models import FileChange, RepositorySnapshot
from .theme import MONO_FONT, stylesheet


class MainWindow(QMainWindow):
    """Janela principal do visualizador."""

    def __init__(self, service: GitService | None = None) -> None:
        super().__init__()
        self._service = service or GitService()
        self._current_path: Path | None = None
        self._snapshot: RepositorySnapshot | None = None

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

    def _make_card(
        self, title_text: str, parent: QWidget
    ) -> tuple[QFrame, QVBoxLayout, QLabel]:
        card = QFrame(parent)
        card.setObjectName("Card")
        card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel(title_text, card)
        title.setObjectName("SectionTitle")
        count_chip = QLabel("0", card)
        count_chip.setObjectName("CountChip")
        header.addWidget(title)
        header.addWidget(count_chip)
        header.addStretch(1)
        layout.addLayout(header)
        return card, layout, count_chip

    def _build_status_card(self) -> QFrame:
        card, layout, self._status_count_chip = self._make_card(
            "Arquivos alterados", self
        )

        self._status_list = QListWidget(card)
        self._status_list.setObjectName("StatusList")
        self._status_list.setMaximumHeight(220)
        self._status_list.setUniformItemSizes(True)
        self._status_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._status_clean_label = QLabel(
            "Working tree limpa — nenhum arquivo difere do último commit.",
            card,
        )
        self._status_clean_label.setObjectName("Muted")

        layout.addWidget(self._status_list)
        layout.addWidget(self._status_clean_label)
        return card

    def _build_commits_card(self) -> QFrame:
        card, layout, self._commits_count_chip = self._make_card("Commits", self)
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
        if selected:
            self._load_repository(Path(selected))

    def _load_repository(self, path: Path) -> None:
        try:
            snapshot = self._service.load_snapshot(path)
        except GitError as exc:
            QMessageBox.warning(self, "Repositório inválido", str(exc))
            return

        self._snapshot = snapshot
        self._current_path = snapshot.info.root
        self._repo_name_label.setText(snapshot.info.name)
        self._branch_label.setText(snapshot.info.branch_label)
        self._branch_label.setVisible(True)
        self._empty_state.setVisible(False)
        self._content.setVisible(True)
        self._populate_status(snapshot.changes)

    # ------------------------------------------------------------------
    # Card de arquivos alterados
    # ------------------------------------------------------------------
    def _populate_status(self, changes: tuple[FileChange, ...]) -> None:
        self._status_list.clear()
        self._status_count_chip.setText(str(len(changes)))
        self._status_clean_label.setVisible(not changes)
        self._status_list.setVisible(bool(changes))

        for change in changes:
            item = QListWidgetItem(self._status_list)
            item.setSizeHint(item.sizeHint())
            item.setToolTip(
                f"{change.display_path}\n"
                f"staged: {change.index_status}  •  "
                f"working tree: {change.worktree_status}"
            )
            self._status_list.addItem(item)
            self._status_list.setItemWidget(item, self._make_change_row(change))

    def _make_change_row(self, change: FileChange) -> QWidget:
        row = QWidget(self._status_list)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(10)

        kind = change.kind
        badge = QLabel(kind.value, row)
        badge.setObjectName("StatusBadge")
        badge.setProperty("statusKind", kind.value)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedWidth(26)
        badge.style().unpolish(badge)
        badge.style().polish(badge)

        path_label = QLabel(change.display_path, row)
        path_label.setToolTip(change.display_path)

        xy_label = QLabel(change.xy_code, row)
        xy_label.setObjectName("Faint")
        xy_label.setFont(QFont(MONO_FONT, 10))
        xy_label.setToolTip(" staged | working tree")

        layout.addWidget(badge)
        layout.addWidget(path_label, stretch=1)
        layout.addWidget(xy_label)
        return row
