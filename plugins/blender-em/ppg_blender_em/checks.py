"""The tick of the pane, drawn here: the theme of the program gives none to a pane with a background of its own."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton


class Check(QCheckBox):
    """A check whose box is seen on the dark theme too, and clearly off when it cannot be used."""

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt
        option = QStyleOptionButton()
        self.initStyleOption(option)
        box = QRectF(self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self))
        box = QRectF(box.left() + 0.5, box.center().y() - 7, 14, 14)
        colours, on = self.palette(), self.isChecked()
        ink = colours.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Text)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.4)
        filled = colours.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight)
        painter.setPen(QPen(filled if on else ink, 1.4, Qt.PenStyle.SolidLine if self.isEnabled() else Qt.PenStyle.DotLine))
        painter.setBrush(filled if on else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 3, 3)
        if on:
            painter.setPen(QPen(colours.color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText), 1.8))
            painter.drawPolyline(QPolygonF([box.topLeft() + QPointF(*p) for p in ((3, 7.5), (6, 10.5), (11, 4))]))
        painter.setPen(ink)
        place = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self)
        painter.drawText(place, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.hasFocus():
            painter.setPen(QPen(filled, 1, Qt.PenStyle.DotLine))
            painter.drawRect(QRectF(place).adjusted(-2, 1, 0, -1))


__all__ = ["Check"]
