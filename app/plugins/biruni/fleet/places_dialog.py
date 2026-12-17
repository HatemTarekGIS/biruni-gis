"""The places of the vehicle panel: named areas (yards, sites, customers) a vehicle's arrival and departure is reported for.
The office adds them from a polygon layer (one place per feature) or from a point layer (a round place of a chosen
radius around each point) and takes the ones it no longer needs away. Saving them is the caller's work (places.save_places)."""
from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
                                 QLabel, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr
from . import places as P

FIRST, ISO_OPEN, ISO_CLOSE = "\u2068", "\u2066", "\u2069"      # first-strong isolate, left-to-right isolate, end of both
NAME_HINTS = ("name", "title", "label", "place", "site")


def _dim(label):
    pal = label.palette()
    pal.setColor(QPalette.ColorRole.WindowText, QApplication.palette().color(QPalette.ColorRole.PlaceholderText))
    label.setPalette(pal)
    label.setWordWrap(True)
    return label


class PlacesDialog(QDialog):
    def __init__(self, places=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Places"))
        self.setMinimumWidth(500)
        self._places = P.sanitize_places({"places": list(places)})
        v = QVBoxLayout(self)
        v.setSpacing(8)
        v.addWidget(_dim(QLabel(tr("A place is a named area such as a yard, a site or a customer. The vehicle panel reports "
                                   "when a vehicle arrives at one or leaves it."))))
        head = QLabel(tr("Add places from a layer"))
        head.setStyleSheet("font-weight: 600;")
        v.addWidget(head)
        form = QFormLayout()
        self.layer = QComboBox()
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsVectorLayer) and P.layer_kind(lyr) and not lyr.customProperty("biruni/volatile"):
                self.layer.addItem(lyr.name(), lyr.id())
        self.field = QComboBox()
        self.radius = QSpinBox()
        self.radius.setRange(*P.RADIUS_RANGE)
        self.radius.setValue(200)
        self.radius.setSuffix(" " + tr("m"))
        self.radius.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.radius_label = QLabel(tr("Radius around each point"))
        form.addRow(tr("Layer"), self.layer)
        form.addRow(tr("Name field"), self.field)
        form.addRow(self.radius_label, self.radius)
        v.addLayout(form)
        row = QHBoxLayout()
        self.result = _dim(QLabel())
        self.add = QPushButton(tr("Add the places"))
        self.add.clicked.connect(self._add)
        row.addWidget(self.result, 1)
        row.addWidget(self.add, 0, Qt.AlignmentFlag.AlignTop)
        v.addLayout(row)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFrameShadow(QFrame.Shadow.Sunken)
        v.addWidget(rule)
        self.count = QLabel()
        self.count.setStyleSheet("font-weight: 600;")
        v.addWidget(self.count)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Name"), tr("Shape")])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(170)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._enable)
        v.addWidget(self.table, 1)
        self.empty = _dim(QLabel(tr("There are no places yet. Choose a layer above and add its places.")))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.empty)
        buttons = QHBoxLayout()
        self.remove = QPushButton(tr("Remove the selected places"))
        self.remove.clicked.connect(self._remove)
        self.clear = QPushButton(tr("Remove all"))
        self.clear.clicked.connect(self._clear)
        ok, no = QPushButton(tr("Save")), QPushButton(tr("Cancel"))
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        buttons.addWidget(self.remove)
        buttons.addWidget(self.clear)
        buttons.addStretch(1)
        buttons.addWidget(ok)
        buttons.addWidget(no)
        v.addLayout(buttons)
        self.layer.currentIndexChanged.connect(self._layer_changed)
        self._layer_changed()
        self._fill()

    # ---- the layer
    def _layer(self):
        lid = self.layer.currentData()
        return QgsProject.instance().mapLayer(lid) if lid else None

    def _layer_changed(self):
        lyr = self._layer()
        self.field.clear()
        self.field.addItem(tr("None (the places are numbered)"), "")
        if lyr is not None:
            names = lyr.fields().names()
            for n in names:
                self.field.addItem(n, n)
            hint = next((n for n in names if n.lower() in NAME_HINTS), None)
            if hint:
                self.field.setCurrentIndex(self.field.findData(hint))
        point = lyr is not None and P.layer_kind(lyr) == "point"
        self.radius.setVisible(point)
        self.radius_label.setVisible(point)
        self.add.setEnabled(lyr is not None)
        self.result.setText(tr("The project has no polygon or point layer to take places from.") if lyr is None else "")

    def _add(self):
        lyr = self._layer()
        if lyr is None:
            return
        got = P.import_layer(lyr, self.field.currentData() or "", self.radius.value(), tr("Place {n}"))
        if got is None:
            self.result.setText(tr("This layer cannot give places."))
            return
        new, skipped = got
        self._places, added, left = P.merge_places(self._places, new)
        left += skipped
        text = tr("{n} places added.").format(n=added)
        if left:
            text += " " + tr("{n} left out (no usable shape, or the limit of {max} places).").format(n=left, max=P.PLACES_MAX)
        self.result.setText(text)
        self._fill()

    # ---- the list
    def _fill(self):
        self.table.setRowCount(len(self._places))
        for i, p in enumerate(self._places):
            shape = tr("Circle, {r} m").format(r=ISO_OPEN + str(p["r"]) + ISO_CLOSE) if p["r"] else tr("Polygon")
            for c, text in enumerate((FIRST + p["name"] + ISO_CLOSE, shape)):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, p["id"])
                self.table.setItem(i, c, it)
        self.count.setText(tr("{n} of {max} places").format(n=len(self._places), max=P.PLACES_MAX))
        self.table.setVisible(bool(self._places))
        self.empty.setVisible(not self._places)
        self._enable()

    def _enable(self):
        self.remove.setEnabled(bool(self.table.selectionModel().selectedRows()))
        self.clear.setEnabled(bool(self._places))

    def _remove(self):
        gone = {self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.table.selectionModel().selectedRows()}
        self._places = [p for p in self._places if p["id"] not in gone]
        self._fill()

    def _clear(self):
        self._places = []
        self.result.setText("")
        self._fill()

    def places(self):
        return list(self._places)
