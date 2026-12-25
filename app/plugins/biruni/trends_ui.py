"""Small windows for the CRS doctor, Google Earth tours and KML, and publishing a website folder."""
import html
import os

from qgis.core import Qgis, QgsProject, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                                 QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .i18n import tr
from .theme import TOKENS
from .ui_kit.dialogs import run_dialog
from .version import APP_NAME
from .safe_text import bar_text

SEVERITY_COLOURS = {"error": TOKENS["light"]["danger"], "warning": TOKENS["light"]["warning"],
                    "info": TOKENS["light"]["info"]}
_SEVERITY_KEYS = {"error": "danger", "warning": "warning", "info": "info"}


def _layers(p):
    """The vector layers chosen in the Layers panel, else the visible ones."""
    chosen = [l for l in p.iface.layerTreeView().selectedLayers() if isinstance(l, QgsVectorLayer)]
    if chosen:
        return chosen
    root = QgsProject.instance().layerTreeRoot()
    return [n.layer() for n in root.findLayers()
            if n.isVisible() and isinstance(n.layer(), QgsVectorLayer) and n.layer().isValid()]


# ---- CRS doctor ------------------------------------------------------------------------------
class CrsDoctorDialog(QDialog):
    def __init__(self, plugin):
        super().__init__(plugin.mw)
        self.plugin = plugin
        self.setWindowTitle(tr("Why don't my layers line up?"))
        self.resize(640, 520)
        v = QVBoxLayout(self)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        v.addWidget(self.scroll)
        self.status = QLabel()
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        row = QHBoxLayout()
        again = QPushButton(tr("Check again"))
        again.clicked.connect(self.refresh)
        row.addWidget(again)
        from . import edit_crs_guard

        warn = QCheckBox(tr("Warn when I edit a layer in another coordinate system than the map"))
        warn.setChecked(edit_crs_guard.enabled())
        warn.toggled.connect(self._warn_toggled)
        row.addWidget(warn)
        row.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)
        self.refresh()

    def _warn_toggled(self, on):
        from . import edit_crs_guard

        edit_crs_guard.set_enabled(on)

    def refresh(self):
        from . import crs_doctor

        findings = crs_doctor.analyse()
        body = QWidget()
        lay = QVBoxLayout(body)
        if not findings:
            lay.addWidget(QLabel(tr("No problems found: every layer has a coordinate system and they line up.")))
        th = getattr(self.plugin, "theme", None)
        t = th.tokens() if th is not None else TOKENS["dark" if self.palette().window().color().lightness() < 128 else "light"]
        for f in findings:
            colour = t.get(_SEVERITY_KEYS.get(f.severity, "text_dim"), t["text_dim"])
            box = QLabel(f"<b style='color:{colour}'>{html.escape(f.title)}</b>"
                         f"{' — ' + html.escape(f.layer_name) if f.layer_name else ''}<br>"
                         f"<span>{html.escape(f.detail)}</span>")
            box.setWordWrap(True)
            box.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(box)
            compare = f.kind == "datum" and f.layer_id
            if f.fixes or compare:
                row = QHBoxLayout()
                if compare:
                    b = QPushButton(tr("Transformation truth…"))
                    b.clicked.connect(lambda _=False, lid=f.layer_id: self._truth(lid))
                    row.addWidget(b)
                for fix in f.fixes:
                    b = QPushButton(fix["label"])
                    b.clicked.connect(lambda _=False, fx=fix: self._apply(fx))
                    row.addWidget(b)
                row.addStretch(1)
                lay.addLayout(row)
        lay.addStretch(1)
        self.scroll.setWidget(body)

    def _truth(self, layer_id):
        from .crs_ui import truth

        layer = QgsProject.instance().mapLayer(layer_id)
        if layer is not None:
            truth.open(self.plugin, layer=layer, parent=self).finished.connect(lambda _r: self.refresh())

    def _apply(self, fix):
        from . import crs_doctor

        try:
            msg = crs_doctor.apply_fix(fix, iface=self.plugin.iface)
        except Exception as e:  # noqa: BLE001 - shown to the user
            msg = tr("The fix could not be applied: {e}").format(e=e)
        self.status.setText(str(msg))
        self.plugin.iface.mapCanvas().refreshAllLayers()
        self.refresh()


def crs_doctor(p):
    run_dialog(CrsDoctorDialog(p))


# ---- Google Earth -----------------------------------------------------------------------------
def earth_tour(p):
    from .share import kml_tour

    layers = _layers(p)
    if not layers:
        p.iface.messageBar().pushWarning(APP_NAME, tr("Choose the layers for the tour in the Layers panel."))
        return
    s = QgsSettings()
    start = s.value("biruni/earth-tour/dir", os.path.expanduser("~"))
    path, _ = QFileDialog.getSaveFileName(p.mw, tr("Google Earth tour"), os.path.join(start, "tour.kmz"),
                                          tr("Google Earth (*.kmz *.kml)"))
    if not path:
        return
    s.setValue("biruni/earth-tour/dir", os.path.dirname(path))
    lines = [l for l in layers if l.geometryType() == Qgis.GeometryType.Line]
    others = [l for l in layers if l not in lines[:1]]
    path, stops = kml_tour.export_tour(others or layers, path, QgsProject.instance().title() or tr("Tour"),
                                       route=lines[0] if lines else None)
    p.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("Tour saved with {n} stops: {p}").format(n=stops, p=path)))


def import_kml(p):
    from .share import kml_tour

    s = QgsSettings()
    path, _ = QFileDialog.getOpenFileName(p.mw, tr("Open KML / KMZ (with colours)"),
                                          s.value("biruni/earth-tour/dir", os.path.expanduser("~")),
                                          tr("Google Earth (*.kmz *.kml)"))
    if not path:
        return
    s.setValue("biruni/earth-tour/dir", os.path.dirname(path))
    layers = kml_tour.import_kml(path)
    if not layers:   # an empty or damaged file is not a success
        p.iface.messageBar().pushWarning(APP_NAME, bar_text(tr("No layer could be opened from {f}: the file has no features "
                                                      "or it is damaged.").format(f=os.path.basename(path))))
        return
    _zoom_to(p, layers)
    p.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("{n} layer(s) opened from {f}.").format(
        n=len(layers), f=os.path.basename(path))))


def _zoom_to(p, layers):
    """Show the opened layers: their combined extent in the map's coordinate system."""
    from qgis.core import QgsCoordinateTransform, QgsRectangle

    canvas = p.iface.mapCanvas()
    box = QgsRectangle()
    box.setNull()
    for lyr in layers:
        if lyr.extent().isNull():
            continue
        t = QgsCoordinateTransform(lyr.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance())
        box.combineExtentWith(t.transformBoundingBox(lyr.extent()))
    if not box.isNull():
        if box.width() == 0 or box.height() == 0:   # one point: a small window around it
            box.grow(0.005 if canvas.mapSettings().destinationCrs().isGeographic() else 500)
        box.scale(1.1)
        canvas.setExtent(box)
        canvas.refresh()


# ---- website ----------------------------------------------------------------------------------
def publish_site(p):
    from .share.webmap_dialog import SiteDialog

    chosen = [lyr.id() for lyr in p.iface.layerTreeView().selectedLayers() if isinstance(lyr, QgsVectorLayer)]
    dlg = SiteDialog(p, chosen or None)
    dlg.exec()
    dlg.deleteLater()
