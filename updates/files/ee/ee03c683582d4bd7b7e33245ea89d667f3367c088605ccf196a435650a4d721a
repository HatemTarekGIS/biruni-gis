"""A layout that wraps its items into rows and follows the layout direction (rows start at the right in Arabic)."""
from qgis.PyQt.QtCore import QPoint, QRect, QSize, Qt
from qgis.PyQt.QtWidgets import QApplication, QLayout

GAP = 8


class FlowLayout(QLayout):
    """Items keep their size hints and wrap when the row is full. With ``equal=True`` every item gets the same
    width, so the rows line up like a grid and fill the width (cards)."""

    def __init__(self, parent=None, hspacing=GAP, vspacing=GAP, equal=False):
        super().__init__(parent)
        self._items = []
        self._h = hspacing
        self._v = vspacing
        self._equal = equal

    # -- QLayout --------------------------------------------------------------------------------------------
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

    def heightForWidth(self, width):
        return self._flow(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._flow(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def setSpacing(self, h, v=None):
        self._h, self._v = h, h if v is None else v
        self.invalidate()

    # -- the work -------------------------------------------------------------------------------------------
    def _rtl(self):
        w = self.parentWidget()
        direction = w.layoutDirection() if w is not None else QApplication.layoutDirection()
        return direction == Qt.LayoutDirection.RightToLeft

    def _flow(self, rect, test_only):
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        items = [i for i in self._items if not i.isEmpty()]
        if not items:
            return m.top() + m.bottom()
        hints = [i.sizeHint() for i in items]
        rtl = self._rtl()
        width = area.width()
        if self._equal:
            cell = max(h.width() for h in hints)
            cols = max(1, (width + self._h) // (cell + self._h))
            if cols < len(items):                    # even rows: six cards are 3 + 3, not 4 + 2
                rows = -(-len(items) // cols)
                cols = -(-len(items) // rows)
            cell = (width - (cols - 1) * self._h) // cols if width > 0 else cell
            hints = [QSize(cell, h.height()) for h in hints]
        rows, row, used = [], [], 0
        for item, hint in zip(items, hints):
            need = hint.width() + (self._h if row else 0)
            if row and used + need > width:
                rows.append(row)
                row, used, need = [], 0, hint.width()
            row.append((item, hint))
            used += need
        rows.append(row)
        y = area.top()
        for row in rows:
            height = max(h.height() for _, h in row)
            x = 0
            for item, hint in row:
                if not test_only:
                    left = area.right() - x - hint.width() + 1 if rtl else area.left() + x
                    item.setGeometry(QRect(QPoint(left, y + (height - hint.height()) // 2), hint))
                x += hint.width() + self._h
            y += height + self._v
        return y - self._v - rect.top() + m.bottom()
