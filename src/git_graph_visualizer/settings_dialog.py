"""Diálogo de configurações de cores do aplicativo e do grafo."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig
from .theme import BORDER, accent_text_color, stylesheet


def _readable_text(background: str) -> str:
    color = QColor(background)
    luminance = (
        0.2126 * color.red() + 0.7152 * color.green() + 0.0722 * color.blue()
    )
    return "#141414" if luminance > 140 else "#FFFFFF"


class SettingsDialog(QDialog):
    """Permite escolher a cor principal do app e as cores do grafo."""

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsDialog")
        self.setWindowTitle("Configurações")
        self.setMinimumWidth(420)
        self.setStyleSheet(stylesheet(config))

        self._app_primary = config.app_primary
        self._graph_primary = config.graph_primary
        # O diálogo só edita cores; demais chaves do config são preservadas.
        self._last_repository = config.last_repository
        self._recent_repositories = config.recent_repositories
        self._editor = config.editor
        self._commit_page_size = config.commit_page_size
        self._secondary_rows: list[dict[str, str]] = []
        self._color_buttons: list[QPushButton] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title = QLabel("CONFIGURAÇÕES DE COR", self)
        title.setObjectName("BranchPopupTitle")
        layout.addWidget(title)

        layout.addWidget(QLabel("Cor principal do aplicativo", self))
        self._app_primary_button = self._color_button(
            self._app_primary, self._pick_app_primary
        )
        layout.addWidget(self._app_primary_button)

        layout.addWidget(QLabel("Cor principal do grafo (branch principal)", self))
        self._graph_primary_button = self._color_button(
            self._graph_primary, self._pick_graph_primary
        )
        layout.addWidget(self._graph_primary_button)

        layout.addWidget(QLabel("Cores secundárias do grafo", self))
        self._secondary_container = QWidget(self)
        self._secondary_layout = QVBoxLayout(self._secondary_container)
        self._secondary_layout.setContentsMargins(0, 0, 0, 0)
        self._secondary_layout.setSpacing(6)
        layout.addWidget(self._secondary_container)

        self._add_button = QPushButton("[ Adicionar cor ]", self)
        self._add_button.clicked.connect(self._add_secondary_row)
        layout.addWidget(self._add_button, alignment=Qt.AlignmentFlag.AlignLeft)

        for color in config.graph_secondary:
            self._add_secondary_row(color)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        cancel_button = QPushButton("[ Cancelar ]", self)
        cancel_button.clicked.connect(self.reject)
        save_button = QPushButton("[ Salvar ]", self)
        save_button.setObjectName("PrimaryButton")
        save_button.clicked.connect(self.accept)
        actions.addWidget(cancel_button)
        actions.addWidget(save_button)
        layout.addLayout(actions)

    # ------------------------------------------------------------------
    def _color_button(self, color: str, on_click) -> QPushButton:
        button = QPushButton(color, self)
        button.setToolTip("Clique para escolher a cor")
        button.clicked.connect(on_click)
        self._paint_color_button(button, color)
        return button

    def _paint_color_button(
        self, button: QPushButton, color: str, *, focused: bool = False
    ) -> None:
        button.setText(color)
        if focused:
            border = f"2px solid {accent_text_color(self._app_primary)}"
        else:
            border = f"1px solid {BORDER}"
        button.setStyleSheet(
            f"background-color: {color};"
            f" color: {_readable_text(color)};"
            f" border: {border}; font-weight: 700;"
        )
        if button not in self._color_buttons:
            self._color_buttons.append(button)
            button.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        # A stylesheet própria do botão prevalece sobre a do diálogo,
        # então o contorno de foco dos botões de cor é aplicado aqui.
        if watched in self._color_buttons:
            if event.type() == QEvent.Type.FocusIn:
                self._paint_color_button(watched, watched.text(), focused=True)
            elif event.type() == QEvent.Type.FocusOut:
                self._paint_color_button(watched, watched.text())
        return super().eventFilter(watched, event)

    def _pick_color(self, current: str) -> str | None:
        color = QColorDialog.getColor(
            QColor(current), self, "Selecionar cor"
        )
        if not color.isValid():
            return None
        return color.name().upper()

    def _pick_app_primary(self) -> None:
        picked = self._pick_color(self._app_primary)
        if picked is not None:
            self._app_primary = picked
            self._paint_color_button(
                self._app_primary_button,
                picked,
                focused=self._app_primary_button.hasFocus(),
            )

    def _pick_graph_primary(self) -> None:
        picked = self._pick_color(self._graph_primary)
        if picked is not None:
            self._graph_primary = picked
            self._paint_color_button(
                self._graph_primary_button,
                picked,
                focused=self._graph_primary_button.hasFocus(),
            )

    def _add_secondary_row(self, color: str | None = None) -> None:
        if color is None:
            picked = self._pick_color("#4C8DFF")
            if picked is None:
                return
            color = picked

        row_widget = QWidget(self._secondary_container)
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)

        holder = {"color": color}
        color_button = QPushButton(color, row_widget)
        color_button.setToolTip("Clique para escolher a cor")
        self._paint_color_button(color_button, color)

        def pick() -> None:
            picked = self._pick_color(holder["color"])
            if picked is not None:
                holder["color"] = picked
                self._paint_color_button(
                    color_button, picked, focused=color_button.hasFocus()
                )

        color_button.clicked.connect(pick)
        row_layout.addWidget(color_button, stretch=1)

        remove_button = QPushButton("[ Remover ]", row_widget)
        remove_button.setToolTip("Remove esta cor secundária")
        row_layout.addWidget(remove_button)

        self._secondary_rows.append(holder)
        self._secondary_layout.addWidget(row_widget)

        def remove() -> None:
            if holder in self._secondary_rows:
                self._secondary_rows.remove(holder)
            # Sem isto o botão destruído continuava no filtro de foco.
            if color_button in self._color_buttons:
                self._color_buttons.remove(color_button)
            color_button.removeEventFilter(self)
            row_widget.setParent(None)
            row_widget.deleteLater()

        remove_button.clicked.connect(remove)

    # ------------------------------------------------------------------
    def result_config(self) -> AppConfig:
        """Configuração montada a partir dos valores escolhidos."""
        return AppConfig(
            app_primary=self._app_primary,
            graph_primary=self._graph_primary,
            graph_secondary=tuple(
                holder["color"] for holder in self._secondary_rows
            ),
            last_repository=self._last_repository,
            recent_repositories=self._recent_repositories,
            editor=self._editor,
            commit_page_size=self._commit_page_size,
        )
