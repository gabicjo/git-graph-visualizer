"""Janela principal do Git Graph Visualizer.

Layout (design aprovado): topo com nome do repositório e branch
atual, abaixo cards empilhados — arquivos alterados (git status) e
tabela de commits com grafo. Nenhum repositório selecionado mostra
um estado vazio com o botão de seleção de pasta.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

from PySide6.QtCore import (
    QDate,
    QEvent,
    QItemSelection,
    QMimeDatabase,
    QPoint,
    QSize,
    Qt,
    QThreadPool,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QFont,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QResizeEvent,
    QShortcut,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig, load_config, save_config
from .git_service import (
    GitError,
    GitNotFoundError,
    GitService,
    NotGitRepositoryError,
)
from .graph import GraphRow, lane_color, layout_graph, set_lane_colors
from .graph_delegate import (
    CommitMessageDelegate,
    GraphDelegate,
    graph_column_width,
)
from .models import (
    ChangeKind,
    CommitFileChange,
    CommitInfo,
    FileChange,
    RepositorySnapshot,
)
from .opener import (
    OCTET_STREAM_MIME,
    GraphicalApplication,
    OpenError,
    discover_graphical_applications,
    open_file,
    open_folder,
    resolve_graphical_application,
)
from .settings_dialog import SettingsDialog
from .theme import (
    ACCENT_TEXT,
    BORDER,
    KIND_TEXT_COLORS,
    MONO_FONT,
    SELECTED,
    TEXT,
    TEXT_FAINT,
    TEXT_MUTED,
    accent_text_color,
    readable_text_color,
    stylesheet,
)
from .workers import FunctionTask, TaskSignals

_T = TypeVar("_T")

# Limite de segurança para [ Carregar tudo ]: evita travar a interface
# (e o desenho do grafo) em repositórios gigantes.
MAX_LOAD_ALL_COMMITS = 5000
HEADER_BREAKPOINT = 600
# Largura útil do card abaixo da qual o painel de filtros (largura natural
# de ~629px em linha única) empilha em vez de estourar para a direita.
FILTER_PANEL_BREAKPOINT = 640
# Abaixo disso os botões de ação do detalhe do commit empilham: em linha
# única eles medem ~580px e clipavam o próprio texto em larguras médias.
DETAIL_ACTIONS_BREAKPOINT = 720
# Abaixo disso a linha de arquivo troca os 3 botões por um menu ⋯: com
# badge+path+xy+botões, o mínimo da linha passava de 600px em paths longos.
STATUS_ROW_BREAKPOINT = 620

# Datas da tabela: formato curto só em janelas estreitas, onde a coluna
# Hash fica oculta e a Mensagem precisa do espaço (ver _update_table_columns).
COMMIT_DATE_FORMAT = "%d/%m/%Y %H:%M"
COMMIT_DATE_FORMAT_NARROW = "%d/%m %H:%M"

# Diff de arquivo: quantas linhas renderizar de cada vez e altura
# (px) do visualizador e da lista de arquivos do detalhe.
MAX_DIFF_LINES = 2000
DIFF_VISIBLE_LINES = 14
DIFF_VIEW_DEFAULT_HEIGHT = 200
DIFF_VIEW_MAX_HEIGHT = 560

# Símbolo exibido no início de cada arquivo, por tipo de mudança.
KIND_SYMBOLS: dict[ChangeKind, str] = {
    ChangeKind.ADDED: "+",
    ChangeKind.DELETED: "-",
    ChangeKind.MODIFIED: "/",
    ChangeKind.RENAMED: "R",
    ChangeKind.COPIED: "C",
    ChangeKind.UNTRACKED: "?",
    ChangeKind.UNKNOWN: "!",
}


def _with_alpha(color: str, alpha: float) -> QColor:
    """QColor de ``color`` com transparência ``alpha`` (0..1)."""
    result = QColor(color)
    result.setAlphaF(alpha)
    return result


class CommitsTable(QTableWidget):
    """Tabela de commits cujo menu de contexto é tratado pela janela.

    Um ``QAbstractItemView`` não entrega ``QEvent.ContextMenu`` aos
    filtros instalados: botão direito e tecla Menu chamam direto
    ``contextMenuEvent``. Por isso o gancho é a subclasse, não um
    filtro. Para a tecla Menu a posição importa menos que a linha
    atual do teclado, então ela é reposicionada para o centro do
    item corrente.
    """

    context_menu_handler: Callable[[QPoint], None] | None = None

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        handler = self.context_menu_handler
        if handler is None:
            super().contextMenuEvent(event)
            return
        pos = event.pos()
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            index = self.currentIndex()
            if index.isValid():
                pos = self.visualRect(index).center()
        handler(pos)
        event.accept()


class ApplicationChooserDialog(QDialog):
    """Accessible modal chooser for one installed graphical application."""

    def __init__(
        self,
        applications: list[GraphicalApplication],
        extension: str | None,
        notice: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Escolher aplicativo")
        self.setAccessibleName("Escolher aplicativo para abrir este arquivo")
        self.setModal(True)
        self.setMinimumSize(360, 320)
        self._applications = {
            application.desktop_id: application
            for application in applications
        }
        layout = QVBoxLayout(self)
        self._build_application_list(layout, applications, notice)
        self._build_remember_checkbox(layout, extension)
        self._build_button_box(layout)

    def _build_application_list(
        self,
        layout: QVBoxLayout,
        applications: list[GraphicalApplication],
        notice: str,
    ) -> None:
        prompt = QLabel("&Selecione um aplicativo para abrir este arquivo:", self)
        layout.addWidget(prompt)
        if notice:
            notice_label = QLabel(notice, self)
            notice_label.setWordWrap(True)
            notice_label.setObjectName("Muted")
            layout.addWidget(notice_label)

        self._application_list = QListWidget(self)
        self._application_list.setAccessibleName("Aplicativos disponíveis")
        self._application_list.setAccessibleDescription(
            "Escolha um aplicativo gráfico instalado"
        )
        prompt.setBuddy(self._application_list)
        self._application_list.setSelectionMode(
            QListWidget.SelectionMode.SingleSelection
        )
        for application in applications:
            item = QListWidgetItem(application.name, self._application_list)
            item.setData(Qt.ItemDataRole.UserRole, application.desktop_id)
        if applications:
            self._application_list.setCurrentRow(0)
        self._application_list.itemDoubleClicked.connect(
            lambda _item: self._accept_selection()
        )
        layout.addWidget(self._application_list, stretch=1)

    def _build_remember_checkbox(
        self,
        layout: QVBoxLayout,
        extension: str | None,
    ) -> None:
        extension_text = (
            f"Lembrar esta escolha como padrão para arquivos {extension}"
            if extension
            else "Lembrar esta escolha como padrão para esta extensão"
        )
        self._remember_checkbox = QCheckBox(extension_text, self)
        self._remember_checkbox.setAccessibleDescription(
            "Salvar o aplicativo escolhido para arquivos com esta extensão"
        )
        self._remember_checkbox.setEnabled(extension is not None)
        if extension is None:
            self._remember_checkbox.setToolTip(
                "Este arquivo não tem extensão; não é possível salvar um padrão"
            )
        layout.addWidget(self._remember_checkbox)

    def _build_button_box(self, layout: QVBoxLayout) -> None:
        self._button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self._open_button = self._button_box.button(
            QDialogButtonBox.StandardButton.Ok
        )
        if self._open_button is not None:
            self._open_button.setText("Abrir")
        cancel_button = self._button_box.button(
            QDialogButtonBox.StandardButton.Cancel
        )
        if cancel_button is not None:
            cancel_button.setText("Cancelar")
        self._button_box.accepted.connect(self._accept_selection)
        self._button_box.rejected.connect(self.reject)
        self._application_list.currentRowChanged.connect(
            self._update_open_button
        )
        self._update_open_button(self._application_list.currentRow())
        layout.addWidget(self._button_box)

    @property
    def selected_application(self) -> GraphicalApplication | None:
        item = self._application_list.currentItem()
        if item is None:
            return None
        desktop_id = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(desktop_id, str):
            return None
        return self._applications.get(desktop_id)

    @property
    def remember_selection(self) -> bool:
        return self._remember_checkbox.isChecked()

    def _accept_selection(self) -> None:
        if self.selected_application is not None:
            self.accept()

    def _update_open_button(self, _row: int) -> None:
        if self._open_button is not None:
            self._open_button.setEnabled(
                self.selected_application is not None
            )


class MainWindow(QMainWindow):
    """Janela principal do visualizador."""

    def __init__(
        self,
        service: GitService | None = None,
        config: AppConfig | None = None,
        config_path: Path | None = None,
    ) -> None:
        super().__init__()
        self._service = service or GitService()
        self._config_path = config_path
        self._current_path: Path | None = None
        self._snapshot: RepositorySnapshot | None = None
        self._all_commits: tuple[CommitInfo, ...] = ()
        self._commits: tuple[CommitInfo, ...] = ()
        self._total_commits = 0
        self._table_narrow = False
        self._status_compact = False
        self._status_changes: tuple[FileChange, ...] = ()
        self._graph_rows: tuple[GraphRow, ...] = ()
        self._updating_filters = False
        self._commit_detail_open = False
        self._closing_commit_detail = False
        self._commit_armed = False
        self._branch_popup: QWidget | None = None
        self._merge_panel: QWidget | None = None
        self._merge_separator: QWidget | None = None
        self._recent_buttons: list[QPushButton] = []
        self._empty_select_button: QPushButton | None = None
        self._shortcuts: list[QShortcut] = []
        self._restoring_selection = False
        # Leituras em segundo plano: cada pedido recebe um número e só
        # o desfecho do pedido mais recente é aplicado (o resto é
        # descartado quando chega, sem misturar repositórios/commits).
        self._snapshot_request_id = 0
        self._snapshot_loading = False
        self._commits_request_id = 0
        self._detail_request_id = 0
        self._detail_commit_hash = ""
        self._diff_expanded: dict[CommitFileChange, QListWidgetItem] = {}
        self._change_items: dict[CommitFileChange, QListWidgetItem] = {}
        self._file_diff_generation = 0
        self._fetching = False
        self._fetch_request_id = 0
        self._active_task_signals: set[TaskSignals] = set()

        self._config = (
            config if config is not None else load_config(self._config_path)
        )
        self._accent_text = accent_text_color(self._config.app_primary)
        set_lane_colors(
            self._config.graph_primary, self._config.graph_secondary
        )

        self.setWindowTitle("Git Graph Visualizer")
        self.resize(1000, 900)
        self.setMinimumSize(360, 560)
        self.setStyleSheet(stylesheet(self._config))

        central = QWidget(self)
        central.setObjectName("Central")
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(20, 18, 20, 20)
        root_layout.setSpacing(16)

        root_layout.addWidget(self._build_header())
        root_layout.addWidget(self._build_empty_state(), stretch=1)

        # Rolagem externa: a janela pode encolher abaixo da altura
        # mínima do conteúdo, sem estourar a tela. O cabeçalho fica fixo no topo.
        content_scroll = QScrollArea(central)
        content_scroll.setObjectName("ContentScroll")
        content_scroll.setWidgetResizable(True)
        content_scroll.setFrameShape(QFrame.Shape.NoFrame)
        content_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        content_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        content_scroll.setWidget(self._build_content())
        content_scroll.setVisible(False)
        self._content_scroll = content_scroll
        root_layout.addWidget(content_scroll, stretch=1)

        self._refresh_repository_shortcuts()
        self._install_keyboard_shortcuts()
        self._apply_tab_order()
        self._restore_last_repository()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_header_layout"):
            self._update_header_layout(event.size().width())
        self._update_table_columns(event.size().width())
        self._update_filter_panel_layout()
        self._update_commit_detail_layout()
        self._update_status_row_mode()

    # ------------------------------------------------------------------
    # Construção da interface
    # ------------------------------------------------------------------
    def _build_header(self) -> QWidget:
        header = QWidget(self)
        header.setObjectName("MainHeader")
        self._header = header
        layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self._header_layout = layout

        identity = QWidget(header)
        identity.setObjectName("RepositoryIdentity")
        identity_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, identity)
        identity_layout.setContentsMargins(0, 0, 0, 0)
        identity_layout.setSpacing(8)
        self._identity_layout = identity_layout

        self._repo_name_label = QLabel("Nenhum repositório", identity)
        self._repo_name_label.setObjectName("RepoName")
        self._repo_name_label.setWordWrap(True)
        self._repo_name_label.setMinimumWidth(0)
        self._repo_name_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )

        self._branch_info = QWidget(identity)
        branch_layout = QHBoxLayout(self._branch_info)
        branch_layout.setContentsMargins(0, 0, 0, 0)
        branch_layout.setSpacing(4)
        self._branch_label = QLabel("", self._branch_info)
        self._branch_label.setObjectName("BranchName")
        self._branch_label.setWordWrap(True)
        self._branch_label.setMinimumWidth(0)
        # Preferred (não Ignored): com Ignored, o sizeHint do _branch_info
        # ignorava o nome da branch e a label colapsava a 0px no header largo.
        self._branch_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        self._branch_button = QPushButton("▾", self._branch_info)
        self._branch_button.setObjectName("BranchPill")
        self._branch_button.setAccessibleName("Select branch")
        self._branch_button.setToolTip("Select another branch")
        self._branch_button.setMinimumWidth(0)
        self._branch_button.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self._branch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._branch_button.clicked.connect(self._show_branch_popup)
        branch_layout.addWidget(self._branch_label, stretch=1)
        branch_layout.addWidget(self._branch_button)
        self._branch_info.setVisible(False)

        self._sync_badge = QLabel("", identity)
        self._sync_badge.setObjectName("SyncBadge")
        self._sync_badge.setAccessibleName("Estado de sincronização do upstream")
        self._sync_badge.setVisible(False)

        identity_layout.addWidget(self._repo_name_label, stretch=1)
        identity_layout.addWidget(self._branch_info)
        identity_layout.addWidget(self._sync_badge)

        # Keep the header indicator unobtrusive while background Git reads run.
        self._loading_bar = QProgressBar(header)
        self._loading_bar.setObjectName("LoadingBar")
        self._loading_bar.setRange(0, 0)
        self._loading_bar.setFixedSize(110, 8)
        self._loading_bar.setTextVisible(False)
        self._loading_bar.setToolTip("Carregando repositório…")
        self._loading_bar.setAccessibleName("Carregando repositório")
        self._loading_bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._loading_bar.setVisible(False)

        self._actions_menu = QMenu(self)
        self._folder_menu = self._actions_menu.addMenu("Folder")
        self._refresh_action = QAction("Refresh", self)
        self._refresh_action.setToolTip(
            "Recarrega status e commits (F5 ou Ctrl+R) e mantém "
            "a mesma quantidade de commits já carregada"
        )
        self._refresh_action.setEnabled(False)
        self._refresh_action.triggered.connect(self._refresh_repository)
        self._pull_action = QAction("Pull", self)
        self._pull_action.setToolTip(
            "Prevê e confirma git pull --ff-only para o upstream da branch atual"
        )
        self._pull_action.setEnabled(False)
        self._pull_action.triggered.connect(self._request_pull)
        self._settings_action = QAction("Settings", self)
        self._settings_action.setToolTip(
            "Muda as cores do aplicativo e do grafo (Ctrl+,)"
        )
        self._settings_action.triggered.connect(self._open_settings)
        self._actions_menu.addAction(self._refresh_action)
        self._actions_menu.addAction(self._pull_action)
        self._actions_menu.addAction(self._settings_action)

        self._menu_button = QToolButton(header)
        self._menu_button.setObjectName("HeaderMenuButton")
        self._menu_button.setText("☰")
        self._menu_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly
        )
        self._menu_button.setAccessibleName("Open actions menu")
        self._menu_button.setAccessibleDescription(
            "Folder, Refresh, Pull, and Settings"
        )
        self._menu_button.setToolTip("Open actions menu")
        self._menu_button.setMinimumSize(44, 44)
        self._menu_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self._menu_button.setMenu(self._actions_menu)

        actions = QWidget(header)
        action_layout = QHBoxLayout(actions)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(10)
        action_layout.addStretch(1)
        action_layout.addWidget(self._loading_bar)
        action_layout.addWidget(self._menu_button)

        layout.addWidget(identity, stretch=1)
        layout.addWidget(actions)
        self._refresh_folder_menu()
        self._update_header_layout(self.width())
        return header

    def _update_commit_detail_layout(self) -> None:
        """Header do detalhe em duas linhas; ações empilham se faltar largura."""
        if not hasattr(self, "_detail_header_layout") or not hasattr(
            self, "_detail_actions_layout"
        ):
            return
        width = self._commits_table_host.width()
        self._detail_header_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
        )
        stacked = width < DETAIL_ACTIONS_BREAKPOINT
        self._detail_actions_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if stacked
            else QBoxLayout.Direction.LeftToRight
        )

    def _update_header_layout(self, width: int) -> None:
        """Reflow repository identity before the header gets constrained."""
        narrow = width < HEADER_BREAKPOINT
        direction = (
            QBoxLayout.Direction.TopToBottom
            if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        identity_direction = (
            QBoxLayout.Direction.TopToBottom
            if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        if self._header_layout.direction() != direction:
            self._header_layout.setDirection(direction)
        if self._identity_layout.direction() != identity_direction:
            self._identity_layout.setDirection(identity_direction)
        self._header_narrow = narrow

    def _update_table_columns(self, width: int) -> None:
        """Oculta o Hash e encurta as datas em janelas estreitas.

        A 360px o viewport da tabela tem ~266px: grafo (32) + hash (85) +
        data cheia (147) espremia a Mensagem a 2px. Em modo estreito o
        hash sai de cena (continua no tooltip do grafo e no detalhe) e a
        data perde o ano; o tooltip da célula mantém a data completa.
        """
        if hasattr(self, "_commit_pager_layout"):
            # O rodapé empilha em estreito: lado a lado, label + 2 botões
            # somavam ~444px de mínimo e travavam o card mais largo que a
            # janela (a rolagem horizontal externa é desligada).
            self._commit_pager_layout.setDirection(
                QBoxLayout.Direction.TopToBottom
                if width < HEADER_BREAKPOINT
                else QBoxLayout.Direction.LeftToRight
            )
        if not hasattr(self, "_commits_table"):
            return
        narrow = width < HEADER_BREAKPOINT
        self._commits_table.setColumnHidden(1, narrow)
        if narrow != self._table_narrow:
            self._table_narrow = narrow
            date_format = (
                COMMIT_DATE_FORMAT_NARROW if narrow else COMMIT_DATE_FORMAT
            )
            for row, commit in enumerate(self._commits):
                item = self._commits_table.item(row, 3)
                if item is not None:
                    item.setText(commit.date.strftime(date_format))
            self._commits_table.resizeColumnToContents(3)
        if narrow:
            # Garante o encaixe mesmo num salto direto de largura: a seção
            # Stretch nem sempre recalcula antes do próximo layout. A conta
            # usa a largura da janela (não a do viewport, que pode estar
            # mais larga enquanto o conteúdo rolável não encolhe).
            reserved = (
                self._commits_table.columnWidth(0)
                + self._commits_table.columnWidth(3)
            )
            # Margens do root (20+20) e do card (16+16), scrollbar e bordas.
            available = width - 82 - reserved
            self._commits_table.setColumnWidth(2, max(available, 40))

    def _update_filter_panel_layout(self) -> None:
        """Empilha os filtros em card estreito (linha única mede ~629px)."""
        if not hasattr(self, "_commit_filter_layout"):
            return
        width = self._commits_table_host.width()
        if width <= 0:
            width = max(self.width() - 82, 0)
        direction = (
            QBoxLayout.Direction.TopToBottom
            if width < FILTER_PANEL_BREAKPOINT
            else QBoxLayout.Direction.LeftToRight
        )
        if self._commit_filter_layout.direction() != direction:
            self._commit_filter_layout.setDirection(direction)

    def _status_rows_compact(self) -> bool:
        return self.width() < STATUS_ROW_BREAKPOINT

    def _update_status_row_mode(self) -> None:
        """Reconstrói as linhas de arquivo ao cruzar o limiar compacto."""
        if not hasattr(self, "_status_list"):
            return
        compact = self._status_rows_compact()
        if compact == self._status_compact:
            return
        self._status_compact = compact
        if self._status_changes:
            self._populate_status(self._status_changes)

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

        button = QPushButton("[ Selecionar repositório… ]", card)
        button.setObjectName("PrimaryButton")
        button.setAutoDefault(False)
        button.setToolTip("Selecionar repositório Git (Ctrl+O)")
        button.clicked.connect(self._select_repository)
        self._empty_select_button = button

        self._recent_container = QWidget(card)
        self._recent_layout = QVBoxLayout(self._recent_container)
        self._recent_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_layout.setSpacing(6)

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(
            self._recent_container,
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )
        self._refresh_recent_repository_buttons()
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
        count_chip.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        header.addWidget(title)
        header.addWidget(count_chip)
        header.addStretch(1)
        layout.addLayout(header)
        return card, layout, count_chip

    def _build_status_card(self) -> QFrame:
        card, layout, self._status_count_chip = self._make_card(
            "Arquivos alterados", self
        )
        card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self._status_list = QListWidget(card)
        self._status_list.setObjectName("StatusList")
        # Sem rolagem interna: a altura acompanha o conteúdo (ver _populate_status).
        self._status_list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._status_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._status_list.setUniformItemSizes(False)
        self._status_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._status_list.setSelectionMode(
            QListWidget.SelectionMode.SingleSelection
        )
        self._status_list.setToolTip(
            "↑/↓ navega; Enter prepara/desprepara o arquivo"
        )
        self._status_list.installEventFilter(self)
        self._status_list.currentItemChanged.connect(
            self._on_status_current_item_changed
        )
        self._status_list.itemDoubleClicked.connect(
            self._on_status_item_double_clicked
        )

        self._status_clean_label = QLabel(
            "Working tree limpa — nenhum arquivo difere do último commit.",
            card,
        )
        self._status_clean_label.setObjectName("Muted")

        layout.addWidget(self._status_list)
        layout.addWidget(self._status_clean_label)
        layout.addWidget(self._build_commit_composer(card))
        return card

    def _build_commit_composer(self, parent: QWidget) -> QFrame:
        """Caixa de mensagem + [ Commit ] + dica do que será enviado."""
        wrapper = QFrame(parent)
        wrapper.setObjectName("CommitComposer")
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._commit_message_edit = QLineEdit(wrapper)
        self._commit_message_edit.setPlaceholderText("Mensagem do commit…")
        self._commit_message_edit.installEventFilter(self)
        self._commit_message_edit.returnPressed.connect(
            self._request_send_commit
        )
        self._commit_message_edit.textChanged.connect(
            self._on_commit_message_changed
        )

        self._send_button = QPushButton("[ Commit ]", wrapper)
        self._send_button.setObjectName("PrimaryButton")
        # Enter/Espaço em outros controles nunca confirma o envio por aqui.
        self._send_button.setAutoDefault(False)
        self._send_button.setEnabled(False)
        self._send_button.clicked.connect(self._request_send_commit)

        row.addWidget(self._commit_message_edit, stretch=1)
        row.addWidget(self._send_button)
        layout.addLayout(row)

        self._commit_hint_label = QLabel("", wrapper)
        self._commit_hint_label.setObjectName("Faint")
        self._commit_hint_label.setWordWrap(True)
        layout.addWidget(self._commit_hint_label)
        return wrapper

    def _build_commits_card(self) -> QFrame:
        card, layout, self._commits_count_chip = self._make_card("Commits", self)
        layout.addLayout(self._build_commit_search_bar(card))
        layout.addWidget(self._build_commit_filter_panel(card))

        self._graph_delegate = GraphDelegate(self)
        self._graph_delegate.set_focus_color(
            accent_text_color(self._config.app_primary)
        )
        self._commits_table_host = QWidget(card)
        self._commits_table_host.setObjectName("CommitsTableHost")
        # Sem mínimo próprio: a largura mínima derivada das colunas (assuntos
        # longos) travava o conteúdo rolável mais largo que a janela.
        self._commits_table_host.setMinimumWidth(0)
        self._commit_overlay_stack = QStackedLayout(
            self._commits_table_host
        )
        self._commit_overlay_stack.setContentsMargins(0, 0, 0, 0)
        self._commit_overlay_stack.setStackingMode(
            QStackedLayout.StackingMode.StackAll
        )
        self._commits_table = CommitsTable(self._commits_table_host)
        self._commits_table.context_menu_handler = (
            self._show_commit_context_menu
        )
        self._commits_table.setObjectName("CommitsTable")
        self._commits_table.setMinimumWidth(0)
        self._commits_table.setColumnCount(4)
        self._commits_table.setHorizontalHeaderLabels(
            ["", "Hash", "Mensagem", "Data"]
        )
        header = self._commits_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(0)
        header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._commits_table.verticalHeader().setVisible(False)
        self._commits_table.verticalHeader().setDefaultSectionSize(32)
        self._commits_table.setShowGrid(False)
        self._commits_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self._commits_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self._commits_table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._commits_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self._commits_table.setToolTip(
            "↑/↓ navega; Enter abre o detalhe; Ctrl+C copia a célula; "
            "botão direito/Menu abre ações do commit"
        )
        self._commits_table.installEventFilter(self)
        self._commits_table.setWordWrap(False)
        # Altura mínima para cerca de 10 commits (10 × 32 px + cabeçalho);
        # acima disso a tabela rola internamente.
        self._commits_table.setMinimumHeight(350)
        self._commits_table.setItemDelegateForColumn(0, self._graph_delegate)
        self._message_delegate = CommitMessageDelegate(self)
        self._message_delegate.set_focus_color(
            accent_text_color(self._config.app_primary)
        )
        self._commits_table.setItemDelegateForColumn(2, self._message_delegate)
        selection_model = self._commits_table.selectionModel()
        if selection_model is not None:
            selection_model.selectionChanged.connect(
                self._on_commit_selection_changed
            )
        self._commit_overlay_stack.addWidget(self._commits_table)
        self._commit_overlay_stack.setCurrentWidget(self._commits_table)

        self._commit_detail_panel = self._build_commit_detail(
            self._commits_table_host
        )
        self._commit_overlay_stack.addWidget(self._commit_detail_panel)
        self._commit_detail_panel.hide()
        self._commits_table_host.installEventFilter(self)

        layout.addWidget(self._commits_table_host, stretch=1)
        layout.addWidget(self._build_commit_pager(card))
        return card

    def _build_commit_pager(self, parent: QWidget) -> QFrame:
        """Rodapé do card: carrega mais uma página ou todo o histórico."""
        footer = QFrame(parent)
        footer.setObjectName("CommitPager")
        self._commit_pager = footer
        layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, footer)
        self._commit_pager_layout = layout
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(8)

        self._commit_pager_label = QLabel("", footer)
        self._commit_pager_label.setObjectName("Faint")
        self._commit_pager_label.setWordWrap(True)

        self._load_more_button = QPushButton("", footer)
        self._load_more_button.setAutoDefault(False)
        self._load_more_button.clicked.connect(
            lambda _checked=False: self._load_more_commits(load_all=False)
        )

        self._load_all_button = QPushButton("[ Carregar tudo ]", footer)
        self._load_all_button.setAutoDefault(False)
        self._load_all_button.setToolTip(
            "Carrega o histórico até o limite de segurança de "
            f"{MAX_LOAD_ALL_COMMITS:,} commits".replace(",", ".")
        )
        self._load_all_button.clicked.connect(
            lambda _checked=False: self._load_more_commits(load_all=True)
        )

        layout.addWidget(self._commit_pager_label, stretch=1)
        layout.addWidget(self._load_more_button)
        layout.addWidget(self._load_all_button)
        footer.setVisible(False)
        return footer

    def _build_commit_search_bar(self, parent: QWidget) -> QHBoxLayout:
        """Busca ao vivo e botões [ Filtros ] e [ Limpar ] sobre a tabela."""
        bar = QHBoxLayout()
        bar.setSpacing(8)

        self._commit_search_edit = QLineEdit(parent)
        self._commit_search_edit.setObjectName("CommitSearchEdit")
        self._commit_search_edit.setPlaceholderText(
            "Buscar por mensagem, hash ou autor…"
        )
        self._commit_search_edit.setClearButtonEnabled(True)
        self._commit_search_edit.setToolTip(
            "Filtra ao vivo por trecho da mensagem, hash (curto ou completo) "
            "ou nome/e-mail do autor (Enter aplica)"
        )
        self._commit_search_edit.textChanged.connect(
            self._apply_commit_filters
        )
        self._commit_search_edit.returnPressed.connect(
            self._apply_commit_filters
        )

        self._filters_toggle_button = QPushButton("[ Filtros ]", parent)
        self._filters_toggle_button.setCheckable(True)
        self._filters_toggle_button.setAutoDefault(False)
        self._filters_toggle_button.setToolTip(
            "Mostra filtros por branch e período (data inicial/final)"
        )
        self._filters_toggle_button.toggled.connect(
            self._toggle_filter_panel
        )

        self._clear_filters_button = QPushButton("[ Limpar ]", parent)
        self._clear_filters_button.setAutoDefault(False)
        self._clear_filters_button.setToolTip(
            "Limpa a busca e os filtros e restaura a lista completa"
        )
        self._clear_filters_button.setVisible(False)
        self._clear_filters_button.clicked.connect(
            lambda _checked=False: self._clear_commit_filters()
        )

        bar.addWidget(self._commit_search_edit, stretch=1)
        bar.addWidget(self._filters_toggle_button)
        bar.addWidget(self._clear_filters_button)
        return bar

    def _build_commit_filter_panel(self, parent: QWidget) -> QFrame:
        """Painel recolhível com filtros de branch e período."""
        panel = QFrame(parent)
        panel.setObjectName("CommitFilterPanel")
        self._commit_filter_panel = panel
        layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, panel)
        self._commit_filter_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        branch_label = QLabel("Branch:", panel)
        branch_label.setObjectName("Muted")
        self._branch_filter_combo = QComboBox(panel)
        self._branch_filter_combo.setToolTip(
            "Mostra só os commits alcançáveis pela branch selecionada"
        )
        self._branch_filter_combo.addItem("Todas as branches", None)
        self._branch_filter_combo.currentIndexChanged.connect(
            self._apply_commit_filters
        )

        self._commit_date_from_check = QCheckBox("De:", panel)
        self._commit_date_from_edit = QDateEdit(panel)
        self._commit_date_from_edit.setCalendarPopup(True)
        self._commit_date_from_edit.setDisplayFormat("dd/MM/yyyy")
        self._commit_date_from_edit.setDate(QDate.currentDate())
        self._commit_date_from_edit.setEnabled(False)
        self._commit_date_from_check.toggled.connect(
            self._on_commit_date_filter_toggled
        )
        self._commit_date_from_edit.dateChanged.connect(
            self._apply_commit_filters
        )

        self._commit_date_to_check = QCheckBox("Até:", panel)
        self._commit_date_to_edit = QDateEdit(panel)
        self._commit_date_to_edit.setCalendarPopup(True)
        self._commit_date_to_edit.setDisplayFormat("dd/MM/yyyy")
        self._commit_date_to_edit.setDate(QDate.currentDate())
        self._commit_date_to_edit.setEnabled(False)
        self._commit_date_to_check.toggled.connect(
            self._on_commit_date_filter_toggled
        )
        self._commit_date_to_edit.dateChanged.connect(
            self._apply_commit_filters
        )

        layout.addWidget(branch_label)
        layout.addWidget(self._branch_filter_combo, stretch=1)
        layout.addSpacing(8)
        layout.addWidget(self._commit_date_from_check)
        layout.addWidget(self._commit_date_from_edit)
        layout.addWidget(self._commit_date_to_check)
        layout.addWidget(self._commit_date_to_edit)
        panel.setVisible(False)
        return panel

    def _build_commit_detail(self, parent: QWidget) -> QFrame:
        """Build the closable commit detail overlay above the commits table."""
        panel = QFrame(parent)
        panel.setObjectName("CommitDetail")
        panel.setMinimumSize(0, 0)
        panel.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self._commit_detail_panel = panel
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Duas linhas sempre: assunto/meta em cima, totais+ações embaixo.
        # Lado a lado, o assunto colapsava e os botões clipavam o texto.
        header = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._detail_header_layout = header
        header_texts = QVBoxLayout()
        header_texts.setSpacing(1)
        self._detail_subject_label = QLabel("", panel)
        self._detail_subject_label.setObjectName("DetailSubject")
        self._detail_subject_label.setWordWrap(True)
        self._detail_subject_label.setMinimumWidth(0)
        # Preferred (não Ignored): com Ignored o assunto colapsava a 0px.
        self._detail_subject_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        self._detail_branch_label = QLabel("", panel)
        self._detail_branch_label.setObjectName("DetailBranchPill")
        self._detail_branch_label.setVisible(False)
        self._detail_tags_label = QLabel("", panel)
        self._detail_tags_label.setObjectName("DetailTagPill")
        self._detail_tags_label.setVisible(False)
        subject_row = QHBoxLayout()
        subject_row.setSpacing(8)
        subject_row.addWidget(self._detail_subject_label, stretch=1)
        subject_row.addWidget(self._detail_branch_label)
        subject_row.addWidget(self._detail_tags_label)
        self._detail_meta_label = QLabel("", panel)
        self._detail_meta_label.setObjectName("DetailMeta")
        self._detail_meta_label.setWordWrap(True)
        header_texts.addLayout(subject_row)
        # Meta e totais na mesma linha: linha própria para os totais
        # alongaria o header estreito e empurraria a lista para fora.
        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        meta_row.addWidget(self._detail_meta_label, stretch=1)

        self._detail_total_added_label = QLabel("+0", panel)
        self._detail_total_added_label.setObjectName("TotalAdded")
        self._detail_total_removed_label = QLabel("-0", panel)
        self._detail_total_removed_label.setObjectName("TotalRemoved")
        self._detail_revert_button = QPushButton(
            "[ Revert this commit… ]", panel
        )
        self._detail_revert_button.setAutoDefault(False)
        self._detail_revert_button.setToolTip(
            "Cria um commit novo que desfaz este commit (git revert)"
        )
        self._detail_revert_button.clicked.connect(
            lambda _checked=False: self._revert_current_detail_commit()
        )
        self._detail_create_tag_button = QPushButton(
            "[ Criar tag… ]", panel
        )
        self._detail_create_tag_button.setAutoDefault(False)
        self._detail_create_tag_button.setToolTip(
            "Cria uma tag local (leve ou anotada) neste commit"
        )
        self._detail_create_tag_button.clicked.connect(
            lambda _checked=False: self._create_tag_current_detail_commit()
        )
        self._detail_remove_tag_button = QPushButton(
            "[ Remover tag… ]", panel
        )
        self._detail_remove_tag_button.setAutoDefault(False)
        self._detail_remove_tag_button.setEnabled(False)
        self._detail_remove_tag_button.setToolTip("Este commit não tem tags")
        self._detail_remove_tag_button.clicked.connect(
            lambda _checked=False: self._remove_tag_current_detail_commit()
        )
        self._detail_close_button = QPushButton("[ Fechar ]", panel)
        self._detail_close_button.setAutoDefault(False)
        self._detail_close_button.setToolTip(
            "Fecha o detalhe do commit (Esc)"
        )
        self._detail_close_button.setVisible(False)
        self._detail_close_button.clicked.connect(
            lambda _checked=False: self._close_commit_detail_from_button()
        )

        totals = QHBoxLayout()
        totals.setSpacing(8)
        totals.addWidget(self._detail_total_added_label)
        totals.addWidget(self._detail_total_removed_label)
        meta_row.addLayout(totals)
        header_texts.addLayout(meta_row)

        actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._detail_actions_layout = actions
        actions.setSpacing(8)
        actions.addWidget(self._detail_revert_button)
        actions.addWidget(self._detail_create_tag_button)
        actions.addWidget(self._detail_remove_tag_button)
        actions.addWidget(self._detail_close_button)

        actions_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._detail_actions_row_layout = actions_row
        actions_row.setSpacing(8)
        actions_row.addStretch(1)
        actions_row.addLayout(actions)

        header.addLayout(header_texts)
        header.addLayout(actions_row)
        layout.addLayout(header)

        self._commit_files_list = QListWidget(panel)
        self._commit_files_list.setObjectName("CommitFilesList")
        self._commit_files_list.setMaximumHeight(200)
        self._commit_files_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._commit_files_list.setSelectionMode(
            QListWidget.SelectionMode.SingleSelection
        )
        self._commit_files_list.setToolTip(
            "↑/↓ navega; Enter abre o arquivo"
        )
        self._commit_files_list.installEventFilter(self)
        self._commit_files_list.currentItemChanged.connect(
            self._on_commit_files_current_item_changed
        )

        self._detail_empty_label = QLabel("", panel)
        self._detail_empty_label.setObjectName("Muted")
        self._detail_empty_label.setWordWrap(True)

        layout.addWidget(self._commit_files_list)
        layout.addWidget(self._detail_empty_label)
        panel.setVisible(False)
        return panel

    # ------------------------------------------------------------------
    # Teclado: atalhos globais e ordem de tabulação
    # ------------------------------------------------------------------
    def _install_keyboard_shortcuts(self) -> None:
        """Atalhos da janela (nunca disparam escrita no repositório)."""
        bindings = (
            ("Ctrl+O", self._select_repository),
            ("Ctrl+,", self._open_settings),
            ("Ctrl+R", self._refresh_repository),
            ("F5", self._refresh_repository),
        )
        for sequence, slot in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

    def _apply_tab_order(self) -> None:
        """Tabulação previsível, na ordem visual dos controles."""
        chain: list[QWidget] = []

        def add(widget: QWidget | None) -> None:
            if isinstance(widget, QWidget) and widget not in chain:
                chain.append(widget)

        add(getattr(self, "_branch_button", None))
        add(getattr(self, "_menu_button", None))
        add(getattr(self, "_empty_select_button", None))
        for button in getattr(self, "_recent_buttons", []):
            add(button)
        add(getattr(self, "_status_list", None))
        add(getattr(self, "_commit_message_edit", None))
        add(getattr(self, "_send_button", None))
        add(getattr(self, "_commit_search_edit", None))
        add(getattr(self, "_filters_toggle_button", None))
        add(getattr(self, "_clear_filters_button", None))
        add(getattr(self, "_branch_filter_combo", None))
        add(getattr(self, "_commit_date_from_check", None))
        add(getattr(self, "_commit_date_from_edit", None))
        add(getattr(self, "_commit_date_to_check", None))
        add(getattr(self, "_commit_date_to_edit", None))
        add(getattr(self, "_commits_table", None))
        add(getattr(self, "_load_more_button", None))
        add(getattr(self, "_load_all_button", None))
        # Cabeçalho do detalhe fica visualmente acima da lista de arquivos.
        add(getattr(self, "_detail_revert_button", None))
        add(getattr(self, "_detail_close_button", None))
        add(getattr(self, "_commit_files_list", None))
        for previous, following in itertools.pairwise(chain):
            self.setTabOrder(previous, following)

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

    def _refresh_repository(self) -> None:
        if self._current_path is not None:
            # Previsível: o Atualizar mantém a quantidade já carregada
            # (nunca reduz para a primeira página).
            self._load_repository(
                self._current_path,
                commit_limit=max(
                    self._config.commit_page_size, len(self._all_commits)
                ),
            )

    def _request_fetch(self) -> None:
        """Confirma e busca explicitamente todas as branches remotas."""
        if (
            self._snapshot is None
            or self._snapshot_loading
            or self._fetching
        ):
            return

        root = self._snapshot.info.root
        answer = QMessageBox.question(
            self,
            "Buscar branches remotas",
            "Buscar atualizações de todos os remotos agora?\n\n"
            "Esta operação acessa a rede e atualiza as refs remotas locais.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._close_branch_popup()
        self._fetching = True
        self._fetch_request_id += 1
        request_id = self._fetch_request_id

        def handle_success(rid: int, _result: object) -> None:
            if rid != self._fetch_request_id:
                return
            self._fetching = False
            if self._current_path != root:
                return

            def show_success(_snapshot: RepositorySnapshot) -> None:
                self._show_commit_hint(
                    "Branches remotas atualizadas.",
                    KIND_TEXT_COLORS[ChangeKind.ADDED],
                )

            self._load_repository(root, on_success=show_success)

        def handle_failure(rid: int, exc: Exception) -> None:
            if rid != self._fetch_request_id:
                return
            self._fetching = False
            if self._current_path != root:
                return
            QMessageBox.critical(
                self,
                "Fetch não concluído",
                "Não foi possível buscar branches remotas. "
                "Verifique a conexão e as configurações dos remotos.\n\n"
                f"{exc}",
            )

        self._start_background_task(
            request_id,
            lambda: self._service.fetch_all_remotes(root),
            handle_success,
            handle_failure,
        )

    def _request_pull(self) -> None:
        """Prevê a pull, confirma a operação e executa git pull --ff-only."""
        if (
            self._snapshot is None
            or self._snapshot_loading
            or self._snapshot.info.branch is None
            or self._snapshot.info.upstream is None
        ):
            return

        root = self._snapshot.info.root
        preview_request = getattr(self, "_pull_preview_request_id", 0) + 1
        self._pull_preview_request_id = preview_request
        self._pull_action.setEnabled(False)

        def handle_preview_success(
            rid: int, result: object
        ) -> None:
            if rid != self._pull_preview_request_id:
                return
            self._update_pull_action_state()
            if not isinstance(result, tuple) or len(result) != 4:
                QMessageBox.critical(
                    self,
                    "Não foi possível prever o pull",
                    "A resposta da prévia do Git é inválida.",
                )
                return
            branch, upstream, count, subjects = result
            if not isinstance(branch, str) or not isinstance(upstream, str):
                return
            if not isinstance(count, int) or not isinstance(subjects, tuple):
                return

            subject_lines = "\n".join(
                f"• {subject}" for subject in subjects
            )
            if not subject_lines:
                subject_lines = "Nenhum commit recebido."
            answer = QMessageBox.question(
                self,
                "Confirmar pull",
                f"Branch: {branch}\n"
                f"Upstream: {upstream}\n"
                f"Commits recebidos: {count}\n\n"
                f"{subject_lines}\n\n"
                "Executar git pull --ff-only?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._execute_pull(root, branch, upstream)

        def handle_preview_failure(rid: int, exc: Exception) -> None:
            if rid != self._pull_preview_request_id:
                return
            self._update_pull_action_state()
            QMessageBox.critical(
                self,
                "Não foi possível prever o pull",
                str(exc),
            )

        self._start_background_task(
            preview_request,
            lambda: self._service.preview_pull(root),
            handle_preview_success,
            handle_preview_failure,
        )

    def _update_pull_action_state(self) -> None:
        """Mantém o botão Pull coerente com snapshot e loading."""
        self._pull_action.setEnabled(
            not self._snapshot_loading
            and self._snapshot is not None
            and self._snapshot.info.branch is not None
            and self._snapshot.info.upstream is not None
        )

    def _execute_pull(self, root: Path, branch: str, upstream: str) -> None:
        """Executa o pull em segundo plano e sempre recarrega o snapshot."""
        self._pull_action.setEnabled(False)
        pull_request = getattr(self, "_pull_request_id", 0) + 1
        self._pull_request_id = pull_request

        def handle_pull_success(_rid: int, new_head: object) -> None:
            def show_success(snapshot: RepositorySnapshot) -> None:
                del snapshot
                if isinstance(new_head, str):
                    self._show_commit_hint(
                        f"Pull concluído em '{branch}' a partir de "
                        f"'{upstream}' (HEAD {new_head[:7]}).",
                        KIND_TEXT_COLORS[ChangeKind.ADDED],
                    )

            self._load_repository(
                root,
                on_success=show_success,
                on_failure=show_success,
            )

        def handle_pull_failure(_rid: int, exc: Exception) -> None:
            def show_failure(_snapshot: RepositorySnapshot) -> None:
                del _snapshot
                QMessageBox.critical(
                    self,
                    "Pull não concluído",
                    str(exc),
                )

            self._load_repository(
                root,
                on_success=show_failure,
                on_failure=show_failure,
            )

        self._start_background_task(
            pull_request,
            lambda: self._service.pull_ff_only(root),
            handle_pull_success,
            handle_pull_failure,
        )

    # ------------------------------------------------------------------
    # Persistência do último repositório e dos recentes
    # ------------------------------------------------------------------
    def _persist_config(self) -> None:
        """Salva o config atual sem interromper o fluxo em caso de erro."""
        try:
            save_config(self._config, self._config_path)
        except OSError:
            pass

    def _record_repository(self, root: Path) -> None:
        """Guarda ``root`` como último aberto e cabeça dos recentes."""
        updated = self._config.with_repository(root)
        if updated == self._config:
            return
        self._config = updated
        self._persist_config()
        self._refresh_repository_shortcuts()

    def _forget_repository(self, path: Path) -> None:
        """Remove ``path`` do config (limpa o último se for ele)."""
        updated = self._config.without_repository(path)
        if updated == self._config:
            return
        self._config = updated
        self._persist_config()
        self._refresh_repository_shortcuts()

    def _forget_repository_if_stale(
        self, path: Path, exc: Exception
    ) -> None:
        """Esquece ``path`` só se ele realmente não serve mais.

        Pasta sumida ou que deixou de ser repositório sai da lista;
        falha transitória (ex.: git fora do PATH nesta máquina) não
        apaga o histórico do usuário.
        """
        if isinstance(exc, GitNotFoundError):
            return
        if isinstance(exc, NotGitRepositoryError) or not path.is_dir():
            self._forget_repository(path)

    def _restore_last_repository(self) -> None:
        """Reabre o último repositório, silenciosamente se ele sumiu."""
        last = self._config.last_repository
        if not last:
            return
        path = Path(last)
        self._load_repository(
            path,
            silent=True,
            on_failure=lambda exc: self._forget_repository_if_stale(
                path, exc
            ),
        )

    def _open_recent_repository(self, path: Path) -> None:
        """Abre um recente; se ele não existir mais, tira-o da lista."""
        self._load_repository(
            path,
            on_failure=lambda exc: self._forget_repository_if_stale(
                path, exc
            ),
        )

    def _refresh_repository_shortcuts(self) -> None:
        """Refresh recent-repository shortcuts and the Folder menu."""
        self._refresh_recent_repository_buttons()
        self._refresh_folder_menu()

    def _refresh_recent_repository_buttons(self) -> None:
        """Recria os botões de recentes do estado vazio."""
        while self._recent_layout.count():
            item = self._recent_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        recents = self._config.recent_repositories
        self._recent_container.setVisible(bool(recents))
        self._recent_buttons = []
        if not recents:
            self._apply_tab_order()
            return

        heading = QLabel("REPOSITÓRIOS RECENTES", self._recent_container)
        heading.setObjectName("BranchPopupTitle")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._recent_layout.addWidget(heading)
        for path_text in recents:
            button = QPushButton(path_text, self._recent_container)
            button.setObjectName("RecentRepositoryButton")
            button.setAutoDefault(False)
            button.setToolTip(path_text)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, p=Path(path_text): (
                    self._open_recent_repository(p)
                )
            )
            self._recent_layout.addWidget(
                button, alignment=Qt.AlignmentFlag.AlignHCenter
            )
            self._recent_buttons.append(button)
        self._apply_tab_order()

    def _refresh_folder_menu(self) -> None:
        """Rebuild folder selection and recent-repository menu actions."""
        self._folder_menu.clear()
        self._select_folder_action = self._folder_menu.addAction(
            "Select folder…"
        )
        self._select_folder_action.setToolTip(
            "Selecionar pasta de um repositório Git (Ctrl+O)"
        )
        self._select_folder_action.triggered.connect(self._select_repository)

        recents = self._config.recent_repositories
        if not recents:
            return
        self._folder_menu.addSeparator()
        recent_heading = self._folder_menu.addAction("Recent repositories")
        recent_heading.setEnabled(False)
        for path_text in recents:
            action = self._folder_menu.addAction(path_text)
            action.setToolTip(path_text)
            action.triggered.connect(
                lambda _checked=False, p=Path(path_text): (
                    self._open_recent_repository(p)
                )
            )

    def _open_settings(self) -> None:
        """Abre o diálogo de cores e aplica/salva o resultado."""
        dialog = SettingsDialog(self._config, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._apply_config(dialog.result_config(), save=True)

    def _apply_config(self, config: AppConfig, *, save: bool) -> None:
        """Aplica as cores na interface e no grafo; opcionalmente salva."""
        self._config = config
        self._accent_text = accent_text_color(config.app_primary)
        set_lane_colors(config.graph_primary, config.graph_secondary)
        self.setStyleSheet(stylesheet(config))
        focus_color = accent_text_color(config.app_primary)
        self._graph_delegate.set_focus_color(focus_color)
        self._message_delegate.set_focus_color(focus_color)
        self._commits_table.viewport().update()
        if self._commit_detail_open:
            row_index = self._commits_table.currentRow()
            if 0 <= row_index < len(self._graph_rows):
                self._set_detail_branch_pill(self._graph_rows[row_index])
        self._refresh_repository_shortcuts()
        if save:
            try:
                save_config(config, self._config_path)
            except OSError as exc:
                QMessageBox.warning(
                    self,
                    "Não foi possível salvar as configurações",
                    str(exc),
                )

    def _start_background_task(
        self,
        request_id: int,
        operation: Callable[[], _T],
        on_success: Callable[[int, _T], None],
        on_failure: Callable[[int, Exception], None],
    ) -> None:
        """Roda ``operation`` no pool global, sem bloquear a interface.

        Os sinais ficam referenciados em ``_active_task_signals`` até o
        desfecho ser entregue, para não morrerem antes do slot rodar.
        """
        task = FunctionTask(request_id, operation)
        signals = task.signals
        self._active_task_signals.add(signals)

        def handle_finished(rid: int, result: object) -> None:
            self._active_task_signals.discard(signals)
            on_success(rid, result)  # type: ignore[arg-type]

        def handle_failed(rid: int, exc: object) -> None:
            self._active_task_signals.discard(signals)
            on_failure(rid, exc)  # type: ignore[arg-type]

        signals.finished.connect(handle_finished)
        signals.failed.connect(handle_failed)
        QThreadPool.globalInstance().start(task)

    def _set_snapshot_loading(self, loading: bool) -> None:
        """Mostra/esconde o indicador e trava o que depende do snapshot.

        ``[ Selecionar pasta… ]``, ``[ Atualizar ]`` (quando já há um
        repositório) e os recentes seguem ativos de propósito: começar
        um pedido novo no meio de um carregamento é o caminho normal
        para trocar de repositório — o desfecho velho é descartado
        pelo número do pedido.
        """
        self._snapshot_loading = loading
        self._loading_bar.setVisible(loading)
        self._content.setEnabled(not loading)
        self._branch_button.setEnabled(not loading)
        self._pull_action.setEnabled(
            not loading
            and self._snapshot is not None
            and self._snapshot.info.branch is not None
            and self._snapshot.info.upstream is not None
        )
        self._refresh_action.setEnabled(self._current_path is not None)

    def _load_repository(
        self,
        path: Path,
        *,
        silent: bool = False,
        commit_limit: int | None = None,
        on_success: Callable[[RepositorySnapshot], None] | None = None,
        on_failure: Callable[[Exception], None] | None = None,
    ) -> int:
        """Carrega ``path`` em segundo plano; retorna o nº do pedido.

        Com ``silent``, falhas não mostram diálogo. ``commit_limit``
        define quantos commits pedir (padrão: o tamanho da página).
        Os callbacks só rodam se este pedido ainda for o mais recente
        quando terminar (e, no sucesso, depois de o snapshot já estar
        na tela).
        """
        self._snapshot_request_id += 1
        request_id = self._snapshot_request_id
        # Uma extensão de commits em voo pertence ao snapshot anterior.
        self._commits_request_id += 1
        limit = (
            commit_limit
            if commit_limit is not None
            else self._config.commit_page_size
        )
        # O popup de branches é do snapshot anterior; feche-o já.
        # Um diff em voo não é invalidado aqui: se este carregamento
        # falhar, o snapshot (e o painel) antigo continuam valendo e
        # o diff ainda pode chegar; se tiver sucesso, o apply fecha
        # o painel (invalidando o pedido) e a checagem de raiz no
        # desfecho do diff impede misturar repositórios.
        self._close_branch_popup()
        self._set_snapshot_loading(True)

        def handle_success(rid: int, snapshot: RepositorySnapshot) -> None:
            if rid != self._snapshot_request_id:
                return
            self._set_snapshot_loading(False)
            self._apply_snapshot(snapshot)
            if on_success is not None:
                on_success(snapshot)

        def handle_failure(rid: int, exc: Exception) -> None:
            if rid != self._snapshot_request_id:
                return
            self._set_snapshot_loading(False)
            if not silent:
                if isinstance(exc, GitNotFoundError):
                    QMessageBox.critical(
                        self, "Git não encontrado", str(exc)
                    )
                elif isinstance(exc, GitError):
                    QMessageBox.warning(
                        self,
                        "Não foi possível carregar o repositório",
                        str(exc),
                    )
                else:
                    QMessageBox.critical(
                        self,
                        "Não foi possível carregar o repositório",
                        str(exc),
                    )
            if on_failure is not None:
                on_failure(exc)

        self._start_background_task(
            request_id,
            lambda: self._service.load_snapshot(path, commit_limit=limit),
            handle_success,
            handle_failure,
        )
        return request_id

    def _apply_snapshot(self, snapshot: RepositorySnapshot) -> None:
        """Mostra ``snapshot`` na tela (thread da interface)."""
        previous_root = (
            self._snapshot.info.root if self._snapshot is not None else None
        )
        self._snapshot = snapshot
        if snapshot.info.root != previous_root:
            self._reset_commit_filters()
        self._disarm_commit_confirmation()
        self._current_path = snapshot.info.root
        self._repo_name_label.setText(snapshot.info.name)
        self._repo_name_label.setToolTip(str(snapshot.info.root))
        self._branch_label.setText(snapshot.info.branch_label)
        self._branch_label.setToolTip(snapshot.info.branch_label)
        self._branch_info.setVisible(True)
        if snapshot.info.branch:
            self._branch_button.setAccessibleName(
                f"Select branch; current branch: {snapshot.info.branch}"
            )
            self._branch_button.setToolTip(
                f"Branch atual: {snapshot.info.branch}\n"
                "Clique para selecionar outra branch (Esc fecha o popup)"
            )
        else:
            self._branch_button.setAccessibleName(
                f"Select branch; current ref: {snapshot.info.branch_label}"
            )
            self._branch_button.setToolTip(
                "HEAD destacado — clique para selecionar uma branch"
            )
        self._update_sync_badge(snapshot.info.upstream, snapshot.info.ahead, snapshot.info.behind)
        self._pull_action.setEnabled(
            not self._snapshot_loading
            and snapshot.info.branch is not None
            and snapshot.info.upstream is not None
        )
        self._refresh_action.setEnabled(True)
        self._empty_state.setVisible(False)
        self._content.setVisible(True)
        self._content_scroll.setVisible(True)
        self._populate_status(snapshot.changes)
        self._total_commits = snapshot.total_commits
        restored = self._populate_commits(snapshot.commits)
        if not restored:
            self._commits_table.scrollToTop()
        self._record_repository(snapshot.info.root)

    def _update_sync_badge(
        self, upstream: str | None, ahead: int, behind: int
    ) -> None:
        """Mostra o estado local do upstream, sem executar operações de rede."""
        if upstream is None:
            self._sync_badge.setVisible(False)
            self._sync_badge.setText("")
            self._sync_badge.setToolTip("")
            self._sync_badge.setAccessibleDescription("")
            return

        if ahead == 0 and behind == 0:
            text = "✓ sincronizado"
            tooltip = f"Sincronizado com {upstream}"
            state = "synced"
        elif behind == 0:
            text = f"↑{ahead}"
            tooltip = f"{ahead} commit{'s' if ahead != 1 else ''} para enviar em {upstream}"
            state = "ahead"
        elif ahead == 0:
            text = f"↓{behind}"
            tooltip = f"{behind} commit{'s' if behind != 1 else ''} para receber em {upstream}"
            state = "behind"
        else:
            text = f"↑{ahead} ↓{behind}"
            tooltip = (
                f"{ahead} commit{'s' if ahead != 1 else ''} para enviar, "
                f"{behind} para receber em {upstream}"
            )
            state = "diverged"

        self._sync_badge.setText(text)
        self._sync_badge.setToolTip(tooltip)
        self._sync_badge.setAccessibleName(f"Estado de sincronização: {text}")
        self._sync_badge.setAccessibleDescription(tooltip)
        self._sync_badge.setProperty("syncState", state)
        self._sync_badge.style().unpolish(self._sync_badge)
        self._sync_badge.style().polish(self._sync_badge)
        self._sync_badge.setVisible(True)

    # ------------------------------------------------------------------
    # Card de arquivos alterados
    # ------------------------------------------------------------------
    def _populate_status(self, changes: tuple[FileChange, ...]) -> None:
        self._status_changes = changes
        self._status_compact = self._status_rows_compact()
        # Memoriza o arquivo atual para recolocá-lo após o reload
        # (ex.: Enter preparou/despreparou e o cursor não se perde).
        current_item = self._status_list.currentItem()
        current_change = (
            current_item.data(Qt.ItemDataRole.UserRole)
            if current_item is not None
            else None
        )
        restore_path = (
            current_change.path
            if isinstance(current_change, FileChange)
            else None
        )
        self._status_list.clear()
        self._status_count_chip.setText(str(len(changes)))
        self._status_clean_label.setVisible(not changes)
        self._status_list.setVisible(bool(changes))
        has_separator = any(c.is_staged for c in changes) and any(
            not c.is_staged for c in changes
        )
        self._status_list.setFixedHeight(
            len(changes) * 34 + (12 if has_separator else 0)
        )

        # Preparados primeiro (ordem estável dentro de cada grupo),
        # separados dos não-preparados por uma linha.
        ordered_changes = sorted(changes, key=lambda change: not change.is_staged)
        previous_was_staged = False
        for change in ordered_changes:
            if previous_was_staged and not change.is_staged:
                self._add_status_separator()
            previous_was_staged = change.is_staged
            item = QListWidgetItem(self._status_list)
            item.setSizeHint(QSize(0, 34))
            item.setData(Qt.ItemDataRole.UserRole, change)
            item.setToolTip(
                f"{change.display_path}\n"
                f"staged: {change.index_status}  •  "
                f"working tree: {change.worktree_status}"
            )
            self._status_list.addItem(item)
            self._status_list.setItemWidget(item, self._make_change_row(change))

        if restore_path is not None:
            for index in range(self._status_list.count()):
                item = self._status_list.item(index)
                data = (
                    item.data(Qt.ItemDataRole.UserRole)
                    if item is not None
                    else None
                )
                if isinstance(data, FileChange) and data.path == restore_path:
                    self._status_list.setCurrentRow(index)
                    break

        self._update_commit_hint()

    def _add_status_separator(self) -> None:
        """Linha divisória entre arquivos preparados e não-preparados."""
        item = QListWidgetItem(self._status_list)
        item.setSizeHint(QSize(0, 12))
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setToolTip("")

        container = QWidget(self._status_list)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 5, 6, 5)
        line = QFrame(container)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {BORDER}; border: none;")
        layout.addWidget(line)

        self._status_list.addItem(item)
        self._status_list.setItemWidget(item, container)

    def _make_change_row(self, change: FileChange) -> QWidget:
        kind = change.kind
        # 100% preparado: texto verde e fundo padrão (sem o tint do tipo).
        fully_prepared = change.is_staged and change.worktree_status == " "

        row = QWidget(self._status_list)
        row.setObjectName("ChangeRow")
        # Fundo verde (adicionado) / vermelho (removido) via QSS em theme.py;
        # "P" não tem regra -> fundo padrão do card.
        row.setProperty("changeKind", "P" if fully_prepared else kind.value)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(10)

        badge = QLabel(KIND_SYMBOLS[kind], row)
        badge.setObjectName("StatusBadge")
        badge.setProperty("statusKind", kind.value)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedWidth(26)
        badge.style().unpolish(badge)
        badge.style().polish(badge)

        path_label = QLabel(change.display_path, row)
        path_label.setMinimumWidth(0)
        path_label.setToolTip(change.display_path)
        if fully_prepared:
            path_label.setStyleSheet(
                f"color: {KIND_TEXT_COLORS[ChangeKind.ADDED]};"
            )
        elif kind is ChangeKind.MODIFIED:
            # Alterados: caminho em azul (o símbolo "/" também é azul).
            path_label.setStyleSheet(
                f"color: {KIND_TEXT_COLORS[ChangeKind.MODIFIED]};"
            )

        xy_label = QLabel(change.xy_code, row)
        xy_label.setObjectName("Faint")
        xy_label.setFont(QFont(MONO_FONT, 10))
        xy_label.setToolTip(" staged | working tree")

        layout.addWidget(badge)
        layout.addWidget(path_label, stretch=1)
        layout.addWidget(xy_label)

        if self._status_compact:
            overflow_button = QPushButton("[ ⋯ ]", row)
            overflow_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            overflow_button.setAutoDefault(False)
            overflow_button.setStyleSheet("padding: 2px 8px;")
            overflow_button.setToolTip("Mais ações para este arquivo")
            overflow_button.setAccessibleName(
                "Mais ações para este arquivo"
            )
            overflow_button.clicked.connect(
                lambda _checked=False, ch=change, b=overflow_button: (
                    self._show_change_row_menu(b, ch)
                )
            )
            layout.addWidget(overflow_button)
            return row

        open_button, folder_button = self._make_open_buttons(
            row, change.path, kind
        )
        layout.addWidget(open_button)
        layout.addWidget(folder_button)

        unstage_only = fully_prepared
        toggle_button = QPushButton(
            "[ Despreparar ]" if unstage_only else "[ Preparar ]", row
        )
        # Mouse apenas: pelo teclado, Enter na lista alterna preparar.
        toggle_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        toggle_button.setAutoDefault(False)
        toggle_button.setStyleSheet("padding: 2px 8px;")
        toggle_button.setToolTip(
            "Desprepara este arquivo (git restore --staged)"
            if unstage_only
            else "Prepara este arquivo (git add)"
        )
        toggle_button.clicked.connect(
            lambda _checked=False, ch=change: self._toggle_file_prepared(ch)
        )
        layout.addWidget(toggle_button)
        return row

    def _show_change_row_menu(self, anchor: QWidget, change: FileChange) -> None:
        """Menu ⋯ da linha compacta: mesmas ações dos botões da linha larga."""
        menu = QMenu(anchor)
        fully_prepared = (
            change.is_staged and change.worktree_status == " "
        )
        open_action = QAction("Abrir", menu)
        open_action.triggered.connect(
            lambda _checked=False, ch=change: self._open_file_change(
                ch.path, ch.kind
            )
        )
        folder_action = QAction("Pasta", menu)
        folder_action.triggered.connect(
            lambda _checked=False, ch=change: self._open_change_folder(
                ch.path
            )
        )
        toggle_action = QAction(
            "Despreparar" if fully_prepared else "Preparar", menu
        )
        toggle_action.triggered.connect(
            lambda _checked=False, ch=change: self._toggle_file_prepared(ch)
        )
        menu.addAction(open_action)
        menu.addAction(folder_action)
        menu.addSeparator()
        menu.addAction(toggle_action)
        anchor_pos = anchor.mapToGlobal(QPoint(0, anchor.height()))
        menu.exec(anchor_pos)

    def _make_open_buttons(
        self, parent: QWidget, path: str, kind: ChangeKind
    ) -> tuple[QPushButton, QPushButton]:
        """Botões [ Abrir ] e [ Pasta ] para uma linha de arquivo."""
        open_button = QPushButton("[ Abrir ]", parent)
        # Mouse apenas: não entram na tabulação (ver _apply_tab_order).
        open_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        open_button.setAutoDefault(False)
        open_button.setStyleSheet("padding: 2px 8px;")
        if kind is ChangeKind.DELETED:
            open_button.setToolTip(
                "Arquivo removido — abre a pasta que o continha"
            )
        else:
            open_button.setToolTip(
                "Escolha um aplicativo gráfico instalado para abrir este arquivo"
            )
        open_button.clicked.connect(
            lambda _checked=False, p=path, k=kind: self._open_file_change(p, k)
        )

        folder_button = QPushButton("[ Pasta ]", parent)
        folder_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        folder_button.setAutoDefault(False)
        folder_button.setStyleSheet("padding: 2px 8px;")
        folder_button.setToolTip(
            "Abre a pasta que contém o arquivo no gerenciador de arquivos"
        )
        folder_button.clicked.connect(
            lambda _checked=False, p=path: self._open_change_folder(p)
        )
        return open_button, folder_button

    def _on_status_item_double_clicked(self, item: QListWidgetItem) -> None:
        change = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(change, FileChange):
            self._open_file_change(change.path, change.kind)

    def _choose_file_application(
        self, target: Path
    ) -> tuple[GraphicalApplication | None, bool, str | None]:
        """Resolve a saved default or present the MIME-aware app chooser."""
        suffix = target.suffix.lower()
        extension = suffix if len(suffix) > 1 else None
        if extension is not None:
            saved_id = self._config.extension_app_defaults.get(extension)
            if saved_id:
                saved_application = resolve_graphical_application(saved_id)
                if saved_application is not None:
                    return saved_application, False, extension

        mime = QMimeDatabase().mimeTypeForFile(
            target.name,
            QMimeDatabase.MatchMode.MatchExtension,
        )
        mime_name = mime.name()
        mime_ancestors = mime.allAncestors()
        if mime.isDefault() or mime_name == OCTET_STREAM_MIME:
            applications = discover_graphical_applications(
                mime_name, mime_ancestors, include_generic=True
            )
            notice = (
                "O tipo deste arquivo é desconhecido. A lista mostra todos "
                "os aplicativos gráficos instalados."
            )
        else:
            applications = discover_graphical_applications(
                mime_name, mime_ancestors
            )
            notice = ""
            if not applications:
                applications = discover_graphical_applications(
                    mime_name, mime_ancestors, include_generic=True
                )
                notice = (
                    f"Nenhum aplicativo instalado declara suporte a "
                    f"{mime_name}. A lista mostra todos os aplicativos "
                    f"gráficos instalados."
                )
        if not applications:
            notice = f"{notice} Nenhum aplicativo gráfico instalado foi encontrado."

        dialog = ApplicationChooserDialog(
            applications, extension, notice, self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None, False, extension
        return (
            dialog.selected_application,
            dialog.remember_selection,
            extension,
        )

    def _open_file_change(self, relative_path: str, kind: ChangeKind) -> None:
        """Choose or reuse a graphical app; absent files open their folder."""
        if self._snapshot is None:
            return
        root = self._snapshot.info.root
        target = root / relative_path
        if (
            kind is ChangeKind.DELETED
            or not target.exists()
            or (target.is_dir() and not target.is_symlink())
        ):
            self._open_change_folder(relative_path)
            return

        application, remember, extension = self._choose_file_application(target)
        if application is None:
            return
        if remember and extension is not None:
            defaults = dict(self._config.extension_app_defaults)
            defaults[extension] = application.desktop_id
            self._apply_config(
                replace(self._config, extension_app_defaults=defaults),
                save=True,
            )
        try:
            open_file(root, relative_path, application)
        except OpenError as exc:
            QMessageBox.warning(
                self, "Não foi possível abrir o arquivo", str(exc)
            )

    def _open_change_folder(self, relative_path: str) -> None:
        """Abre a pasta que contém o arquivo no gerenciador de arquivos."""
        if self._snapshot is None:
            return
        try:
            open_folder(self._snapshot.info.root, relative_path)
        except OpenError as exc:
            QMessageBox.warning(
                self, "Não foi possível abrir a pasta", str(exc)
            )

    def _toggle_file_prepared(self, change: FileChange) -> None:
        """Prepara (ou desprepara, se já estiver só staged) um arquivo."""
        if self._snapshot is None or self._snapshot_loading:
            return
        root = self._snapshot.info.root
        unstage_only = change.is_staged and change.worktree_status == " "

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if unstage_only:
                self._service.unstage_changes(root, (change,))
            else:
                self._service.stage_changes(root, (change,))
        except GitError as exc:
            action = "despreparar" if unstage_only else "preparar"
            QMessageBox.critical(
                self, f"Não foi possível {action} o arquivo", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(root)

    # ------------------------------------------------------------------
    # Envio do commit (caixa de mensagem + [ Commit ], em dois passos)
    # ------------------------------------------------------------------
    def _staged_changes(self) -> tuple[FileChange, ...]:
        if self._snapshot is None:
            return ()
        return tuple(c for c in self._snapshot.changes if c.is_staged)

    def _current_branch_description(self) -> str:
        """Branch atual, ou ``HEAD destacado @ hash`` se destacado."""
        if self._snapshot is None:
            return ""
        info = self._snapshot.info
        if info.branch:
            return info.branch
        if info.head_hash:
            return f"HEAD destacado @ {info.head_hash[:7]}"
        return info.branch_label

    def _show_commit_hint(self, text: str, color: str | None = None) -> None:
        self._commit_hint_label.setText(text)
        self._commit_hint_label.setStyleSheet(
            f"color: {color};" if color else ""
        )

    def _update_commit_hint(self) -> None:
        """Dica padrão conforme preparados/total e estado do [ Commit ]."""
        if self._snapshot is None:
            self._send_button.setEnabled(False)
            self._show_commit_hint(
                "Selecione um repositório para enviar commits."
            )
            return

        changes = self._snapshot.changes
        staged = self._staged_changes()
        desc = self._current_branch_description()
        self._send_button.setEnabled(
            bool(changes) and not self._snapshot_loading
        )
        if not changes:
            self._show_commit_hint(
                f"Nenhuma alteração para enviar (branch: {desc})."
            )
        elif staged:
            noun = (
                "arquivo preparado"
                if len(staged) == 1
                else "arquivos preparados"
            )
            self._show_commit_hint(
                f"{len(staged)} {noun} — [ Commit ] comita só eles "
                f"(branch: {desc})."
            )
        else:
            noun = "alteração" if len(changes) == 1 else "alterações"
            self._show_commit_hint(
                f"Nenhum arquivo preparado — [ Commit ] faz git add . "
                f"e comita {'a' if len(changes) == 1 else 'as'} "
                f"{len(changes)} {noun} (branch: {desc})."
            )

    def _disarm_commit_confirmation(self) -> None:
        self._commit_armed = False
        self._send_button.setText("[ Commit ]")
        self._update_commit_hint()

    def _on_commit_message_changed(self, _text: str) -> None:
        if self._commit_armed:
            self._disarm_commit_confirmation()

    def _request_send_commit(self) -> None:
        """Primeiro passo arma; o segundo (Enter/clique) executa."""
        if self._snapshot is None or self._snapshot_loading:
            return

        message = self._commit_message_edit.text().strip()
        if not self._snapshot.changes:
            self._commit_armed = False
            self._send_button.setText("[ Commit ]")
            self._show_commit_hint("Nada para enviar: nenhuma alteração.")
            return
        if not message:
            self._commit_armed = False
            self._send_button.setText("[ Commit ]")
            self._show_commit_hint(
                "Digite a mensagem do commit antes de enviar.",
                self._accent_text,
            )
            self._commit_message_edit.setFocus()
            return

        staged = self._staged_changes()
        if not self._commit_armed:
            self._commit_armed = True
            self._send_button.setText("[ Confirmar? ]")
            if staged:
                description = (
                    f"do {len(staged)} arquivo preparado"
                    if len(staged) == 1
                    else f"dos {len(staged)} arquivos preparados"
                )
            else:
                noun = (
                    "alteração" if len(self._snapshot.changes) == 1 else "alterações"
                )
                description = (
                    f"de {'a' if len(self._snapshot.changes) == 1 else 'as'} "
                    f"{len(self._snapshot.changes)} {noun} (git add .)"
                )
            desc = self._current_branch_description()
            if self._snapshot.info.branch:
                location = f" na branch '{desc}'"
            else:
                location = " no HEAD destacado"
            self._show_commit_hint(
                f"Confirmar envio {description} com '{message}'"
                f"{location}? "
                "Pressione Enter de novo ou clique em [ Confirmar? ].",
                self._accent_text,
            )
            return

        self._execute_commit(message, staged_only=bool(staged))

    def _execute_commit(self, message: str, *, staged_only: bool) -> None:
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error: GitError | None = None
        new_hash = ""
        try:
            if staged_only:
                new_hash = self._service.commit_staged(root, message)
            else:
                new_hash = self._service.commit_all(root, message)
        except GitError as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()

        if error is not None:
            self._disarm_commit_confirmation()
            QMessageBox.critical(self, "Falha ao enviar o commit", str(error))
            return

        self._commit_message_edit.clear()
        self._load_repository(
            root,
            on_success=lambda _snapshot: self._show_commit_hint(
                f"Commit {new_hash[:7]} criado: {message}",
                KIND_TEXT_COLORS[ChangeKind.ADDED],
            ),
        )

    # ------------------------------------------------------------------
    # Seletor de branches (popup do botão do topo)
    # ------------------------------------------------------------------
    @staticmethod
    def _popup_scroll_area(
        container: QWidget,
        *,
        width: int | None = None,
        max_height: int = 320,
    ) -> QScrollArea:
        """Área rolável do popup, com altura limitada a ``max_height``."""
        scroll = QScrollArea(container.parentWidget())
        scroll.setObjectName("BranchPopupScroll")
        scroll.setWidget(container)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        hint = container.sizeHint()
        capped = hint.height() > max_height
        scroll_width = (
            width
            if width is not None
            else hint.width() + (14 if capped else 0)
        )
        scroll.setFixedSize(
            scroll_width, min(hint.height(), max_height)
        )
        return scroll

    def _show_branch_popup(self) -> None:
        """Abre (ou fecha, se já aberto) o popup de branches locais."""
        if self._branch_popup is not None and (
            self._branch_popup.isVisible()
        ):
            self._close_branch_popup()
            return
        self._close_branch_popup()
        if self._snapshot is None or self._snapshot_loading:
            return

        snapshot = self._snapshot
        info = snapshot.info
        current = info.branch
        branches = snapshot.branches
        remote_branches = getattr(snapshot, "remote_branches", ())
        others = [name for name in branches if name != current]

        popup = QWidget(self, Qt.WindowType.Popup)
        popup.setObjectName("BranchPopup")
        outer = QHBoxLayout(popup)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        outer.addLayout(left)

        title = QLabel("BRANCHES LOCAIS", popup)
        title.setObjectName("BranchPopupTitle")
        left.addWidget(title)

        if info.is_detached:
            hint = QLabel(
                "HEAD destacado — selecione uma branch para "
                "voltar a ela.",
                popup,
            )
            hint.setObjectName("BranchPopupHint")
            hint.setWordWrap(True)
            hint.setFixedWidth(260)
            left.addWidget(hint)

        # A lista de branches rola dentro do popup: sem limite de altura,
        # um repositório com muitas branches estouraria a tela.
        branches_container = QWidget(popup)
        branches_layout = QVBoxLayout(branches_container)
        branches_layout.setContentsMargins(0, 0, 0, 0)
        branches_layout.setSpacing(8)

        if not branches:
            empty = QLabel("Nenhuma branch local ainda.", popup)
            empty.setObjectName("Muted")
            branches_layout.addWidget(empty)

        for branch in branches:
            is_current = branch == current
            row = QHBoxLayout()
            row.setSpacing(6)

            name_button = QPushButton(
                ("✓ " if is_current else "  ") + branch, popup
            )
            name_button.setObjectName("BranchRowName")
            name_button.setToolTip(
                "Branch atual"
                if is_current
                else f"Tornar '{branch}' a branch atual"
            )
            name_button.setEnabled(not is_current)
            name_button.clicked.connect(
                lambda _checked=False, b=branch: (
                    self._checkout_branch(b)
                )
            )
            row.addWidget(name_button)

            if is_current:
                current_label = QLabel("atual", popup)
                current_label.setObjectName("Faint")
                row.addWidget(current_label)
            row.addStretch(1)

            rename_button = QPushButton("[ Renomear ]", popup)
            rename_button.setStyleSheet("padding: 2px 8px;")
            rename_button.setToolTip(
                f"Renomear '{branch}' (git branch -m)"
            )
            rename_button.clicked.connect(
                lambda _checked=False, b=branch: (
                    self._rename_branch(b)
                )
            )
            row.addWidget(rename_button)

            if not is_current:
                remove_button = QPushButton("[ Remover ]", popup)
                remove_button.setStyleSheet("padding: 2px 8px;")
                remove_button.setToolTip(
                    f"Remover '{branch}' (git branch -d, "
                    "só se já incorporada)"
                )
                remove_button.clicked.connect(
                    lambda _checked=False, b=branch: (
                        self._remove_branch(b)
                    )
                )
                row.addWidget(remove_button)

            branches_layout.addLayout(row)

        remote_title = QLabel("REMOTAS", branches_container)
        remote_title.setObjectName("BranchPopupTitle")
        branches_layout.addWidget(remote_title)
        if not remote_branches:
            remote_empty = QLabel(
                "Nenhuma branch remota disponível. Use buscar para atualizar.",
                branches_container,
            )
            remote_empty.setObjectName("Muted")
            remote_empty.setWordWrap(True)
            branches_layout.addWidget(remote_empty)
        for remote_branch in remote_branches:
            local_name = remote_branch.partition("/")[2]
            is_current = local_name == current
            remote_button = QPushButton(
                ("✓ " if is_current else "↳ ") + remote_branch,
                branches_container,
            )
            remote_button.setObjectName("BranchRowName")
            remote_button.setToolTip(
                f"Selecionar '{remote_branch}'"
                + (
                    f" usando a branch local '{local_name}'"
                    if local_name in branches
                    else f" criando '{local_name}' com tracking"
                )
            )
            remote_button.setEnabled(not is_current)
            remote_button.clicked.connect(
                lambda _checked=False, b=remote_branch: (
                    self._checkout_remote_branch(b)
                )
            )
            branches_layout.addWidget(remote_button)

        left.addWidget(self._popup_scroll_area(branches_container))

        separator = QFrame(popup)
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        separator.setStyleSheet(
            f"background-color: {BORDER}; border: none;"
        )
        left.addWidget(separator)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        new_button = QPushButton("[ Nova branch… ]", popup)
        if info.head_hash is None:
            new_button.setEnabled(False)
            new_button.setToolTip("Repositório sem commits ainda")
        else:
            new_button.setToolTip(
                "Cria e seleciona uma nova branch"
            )
        new_button.clicked.connect(self._create_branch_flow)
        actions.addWidget(new_button)

        fetch_button = QPushButton("[ Buscar remotas… ]", popup)
        fetch_button.setToolTip(
            "Confirma e busca atualizações de todos os remotos "
            "em segundo plano"
        )
        fetch_button.setEnabled(not self._fetching)
        fetch_button.clicked.connect(self._request_fetch)
        actions.addWidget(fetch_button)
        actions.addStretch(1)

        merge_button = QPushButton("[ Fazer merge… ]", popup)
        if current is None:
            merge_button.setEnabled(False)
            merge_button.setToolTip(
                "Selecione uma branch antes de fazer merge"
            )
        elif not others:
            merge_button.setEnabled(False)
            merge_button.setToolTip(
                "Nenhuma outra branch local para mesclar"
            )
        else:
            merge_button.setToolTip(
                "Lista as outras branches para mesclar na atual"
            )
        merge_button.clicked.connect(self._toggle_merge_panel)
        actions.addWidget(merge_button)

        left.addLayout(actions)

        merge_separator = QFrame(popup)
        merge_separator.setFrameShape(QFrame.Shape.VLine)
        merge_separator.setFixedWidth(1)
        merge_separator.setStyleSheet(
            f"background-color: {BORDER}; border: none;"
        )
        merge_separator.setVisible(False)
        outer.addWidget(merge_separator)

        merge_panel = QWidget(popup)
        merge_outer = QVBoxLayout(merge_panel)
        merge_outer.setContentsMargins(0, 0, 0, 0)
        merge_outer.setSpacing(8)
        if current is not None:
            merge_title = QLabel(
                f"MERGE PARA '{current}'", merge_panel
            )
            merge_title.setObjectName("BranchPopupTitle")
            merge_outer.addWidget(merge_title)
            # As origens do merge também rolam, pelo mesmo motivo.
            merge_container = QWidget(merge_panel)
            merge_layout = QVBoxLayout(merge_container)
            merge_layout.setContentsMargins(0, 0, 0, 0)
            merge_layout.setSpacing(8)
            for other in others:
                merge_row_button = QPushButton(other, merge_panel)
                merge_row_button.setObjectName("BranchRowName")
                merge_row_button.setToolTip(
                    f"Fazer merge de '{other}' em '{current}'"
                )
                merge_row_button.clicked.connect(
                    lambda _checked=False, b=other: (
                        self._merge_branch_flow(b)
                    )
                )
                merge_layout.addWidget(merge_row_button)
            merge_hint = QLabel(
                "A origem é mesclada na branch atual.",
                merge_panel,
            )
            merge_hint.setObjectName("BranchPopupHint")
            merge_hint.setWordWrap(True)
            merge_hint.setFixedWidth(180)
            merge_layout.addWidget(merge_hint)
            merge_outer.addWidget(
                self._popup_scroll_area(merge_container)
            )
        merge_panel.setVisible(False)
        outer.addWidget(merge_panel)

        self._branch_popup = popup
        self._merge_panel = merge_panel
        self._merge_separator = merge_separator
        # Esc fecha o popup mesmo com foco num botão dele (ver eventFilter).
        popup.installEventFilter(self)
        for button in popup.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.installEventFilter(self)

        popup.adjustSize()
        button = self._branch_button
        pos = button.mapToGlobal(QPoint(0, button.height() + 4))
        x = pos.x()
        y = pos.y()
        screen = QApplication.screenAt(pos)
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = min(x, avail.right() - popup.width() + 8)
            x = max(x, avail.left() + 8)
            if y + popup.height() > avail.bottom():
                above_y = (
                    button.mapToGlobal(QPoint(0, 0)).y()
                    - popup.height()
                    - 4
                )
                if above_y >= avail.top() + 8:
                    y = above_y
                else:
                    y = min(
                        y, avail.bottom() - popup.height() + 8
                    )
                    y = max(y, avail.top() + 8)
            else:
                y = min(y, avail.bottom() - popup.height() + 8)
                y = max(y, avail.top() + 8)
        popup.move(x, y)
        popup.show()

    def _close_branch_popup(self) -> None:
        """Fecha o popup de branches e limpa as referências."""
        if self._branch_popup is not None:
            self._branch_popup.close()
            self._branch_popup.deleteLater()
        self._branch_popup = None
        self._merge_panel = None
        self._merge_separator = None

    def _toggle_merge_panel(self) -> None:
        """Mostra/oculta o painel lateral de merge do popup."""
        if self._merge_panel is None or self._branch_popup is None:
            return
        visible = not self._merge_panel.isVisible()
        self._merge_panel.setVisible(visible)
        if self._merge_separator is not None:
            self._merge_separator.setVisible(visible)
        self._branch_popup.adjustSize()

    def _checkout_branch(self, branch: str) -> None:
        """Troca para ``branch`` (os próximos commits vão para ela)."""
        self._close_branch_popup()
        if self._snapshot is None:
            return
        if branch == self._snapshot.info.branch:
            return
        root = self._snapshot.info.root

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error: GitError | None = None
        try:
            self._service.checkout_branch(root, branch)
        except GitError as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()

        # Recarrega antes do diálogo para refletir o estado real: o
        # erro do checkout só aparece quando o reload termina.
        def show_checkout_error(_result: object) -> None:
            if error is not None:
                QMessageBox.critical(
                    self, "Não foi possível trocar de branch", str(error)
                )

        self._load_repository(
            root, on_success=show_checkout_error, on_failure=show_checkout_error
        )

    def _checkout_remote_branch(self, remote_branch: str) -> None:
        """Seleciona a branch local rastreada pela ref remota escolhida."""
        self._close_branch_popup()
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error: GitError | None = None
        try:
            self._service.checkout_remote_branch(root, remote_branch)
        except GitError as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()

        def show_checkout_error(_result: object) -> None:
            if error is not None:
                QMessageBox.critical(
                    self,
                    "Não foi possível trocar para a branch remota",
                    str(error),
                )

        self._load_repository(
            root, on_success=show_checkout_error, on_failure=show_checkout_error
        )

    def _create_branch_flow(self) -> None:
        """Pede o nome, cria a branch e já a seleciona."""
        self._close_branch_popup()
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        name, accepted = QInputDialog.getText(
            self,
            "Nova branch",
            "Nome da nova branch\n(ela será criada e selecionada):",
            QLineEdit.EchoMode.Normal,
            "",
        )
        if not accepted or not name.strip():
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            created = self._service.create_branch(root, name)
        except GitError as exc:
            QMessageBox.critical(
                self, "Não foi possível criar a branch", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(
            root,
            on_success=lambda _snapshot: self._show_commit_hint(
                f"Branch '{created}' criada e selecionada.",
                KIND_TEXT_COLORS[ChangeKind.ADDED],
            ),
        )

    def _rename_branch(self, old: str) -> None:
        """Pede o nome novo e renomeia a branch (``git branch -m``)."""
        self._close_branch_popup()
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        new_name, accepted = QInputDialog.getText(
            self,
            "Renomear branch",
            f"Novo nome para '{old}':",
            QLineEdit.EchoMode.Normal,
            old,
        )
        if not accepted:
            return
        new_name = new_name.strip()
        if not new_name or new_name == old:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._service.rename_branch(root, old, new_name)
        except GitError as exc:
            QMessageBox.critical(
                self, "Não foi possível renomear a branch", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(root)

    def _remove_branch(self, branch: str) -> None:
        """Confirma e remove a branch (``git branch -d``, seguro)."""
        self._close_branch_popup()
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        answer = QMessageBox.question(
            self,
            "Remover branch",
            f"Remover a branch '{branch}'?\n\n"
            "Só branches já incorporadas a outra podem ser "
            "removidas (git branch -d); se houver commits não "
            "incorporados, o Git vai recusar.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._service.delete_branch(root, branch)
        except GitError as exc:
            QMessageBox.critical(
                self, "Não foi possível remover a branch", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(root)

    def _merge_branch_flow(self, source: str) -> None:
        """Confirma e faz merge de ``source`` na branch atual."""
        self._close_branch_popup()
        if self._snapshot is None:
            return
        target = self._snapshot.info.branch
        if target is None:
            return
        root = self._snapshot.info.root
        head_before = self._snapshot.info.head_hash

        answer = QMessageBox.question(
            self,
            "Fazer merge",
            f"Fazer merge de '{source}' em '{target}'?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error: GitError | None = None
        new_head = ""
        try:
            new_head = self._service.merge_branch(root, source)
        except GitError as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()

        def show_merge_outcome(_result: object) -> None:
            """Mostra o desfecho do merge depois do reload terminar."""
            if error is not None:
                QMessageBox.critical(
                    self,
                    "Merge não concluído",
                    f"{error}\n\n"
                    "Se houve conflitos, eles ficaram marcados nos "
                    "arquivos: resolva-os e envie o commit pela caixa "
                    "de mensagem.",
                )
                return

            if new_head == head_before:
                self._show_commit_hint(
                    f"'{source}' já estava incorporada em '{target}' "
                    "— nada para mesclar.",
                    TEXT_MUTED,
                )
            else:
                self._show_commit_hint(
                    f"Merge de '{source}' em '{target}' concluído "
                    f"({new_head[:7]}).",
                    KIND_TEXT_COLORS[ChangeKind.ADDED],
                )

        self._load_repository(
            root, on_success=show_merge_outcome, on_failure=show_merge_outcome
        )

    # ------------------------------------------------------------------
    # Card/tabela de commits (com grafo)
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Busca e filtros de commits
    # ------------------------------------------------------------------
    def _toggle_filter_panel(self, checked: bool) -> None:
        self._update_filter_panel_layout()
        self._commit_filter_panel.setVisible(checked)

    def _on_commit_date_filter_toggled(self, _checked: bool) -> None:
        self._commit_date_from_edit.setEnabled(
            self._commit_date_from_check.isChecked()
        )
        self._commit_date_to_edit.setEnabled(
            self._commit_date_to_check.isChecked()
        )
        self._apply_commit_filters()

    def _reset_commit_filters(self) -> None:
        """Volta busca e filtros ao estado neutro (sem disparar filtragem)."""
        self._updating_filters = True
        try:
            self._commit_search_edit.clear()
            self._branch_filter_combo.setCurrentIndex(0)
            self._commit_date_from_check.setChecked(False)
            self._commit_date_to_check.setChecked(False)
            self._commit_date_from_edit.setEnabled(False)
            self._commit_date_to_edit.setEnabled(False)
            self._filters_toggle_button.setChecked(False)
            self._commit_filter_panel.setVisible(False)
        finally:
            self._updating_filters = False

    def _clear_commit_filters(self) -> None:
        """[ Limpar ]: restaura a lista completa carregada."""
        self._reset_commit_filters()
        self._apply_commit_filters()

    def _refresh_branch_filter_options(self) -> None:
        """Atualiza o combo de branches preservando a seleção válida."""
        branches = self._snapshot.branches if self._snapshot is not None else ()
        current = self._branch_filter_combo.currentData()
        self._branch_filter_combo.blockSignals(True)
        try:
            self._branch_filter_combo.clear()
            self._branch_filter_combo.addItem("Todas as branches", None)
            for branch in branches:
                self._branch_filter_combo.addItem(branch, branch)
            index = self._branch_filter_combo.findData(current)
            self._branch_filter_combo.setCurrentIndex(max(index, 0))
        finally:
            self._branch_filter_combo.blockSignals(False)

    def _update_filter_date_bounds(self) -> None:
        """Datas padrão dos filtros = menor/maior data dos commits carregados."""
        if not self._all_commits:
            return
        dates = [commit.date.date() for commit in self._all_commits]
        earliest, latest = min(dates), max(dates)
        self._updating_filters = True
        try:
            if not self._commit_date_from_check.isChecked():
                self._commit_date_from_edit.setDate(
                    QDate(earliest.year, earliest.month, earliest.day)
                )
            if not self._commit_date_to_check.isChecked():
                self._commit_date_to_edit.setDate(
                    QDate(latest.year, latest.month, latest.day)
                )
        finally:
            self._updating_filters = False

    def _commit_filters_active(self) -> bool:
        return (
            bool(self._commit_search_edit.text().strip())
            or self._branch_filter_combo.currentData() is not None
            or self._commit_date_from_check.isChecked()
            or self._commit_date_to_check.isChecked()
        )

    def _filtered_commits(self) -> tuple[CommitInfo, ...]:
        """Aplica busca (mensagem/hash/autor) + branch + período juntos."""
        commits = self._all_commits
        if not self._commit_filters_active():
            return commits
        query = self._commit_search_edit.text().strip().casefold()
        branch = self._branch_filter_combo.currentData()
        date_from = (
            self._commit_date_from_edit.date().toPython()
            if self._commit_date_from_check.isChecked()
            else None
        )
        date_to = (
            self._commit_date_to_edit.date().toPython()
            if self._commit_date_to_check.isChecked()
            else None
        )

        reachable: set[str] | None = None
        if branch is not None:
            # Mesmo critério de `git log <branch>`: commits alcançáveis
            # a partir da ponta da branch, dentro do que foi carregado.
            by_hash = {commit.hash: commit for commit in commits}
            reachable = set()
            stack = [
                commit.hash for commit in commits if branch in commit.branches
            ]
            while stack:
                commit_hash = stack.pop()
                if commit_hash in reachable:
                    continue
                commit = by_hash.get(commit_hash)
                if commit is None:
                    continue
                reachable.add(commit_hash)
                stack.extend(commit.parents)

        filtered: list[CommitInfo] = []
        for commit in commits:
            if reachable is not None and commit.hash not in reachable:
                continue
            if query and not any(
                query in field.casefold()
                for field in (
                    commit.subject,
                    commit.hash,
                    commit.author_name,
                    commit.author_email,
                )
            ):
                continue
            if date_from is not None or date_to is not None:
                commit_date = commit.date.date()
                if date_from is not None and commit_date < date_from:
                    continue
                if date_to is not None and commit_date > date_to:
                    continue
            filtered.append(commit)
        return tuple(filtered)

    def _apply_commit_filters(self, *_args: object) -> None:
        if self._updating_filters:
            return
        restored = self._render_commits(self._filtered_commits())
        if not restored:
            self._commits_table.scrollToTop()

    def _populate_commits(self, commits: tuple[CommitInfo, ...]) -> bool:
        self._all_commits = commits
        self._refresh_branch_filter_options()
        self._update_filter_date_bounds()
        return self._render_commits(self._filtered_commits())

    def _update_commit_pager(self) -> None:
        """Mostra o rodapé só quando ainda há histórico não carregado."""
        loaded = len(self._all_commits)
        total = max(self._total_commits, loaded)
        partial = total > loaded
        self._commit_pager.setVisible(partial)
        if not partial:
            return
        remaining = total - loaded
        next_page = min(self._config.commit_page_size, remaining)
        self._commit_pager_label.setText(
            f"Histórico parcial: {loaded} de {total} commits carregados."
        )
        self._load_more_button.setText(f"[ Carregar mais {next_page} ]")
        self._load_more_button.setToolTip(
            f"Busca os próximos {next_page} commits, em ordem, "
            "sem repetir nenhum"
        )
        busy = self._snapshot_loading
        self._load_more_button.setEnabled(not busy)
        self._load_all_button.setEnabled(not busy)

    def _load_more_commits(self, *, load_all: bool) -> None:
        """Busca a próxima página (ou todo o histórico) em segundo plano."""
        if self._current_path is None or self._snapshot is None:
            return
        root = self._current_path
        already = len(self._all_commits)
        total = max(self._total_commits, already)
        page_size = self._config.commit_page_size

        if load_all:
            target = total
            if total > MAX_LOAD_ALL_COMMITS:
                limit_text = str(MAX_LOAD_ALL_COMMITS).replace(",", ".")
                total_text = str(total).replace(",", ".")
                answer = QMessageBox.question(
                    self,
                    "Carregar todo o histórico",
                    f"O repositório tem {total_text} commits. Para não "
                    "travar a interface, o limite é de "
                    f"{limit_text} commits.\n\nCarregar até esse limite?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                target = MAX_LOAD_ALL_COMMITS
        else:
            target = min(total, already + page_size)

        if target <= already:
            return

        self._commits_request_id += 1
        request_id = self._commits_request_id
        existing = self._all_commits
        self._set_snapshot_loading(True)
        self._update_commit_pager()

        def collect() -> tuple[CommitInfo, ...]:
            seen = {commit.hash for commit in existing}
            result = list(existing)
            skip = len(existing)
            while len(result) < target:
                want = min(page_size, target - len(result))
                page = self._service.list_commits(
                    root, limit=want, skip=skip
                )
                for commit in page:
                    if commit.hash not in seen:
                        seen.add(commit.hash)
                        result.append(commit)
                skip += len(page)
                if not page or len(page) < want:
                    break
            return tuple(result)

        def handle_success(rid: int, commits: tuple[CommitInfo, ...]) -> None:
            if rid != self._commits_request_id:
                return
            self._set_snapshot_loading(False)
            if self._current_path != root:
                return
            self._total_commits = max(self._total_commits, len(commits))
            restored = self._populate_commits(commits)
            if not restored:
                self._commits_table.scrollToTop()

        def handle_failure(rid: int, exc: Exception) -> None:
            if rid != self._commits_request_id:
                return
            self._set_snapshot_loading(False)
            self._update_commit_pager()
            QMessageBox.warning(
                self,
                "Não foi possível carregar mais commits",
                str(exc),
            )

        self._start_background_task(
            request_id, collect, handle_success, handle_failure
        )

    def _render_commits(self, commits: tuple[CommitInfo, ...]) -> bool:
        # Recarregar (F5/Ctrl+R, preparar, etc.) não perde o lugar:
        # mesmo hash volta a ser a célula atual, com o detalhe se estava aberto.
        previous_row = self._commits_table.currentRow()
        previous_column = self._commits_table.currentColumn()
        previous_hash = (
            self._commits[previous_row].hash
            if 0 <= previous_row < len(self._commits)
            else None
        )
        detail_was_open = self._commit_detail_open
        self._commits = commits
        self._close_commit_detail()
        principal = (
            self._snapshot.info.principal_branch if self._snapshot else None
        )
        rows = layout_graph(commits, principal)
        self._graph_rows = rows
        self._graph_delegate.set_rows(rows)
        self._message_delegate.set_rows(rows)
        max_lanes = max((row.lane_count for row in rows), default=1)
        self._commits_table.setColumnWidth(0, graph_column_width(max_lanes))
        filters_active = self._commit_filters_active()
        partial = self._total_commits > len(self._all_commits)
        if filters_active:
            self._commits_count_chip.setText(
                f"{len(commits)} de {len(self._all_commits)}"
            )
        elif partial:
            self._commits_count_chip.setText(
                f"{len(commits)} de {self._total_commits}"
            )
        else:
            self._commits_count_chip.setText(str(len(commits)))
        if partial:
            self._commits_count_chip.setToolTip(
                "Histórico parcial: "
                f"{len(self._all_commits)} de {self._total_commits} "
                "commits carregados; use [ Carregar mais ] no rodapé."
            )
        else:
            self._commits_count_chip.setToolTip("")
        self._clear_filters_button.setVisible(filters_active)
        self._update_commit_pager()

        if not commits:
            self._commits_table.clearContents()
            self._commits_table.setRowCount(1)
            empty_text = (
                "Nenhum commit corresponde ao filtro"
                if filters_active
                else "Nenhum commit ainda — repositório vazio."
            )
            item = QTableWidgetItem(empty_text)
            item.setForeground(QColor(TEXT_MUTED))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self._commits_table.setItem(0, 2, item)
            return False

        self._commits_table.setRowCount(len(commits))
        narrow = self.width() < HEADER_BREAKPOINT
        date_format = (
            COMMIT_DATE_FORMAT_NARROW if narrow else COMMIT_DATE_FORMAT
        )
        for index, commit in enumerate(commits):
            graph_item = QTableWidgetItem("")
            graph_item.setToolTip(commit.hash)

            hash_item = QTableWidgetItem(commit.short_hash)
            hash_item.setFont(QFont(MONO_FONT, 11))
            hash_item.setForeground(QColor(TEXT_MUTED))
            hash_item.setToolTip(commit.hash)

            message_item = QTableWidgetItem(commit.subject)
            message_tooltip = commit.subject
            if commit.author_label:
                message_tooltip += f"\n\nAutor: {commit.author_label}"
            if rows[index].branch_label:
                message_tooltip += f"\n\nBranch: {rows[index].branch_label}"
            if commit.tags:
                message_tooltip += f"\n\nTags: {', '.join(commit.tags)}"
            if commit.refs:
                message_tooltip += f"\nRefs: {', '.join(commit.refs)}"
            message_item.setToolTip(message_tooltip)

            date_item = QTableWidgetItem(commit.date.strftime(date_format))
            date_item.setForeground(QColor(TEXT_MUTED))
            date_item.setToolTip(commit.date.strftime("%d/%m/%Y %H:%M:%S"))

            self._commits_table.setItem(index, 0, graph_item)
            self._commits_table.setItem(index, 1, hash_item)
            self._commits_table.setItem(index, 2, message_item)
            self._commits_table.setItem(index, 3, date_item)

        self._commits_table.resizeColumnToContents(1)
        self._commits_table.resizeColumnToContents(3)
        self._update_table_columns(self.width())

        if previous_hash is None:
            return False
        for index, commit in enumerate(commits):
            if commit.hash != previous_hash:
                continue
            column = min(max(previous_column, 0), 3)
            if self._commits_table.isColumnHidden(column):
                column = 2
            self._restoring_selection = True
            try:
                self._commits_table.setCurrentCell(index, column)
            finally:
                self._restoring_selection = False
            if detail_was_open:
                graph_row = (
                    self._graph_rows[index]
                    if index < len(self._graph_rows)
                    else None
                )
                self._populate_commit_detail(commit, graph_row)
            return True
        return False

    # ------------------------------------------------------------------
    # Painel de detalhe do commit selecionado
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Teclado nas listas/tabela (via eventFilter, antes do handler Qt)
    # ------------------------------------------------------------------
    @staticmethod
    def _is_plain_key(event: QKeyEvent) -> bool:
        """True sem Ctrl/Alt/Meta (Enter/Espaço puros)."""
        return not (
            event.modifiers()
            & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
            )
        )

    @staticmethod
    def _is_copy_key(event: QKeyEvent) -> bool:
        modifiers = event.modifiers()
        return (
            event.key() == Qt.Key.Key_C
            and bool(modifiers & Qt.KeyboardModifier.ControlModifier)
            and not (
                modifiers
                & (
                    Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier
                )
            )
        )

    def eventFilter(self, watched: QWidget, event: QEvent) -> bool:
        if (
            watched is getattr(self, "_commits_table_host", None)
            and event.type() == QEvent.Type.Resize
        ):
            self._update_commit_detail_layout()
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
        ):
            change = getattr(watched, "_diff_change", None)
            if isinstance(change, CommitFileChange):
                self._toggle_commit_file_diff(change)
                return True
        if event.type() == QEvent.Type.KeyPress and isinstance(
            event, QKeyEvent
        ):
            key = event.key()
            if key == Qt.Key.Key_Escape and self._handle_escape():
                return True
            if watched is self._commits_table:
                if key in (
                    Qt.Key.Key_Return,
                    Qt.Key.Key_Enter,
                    Qt.Key.Key_Space,
                ) and self._is_plain_key(event):
                    self._open_current_commit_detail()
                    return True
                if key in (
                    Qt.Key.Key_Home,
                    Qt.Key.Key_End,
                ) and self._is_plain_key(event):
                    # Home/End pelo padrão Qt iriam à 1ª/última coluna;
                    # aqui valem primeiro/último commit (como nas listas).
                    if self._commits:
                        row = (
                            0
                            if key == Qt.Key.Key_Home
                            else len(self._commits) - 1
                        )
                        column = self._commits_table.currentColumn()
                        self._commits_table.setCurrentCell(
                            row, column if column >= 0 else 1
                        )
                    return True
                if self._is_copy_key(event):
                    self._copy_current_commit()
                    return True
            elif watched is self._status_list:
                if key in (
                    Qt.Key.Key_Return,
                    Qt.Key.Key_Enter,
                ) and self._is_plain_key(event):
                    self._toggle_current_status_file()
                    return True
                if self._is_copy_key(event):
                    self._copy_current_change_path(self._status_list)
                    return True
            elif watched is self._commit_files_list:
                if key in (
                    Qt.Key.Key_Return,
                    Qt.Key.Key_Enter,
                    Qt.Key.Key_Space,
                ) and self._is_plain_key(event):
                    self._open_current_commit_file()
                    return True
                if self._is_copy_key(event):
                    self._copy_current_change_path(self._commit_files_list)
                    return True
        return super().eventFilter(watched, event)

    def _handle_escape(self) -> bool:
        """Esc: fecha popup de branches ou o detalhe do commit."""
        popup = self._branch_popup
        if popup is not None and popup.isVisible():
            self._close_branch_popup()
            self._branch_button.setFocus()
            return True
        if self._commit_detail_open:
            self._close_commit_detail(keep_current_cell=True)
            self._commits_table.setFocus()
            return True
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._handle_escape():
            event.accept()
            return
        super().keyPressEvent(event)

    def _open_current_commit_detail(self) -> None:
        """Enter/Espaço na tabela: abre o detalhe da linha atual."""
        row_index = self._commits_table.currentRow()
        if 0 <= row_index < len(self._commits):
            graph_row = (
                self._graph_rows[row_index]
                if row_index < len(self._graph_rows)
                else None
            )
            self._populate_commit_detail(
                self._commits[row_index], graph_row
            )

    def _show_commit_context_menu(self, pos: QPoint) -> None:
        """Menu de contexto da linha de commit (botão direito ou Menu)."""
        row_index = self._commits_table.indexAt(pos).row()
        if not (0 <= row_index < len(self._commits)):
            return
        current_column = self._commits_table.currentColumn()
        self._commits_table.setCurrentCell(
            row_index, current_column if current_column >= 0 else 1
        )
        menu = self._build_commit_context_menu(self._commits[row_index])
        menu.exec(self._commits_table.viewport().mapToGlobal(pos))

    def _build_commit_context_menu(self, commit: CommitInfo) -> QMenu:
        """Build a commit menu independently from its modal display."""
        has_hash = bool(commit.hash.strip())
        menu = QMenu(self._commits_table)
        copy_hash = menu.addAction("Copiar hash")
        copy_hash.setEnabled(has_hash)
        copy_hash.triggered.connect(
            lambda _checked=False: self._copy_commit_text(
                commit.hash, "Hash copiado"
            )
        )
        copy_message = menu.addAction("Copiar mensagem")
        copy_message.setEnabled(bool(commit.subject.strip()))
        copy_message.triggered.connect(
            lambda _checked=False: self._copy_commit_text(
                commit.subject, "Mensagem copiada"
            )
        )
        menu.addSeparator()
        create_branch = menu.addAction(
            "Criar branch a partir deste commit…"
        )
        create_branch.setEnabled(has_hash)
        create_branch.triggered.connect(
            lambda _checked=False: self._create_branch_at_commit_flow(commit)
        )
        checkout = menu.addAction("Mudar para este commit…")
        checkout.setEnabled(has_hash)
        checkout.triggered.connect(
            lambda _checked=False: self._checkout_commit_flow(commit)
        )
        create_tag = menu.addAction("Criar tag…")
        create_tag.setEnabled(has_hash)
        create_tag.setToolTip(
            "Cria uma tag local (leve ou anotada) neste commit"
        )
        create_tag.triggered.connect(
            lambda _checked=False: self._create_tag_flow(commit)
        )
        commit_tags = getattr(commit, "tags", ())
        remove_tag = menu.addAction("Remover tag…")
        remove_tag.setEnabled(has_hash and bool(commit_tags))
        remove_tag.setToolTip(
            "Remove uma tag local deste commit (pede confirmação)"
            if commit_tags
            else "Este commit não tem tags"
        )
        remove_tag.triggered.connect(
            lambda _checked=False: self._remove_tag_flow(commit)
        )
        menu.addSeparator()
        revert = menu.addAction("Revert this commit…")
        revert.setEnabled(has_hash)
        revert.setToolTip(
            "Cria um commit novo que desfaz este commit (git revert)"
        )
        revert.triggered.connect(
            lambda _checked=False: self._revert_commit_flow(commit)
        )
        if not has_hash:
            copy_hash.setToolTip("Commit sem hash carregado")
            create_branch.setToolTip("Commit sem hash carregado")
            checkout.setToolTip("Commit sem hash carregado")
            create_tag.setToolTip("Commit sem hash carregado")
            remove_tag.setToolTip("Commit sem hash carregado")
            revert.setToolTip("Commit sem hash carregado")
        return menu

    def _copy_commit_text(self, text: str, label: str) -> None:
        """Copia ``text`` e mostra o resultado na dica do compositor."""
        QApplication.clipboard().setText(text)
        preview = text if len(text) <= 60 else f"{text[:57]}…"
        self._show_commit_hint(f"{label}: {preview}")

    def _create_branch_at_commit_flow(self, commit: CommitInfo) -> None:
        """Pede o nome e cria uma branch apontando para ``commit``."""
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        name, accepted = QInputDialog.getText(
            self,
            "Nova branch a partir deste commit",
            f"Nome da nova branch em {commit.short_hash} "
            f"({commit.subject})\n"
            "(ela será criada e selecionada):",
            QLineEdit.EchoMode.Normal,
            "",
        )
        if not accepted or not name.strip():
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            created = self._service.create_branch_at(
                root, name, commit.hash
            )
        except GitError as exc:
            QMessageBox.critical(
                self, "Não foi possível criar a branch", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(
            root,
            on_success=lambda _snapshot: self._show_commit_hint(
                f"Branch '{created}' criada em {commit.short_hash} "
                "e selecionada.",
                KIND_TEXT_COLORS[ChangeKind.ADDED],
            ),
        )

    def _create_tag_current_detail_commit(self) -> None:
        """[ Criar tag… ] do detalhe: age no commit atual."""
        row_index = self._commits_table.currentRow()
        if 0 <= row_index < len(self._commits):
            self._create_tag_flow(self._commits[row_index])

    def _create_tag_flow(self, commit: CommitInfo) -> None:
        """Pede nome/tipo e cria uma tag local em ``commit``."""
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        name, accepted = QInputDialog.getText(
            self,
            "Criar tag",
            f"Nome da nova tag em {commit.short_hash} "
            f"({commit.subject}):",
            QLineEdit.EchoMode.Normal,
            "",
        )
        if not accepted or not name.strip():
            return
        kind, accepted = QInputDialog.getItem(
            self,
            "Tipo de tag",
            f"Tipo da tag '{name.strip()}':",
            [
                "Leve (sem mensagem)",
                "Anotada (com mensagem)",
            ],
            0,
            False,
        )
        if not accepted:
            return
        message: str | None = None
        if kind.startswith("Anotada"):
            message, accepted = QInputDialog.getMultiLineText(
                self,
                "Mensagem da tag",
                f"Mensagem da tag anotada '{name.strip()}':",
                "",
            )
            if not accepted:
                return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            created = self._service.create_tag(
                root, name, commit.hash, message
            )
        except GitError as exc:
            QMessageBox.critical(
                self, "Não foi possível criar a tag", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(
            root,
            on_success=lambda _snapshot: self._show_commit_hint(
                f"Tag '{created}' criada em {commit.short_hash} (local).",
                KIND_TEXT_COLORS[ChangeKind.ADDED],
            ),
        )

    def _remove_tag_current_detail_commit(self) -> None:
        """[ Remover tag… ] do detalhe: age no commit atual."""
        row_index = self._commits_table.currentRow()
        if 0 <= row_index < len(self._commits):
            self._remove_tag_flow(self._commits[row_index])

    def _remove_tag_flow(
        self, commit: CommitInfo, tag: str | None = None
    ) -> None:
        """Confirma e remove uma tag apenas do repositório local."""
        if self._snapshot is None:
            return
        tags = getattr(commit, "tags", ())
        if not tags:
            return
        if tag is None:
            if len(tags) == 1:
                tag = tags[0]
            else:
                tag, accepted = QInputDialog.getItem(
                    self,
                    "Remover tag",
                    f"Escolha a tag a remover de {commit.short_hash} "
                    f"({commit.subject}):",
                    list(tags),
                    0,
                    False,
                )
                if not accepted:
                    return
        confirmed = QMessageBox.question(
            self,
            "Remover tag",
            f"Remover a tag '{tag}' de {commit.short_hash} "
            f"({commit.subject})?\n\n"
            "A remoção é apenas local: nenhum remoto é alterado.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return

        root = self._snapshot.info.root
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._service.delete_tag(root, tag)
        except GitError as exc:
            QMessageBox.critical(
                self, "Não foi possível remover a tag", str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()

        self._load_repository(
            root,
            on_success=lambda _snapshot: self._show_commit_hint(
                f"Tag '{tag}' removida (apenas local).",
                KIND_TEXT_COLORS[ChangeKind.DELETED],
            ),
        )

    def _checkout_commit_flow(self, commit: CommitInfo) -> None:
        """Confirma em dois passos e muda para ``commit`` (HEAD destacado)."""
        if self._snapshot is None:
            return
        root = self._snapshot.info.root

        first = QMessageBox.question(
            self,
            "Mudar para este commit",
            f"Mudar para o commit {commit.short_hash} "
            f"({commit.subject})?\n\n"
            "O HEAD ficará destacado: os próximos commits não "
            "pertencerão a uma branch até você selecionar uma.\n"
            "Alterações locais que o Git recusar impedem a mudança.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.question(
            self,
            "Confirmar checkout destacado",
            f"Confirmar checkout destacado em {commit.short_hash}?\n"
            "Você poderá voltar a uma branch pelo seletor no topo.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if second != QMessageBox.StandardButton.Yes:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error: GitError | None = None
        try:
            self._service.checkout_commit(root, commit.hash)
        except GitError as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()

        def show_outcome(_result: object) -> None:
            if error is not None:
                QMessageBox.critical(
                    self,
                    "Não foi possível mudar para o commit",
                    str(error),
                )
                return
            self._show_commit_hint(
                f"HEAD destacado em {commit.short_hash}.",
                KIND_TEXT_COLORS[ChangeKind.ADDED],
            )

        self._load_repository(
            root, on_success=show_outcome, on_failure=show_outcome
        )

    def _revert_current_detail_commit(self) -> None:
        """[ Reverter este commit… ] do detalhe: age no commit atual."""
        row_index = self._commits_table.currentRow()
        if 0 <= row_index < len(self._commits):
            self._revert_commit_flow(self._commits[row_index])

    def _revert_commit_flow(self, commit: CommitInfo) -> None:
        """Confirma em dois passos e reverte ``commit`` (git revert)."""
        if self._snapshot is None:
            return
        if len(commit.parents) > 1:
            QMessageBox.warning(
                self,
                "Não é possível reverter um merge",
                f"O commit {commit.short_hash} ({commit.subject}) é um "
                "commit de merge.\n\n"
                "Reverter um merge exige escolher qual parente desfazer "
                "(git revert -m), o que ainda não é suportado. "
                "Escolha um commit comum.",
            )
            return
        root = self._snapshot.info.root

        first = QMessageBox.question(
            self,
            "Reverter este commit",
            f"Reverter o commit {commit.short_hash} "
            f"({commit.subject})?\n\n"
            "Um commit novo será criado para desfazer as mudanças "
            "deste commit. O histórico não é reescrito e o commit "
            "original continua no grafo.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.question(
            self,
            "Confirmar revert",
            f"Confirmar revert de {commit.short_hash} "
            f"({commit.subject})?\n"
            "O Git vai criar um commit novo com a reversão.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if second != QMessageBox.StandardButton.Yes:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error: GitError | None = None
        new_head = ""
        try:
            new_head = self._service.revert_commit(root, commit.hash)
        except GitError as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()

        def show_revert_outcome(_result: object) -> None:
            """Mostra o desfecho do revert depois do reload terminar."""
            if error is not None:
                QMessageBox.critical(
                    self,
                    "Revert não concluído",
                    f"{error}\n\n"
                    "Se houve conflitos, eles ficaram marcados nos "
                    "arquivos: resolva-os e envie o commit pela caixa "
                    "de mensagem.",
                )
                return
            self._show_commit_hint(
                f"Revert de {commit.short_hash} concluído "
                f"(novo commit {new_head[:7]}).",
                KIND_TEXT_COLORS[ChangeKind.ADDED],
            )

        self._load_repository(
            root, on_success=show_revert_outcome, on_failure=show_revert_outcome
        )

    def _copy_current_commit(self) -> None:
        """Ctrl+C: hash completo, ou o assunto/data conforme a coluna."""
        row_index = self._commits_table.currentRow()
        if not (0 <= row_index < len(self._commits)):
            return
        commit = self._commits[row_index]
        column = self._commits_table.currentColumn()
        if column == 2:
            text = commit.subject
        elif column == 3:
            text = commit.date.strftime("%d/%m/%Y %H:%M")
        else:
            # Grafo (0) e Hash (1): o hash completo é o identificador útil.
            text = commit.hash
        QApplication.clipboard().setText(text)

    def _toggle_current_status_file(self) -> None:
        """Enter na lista de alterações: prepara/desprepara a linha atual."""
        item = self._status_list.currentItem()
        change = (
            item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        )
        if isinstance(change, FileChange):
            self._toggle_file_prepared(change)

    def _open_current_commit_file(self) -> None:
        """Enter/Espaço na lista do detalhe: abre o arquivo da linha atual."""
        item = self._commit_files_list.currentItem()
        change = (
            item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        )
        if isinstance(change, CommitFileChange):
            self._open_file_change(change.path, change.kind)

    def _copy_current_change_path(self, list_widget: QListWidget) -> None:
        """Ctrl+C nas listas de arquivos: copia o caminho atual."""
        item = list_widget.currentItem()
        change = (
            item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        )
        if isinstance(change, (FileChange, CommitFileChange)):
            QApplication.clipboard().setText(change.path)

    @staticmethod
    def _mark_current_change_row(
        list_widget: QListWidget, current: QListWidgetItem | None
    ) -> None:
        """Marca a linha atual (contorno QSS `current`) p/ foco visível."""
        for index in range(list_widget.count()):
            item = list_widget.item(index)
            widget = (
                list_widget.itemWidget(item) if item is not None else None
            )
            if widget is None:
                continue
            widget.setProperty(
                "current", "true" if item is current else "false"
            )
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def _on_status_current_item_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        self._mark_current_change_row(self._status_list, current)

    def _on_commit_files_current_item_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        self._mark_current_change_row(self._commit_files_list, current)

    def _on_commit_selection_changed(
        self, _selected: QItemSelection, _deselected: QItemSelection
    ) -> None:
        if self._closing_commit_detail or self._restoring_selection:
            return
        row_index = self._commits_table.currentRow()
        if 0 <= row_index < len(self._commits):
            graph_row = (
                self._graph_rows[row_index]
                if row_index < len(self._graph_rows)
                else None
            )
            self._populate_commit_detail(self._commits[row_index], graph_row)
        elif self._commit_detail_open:
            self._close_commit_detail()

    def _set_commit_detail_open(self, is_open: bool) -> None:
        self._commit_detail_open = is_open
        self._commit_detail_panel.setVisible(is_open)
        self._detail_close_button.setVisible(is_open)
        self._commit_overlay_stack.setCurrentWidget(
            self._commit_detail_panel if is_open else self._commits_table
        )
        if is_open:
            self._update_commit_detail_layout()

    def _close_commit_detail_from_button(self) -> None:
        """Close the overlay and return keyboard interaction to the table."""
        self._close_commit_detail(keep_current_cell=True)
        self._commits_table.setFocus()

    def _close_commit_detail(
        self, *, keep_current_cell: bool = False
    ) -> None:
        """Close the overlay and optionally preserve the selected table cell.

        Com ``keep_current_cell`` (Esc/[ Fechar ]), a linha atual da
        tabela é mantida para Enter/Espaço reabrirem o mesmo commit.
        """
        if self._closing_commit_detail:
            return
        # Fechar invalida um diff ainda em voo: o resultado tardio
        # não pode reabrir nem repovoar o painel.
        self._detail_request_id += 1
        self._detail_commit_hash = ""
        self._closing_commit_detail = True
        try:
            self._set_commit_detail_open(False)
            self._reset_commit_file_diffs()
            self._commit_files_list.clear()
            self._detail_subject_label.clear()
            self._detail_subject_label.setToolTip("")
            self._detail_branch_label.clear()
            self._detail_branch_label.setVisible(False)
            self._detail_tags_label.clear()
            self._detail_tags_label.setVisible(False)
            self._detail_remove_tag_button.setEnabled(False)
            self._detail_remove_tag_button.setToolTip(
                "Este commit não tem tags"
            )
            self._detail_meta_label.clear()
            self._detail_total_added_label.setVisible(False)
            self._detail_total_removed_label.setVisible(False)
            self._detail_empty_label.setVisible(False)
            if (
                not keep_current_cell
                and self._commits_table.currentRow() != -1
            ):
                self._commits_table.clearSelection()
                self._commits_table.setCurrentCell(-1, -1)
        finally:
            self._closing_commit_detail = False

    @staticmethod
    def _commit_detail_meta(commit: CommitInfo) -> str:
        """Linha de metadados do detalhe: hash, autor e data."""
        parts = [commit.hash]
        if commit.author_label:
            parts.append(commit.author_label)
        parts.append(f"{commit.date:%d/%m/%Y %H:%M:%S}")
        return " · ".join(parts)

    def _set_detail_branch_pill(self, graph_row: GraphRow | None) -> None:
        """Pill da branch ao lado do assunto, com a cor da lane do grafo."""
        if graph_row is None or not graph_row.branch_label:
            self._detail_branch_label.clear()
            self._detail_branch_label.setVisible(False)
            return
        background = lane_color(graph_row.lane)
        self._detail_branch_label.setText(graph_row.branch_label)
        self._detail_branch_label.setStyleSheet(
            f"background-color: {background};"
            f" color: {readable_text_color(background)};"
            " font-weight: 700; font-size: 11px; padding: 2px 6px;"
        )
        self._detail_branch_label.setVisible(True)

    def _set_detail_tags(self, commit: CommitInfo) -> None:
        """Mostra as tags do commit ao lado do assunto, em contorno."""
        tags = getattr(commit, "tags", ())
        self._detail_remove_tag_button.setEnabled(bool(tags))
        self._detail_remove_tag_button.setToolTip(
            "Remove uma tag local deste commit (pede confirmação)"
            if tags
            else "Este commit não tem tags"
        )
        if not tags:
            self._detail_tags_label.clear()
            self._detail_tags_label.setVisible(False)
            return
        self._detail_tags_label.setText(
            " ".join(f"tag: {tag}" for tag in tags)
        )
        self._detail_tags_label.setToolTip(
            "Tags que apontam para este commit: " + ", ".join(tags)
        )
        self._detail_tags_label.setStyleSheet(
            f"color: {ACCENT_TEXT};"
            f" border: 1px solid {ACCENT_TEXT};"
            " font-size: 11px; padding: 2px 6px;"
        )
        self._detail_tags_label.setVisible(True)

    def _populate_commit_detail(
        self, commit: CommitInfo, graph_row: GraphRow | None = None
    ) -> None:
        """Abre o painel já e busca o diff em segundo plano.

        O cabeçalho (que não depende do Git) aparece na hora com
        ``Carregando diff…`` no lugar da lista; quando a leitura
        termina, o painel é preenchido — a menos que o usuário já
        tenha selecionado outro commit, fechado o painel ou trocado
        de repositório (o número do pedido descarta o desfecho velho).
        """
        if self._snapshot is None:
            self._close_commit_detail()
            return
        root = self._snapshot.info.root
        self._detail_request_id += 1
        request_id = self._detail_request_id
        # Até o diff chegar, o painel não é mais do commit anterior.
        self._detail_commit_hash = ""
        self._set_commit_detail_open(True)

        self._detail_subject_label.setText(commit.subject)
        self._detail_subject_label.setToolTip(commit.subject)
        self._set_detail_branch_pill(graph_row)
        self._set_detail_tags(commit)
        self._detail_meta_label.setText(
            self._commit_detail_meta(commit)
        )
        self._detail_total_added_label.setVisible(False)
        self._detail_total_removed_label.setVisible(False)
        self._reset_commit_file_diffs()
        self._commit_files_list.clear()
        self._commit_files_list.setVisible(False)
        self._detail_empty_label.setText(
            f"Carregando diff de {commit.short_hash}…"
        )
        self._detail_empty_label.setVisible(True)

        def still_current() -> bool:
            return (
                request_id == self._detail_request_id
                and self._snapshot is not None
                and self._snapshot.info.root == root
            )

        def handle_success(
            _rid: int, changes: tuple[CommitFileChange, ...]
        ) -> None:
            if still_current():
                self._fill_commit_detail(commit, graph_row, changes)

        def handle_failure(_rid: int, exc: Exception) -> None:
            if still_current():
                self._show_commit_detail_error(commit, exc)

        self._start_background_task(
            request_id,
            lambda: self._service.list_commit_changes(root, commit),
            handle_success,
            handle_failure,
        )

    def _show_commit_detail_error(
        self, commit: CommitInfo, exc: Exception
    ) -> None:
        """Erro de leitura do diff dentro do próprio painel."""
        self._detail_commit_hash = ""
        self._detail_branch_label.setVisible(False)
        self._detail_tags_label.clear()
        self._detail_tags_label.setVisible(False)
        self._detail_subject_label.setText("Diff indisponível")
        self._detail_subject_label.setToolTip("")
        self._detail_meta_label.setText(
            f"Não foi possível carregar os arquivos de "
            f"{commit.short_hash}: {exc}"
        )
        self._detail_total_added_label.setVisible(False)
        self._detail_total_removed_label.setVisible(False)
        self._reset_commit_file_diffs()
        self._commit_files_list.clear()
        self._commit_files_list.setVisible(False)
        self._detail_empty_label.setVisible(False)

    def _fill_commit_detail(
        self,
        commit: CommitInfo,
        graph_row: GraphRow | None,
        changes: tuple[CommitFileChange, ...],
    ) -> None:
        """Preenche o painel com o diff já lido (thread da interface)."""
        self._detail_commit_hash = commit.hash
        total_added = sum(c.additions or 0 for c in changes)
        total_removed = sum(c.deletions or 0 for c in changes)

        self._detail_subject_label.setText(commit.subject)
        self._detail_subject_label.setToolTip(commit.subject)
        self._set_detail_branch_pill(graph_row)
        self._set_detail_tags(commit)
        self._detail_meta_label.setText(
            self._commit_detail_meta(commit)
        )
        self._detail_total_added_label.setText(f"+{total_added}")
        self._detail_total_removed_label.setText(f"-{total_removed}")
        self._detail_total_added_label.setVisible(True)
        self._detail_total_removed_label.setVisible(True)
        self._reset_commit_file_diffs()
        self._commit_files_list.clear()
        has_changes = bool(changes)
        self._commit_files_list.setVisible(has_changes)
        self._detail_empty_label.setVisible(not has_changes)
        if not has_changes:
            self._detail_empty_label.setText(
                "Este commit não altera arquivos (diff vazio)."
            )
            return

        groups: list[tuple[str, tuple[ChangeKind, ...]]] = [
            ("Adicionados", (ChangeKind.ADDED, ChangeKind.COPIED)),
            ("Removidos", (ChangeKind.DELETED,)),
            (
                "Editados",
                (
                    ChangeKind.MODIFIED,
                    ChangeKind.RENAMED,
                    ChangeKind.UNKNOWN,
                ),
            ),
        ]
        for title, kinds in groups:
            group_changes = [c for c in changes if c.kind in kinds]
            if not group_changes:
                continue
            self._add_commit_group_header(title, len(group_changes))
            for change in group_changes:
                self._add_commit_change_row(change)

    def _add_commit_group_header(self, title: str, count: int) -> None:
        item = QListWidgetItem(self._commit_files_list)
        item.setSizeHint(QSize(0, 28))
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self._commit_files_list.addItem(item)

        label = QLabel(f"{title} ({count})", self._commit_files_list)
        label.setObjectName("CommitGroupHeader")
        self._commit_files_list.setItemWidget(item, label)

    def _add_commit_change_row(self, change: CommitFileChange) -> None:
        item = QListWidgetItem(self._commit_files_list)
        item.setSizeHint(QSize(0, 30))
        lines_tooltip = (
            "binário"
            if change.is_binary
            else f"+{change.additions} / -{change.deletions} linhas"
        )
        item.setToolTip(
            f"{change.display_path}\n{lines_tooltip}\n"
            "Clique para expandir/recolher o diff; Enter abre o arquivo"
        )
        item.setData(Qt.ItemDataRole.UserRole, change)
        self._commit_files_list.addItem(item)
        self._change_items[change] = item
        self._commit_files_list.setItemWidget(
            item, self._make_commit_change_row(change)
        )

    def _make_commit_change_row(self, change: CommitFileChange) -> QWidget:
        kind = change.kind

        row = QWidget(self._commit_files_list)
        row.setObjectName("ChangeRow")
        row.setProperty("changeKind", kind.value)
        row.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(10)

        chevron = QLabel("▸", row)
        chevron.setObjectName("DiffChevron")
        chevron.setFixedWidth(14)
        chevron.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chevron.setStyleSheet(f"color: {TEXT_FAINT};")

        badge = QLabel(KIND_SYMBOLS[kind], row)
        badge.setObjectName("StatusBadge")
        badge.setProperty("statusKind", kind.value)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedWidth(26)
        badge.style().unpolish(badge)
        badge.style().polish(badge)

        path_label = QLabel(change.display_path, row)
        path_label.setToolTip(change.display_path)
        if kind is ChangeKind.MODIFIED:
            path_label.setStyleSheet(
                f"color: {KIND_TEXT_COLORS[ChangeKind.MODIFIED]};"
            )

        row._diff_change = change  # type: ignore[attr-defined]
        row.installEventFilter(self)

        layout.addWidget(chevron)
        layout.addWidget(badge)
        layout.addWidget(path_label, stretch=1)

        if change.is_binary:
            binary_label = QLabel("binário", row)
            binary_label.setObjectName("Faint")
            layout.addWidget(binary_label)
        else:
            layout.addWidget(self._make_lines_label(change.additions, "+"))
            layout.addWidget(self._make_lines_label(change.deletions, "-"))
        open_button, folder_button = self._make_open_buttons(
            row, change.path, kind
        )
        layout.addWidget(open_button)
        layout.addWidget(folder_button)
        return row

    def _make_lines_label(self, count: int | None, sign: str) -> QLabel:
        value = count or 0
        label = QLabel(f"{sign}{value}", self)
        label.setFont(QFont(MONO_FONT, 10, QFont.Weight.Bold))
        label.setAlignment(Qt.AlignmentFlag.AlignRight)
        label.setFixedWidth(56)
        if sign == "+":
            color = (
                KIND_TEXT_COLORS[ChangeKind.ADDED]
                if value > 0
                else TEXT_FAINT
            )
        else:
            color = (
                KIND_TEXT_COLORS[ChangeKind.DELETED]
                if value > 0
                else TEXT_FAINT
            )
        label.setStyleSheet(f"color: {color};")
        return label

    # ------------------------------------------------------------------
    # Diff unificado de um arquivo do commit (expansão sob demanda)
    # ------------------------------------------------------------------
    def _reset_commit_file_diffs(self) -> None:
        """Recolhe todos os arquivos expandidos e invalida pedidos em voo."""
        self._file_diff_generation += 1
        self._diff_expanded.clear()
        self._change_items.clear()
        self._update_commit_files_list_height()

    def _update_commit_files_list_height(self) -> None:
        """A lista cresce quando algum diff está aberto; senão fica compacta."""
        self._commit_files_list.setMaximumHeight(
            DIFF_VIEW_MAX_HEIGHT
            if self._diff_expanded
            else DIFF_VIEW_DEFAULT_HEIGHT
        )

    def _set_commit_file_expanded_marker(
        self, item: QListWidgetItem, expanded: bool
    ) -> None:
        row = self._commit_files_list.itemWidget(item)
        if row is None:
            return
        chevron = row.findChild(QLabel, "DiffChevron")
        if chevron is not None:
            chevron.setText("▾" if expanded else "▸")

    def _toggle_commit_file_diff(self, change: CommitFileChange) -> None:
        item = self._change_items.get(change)
        if item is None:
            return
        if change in self._diff_expanded:
            self._collapse_commit_file_diff(change)
        else:
            self._expand_commit_file_diff(change, item)

    def _collapse_commit_file_diff(self, change: CommitFileChange) -> None:
        diff_item = self._diff_expanded.pop(change, None)
        if diff_item is not None:
            row = self._commit_files_list.row(diff_item)
            if row >= 0:
                self._commit_files_list.takeItem(row)
        item = self._change_items.get(change)
        if item is not None:
            self._set_commit_file_expanded_marker(item, False)
        self._update_commit_files_list_height()

    def _expand_commit_file_diff(
        self, change: CommitFileChange, item: QListWidgetItem
    ) -> None:
        """Abre o diff do arquivo logo abaixo da linha e busca sob demanda."""
        if self._snapshot is None or not self._detail_commit_hash:
            return
        root = self._snapshot.info.root
        commit_hash = self._detail_commit_hash
        row = self._commit_files_list.row(item)
        if row < 0:
            return

        diff_item = QListWidgetItem()
        diff_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self._commit_files_list.insertItem(row + 1, diff_item)

        container = QFrame(self._commit_files_list)
        container.setObjectName("DiffPanel")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(30, 6, 8, 8)
        layout.setSpacing(4)
        loading = QLabel("Carregando diff…", container)
        loading.setObjectName("Faint")
        layout.addWidget(loading)
        loading.show()
        self._commit_files_list.setItemWidget(diff_item, container)
        diff_item.setSizeHint(QSize(0, 48))

        self._diff_expanded[change] = diff_item
        self._set_commit_file_expanded_marker(item, True)
        self._update_commit_files_list_height()
        self._commit_files_list.scrollToItem(item)

        generation = self._file_diff_generation

        def still_current() -> bool:
            return (
                generation == self._file_diff_generation
                and self._snapshot is not None
                and self._snapshot.info.root == root
                and self._diff_expanded.get(change) is diff_item
            )

        def handle_success(_rid: int, text: str) -> None:
            if still_current():
                self._render_commit_file_diff(
                    change, container, diff_item, text
                )

        def handle_failure(_rid: int, exc: Exception) -> None:
            if still_current():
                self._show_commit_file_diff_message(
                    container,
                    diff_item,
                    f"Não foi possível carregar o diff: {exc}",
                )

        self._start_background_task(
            generation,
            lambda: self._service.commit_file_diff(root, commit_hash, change),
            handle_success,
            handle_failure,
        )

    @staticmethod
    def _clear_diff_container(container: QWidget) -> QVBoxLayout:
        layout = container.layout()
        while layout is not None and layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        return layout

    def _sync_diff_item_size(
        self, diff_item: QListWidgetItem, container: QWidget
    ) -> None:
        layout = container.layout()
        if layout is not None:
            layout.activate()
        container.adjustSize()
        diff_item.setSizeHint(
            QSize(0, max(48, container.sizeHint().height()))
        )

    def _show_commit_file_diff_message(
        self,
        container: QWidget,
        diff_item: QListWidgetItem,
        message: str,
    ) -> None:
        layout = self._clear_diff_container(container)
        label = QLabel(message, container)
        label.setObjectName("Faint")
        label.setWordWrap(True)
        if layout is not None:
            layout.addWidget(label)
        label.show()
        self._sync_diff_item_size(diff_item, container)

    def _render_commit_file_diff(
        self,
        change: CommitFileChange,
        container: QWidget,
        diff_item: QListWidgetItem,
        text: str,
    ) -> None:
        """Desenha o diff unificado em linhas coloridas, com corte seguro."""
        if change.is_binary:
            self._show_commit_file_diff_message(
                container, diff_item, "binário — sem diff de texto"
            )
            return
        lines = text.splitlines()
        if not lines:
            self._show_commit_file_diff_message(
                container, diff_item, "Sem diferenças de texto."
            )
            return

        layout = self._clear_diff_container(container)
        edit = QPlainTextEdit(container)
        edit.setObjectName("DiffView")
        edit.setReadOnly(True)
        edit.setFrameShape(QFrame.Shape.NoFrame)
        edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont(MONO_FONT, 10)
        edit.setFont(font)
        edit.document().setDefaultFont(font)
        edit.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        edit.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        line_height = edit.fontMetrics().lineSpacing()
        shown = min(len(lines), MAX_DIFF_LINES)

        def apply_height() -> None:
            visible = max(3, min(shown, DIFF_VISIBLE_LINES))
            edit.setFixedHeight(visible * line_height + 18)

        self._fill_diff_document(edit, lines, shown)
        apply_height()
        if layout is not None:
            layout.addWidget(edit)
        edit.show()

        notice = QLabel("", container)
        notice.setObjectName("Faint")
        notice.setWordWrap(True)
        more_button = QPushButton("[ Mostrar mais ]", container)
        more_button.setAutoDefault(False)
        more_button.setCursor(Qt.CursorShape.PointingHandCursor)

        def update_truncation_labels() -> None:
            remaining = len(lines) - shown
            truncated = remaining > 0
            if truncated:
                extra = min(MAX_DIFF_LINES, remaining)
                notice.setText(
                    f"Diff grande: mostrando {shown} de {len(lines)} linhas."
                )
                more_button.setText(f"[ Mostrar mais ] (+{extra})")
            notice.setVisible(truncated)
            more_button.setVisible(truncated)

        def show_more(_checked: bool = False) -> None:
            nonlocal shown
            shown = min(len(lines), shown + MAX_DIFF_LINES)
            self._fill_diff_document(edit, lines, shown)
            apply_height()
            update_truncation_labels()
            self._sync_diff_item_size(diff_item, container)

        more_button.clicked.connect(show_more)
        update_truncation_labels()
        if layout is not None:
            layout.addWidget(notice)
            layout.addWidget(
                more_button, alignment=Qt.AlignmentFlag.AlignLeft
            )
        self._sync_diff_item_size(diff_item, container)

    def _fill_diff_document(
        self, edit: QPlainTextEdit, lines: list[str], shown: int
    ) -> None:
        """Preenche ``edit`` com as primeiras ``shown`` linhas coloridas."""
        document = edit.document()
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        in_hunk = False
        for index, line in enumerate(lines[:shown]):
            if line.startswith("diff --git "):
                in_hunk = False
            if line.startswith("@@"):
                in_hunk = True
                background: QColor | None = QColor(SELECTED)
                foreground = QColor(TEXT_MUTED)
            elif not in_hunk:
                background = None
                foreground = QColor(TEXT_FAINT)
            elif line.startswith("+"):
                background = _with_alpha(
                    KIND_TEXT_COLORS[ChangeKind.ADDED], 0.20
                )
                foreground = QColor(TEXT)
            elif line.startswith("-"):
                background = _with_alpha(
                    KIND_TEXT_COLORS[ChangeKind.DELETED], 0.20
                )
                foreground = QColor(TEXT)
            elif line.startswith("\\"):
                background = None
                foreground = QColor(TEXT_FAINT)
            else:
                background = None
                foreground = QColor(TEXT_MUTED)

            if index > 0:
                cursor.insertBlock()
            block_format = QTextBlockFormat()
            if background is not None:
                block_format.setBackground(background)
            char_format = QTextCharFormat()
            char_format.setForeground(foreground)
            cursor.setBlockFormat(block_format)
            cursor.setBlockCharFormat(char_format)
            cursor.insertText(line if line else " ", char_format)
        cursor.endEditBlock()
