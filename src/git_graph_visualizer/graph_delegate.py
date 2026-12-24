"""Delegate que pinta a coluna do grafo da tabela de commits.

Desenha, para cada linha, as lanes verticais que a atravessam, as
curvas Bézier de branch/merge (entrando/saindo do ponto do commit)
e o ponto — preenchido na cor da lane, vazado quando é o HEAD.
"""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from .graph import GraphRow, lane_color
from .theme import CARD, CARD_HOVER, SELECTED

LANE_SPACING = 18
_EDGE_PADDING = 7
_LINE_WIDTH = 2.0
_DOT_RADIUS = 5.0


def graph_column_width(lane_count: int) -> int:
    """Largura em px da coluna do grafo para ``lane_count`` lanes."""
    return int(2 * _EDGE_PADDING + max(1, lane_count) * LANE_SPACING)


class GraphDelegate(QStyledItemDelegate):
    """Pinta apenas linhas/curvas/ponto; não desenha texto."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: tuple[GraphRow, ...] = ()

    def set_rows(self, rows: tuple[GraphRow, ...]) -> None:
        self._rows = rows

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
        background = self._background(option)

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
        painter.restore()

    # ------------------------------------------------------------------
    @staticmethod
    def _background(option: QStyleOptionViewItem) -> str:
        if option.state & QStyle.StateFlag.State_Selected:
            return SELECTED
        if option.state & QStyle.StateFlag.State_MouseOver:
            return CARD_HOVER
        return CARD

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
