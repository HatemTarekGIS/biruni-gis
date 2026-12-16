"""The list of classes of a "by type" style: a drag handle, how many features, an editable name, a colour, a tick.

A real model and view (at most 200 rows). The model holds plain rows; edits leave as signals and the panel changes the
renderer, then loads the rows again."""
from qgis.PyQt.QtCore import (QAbstractListModel, QMimeData, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal)
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPen
from qgis.PyQt.QtWidgets import (QAbstractItemView, QLineEdit, QListView, QSizePolicy, QStyle, QStyledItemDelegate)

from ..ui_kit import fmt
from ..ui_kit import tokens as tk
from ..ui_kit.draw import hairline, smooth, start_align, visual

ROW_H = 30
MAX_ROWS = 200
VISIBLE = 8
MIME = "application/x-biruni-style-row"
VALUE, LABEL, COLOUR, SHOWN, REST, COUNT = (Qt.ItemDataRole.UserRole + i for i in range(1, 7))


class CategoryModel(QAbstractListModel):
    """Rows are dicts {"value", "label", "color", "shown", "rest", "count"}."""

    label_edited = pyqtSignal(int, str)
    shown_changed = pyqtSignal(int, bool)
    moved = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows)[:MAX_ROWS]
        self.endResetModel()

    def rows(self):
        return list(self._rows)

    def rowCount(self, parent=QModelIndex()):      # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        row = self._rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, LABEL):
            return row["label"]
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return row["label"]
        return {VALUE: row["value"], COLOUR: row["color"], SHOWN: row["shown"], REST: row["rest"],
                COUNT: row.get("count")}.get(role)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):      # noqa: N802
        if not index.isValid() or role != Qt.ItemDataRole.EditRole:
            return False
        text = str(value).strip()
        if not text or text == self._rows[index.row()]["label"]:
            return False
        self._rows[index.row()]["label"] = text
        self.dataChanged.emit(index, index)
        self.label_edited.emit(index.row(), text)
        return True

    def toggle(self, row):
        r = self._rows[row]
        r["shown"] = not r["shown"]
        i = self.index(row)
        self.dataChanged.emit(i, i)
        self.shown_changed.emit(row, r["shown"])

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled
        if self._rows[index.row()]["rest"]:
            return base
        return base | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled

    # -- drag and drop --------------------------------------------------------------------------------------
    def supportedDropActions(self):      # noqa: N802
        return Qt.DropAction.MoveAction

    def mimeTypes(self):      # noqa: N802
        return [MIME]

    def mimeData(self, indexes):      # noqa: N802
        data = QMimeData()
        rows = sorted({i.row() for i in indexes if i.isValid()})
        data.setData(MIME, ",".join(str(r) for r in rows[:1]).encode("ascii"))
        return data

    def canDropMimeData(self, data, action, row, column, parent):      # noqa: N802
        return data.hasFormat(MIME)

    def dropMimeData(self, data, action, row, column, parent):      # noqa: N802
        if not data.hasFormat(MIME):
            return False
        try:
            src = int(bytes(data.data(MIME)).decode("ascii"))
        except ValueError:
            return False
        ins = row if row >= 0 else (parent.row() if parent.isValid() else len(self._rows))
        self.move_row(src, ins)
        return False       # the panel moves the class and loads the rows again; the view must not remove the source

    def move_row(self, src, insert_before):
        """Ask for class ``src`` to be put before place ``insert_before`` (counted before the move)."""
        last = len(self._rows)
        if self._rows and self._rows[-1]["rest"]:
            last -= 1       # the grey class of other values stays last
        ins = min(insert_before, last)
        dst = ins - 1 if ins > src else ins
        if 0 <= src < len(self._rows) and 0 <= dst < last and dst != src:
            self.moved.emit(src, dst)


class RowDelegate(QStyledItemDelegate):
    """Paints a class row from the tokens; a click on the colour or the tick is turned into a signal."""

    color_clicked = pyqtSignal(int, QRect)

    HANDLE, COUNTW, SWATCH, TICK = 16, 40, 22, 18

    def sizeHint(self, option, index):      # noqa: N802
        return QSize(option.rect.width(), ROW_H)

    def _parts(self, view, rect):
        """Rectangles of the parts, laid out from the left and mirrored for the view's direction."""
        def vis(r):
            return QStyle.visualRect(view.layoutDirection(), rect, r)

        x = rect.left() + 4
        handle = QRect(x, rect.top(), self.HANDLE, rect.height())
        x += self.HANDLE + 2
        count = QRect(x, rect.top(), self.COUNTW, rect.height())
        x += self.COUNTW + 8
        tick = QRect(rect.right() - 4 - self.TICK, rect.top() + (rect.height() - self.TICK) // 2, self.TICK, self.TICK)
        swatch = QRect(tick.left() - 6 - self.SWATCH, rect.top() + (rect.height() - 16) // 2, self.SWATCH, 16)
        label = QRect(x, rect.top(), max(10, swatch.left() - 8 - x), rect.height())
        return {"handle": vis(handle), "count": vis(count), "label": vis(label), "swatch": vis(swatch),
                "tick": vis(tick)}

    def paint(self, painter, option, index):
        view = option.widget
        t = tk.ambient(view)
        painter.save()
        smooth(painter)
        rect = option.rect.adjusted(0, 1, 0, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        over = bool(option.state & QStyle.StateFlag.State_MouseOver)
        shown = bool(index.data(SHOWN))
        if selected or over:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t["accent_soft"] if selected else t["hover"]))
            painter.drawRoundedRect(QRectF(rect).adjusted(1, 0, -1, 0), 6, 6)
        parts = self._parts(view, rect)
        ink = QColor(t["text"] if shown else t["text_disabled"])
        dim = QColor(t["text_dim"] if shown else t["text_disabled"])
        if not index.data(REST):        # the handle: six dots
            hc = parts["handle"].center()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t["text_disabled"] if not (selected or over) else t["text_dim"]))
            for dx in (-2.5, 2.5):
                for dy in (-4.0, 0.0, 4.0):
                    painter.drawEllipse(QPointF(hc.x() + dx, hc.y() + dy), 1.1, 1.1)
        font = option.font
        painter.setFont(font)
        n = index.data(COUNT)
        if n is not None:
            painter.setPen(dim)
            painter.drawText(parts["count"], int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute
                                                  | Qt.AlignmentFlag.AlignVCenter), fmt.count(n))
        label = index.data(LABEL) or ""
        fm = QFontMetrics(font)
        painter.setPen(ink)
        painter.setLayoutDirection(view.layoutDirection())
        painter.drawText(parts["label"], int(start_align(view) | Qt.AlignmentFlag.AlignVCenter),
                         fm.elidedText(label, Qt.TextElideMode.ElideRight, parts["label"].width()))
        sw = QRectF(parts["swatch"])
        painter.setBrush(QColor(index.data(COLOUR)))
        painter.setPen(QPen(QColor(t["control_border"]), 1.0))
        painter.setOpacity(1.0 if shown else 0.4)
        painter.drawRoundedRect(sw, 4, 4)
        painter.setOpacity(1.0)
        box = QRectF(parts["tick"]).adjusted(1, 1, -1, -1)
        if shown:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t["accent"]))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QPen(QColor(t["accent_text"]), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            c = box.center()
            painter.drawPolyline([c + QPointF(-3.6, 0.2), c + QPointF(-1.0, 2.8), c + QPointF(3.8, -2.6)])
        else:
            hairline(painter, box, QColor(t["control_border"]), 4)
        painter.restore()

    # -- the label editor -----------------------------------------------------------------------------------
    def createEditor(self, parent, option, index):      # noqa: N802
        ed = QLineEdit(parent)
        ed.setFrame(True)
        return ed

    def setEditorData(self, editor, index):      # noqa: N802
        editor.setText(index.data(LABEL) or "")
        editor.selectAll()

    def setModelData(self, editor, model, index):      # noqa: N802
        model.setData(index, editor.text(), Qt.ItemDataRole.EditRole)

    def updateEditorGeometry(self, editor, option, index):      # noqa: N802
        parts = self._parts(option.widget, option.rect)
        editor.setGeometry(parts["label"].adjusted(-2, 3, 2, -3))

    def editorEvent(self, event, model, option, index):      # noqa: N802
        if event.type() == event.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            parts = self._parts(option.widget, option.rect)
            pos = event.position().toPoint()
            if parts["tick"].adjusted(-4, -4, 4, 4).contains(pos):
                model.toggle(index.row())
                return True
            if parts["swatch"].adjusted(-3, -3, 3, 3).contains(pos):
                self.color_clicked.emit(index.row(), parts["swatch"])
                return True
        return super().editorEvent(event, model, option, index)


class CategoryView(QListView):
    """The class list. Space ticks, F2 edits, Alt with the arrows moves a class, the mouse drags it."""

    color_requested = pyqtSignal(int, QRect)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("KitCategories")
        self._model = CategoryModel(self)
        self.setModel(self._model)
        self._delegate = RowDelegate(self)
        self.setItemDelegate(self._delegate)
        self._delegate.color_clicked.connect(self.color_requested)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(True)
        self.setMouseTracking(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setUniformItemSizes(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)
        self.setAccessibleName("classes")
        self.fit()

    def model_(self):
        return self._model

    def set_rows(self, rows):
        bar = self.verticalScrollBar().value()
        self._model.set_rows(rows)
        self.fit()
        self.verticalScrollBar().setValue(bar)

    def fit(self):
        n = min(self._model.rowCount(), VISIBLE)
        self.setFixedHeight(max(1, n) * ROW_H + 4)

    def keyPressEvent(self, event):
        i = self.currentIndex()
        key = event.key()
        if key == Qt.Key.Key_Space and i.isValid():
            self._model.toggle(i.row())
        elif event.modifiers() & Qt.KeyboardModifier.AltModifier and key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and i.isValid():
            src = i.row()
            self._model.move_row(src, src - 1 if key == Qt.Key.Key_Up else src + 2)
        else:
            super().keyPressEvent(event)
