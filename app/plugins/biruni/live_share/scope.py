"""What the people with the link may see: the layers, their columns and the part of the map the user chose.

Without a choice the share shows every layer that is on the map, as before. With one it is a list of what is allowed:
a layer added later, or a column added later, stays out until it is ticked here. The choice is kept in the project.
"""
import json
import math

from qgis.core import QgsMapLayerStyle, QgsProject, QgsRectangle, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QPushButton, QRadioButton, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout)

from ..i18n import tr

GROUP, ENTRY = "BiruniLiveShare", "/scope"
ROLE = Qt.ItemDataRole.UserRole


class Scope:
    """layers: {layer id: names of its columns that may be seen}, or None for everything on the map;
    area: [x0, y0, x1, y1] in EPSG:3857, or None for the whole map."""

    def __init__(self, layers=None, area=None):
        self.layers = layers
        self.area = area
        self._quiet = {}        # layer id -> its style without labels, when a label shows a column left out

    @classmethod
    def load(cls):
        raw, ok = QgsProject.instance().readEntry(GROUP, ENTRY, "")
        if not raw:
            return cls()
        try:
            d = json.loads(raw)
            layers = d["layers"]
            if layers is not None:
                layers = {str(k): [str(n) for n in v] for k, v in layers.items()}
            area = d["area"]
            if area is not None:
                area = [float(v) for v in area]
                if len(area) != 4 or not all(math.isfinite(v) for v in area) or area[0] >= area[2] or area[1] >= area[3]:
                    raise ValueError("area")
            return cls(layers, area)
        except (ValueError, TypeError, KeyError, AttributeError):
            return cls({}, None)     # a choice was made and cannot be read: nothing is shown rather than everything

    def save(self):
        if self.layers is None and self.area is None:
            QgsProject.instance().removeEntry(GROUP, ENTRY)
        else:
            QgsProject.instance().writeEntry(GROUP, ENTRY, json.dumps({"layers": self.layers, "area": self.area}))

    def limited(self):
        return self.layers is not None or self.area is not None

    def allows(self, layer):
        return self.layers is None or layer.id() in self.layers

    def column(self, layer, name):
        return name in self._shown(layer)

    def shown_columns(self, layer):
        """The columns whose values they may see: the chosen ones, never a personal one (share/columns.py)."""
        return self._shown(layer)

    def title_allowed(self, layer):
        from ..share.columns import expression_allowed

        return expression_allowed(layer.displayExpression(), layer, self._shown(layer))

    def _shown(self, layer):
        from ..share.columns import allowed_names

        return allowed_names(layer, None if self.layers is None else self.layers.get(layer.id(), ()))

    def rect(self):
        return QgsRectangle(*self.area) if self.area else None

    def restyle(self):
        """The map or the choice changed: the styles without labels are made again when they are needed."""
        self._quiet.clear()

    def overrides(self, layers):
        """{layer id: style XML} for the layers whose labels would show a column that is left out."""
        from ..share.columns import labels_allowed

        for lyr in layers:
            if lyr.id() in self._quiet or not isinstance(lyr, QgsVectorLayer):
                continue
            xml = ""
            if lyr.labelsEnabled() and not labels_allowed(lyr, self._shown(lyr)):
                copy = lyr.clone()
                copy.setLabelsEnabled(False)
                style = QgsMapLayerStyle()
                style.readFromLayer(copy)
                xml = style.xmlData()
            self._quiet[lyr.id()] = xml
        return {lyr.id(): self._quiet[lyr.id()] for lyr in layers if self._quiet.get(lyr.id())}


class ScopeDialog(QDialog):
    def __init__(self, canvas, view, parent=None):
        """view: the map's present view in EPSG:3857."""
        super().__init__(parent)
        self.setObjectName("LiveShareScope")
        self.setWindowTitle(tr("What they can see"))
        self.resize(470, 560)
        self.view = [float(x) for x in view]
        now = Scope.load()
        self.area = now.area
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 14)
        v.setSpacing(10)
        v.addWidget(self._text(tr("Choose the layers, and the columns that show when a feature is tapped. Columns that look "
                                  "personal are not ticked at first. Labels that use a column you leave out are not "
                                  "drawn. A layer you add to the map later stays out until you tick it here.")))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(tr("Layers and columns they can see"))
        v.addWidget(self.tree, 1)
        self._fill(canvas, now)
        self.whole = QRadioButton(tr("The whole map"))
        self.part = QRadioButton(tr("Only the part that is on my screen now"))
        v.addWidget(self.whole)
        v.addWidget(self.part)
        self.kept = QRadioButton(tr("The part I chose before"))
        self.kept.setVisible(bool(now.area))
        v.addWidget(self.kept)
        (self.kept if now.area else self.whole).setChecked(True)
        bb = QDialogButtonBox()
        ok = bb.addButton(tr("Apply"), QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setObjectName("Primary")
        ok.setDefault(True)
        every = bb.addButton(tr("Show everything again"), QDialogButtonBox.ButtonRole.ResetRole)
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        every.clicked.connect(self._everything)
        v.addWidget(bb)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(b is ok)
        self._look()

    def _text(self, t):
        w = QLabel(t)
        w.setWordWrap(True)
        return w

    def _look(self):
        from ..field_photos.capture_ui import tokens
        from ..widgets import panel_qss

        sheet = panel_qss(tokens(self), self.objectName())
        if sheet != self.styleSheet():
            self.setStyleSheet(sheet)

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)
        if e.type() == e.Type.PaletteChange and hasattr(self, "tree"):
            self._look()

    def _fill(self, canvas, now):
        from ..pubmap.build import fields_of

        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        for lyr in canvas.layers():
            top = QTreeWidgetItem(self.tree, [lyr.name()])
            top.setData(0, ROLE, lyr.id())
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            top.setCheckState(0, on if now.allows(lyr) else off)
            if not isinstance(lyr, QgsVectorLayer):
                continue
            known = now.layers is not None and lyr.id() in now.layers
            for d in fields_of(lyr):
                note = "(" + tr("marked personal") + ")" if d["locked"] else tr("(looks personal)")
                it = QTreeWidgetItem(top, [d["title"] + ("  " + note if d["personal"] else "")])
                it.setData(0, ROLE, d["name"])
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ticked = now.column(lyr, d["name"]) if known else not d["personal"]
                it.setCheckState(0, on if ticked and not d["locked"] else off)
                it.setDisabled(d["locked"])

    def scope(self):
        layers = {}
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.checkState(0) == Qt.CheckState.Checked:
                layers[top.data(0, ROLE)] = [top.child(k).data(0, ROLE) for k in range(top.childCount())
                                             if top.child(k).checkState(0) == Qt.CheckState.Checked]
        area = self.view if self.part.isChecked() else self.area if self.kept.isChecked() else None
        return Scope(layers, area)

    def _apply(self):
        self.scope().save()
        self.accept()

    def _everything(self):
        Scope().save()
        self.accept()
