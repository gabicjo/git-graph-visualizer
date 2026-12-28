"""Delegate que pinta a coluna do grafo da tabela de commits.

Desenha, para cada linha, as lanes verticais que a atravessam, as
curvas Bézier de branch/merge (entrando/saindo do ponto do commit)
e o ponto — preenchido na cor da lane, vazado quando é o HEAD.
"""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from .graph import GraphRow, lane_color
from .theme import (
    ACCENT_TEXT,
    CARD,
    CARD_HOVER,
    SELECTED,
    TEXT,
    readable_text_color,
)

LANE_SPACING = 18
_EDGE_PADDING = 7
_LINE_WIDTH = 2.0
_DOT_RADIUS = 5.0


def graph_column_width(lane_count: int) -> int:
    """Largura em px da coluna do grafo para ``lane_count`` lanes."""
    return int(2 * _EDGE_PADDING + max(1, lane_count) * LANE_SPACING)


def _cell_background(option: QStyleOptionViewItem) -> str:
    if option.state & QStyle.StateFlag.State_Selected:
        # Célula atual com o widget focado: tom distinto do restante da linha.
        if option.state & QStyle.StateFlag.State_HasFocus:
            return CARD_HOVER
        return SELECTED
    if option.state & QStyle.StateFlag.State_MouseOver:
        return CARD_HOVER
    return CARD


def _draw_focus_rect(
    painter: QPainter, option: QStyleOptionViewItem, color: str
) -> None:
    """Contorno da célula atual quando a tabela está focada."""
    if not (option.state & QStyle.StateFlag.State_HasFocus):
        return
    # Sólido por dentro da célula: drawRect na borda seria clipado/mesclado.
    rect = option.rect
    painter.fillRect(
        QRect(rect.left(), rect.top(), rect.width(), 1), QColor(color)
    )
    painter.fillRect(
        QRect(rect.left(), rect.bottom(), rect.width(), 1), QColor(color)
    )
    painter.fillRect(
        QRect(rect.left(), rect.top(), 1, rect.height()), QColor(color)
    )
    painter.fillRect(
        QRect(rect.right(), rect.top(), 1, rect.height()), QColor(color)
    )


class GraphDelegate(QStyledItemDelegate):
    """Pinta apenas linhas/curvas/ponto; não desenha texto."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: tuple[GraphRow, ...] = ()
        self._focus_color = ACCENT_TEXT

    def set_rows(self, rows: tuple[GraphRow, ...]) -> None:
        self._rows = rows

    def set_focus_color(self, color: str) -> None:
        self._focus_color = color

    # ------------------------------------------------------------------
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        if index.row() >= len(self._rows):
            super().paint(painter, option, index)
            return

        row = self._rows[index.row()]
        rect = option.rect
        background = _cell_background(option)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(rect, QColor(background))

        center_y = rect.top() + rect.height() / 2
        dot = QPointF(self._x(rect, row.lane), center_y)

        # Lanes que atravessam, terminam ou nascem nesta linha.
        for lane in range(row.lane_count):
            if lane == row.lane:
                continue
            color = QColor(lane_color(lane))
            lane_x = self._x(rect, lane)
            if lane in row.incoming_lanes:
                self._curve(
                    painter,
                    QPointF(lane_x, rect.top()),
                    dot,
                    color,
                )
            elif lane in row.outgoing_lanes:
                self._curve(
                    painter,
                    dot,
                    QPointF(lane_x, rect.bottom()),
                    color,
                )
            elif self._active(row.active_before, lane) and self._active(
                row.active_after, lane
            ):
                self._line(painter, lane_x, rect.top(), lane_x, rect.bottom(), color)
            elif self._active(row.active_before, lane):
                self._line(painter, lane_x, rect.top(), lane_x, center_y, color)
            elif self._active(row.active_after, lane):
                self._line(painter, lane_x, center_y, lane_x, rect.bottom(), color)

        # Continuação da própria lane (acima e abaixo do ponto).
        own_color = QColor(lane_color(row.lane))
        own_x = dot.x()
        if self._active(row.active_before, row.lane) or row.incoming_lanes:
            self._line(painter, own_x, rect.top(), own_x, center_y, own_color)
        if self._active(row.active_after, row.lane):
            self._line(painter, own_x, center_y, own_x, rect.bottom(), own_color)

        self._draw_dot(painter, dot, own_color, row.is_head, background)
        _draw_focus_rect(painter, option, self._focus_color)
        painter.restore()

    # ------------------------------------------------------------------
    @staticmethod
    def _x(rect: QRect, lane: int) -> float:
        return rect.left() + _EDGE_PADDING + lane * LANE_SPACING + LANE_SPACING / 2

    @staticmethod
    def _active(flags: tuple[bool, ...], lane: int) -> bool:
        return lane < len(flags) and flags[lane]

    @staticmethod
    def _line(
        painter: QPainter,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: QColor,
    ) -> None:
        pen = QPen(color, _LINE_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    @staticmethod
    def _curve(
        painter: QPainter,
        start: QPointF,
        end: QPointF,
        color: QColor,
    ) -> None:
        """Curva em S: sai vertical de um ponto e chega vertical no outro."""
        path = QPainterPath(start)
        path.cubicTo(
            QPointF(start.x(), end.y()),
            QPointF(end.x(), start.y()),
            end,
        )
        pen = QPen(color, _LINE_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPath(path)

    @staticmethod
    def _draw_dot(
        painter: QPainter,
        center: QPointF,
        color: QColor,
        is_head: bool,
        background: str,
    ) -> None:
        outer = QRectF(
            center.x() - _DOT_RADIUS,
            center.y() - _DOT_RADIUS,
            2 * _DOT_RADIUS,
            2 * _DOT_RADIUS,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(outer)
        if is_head:
            inner_radius = _DOT_RADIUS - 2.5
            inner = QRectF(
                center.x() - inner_radius,
                center.y() - inner_radius,
                2 * inner_radius,
                2 * inner_radius,
            )
            painter.setBrush(QColor(background))
            painter.drawEllipse(inner)


class CommitMessageDelegate(QStyledItemDelegate):
    """Pinta a mensagem do commit seguida da pill da branch, se houver.

    A pill usa a cor da lane do commit no grafo como fundo (quadrada,
    como todo o design system) e só aparece em commits de branches
    não-principais (``GraphRow.branch_label``).
    """

    _PADDING = 8
    _GAP = 8
    _PILL_HEIGHT = 18
    _PILL_PADDING_X = 6

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: tuple[GraphRow, ...] = ()
        self._focus_color = ACCENT_TEXT

    def set_rows(self, rows: tuple[GraphRow, ...]) -> None:
        self._rows = rows

    def set_focus_color(self, color: str) -> None:
        self._focus_color = color

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        if index.row() >= len(self._rows):
            super().paint(painter, option, index)
            return

        row = self._rows[index.row()]
        rect = option.rect
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(rect)
        painter.fillRect(rect, QColor(_cell_background(option)))
        painter.setFont(option.font)
        painter.setPen(QColor(TEXT))

        metrics = QFontMetrics(option.font)
        available = rect.width() - 2 * self._PADDING

        pill_font = QFont(option.font)
        pill_font.setPointSize(9)
        pill_font.setBold(True)
        pill_metrics = QFontMetrics(pill_font)
        tag_font = QFont(option.font)
        tag_font.setPointSize(9)
        tag_metrics = QFontMetrics(tag_font)

        # Pills: branch (preenchida) e tags (contorno na cor secundária).
        # Tags são metadados do commit e não afetam as lanes do grafo.
        pills: list[tuple[str, bool, int]] = []
        reserved = 0
        branch = row.branch_label
        if branch:
            width = (
                pill_metrics.horizontalAdvance(branch)
                + 2 * self._PILL_PADDING_X
            )
            pills.append((branch, True, width))
            reserved = width
        for tag in row.tags:
            label = f"tag: {tag}"
            width = (
                tag_metrics.horizontalAdvance(label)
                + 2 * self._PILL_PADDING_X
            )
            gap = self._GAP if pills else 0
            if pills and available - reserved - gap - width < 60:
                break
            pills.append((label, False, width))
            reserved += gap + width
        text_available = available - (reserved + self._GAP if pills else 0)

        elided = metrics.elidedText(
            text,
            Qt.TextElideMode.ElideRight,
            max(0, text_available),
        )
        text_width = metrics.horizontalAdvance(elided)
        text_rect = QRect(
            rect.left() + self._PADDING,
            rect.top(),
            text_width,
            rect.height(),
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided,
        )

        pill_x = text_rect.right() + 1 + self._GAP
        for label, is_branch, width in pills:
            pill_rect = QRectF(
                pill_x,
                rect.center().y() - self._PILL_HEIGHT / 2,
                width,
                self._PILL_HEIGHT,
            )
            if is_branch:
                pill_color = QColor(lane_color(row.lane))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(pill_color)
                painter.drawRect(pill_rect)
                painter.setFont(pill_font)
                painter.setPen(
                    QColor(readable_text_color(lane_color(row.lane)))
                )
            else:
                painter.setPen(QPen(QColor(ACCENT_TEXT), 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(pill_rect.adjusted(0.5, 0.5, -0.5, -0.5))
                painter.setFont(tag_font)
                painter.setPen(QColor(ACCENT_TEXT))
            painter.drawText(
                pill_rect,
                Qt.AlignmentFlag.AlignCenter,
                label,
            )
            pill_x += width + self._GAP

        _draw_focus_rect(painter, option, self._focus_color)
        painter.restore()
