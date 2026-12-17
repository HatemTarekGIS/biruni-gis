"""The six relation cards of the Location tab: a larger picture, the word, and the one line that says what it means
on the card itself. Three to a row when there is room (two when narrow), every card as tall as the tallest."""
from qgis.PyQt.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import QApplication, QLayout

from ..ui_kit import pictures
from ..ui_kit.cards import CardGrid, PictureCard
from ..ui_kit.draw import focus_ring, hairline, smooth, visual, widget_font

PIC = (84, 56)              # the picture (the kit's cards draw 60 x 40)
PAD = 10
GAP = 8
MIN_CELL = 112              # three to a row from 3 cells of this width on, two below it
TICK = 16
WRAP = int(Qt.TextFlag.TextWordWrap.value)
CENTER_TOP = int(Qt.AlignmentFlag.AlignHCenter.value) | int(Qt.AlignmentFlag.AlignTop.value)


class RelationCard(PictureCard):
    """A PictureCard that is big enough to carry its explanation. The state, keyboard and hover logic are the kit's."""

    def _fonts(self):
        title = widget_font(self, delta=1.0, bold=True)
        hint = widget_font(self, bold=False)
        return title, hint

    def height_for(self, width):
        title, hint = self._fonts()
        inner = max(40, width - 2 * PAD - 4)
        lines = QFontMetrics(hint).boundingRect(0, 0, inner, 10000, int(Qt.AlignmentFlag.AlignHCenter.value) | WRAP,
                                                self._hint).height()
        return 2 + PAD + PIC[1] + 6 + QFontMetrics(title).height() + 4 + lines + PAD + 2

    def sizeHint(self):
        return QSize(MIN_CELL, self.height_for(MIN_CELL))

    def minimumSizeHint(self):
        return QSize(MIN_CELL - 16, self.height_for(MIN_CELL - 16))

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        blocked = bool(self._reason) or not self.isEnabled()
        checked = self.isChecked() and not self._reason
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if checked:
            bg, line, width = QColor(t["accent_soft"]), QColor(t["accent"]), 2.0
        elif self.isDown() and not blocked:
            bg, line, width = QColor(t["pressed"]), QColor(t["control_border"]), 1.0
        elif self.underMouse() and not blocked:
            bg, line, width = QColor(t["card_hover"]), QColor(t["control_border"]), 1.0
        else:
            bg, line, width = QColor(t["card"]), QColor(t["border"]), 1.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 8, 8)
        hairline(p, rect, line, 8, width)

        pm = pictures.picture(self._picture, t, PIC, self.devicePixelRatioF(), self.isRightToLeft()) if self._picture else None
        y = rect.top() + PAD
        if pm is not None:
            p.setOpacity(0.38 if blocked else 1.0)
            p.drawPixmap(QPointF(rect.center().x() - PIC[0] / 2, y), pm)
            p.setOpacity(1.0)
        y += PIC[1] + 6
        title_font, hint_font = self._fonts()
        p.setLayoutDirection(self.layoutDirection())
        p.setFont(title_font)
        p.setPen(QColor(t["text_disabled"] if blocked else t["accent"] if checked else t["text"]))
        fm = QFontMetrics(title_font)
        inner = rect.width() - 2 * PAD + 6
        x = rect.left() + (rect.width() - inner) / 2
        p.drawText(QRectF(x, y, inner, fm.height()), int(Qt.AlignmentFlag.AlignHCenter.value) | int(Qt.AlignmentFlag.AlignVCenter.value),
                   fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(inner)))
        y += fm.height() + 4
        p.setFont(hint_font)
        p.setPen(QColor(t["text_disabled"] if blocked else t["text_dim"]))
        p.drawText(QRectF(x, y, inner, rect.bottom() - y - PAD / 2),
                   CENTER_TOP | WRAP, self._hint)

        if checked:     # a tick as well as the colour: the state never rests on colour alone
            c = QRectF(visual(self, QRect(int(rect.left()) + 6, int(rect.top()) + 6, TICK, TICK)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawEllipse(c)
            p.setPen(QPen(QColor(t["accent_text"]), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(c.left() + 4.2, c.center().y() + 0.2), QPointF(c.left() + 7.0, c.center().y() + 3.0),
                            QPointF(c.left() + 11.8, c.center().y() - 2.8)])
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 9)


class _Grid(QLayout):
    """Cells of equal width, three to a row when each can be MIN_CELL wide, else two; one row height for all."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        if 0 <= i < len(self._items):
            item = self._items.pop(i)
            self.invalidate()
            return item
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def _live(self):
        return [i for i in self._items if not i.isEmpty() and i.widget() is not None]

    def _shape(self, width):
        """(columns, cell width, row height) for a layout ``width`` wide."""
        items = self._live()
        if not items:
            return 1, max(width, 1), 0
        cols = 3 if width >= 3 * MIN_CELL + 2 * GAP else 2
        cols = min(cols, len(items))
        cell = max(1, (width - (cols - 1) * GAP) // cols)
        return cols, cell, max(i.widget().height_for(cell) for i in items)

    def _height(self, width):
        m = self.contentsMargins()
        items = self._live()
        cols, _cell, row = self._shape(width - m.left() - m.right())
        rows = -(-len(items) // cols) if items else 0
        return m.top() + m.bottom() + (rows * row + (rows - 1) * GAP if rows else 0)

    def heightForWidth(self, width):
        return self._height(width)

    def minimumHeightForWidth(self, width):
        return self._height(width)

    def sizeHint(self):
        return QSize(3 * MIN_CELL + 2 * GAP, self._height(3 * MIN_CELL + 2 * GAP))

    def minimumSize(self):
        w = 2 * (MIN_CELL - 16) + GAP
        return QSize(w, self._height(w))

    def _rtl(self):
        w = self.parentWidget()
        return (w.layoutDirection() if w is not None else QApplication.layoutDirection()) == Qt.LayoutDirection.RightToLeft

    def setGeometry(self, rect):
        super().setGeometry(rect)
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        cols, cell, row = self._shape(area.width())
        rtl = self._rtl()
        for n, item in enumerate(self._live()):
            r, c = divmod(n, cols)
            x = c * (cell + GAP)
            left = area.right() - x - cell + 1 if rtl else area.left() + x
            item.setGeometry(QRect(QPoint(left, area.top() + r * (row + GAP)), QSize(cell, row)))


class RelationGrid(CardGrid):
    """CardGrid (same signals and methods) with the bigger cards; the explanation is on each card, so the hint line
    under the grid is not used."""

    card_class = RelationCard

    def make_flow(self, holder):
        return _Grid(holder)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.line.hide()
