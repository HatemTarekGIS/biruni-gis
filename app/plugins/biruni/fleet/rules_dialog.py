"""The alert rules of the vehicle panel: speed limit, long stop, silent phone, and the allowed area (a polygon layer of the
project, kept as WKT in EPSG:4326 next to the photos)."""
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox,
                                 QVBoxLayout)

from ..i18n import tr
from . import alerts

MAX_AREA_FEATURES = 50_000


def area_wkt(layer):
    """The polygons of a layer as one WKT in EPSG:4326 (what is selected, or else every feature); None when it has none
    or the result is too big to judge a position against."""
    if not isinstance(layer, QgsVectorLayer) or QgsWkbTypes.geometryType(layer.wkbType()) != QgsWkbTypes.GeometryType.PolygonGeometry:
        return None
    feats = layer.selectedFeatures() if layer.selectedFeatureCount() else layer.getFeatures()
    geoms = []
    for i, f in enumerate(feats):
        if i >= MAX_AREA_FEATURES:
            return None
        g = f.geometry()
        if g is not None and not g.isEmpty():
            geoms.append(g)
    if not geoms:
        return None
    xf = QgsCoordinateTransform(layer.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance().transformContext())
    whole = QgsGeometry.collectGeometry(geoms)
    if whole.transform(xf) != Qgis.GeometryOperationResult.Success:
        return None
    wkt = whole.asWkt(7)
    if len(wkt) > alerts.WKT_MAX:
        whole = whole.simplify(0.00002)
        wkt = whole.asWkt(7)
    return wkt if alerts.parse_wkt(wkt) else None


class RulesDialog(QDialog):
    def __init__(self, rules, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Alert rules"))
        self.setMinimumWidth(380)
        self._rules = alerts.sanitize_rules(rules)
        self._wkt, self._name = self._rules["area"]["wkt"], self._rules["area"]["name"]
        v = QVBoxLayout(self)
        form = QFormLayout()
        self.speed_on = QCheckBox(tr("Warn when a vehicle goes faster than"))
        self.speed = QSpinBox()
        self.speed.setRange(*alerts.SPEED_RANGE)
        self.speed.setSuffix(" " + tr("km/h"))
        self.stop_on = QCheckBox(tr("Warn when a vehicle stands longer than"))
        self.stop = QSpinBox()
        self.stop.setRange(*alerts.STOP_RANGE)
        self.stop.setSuffix(" " + tr("min"))
        self.silent_on = QCheckBox(tr("Warn when a phone stops reporting"))
        self.area_on = QCheckBox(tr("Warn when a vehicle leaves the allowed area"))
        self.layer = QComboBox()
        self.layer.addItem(tr("Keep the area as it is"), "")
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsVectorLayer) and lyr.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry \
                    and not lyr.customProperty("biruni/volatile"):
                self.layer.addItem(lyr.name(), lyr.id())
        self.area_now = QLabel()
        self.area_now.setWordWrap(True)
        self.area_clear = QPushButton(tr("Remove the area"))
        self.area_clear.clicked.connect(self._clear_area)
        for w in (self.speed_on, self.stop_on, self.silent_on, self.area_on):
            v.addWidget(w)
            if w is self.speed_on:
                v.addWidget(self.speed)
            elif w is self.stop_on:
                v.addWidget(self.stop)
        v.addWidget(QLabel(tr("The allowed area is a polygon layer of this project; if some of its polygons are selected, "
                              "only those are used.")))
        form.addRow(tr("Polygon layer"), self.layer)
        v.addLayout(form)
        row = QHBoxLayout()
        row.addWidget(self.area_now, 1)
        row.addWidget(self.area_clear)
        v.addLayout(row)
        self.note = QLabel()
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        buttons = QHBoxLayout()
        ok, no = QPushButton(tr("Save")), QPushButton(tr("Cancel"))
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        no.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(ok)
        buttons.addWidget(no)
        v.addLayout(buttons)
        r = self._rules
        self.speed_on.setChecked(r["speed"]["on"])
        self.speed.setValue(r["speed"]["kmh"])
        self.stop_on.setChecked(r["stop"]["on"])
        self.stop.setValue(r["stop"]["min"])
        self.silent_on.setChecked(r["silent"]["on"])
        self.area_on.setChecked(r["area"]["on"])
        self._show_area()

    def _show_area(self):
        self.area_now.setText(tr("The area now: {name}").format(name=self._name or tr("a polygon layer")) if self._wkt
                              else tr("No area is set."))
        self.area_clear.setEnabled(bool(self._wkt))

    def _clear_area(self):
        self._wkt = self._name = ""
        self.area_on.setChecked(False)
        self._show_area()

    def _accept(self):
        lid = self.layer.currentData()
        if lid:
            lyr = QgsProject.instance().mapLayer(lid)
            wkt = area_wkt(lyr) if lyr is not None else None
            if not wkt:
                self.note.setText(tr("This layer has no polygons that can be used as an area."))
                return
            self._wkt, self._name = wkt, alerts.plain(lyr.name(), 80)
        if self.area_on.isChecked() and not self._wkt:
            self.note.setText(tr("Choose a polygon layer first."))
            return
        self.accept()

    def rules(self):
        return alerts.sanitize_rules({
            "speed": {"on": self.speed_on.isChecked(), "kmh": self.speed.value()},
            "stop": {"on": self.stop_on.isChecked(), "min": self.stop.value()},
            "silent": {"on": self.silent_on.isChecked()},
            "area": {"on": self.area_on.isChecked(), "name": self._name, "wkt": self._wkt}})
