"""Display-only rows. All interactive items remain native menu actions."""
from collections import Counter
import re

from qgis.core import Qgis, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget, QWidgetAction

from ...i18n import format_number, tr
from ...layer_info import REMOTE

KINDS = {Qgis.GeometryType.Point: ("Points", "layers/kind-point"), Qgis.GeometryType.Line: ("Lines", "layers/kind-line"),
         Qgis.GeometryType.Polygon: ("Polygons", "layers/kind-polygon"), Qgis.GeometryType.Null: ("Table", "layers/kind-table")}


def isolate(value):
    return f"\u2066{value}\u2069"


def isolate_codes(text):
    return re.sub(r"(?:[A-Z]+:)?\d+(?:[.,:]\d+)*|[A-Za-z]:[\\/][^\n]+", r"⁦\g<0>⁩", text)


def number(value):
    return isolate(format_number(value, 0) if value >= 0 else "-")


def kind(layer):
    if isinstance(layer, QgsVectorLayer):
        return KINDS.get(layer.geometryType(), ("Vector", "shape"))
    if isinstance(layer, QgsRasterLayer):
        return "Raster", "layers/kind-raster"
    return "Layer", "stack"


def summary(layers, group, selected):
    if group is not None:
        nodes = group.findLayers()
        shown = sum(node.isVisible() for node in nodes)
        detail = tr("{shown} of {total} shown").format(shown=number(shown), total=number(len(nodes)))
        return group.name(), tr("Layer group"), "folder", shown / len(nodes) if nodes else 0, detail
    if len(layers) != 1:
        counts = Counter(kind(layer)[0] for layer in layers)
        detail = ", ".join(f"{number(count)} {tr(name).lower()}" for name, count in counts.items())
        return tr("{n} layers").format(n=number(len(layers))), detail, "stack", 1, tr("Selection")
    layer = layers[0]
    name, glyph = kind(layer)
    parts = [tr(name)]
    provider = layer.providerType()
    fraction = 1
    caption = "" if provider == "gdal" else isolate(provider)
    if isinstance(layer, QgsVectorLayer):
        total = layer.featureCount() if layer.isValid() and provider.lower() not in REMOTE else -1
        parts.append(tr("{n} features").format(n=number(total)))
        caption = tr("{n} selected").format(n=number(selected))
        if selected and total > 0:
            caption = tr("{selected} of {total} selected").format(selected=number(selected), total=number(total))
            fraction = min(1, selected / total)
    code = layer.crs().authid()
    if code:
        parts.append(isolate(code))
    if provider == "ogr" and layer.isValid():
        provider = layer.storageType() or provider
    if provider == "memory":
        parts.append(tr("Temporary layer"))     # it is gone when the program closes
    elif provider and isinstance(layer, QgsVectorLayer):
        parts.append(isolate(provider))
    return layer.name(), " · ".join(parts), glyph, fraction, caption


class Limb(QWidget):
    def __init__(self, fraction, brass):
        super().__init__()
        self.fraction = fraction
        self.brass = brass
        self.setFixedHeight(16)

    def paintEvent(self, event):
        painter = QPainter(self)
        width = self.width()
        if self.isRightToLeft():
            painter.translate(width, 0)
            painter.scale(-1, 1)
        filled = round(width * self.fraction)
        colour = QColor(self.brass)
        painter.setOpacity(0.26)
        painter.fillRect(0, 13, width, 3, colour)
        painter.setOpacity(1)
        painter.fillRect(0, 13, filled, 3, colour)
        painter.setPen(colour)
        for tick in range(0, width, 5):
            painter.setOpacity(1 if tick <= filled else 0.35)
            painter.drawLine(tick, 2 if tick % 50 == 0 else 7 if tick % 10 == 0 else 10, tick, 12)
        painter.end()


def display(menu, widget):
    action = QWidgetAction(menu)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    action.setDefaultWidget(widget)
    action.setEnabled(False)    # skipped by the keyboard
    menu.addAction(action)
    widget.setEnabled(True)     # but not drawn as switched off: the glyph would turn grey


class ElidedLabel(QLabel):
    def __init__(self, text, width):
        super().__init__()
        self.full_text = text
        self.setMaximumWidth(width)
        self.setToolTip(text)
        self.setAccessibleName(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideMiddle, self.width()))


def label(text, colour, size, width=None, bold=False):
    widget = ElidedLabel(text, width) if width else QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setStyleSheet(f"color:{colour};font-size:{size}px;font-weight:{600 if bold else 400};")
    widget.setText(text)
    return widget


def header(menu, info, colours, compact, glyphs):
    title, detail, glyph, fraction, caption = info
    if glyph == "folder":
        menu.setAccessibleName(f"{title}: {caption}")
    else:
        menu.setAccessibleName(f"{title}: {detail}. {caption}")
    if compact and glyph in ("folder", "stack"):
        title = menu.accessibleName()
    widget = QWidget(menu)
    widget.setObjectName("biruniPlate")
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    widget.setStyleSheet(f"#biruniPlate {{background:{colours['plate']};}}")
    widget.setFixedWidth(374)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(14, 4 if compact else 10, 14, 4 if compact else 8)
    layout.setSpacing(3)
    row = QHBoxLayout()
    row.setSpacing(10)
    ring = QLabel()
    size = 30 if compact else 34
    ring.setFixedSize(size, size)
    ring.setAlignment(Qt.AlignmentFlag.AlignCenter)
    ring.setStyleSheet(f"border:1px solid {colours['brass']};border-radius:{size // 2}px;")
    ring.setPixmap(glyphs[glyph])
    row.addWidget(ring)
    stack = QVBoxLayout()
    stack.setSpacing(0)
    stack.addWidget(label(title, colours["text"], 16, 300, True))
    row.addLayout(stack, 1)
    layout.addLayout(row)
    if compact:
        widget.setFixedHeight(40)
    else:
        stack.addWidget(label(detail, colours["text_dim"], 12, 300))
        layout.addWidget(Limb(fraction, colours["brass"]))
        layout.addWidget(label(caption, colours["text_dim"], 12, 344))
    display(menu, widget)


def heading(menu, text, colours, problem=False):
    widget = QWidget(menu)
    row = QHBoxLayout(widget)
    row.setContentsMargins(14, 6, 14, 3)
    row.setSpacing(8)
    if problem:
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background:{colours['amber']};border-radius:4px;")
        row.addWidget(dot)
        row.addWidget(label(isolate_codes(text), colours["text"], 13, 326), 1)
    else:
        row.addWidget(label(text, colours["brass"], 12, bold=True))
        rule = QWidget()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background:{colours['border']};")
        row.addWidget(rule, 1)
    display(menu, widget)
