"""The alert rules of the vehicle panel: speed limit (also per vehicle type), long stop, silent phone, working hours, the
named places, and the allowed area (a polygon layer of the project, kept as WKT in EPSG:4326 next to the photos)."""
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsCsException,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QTime, Qt
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
                                 QLabel, QPushButton, QScrollArea, QSpinBox, QTimeEdit, QVBoxLayout, QWidget)

from ..i18n import tr
from . import alerts
from .vehicle_types import LABELS, TYPES

# Python's weekday numbers (Monday is 0) in the order the Arabic week is written, Saturday first
DAYS = ((5, "Saturday"), (6, "Sunday"), (0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"), (4, "Friday"))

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
            g = QgsGeometry(g)
            g.convertToStraightSegment()     # curved boundaries (.crv shapefiles) as straight pieces
            geoms.append(g)
    if not geoms:
        return None
    xf = QgsCoordinateTransform(layer.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance().transformContext())
    whole = QgsGeometry.collectGeometry(geoms)
    try:
        if whole.transform(xf) != Qgis.GeometryOperationResult.Success:
            return None
    except QgsCsException:
        return None
    wkt = whole.asWkt(7)
    if len(wkt) > alerts.WKT_MAX:
        whole = whole.simplify(0.00002)
        wkt = whole.asWkt(7)
    return wkt if alerts.parse_wkt(wkt) else None


def _dim(label):
    """A note in the muted text colour of the theme."""
    pal = label.palette()
    pal.setColor(QPalette.ColorRole.WindowText, QApplication.palette().color(QPalette.ColorRole.PlaceholderText))
    label.setPalette(pal)
    label.setWordWrap(True)
    return label


def _ltr(widget, width=140):
    """Numbers and clock times read left to right, also in an Arabic window; a fixed width keeps the fields tidy."""
    widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    widget.setFixedWidth(width)
    return widget


def _pair(left, right):
    """A line with a text (a check box or a label) that takes the room and the field after it."""
    row = QHBoxLayout()
    row.addWidget(left, 1)
    row.addWidget(right)
    return row


class RulesDialog(QDialog):
    """places: the named places as places.py keeps them (a list); places() gives them back, places_changed says whether the
    office changed them here. The caller saves both the rules and the places."""

    def __init__(self, rules, parent=None, places=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Alert rules"))
        self.setMinimumWidth(520)
        self._rules = alerts.sanitize_rules(rules)
        self._wkt, self._name = self._rules["area"]["wkt"], self._rules["area"]["name"]
        self._places = list(places) if places else []
        self.places_changed = False
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(6)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        def section(title, first=False):
            if not first:
                rule = QFrame()
                rule.setFrameShape(QFrame.Shape.HLine)
                rule.setFrameShadow(QFrame.Shadow.Sunken)
                v.addSpacing(4)
                v.addWidget(rule)
            head = QLabel(title)
            head.setStyleSheet("font-weight: 600;")
            v.addWidget(head)

        # ---- driving
        section(tr("Driving"), True)
        self.speed_on = QCheckBox(tr("Warn when a vehicle goes faster than"))
        self.speed = _ltr(QSpinBox())
        self.speed.setRange(*alerts.SPEED_RANGE)
        self.speed.setSuffix(" " + tr("km/h"))
        v.addLayout(_pair(self.speed_on, self.speed))
        self.by_type = QGroupBox(tr("A different limit for some vehicle types"))
        self.by_type.setCheckable(True)
        tform = QFormLayout(self.by_type)
        self.type_spin = {}
        for t in TYPES:
            sp = _ltr(QSpinBox(), 170)
            sp.setRange(alerts.SPEED_RANGE[0] - 1, alerts.SPEED_RANGE[1])
            sp.setSpecialValueText(tr("Same as the general limit"))
            sp.setSuffix(" " + tr("km/h"))
            self.type_spin[t] = sp
            tform.addRow(tr(LABELS[t]), sp)
        v.addWidget(self.by_type)
        v.addWidget(_dim(QLabel(tr("A vehicle whose type is not set follows the general limit."))))
        self.stop_on = QCheckBox(tr("Warn when a vehicle stands longer than"))
        self.stop = _ltr(QSpinBox())
        self.stop.setRange(*alerts.STOP_RANGE)
        self.stop.setSuffix(" " + tr("min"))
        self.skip_places = QCheckBox(tr("Do not report a stop inside a named place"))
        v.addLayout(_pair(self.stop_on, self.stop))
        v.addWidget(self.skip_places)
        self.silent_on = QCheckBox(tr("Warn when a phone stops reporting"))
        v.addWidget(self.silent_on)

        # ---- working hours
        section(tr("Working hours"))
        self.hours_on = QCheckBox(tr("Warn when a vehicle moves outside working hours"))
        v.addWidget(self.hours_on)
        grid = QGridLayout()
        self.day_box = {}
        for i, (wd, name) in enumerate(DAYS):
            cb = QCheckBox(tr(name))
            self.day_box[wd] = cb
            grid.addWidget(cb, i // 4, i % 4)
        v.addLayout(grid)
        row = QHBoxLayout()
        self.t_from, self.t_to = _ltr(QTimeEdit(), 80), _ltr(QTimeEdit(), 80)
        for te in (self.t_from, self.t_to):
            te.setDisplayFormat("HH:mm")
        self.hours_from_label, self.hours_to_label = QLabel(tr("From")), QLabel(tr("to"))
        row.addWidget(self.hours_from_label)
        row.addWidget(self.t_from)
        row.addWidget(self.hours_to_label)
        row.addWidget(self.t_to)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(_dim(QLabel(tr("A phone set to send positions only during working hours sends nothing outside them, "
                                   "so this warning cannot appear for it."))))

        # ---- places
        section(tr("Places"))
        self.places_on = QCheckBox(tr("Warn when a vehicle arrives at or leaves a named place"))
        v.addWidget(self.places_on)
        self.dwell_label = QLabel(tr("A moving vehicle counts as arrived after"))
        self.dwell = _ltr(QSpinBox())
        self.dwell.setRange(*alerts.DWELL_RANGE)
        self.dwell.setSuffix(" " + tr("s"))
        v.addLayout(_pair(self.dwell_label, self.dwell))
        row = QHBoxLayout()
        self.places_now = QLabel()
        self.places_btn = QPushButton(tr("Places..."))
        self.places_btn.clicked.connect(self._edit_places)
        row.addWidget(self.places_now, 1)
        row.addWidget(self.places_btn)
        v.addLayout(row)

        # ---- the allowed area
        section(tr("Allowed area"))
        form = QFormLayout()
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
        v.addWidget(self.area_on)
        v.addWidget(_dim(QLabel(tr("The allowed area is a polygon layer of this project; if some of its polygons are selected, "
                                   "only those are used."))))
        form.addRow(tr("Polygon layer"), self.layer)
        v.addLayout(form)
        row = QHBoxLayout()
        row.addWidget(self.area_now, 1)
        row.addWidget(self.area_clear)
        v.addLayout(row)
        v.addStretch(1)

        self.note = QLabel()
        self.note.setWordWrap(True)
        outer.addWidget(self.note)
        buttons = QHBoxLayout()
        ok, no = QPushButton(tr("Save")), QPushButton(tr("Cancel"))
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        no.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(ok)
        buttons.addWidget(no)
        outer.addLayout(buttons)

        r = self._rules
        self.speed_on.setChecked(r["speed"]["on"])
        self.speed.setValue(r["speed"]["kmh"])
        self.by_type.setChecked(bool(r["speed"]["by_type"]))
        for t in TYPES:
            self.type_spin[t].setValue(r["speed"]["by_type"].get(t, self.type_spin[t].minimum()))
        self.stop_on.setChecked(r["stop"]["on"])
        self.stop.setValue(r["stop"]["min"])
        self.skip_places.setChecked(r["stop"]["skip_places"])
        self.silent_on.setChecked(r["silent"]["on"])
        self.hours_on.setChecked(r["hours"]["on"])
        for wd, cb in self.day_box.items():
            cb.setChecked(wd in r["hours"]["days"])
        self.t_from.setTime(QTime(r["hours"]["from"] // 60, r["hours"]["from"] % 60))
        self.t_to.setTime(QTime(r["hours"]["to"] // 60, r["hours"]["to"] % 60))
        self.places_on.setChecked(r["places"]["on"])
        self.dwell.setValue(r["places"]["dwell_s"])
        self.area_on.setChecked(r["area"]["on"])
        for cb in (self.speed_on, self.hours_on, self.places_on):
            cb.toggled.connect(self._enable)
        self.stop_on.toggled.connect(self._enable)
        self._enable()
        self._show_area()
        self._show_places()
        screen = self.screen() or QApplication.primaryScreen()
        want = body.sizeHint().height() + 120
        if screen is not None:
            want = min(want, int(screen.availableGeometry().height() * 0.88))
        self.resize(max(560, body.sizeHint().width() + 60), want)

    def _enable(self, _=None):
        on = self.speed_on.isChecked()
        self.speed.setEnabled(on)
        self.by_type.setEnabled(on)
        self.stop.setEnabled(self.stop_on.isChecked())
        h = self.hours_on.isChecked()
        for w in (*self.day_box.values(), self.t_from, self.t_to, self.hours_from_label, self.hours_to_label):
            w.setEnabled(h)
        p = self.places_on.isChecked()
        self.dwell.setEnabled(p)
        self.dwell_label.setEnabled(p)

    # ---- places
    def _show_places(self):
        self.places_now.setText(tr("Places in the list: {n}").format(n=len(self._places)))

    def _edit_places(self):
        from ..ui_kit.dialogs import run_dialog
        from .places_dialog import PlacesDialog

        dlg = PlacesDialog(self._places, self)
        if run_dialog(dlg):
            got = dlg.places()
            if got != self._places:
                self._places, self.places_changed = got, True
                self._show_places()

    def places(self):
        return list(self._places)

    # ---- the area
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
        if self.hours_on.isChecked():
            if not any(cb.isChecked() for cb in self.day_box.values()):
                self.note.setText(tr("Choose at least one working day."))
                return
            if self.t_from.time() == self.t_to.time():
                self.note.setText(tr("The working hours must begin and end at different times."))
                return
        self.accept()

    def rules(self):
        t0, t1 = self.t_from.time(), self.t_to.time()
        by_type = {t: sp.value() for t, sp in self.type_spin.items() if self.by_type.isChecked() and sp.value() >= sp.minimum() + 1}
        return alerts.sanitize_rules({
            "speed": {"on": self.speed_on.isChecked(), "kmh": self.speed.value(), "by_type": by_type},
            "stop": {"on": self.stop_on.isChecked(), "min": self.stop.value(), "skip_places": self.skip_places.isChecked()},
            "silent": {"on": self.silent_on.isChecked()},
            "hours": {"on": self.hours_on.isChecked(), "days": [wd for wd, cb in self.day_box.items() if cb.isChecked()],
                      "from": t0.hour() * 60 + t0.minute(), "to": t1.hour() * 60 + t1.minute()},
            "places": {"on": self.places_on.isChecked(), "dwell_s": self.dwell.value()},
            "area": {"on": self.area_on.isChecked(), "name": self._name, "wkt": self._wkt}})
