"""How a row of the Layers panel looks and what it says when the mouse rests on it.

The engine underlines the current layer and fades and slants the hidden ones. Here the current layer has a soft fill
and an accent bar at the reading start, hidden layers are dimmer but upright, groups and classes have their own
weight. The badges sit at the reading end: the engine puts them at the right in every language, in Arabic over the
tick and the name, where a click meant for the tick opened a badge. Facts of a layer (count, file, size, origin) are
read when its tooltip is asked for, never before."""
import time

from qgis.core import QgsLayerTree, QgsLayerTreeModel, QgsProject, QgsSymbolLegendNode
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QRect, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QPalette
from qgis.PyQt.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip

from ..i18n import tr
from ..theme import TOKENS

FOLD_ABOVE = 12     # a layer with more classes than this comes folded
CLASSES = 100       # only so many symbols of one layer are brought to one size
PATCH = 16          # the symbols beside the names, so that names start at one line
BAR = 3
BADGE, GAP = 16, 4
_FLAG = QgsLayerTreeModel.Flag.UseTextFormatting


def is_rtl(view):
    return view.layoutDirection() == Qt.LayoutDirection.RightToLeft


def _owner(badge):
    return badge.parent().metaObject().className() if badge.parent() is not None else ""


def badges(view, node):
    """The badges shown on a row, the first beside the name: the engine's "source not found" goes when ours is there."""
    found = view.indicators(node)
    if len(found) > 1 and any(b.objectName() == "biruniLayerHealth" for b in found):
        found = [b for b in found if "BadLayer" not in _owner(b)]
    return found


def badge_rects(view, row, n):
    """Where the n badges of a row are drawn, the first beside the name."""
    side = min(BADGE, row.height())
    port, y = view.viewport().rect(), row.top() + (row.height() - side) // 2
    step = side + GAP
    if is_rtl(view):
        return [QRect(port.left() + GAP + (n - 1 - i) * step, y, side, side) for i in range(n)]
    return [QRect(port.right() + 1 - (n - i) * step, y, side, side) for i in range(n)]


class RowDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.set_tokens(TOKENS["light"])

    def set_tokens(self, t):
        self.text, self.dim, self.accent, self.soft, self.hover = (
            QColor(t[k]) for k in ("text", "text_dim", "accent", "accent_soft", "hover"))

    def look(self, node):
        """(weight, colour, points smaller) of a row; `node` is None for a class of a layer's legend."""
        if node is None:
            return QFont.Weight.Normal, self.dim, 0.5
        if QgsLayerTree.isGroup(node):
            return QFont.Weight.DemiBold, self.text if node.isVisible() else self.dim, 0
        layer = node.layer()
        shown = node.isVisible() and (layer is None or layer.isInScaleRange(self.scale()))
        return QFont.Weight.Normal, self.text if shown else self.dim, 0

    def scale(self):
        return self.view.layerTreeModel().legendMapViewData()[2] or 1.0

    def initStyleOption(self, option, index):       # noqa: N802
        super().initStyleOption(option, index)
        node = self.view.index2node(index)
        weight, colour, less = self.look(node)
        if node is not None and index == self.view.currentIndex():
            weight = QFont.Weight.DemiBold
        font = QFont(option.font)
        font.setStyleName("")       # a font that names its style ("Regular") ignores the weight
        font.setWeight(weight)
        if less and font.pointSizeF() > 0:
            font.setPointSizeF(max(7.0, font.pointSizeF() - less))
        option.font = font
        option.palette.setColor(QPalette.ColorRole.Text, colour)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        node = self.view.index2node(index)
        current = index == self.view.currentIndex()
        marks = badges(self.view, node) if node is not None else []
        rects = badge_rects(self.view, option.rect, len(marks))
        state = QStyle.StateFlag
        if opt.state & state.State_Selected:
            painter.fillRect(option.rect, self.soft)
        elif opt.state & state.State_MouseOver:
            painter.fillRect(option.rect, self.hover)
        opt.state &= ~(state.State_Selected | state.State_MouseOver | state.State_HasFocus)
        if rects:       # the name ends where the badges begin
            if is_rtl(self.view):
                opt.rect.setLeft(max(opt.rect.left(), rects[0].right() + GAP))
            else:
                opt.rect.setRight(min(opt.rect.right(), rects[0].left() - GAP))
        super().paint(painter, opt, index)
        for mark, rect in zip(marks, rects):
            mark.icon().paint(painter, rect)
        if current:
            port, row = self.view.viewport().rect(), option.rect
            x = port.right() - BAR + 1 if is_rtl(self.view) else port.left()
            painter.save()
            painter.setClipping(False)
            painter.fillRect(QRect(x, row.top() + 2, BAR, row.height() - 4), self.accent)
            painter.restore()

    def sizeHint(self, option, index):      # noqa: N802
        size = super().sizeHint(option, index)
        size.setHeight(max(size.height(), option.fontMetrics.height() + 8))
        return size


def row_text(layer, project_crs=None):
    """The tooltip of a layer: its name, its facts, where it came from and what is worth knowing about it."""
    from html import escape

    from ..layer_info import facts_text, layer_facts
    from .health import describe, problems_of
    from .origin import origin_of, origin_text

    parts = [f"<b>{escape(layer.name())}</b>", facts_text(layer_facts(layer))]
    data = origin_of(layer)
    if data:
        parts.append(origin_text(data))
    parts += [describe(key, layer, None, project_crs) for key in problems_of(layer, project_crs) if key in ("empty", "crs")]
    return "<br>".join(p for p in parts if p)


class Rows(QObject):
    def __init__(self, plugin, view):
        super().__init__(view)
        self.plugin, self.view = plugin, view
        self.model = view.layerTreeModel()
        self.closed = False
        self.memory = {}        # layer id -> the engine's own words on its "temporary layer" badge
        self.tip = ("", 0.0, "")
        self.pressed, self.muted = None, []
        self.unmute = QTimer(self)
        self.unmute.setSingleShot(True)
        self.unmute.setInterval(0)
        self.unmute.timeout.connect(self.let_speak)
        self.was = (self.model.testFlag(_FLAG), self.model.autoCollapseLegendNodes(), QPalette(view.palette()),
                    view.testAttribute(Qt.WidgetAttribute.WA_SetPalette))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.settle)
        self.engine = view.itemDelegate()
        self.delegate = RowDelegate(view)
        self.model.setFlag(_FLAG, False)
        self.model.setAutoCollapseLegendNodes(FOLD_ABOVE)
        view.setItemDelegate(self.delegate)
        project = QgsProject.instance()
        self.conns = [(project.layersAdded, self.later), (project.readProject, self.later),
                      (project.layerTreeRoot().addedChildren, self.later), (self.model.dataChanged, self.later)]
        for sig, slot in self.conns:
            sig.connect(slot)
        self.refresh_theme()
        self.settle()

    def refresh_theme(self):
        theme = getattr(self.plugin, "theme", None)
        t = theme.tokens() if theme is not None else TOKENS["light"]
        self.delegate.set_tokens(t)
        pal = QPalette(self.view.palette())
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
            pal.setColor(group, QPalette.ColorRole.Highlight, QColor(t["accent_soft"]))
            pal.setColor(group, QPalette.ColorRole.HighlightedText, QColor(t["text"]))
        self.view.setPalette(pal)
        self.view.viewport().update()

    def later(self, *_args):
        if not self.closed:
            self.timer.start()

    def settle(self):
        """After the tree changed: one size for the symbols beside the names, our words on the engine's badge of
        temporary layers. Both stay as they are when nothing is new."""
        if self.closed:
            return
        if QApplication.activeModalWidget() is not None:    # a project half read behind a question of the engine
            self.timer.start()
            return
        for node in QgsProject.instance().layerTreeRoot().findLayers():
            for patch in [self.model.legendNodeEmbeddedInParent(node), *self.model.layerLegendNodes(node)[:CLASSES]]:
                if isinstance(patch, QgsSymbolLegendNode):
                    size = patch.iconSize()
                    if size.width() > PATCH or size.height() > PATCH:
                        patch.setIconSize(size.scaled(PATCH, PATCH, Qt.AspectRatioMode.KeepAspectRatio))
            layer = node.layer()
            if layer is not None and layer.isTemporary():
                for badge in self._memory_badges(node):
                    text = tr("Temporary layer: it is lost when Biruni closes. Click to save it.")
                    if badge.toolTip() != text:
                        self.memory.setdefault(layer.id(), badge.toolTip())
                        badge.setToolTip(text)

    def _memory_badges(self, node):
        return [b for b in self.view.indicators(node) if "Memory" in _owner(b)]

    def badge_under(self, pos):
        """-> (index, badge) under this point of the view; None where there is none."""
        index = self.view.indexAt(pos)
        node = self.view.index2node(index) if index.isValid() else None
        if node is None:
            return index, None
        marks = badges(self.view, node)
        for mark, rect in zip(marks, badge_rects(self.view, self.view.visualRect(index), len(marks))):
            if rect.adjusted(-GAP // 2, -GAP, GAP // 2, GAP).contains(pos):
                return index, mark
        return index, None

    def mouse(self, event):
        """A click on a badge is the badge's alone -> True when the view must not see this press or release."""
        press = event.type() == QEvent.Type.MouseButtonPress
        if event.button() != Qt.MouseButton.LeftButton or not (press or event.type() == QEvent.Type.MouseButtonRelease):
            return False
        pos = event.position().toPoint()
        index, mark = self.badge_under(pos)
        if press:
            self.pressed = mark
            return mark is not None
        pressed, self.pressed = self.pressed, None
        if pressed is not None:
            if mark is pressed:
                mark.clicked.emit(index)
            return True
        node = self.view.index2node(index) if index.isValid() else None
        if node is not None:    # the engine still looks for a click at the right edge, where no badge is drawn now
            self.muted = self.view.indicators(node)
            for b in self.muted:
                b.blockSignals(True)
            self.unmute.start()
        return False

    def let_speak(self):
        for b in self.muted:
            if not sip.isdeleted(b):
                b.blockSignals(False)
        self.muted = []

    def show_tip(self, event):
        """The mouse rests on a row -> True when a tooltip was shown."""
        index, mark = self.badge_under(event.pos())
        if mark is not None:
            QToolTip.showText(event.globalPos(), mark.toolTip(), self.view.viewport())
            return True
        node = self.view.index2node(index) if index.isValid() else None
        if node is None or not QgsLayerTree.isLayer(node) or node.layer() is None:
            return False
        lid, at, text = self.tip
        if lid != node.layerId() or time.monotonic() - at > 2:
            text = row_text(node.layer(), QgsProject.instance().crs())
            self.tip = (node.layerId(), time.monotonic(), text)
        QToolTip.showText(event.globalPos(), text, self.view.viewport(), self.view.visualRect(index))
        return True

    def teardown(self):
        self.closed = True
        self.timer.stop()
        self.let_speak()
        for sig, slot in self.conns:
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        for node in QgsProject.instance().layerTreeRoot().findLayers():
            old = self.memory.get(node.layerId())
            for badge in self._memory_badges(node) if old else ():
                badge.setToolTip(old)
        flag, fold, palette, own = self.was
        self.model.setFlag(_FLAG, flag)
        self.model.setAutoCollapseLegendNodes(fold)
        if not sip.isdeleted(self.engine):
            self.view.setItemDelegate(self.engine)
        self.view.setPalette(palette if own else QPalette())
        self.delegate.deleteLater()
