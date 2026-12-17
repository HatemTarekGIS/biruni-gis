"""The "Vehicles" layer: one memory layer in EPSG:4326 (QGIS transforms it to the map), an arrow turned to the course for
a moving vehicle, a dot for a stopped or parked one, grey for a silent one, hollow when the place is predicted. The label
is the vehicle's name as plain text from a field: nothing a phone sent is ever evaluated as an expression.

The layer is the panel's, not the project's: it never marks the project as changed, its place in the layer tree is left
out of a saved project, the autosave and "Save temporary layers" leave it alone (custom property biruni/volatile), and a
project change or the user deleting it never leaves the panel with a dead object. QGIS writes the layer element itself
(the writeProject signal comes before the layers are written, so it cannot be stopped), so project.drop_volatile_layers() removes the empty copy that comes
back when the file is read.
"""
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProject,
    QgsProperty,
    QgsRuleBasedRenderer,
    QgsSimpleMarkerSymbolLayer,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, pyqtSignal
from qgis.PyQt.QtGui import QColor

from ..i18n import tr

VOLATILE = "biruni/volatile"
COLORS = {"moving": "#1E9E5A", "stopped": "#E0A020", "parked": "#3B6FD1", "silent": "#8A8F98", "off_shift": "#B3B9C2",
          "none": "#B3B9C2"}
FIELDS = ("dev", "name", "status", "src", "cog")
SIZE_ARROW, SIZE_DOT = 4.2, 3.4


def _symbol(status, hollow):
    color = QColor(COLORS.get(status, COLORS["none"]))
    arrow = status == "moving"
    sl = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Triangle if arrow else Qgis.MarkerShape.Circle,
                                    SIZE_ARROW if arrow else SIZE_DOT)
    if hollow:
        sl.setColor(QColor(color.red(), color.green(), color.blue(), 0))
        sl.setStrokeColor(color)
        sl.setStrokeWidth(0.7)
    else:
        sl.setColor(color)
        sl.setStrokeColor(QColor("#FFFFFF"))
        sl.setStrokeWidth(0.5)
    sym = QgsMarkerSymbol([sl])
    if arrow:
        sym.setDataDefinedAngle(QgsProperty.fromField("cog"))
    return sym


def _renderer():
    root = QgsRuleBasedRenderer.Rule(None)
    for status, text in (("moving", tr("Moving")), ("stopped", tr("Stopped")), ("parked", tr("Parked")),
                         ("silent", tr("Silent")), ("off_shift", tr("Off shift"))):
        for src, hollow, extra in (("measured", False, ""), ("predicted", True, " (" + tr("predicted") + ")")):
            if status != "moving" and src == "predicted":
                continue
            root.appendChild(QgsRuleBasedRenderer.Rule(_symbol(status, hollow), 0, 0,
                                                       f"\"status\" = '{status}' AND \"src\" = '{src}'", text + extra))
    root.appendChild(QgsRuleBasedRenderer.Rule(_symbol("none", False), 0, 0, "ELSE", tr("Unknown"), "", True))
    return QgsRuleBasedRenderer(root)


def _labeling():
    pal = QgsPalLayerSettings()
    pal.fieldName = "name"              # a plain field: the text is shown, never evaluated
    pal.isExpression = False
    fmt = QgsTextFormat()
    fmt.setSize(9)
    fmt.setColor(QColor("#1B1F24"))
    buf = fmt.buffer()
    buf.setEnabled(True)
    buf.setColor(QColor("#FFFFFF"))
    buf.setSize(1.0)
    fmt.setBuffer(buf)
    pal.setFormat(fmt)
    pal.dist = 1.5
    return QgsVectorLayerSimpleLabeling(pal)


def _sig(v):
    return (round(v["lat"], 6), round(v["lon"], 6), v["status"] or "", v["source"] or "", round(v["cog"] or 0), v["label"])


class VehicleLayer(QObject):
    """Keeps the layer and puts the vehicles' views on it. `gone` is emitted when the user deletes the layer."""

    gone = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.layer = None
        self._fids = {}                 # dev -> feature id
        self._sigs = {}
        self._own_removal = False
        self._clearing = False
        prj = QgsProject.instance()
        prj.layerWillBeRemoved.connect(self._will_remove)
        prj.writeProject.connect(self._strip)
        prj.aboutToBeCleared.connect(self._before_clear)
        prj.cleared.connect(self._after_clear)

    def disconnect_project(self):
        prj = QgsProject.instance()
        for sig, slot in ((prj.layerWillBeRemoved, self._will_remove), (prj.writeProject, self._strip),
                          (prj.aboutToBeCleared, self._before_clear), (prj.cleared, self._after_clear)):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    # ---- the layer itself
    def live(self):
        lyr = self.layer
        if lyr is None:
            return None
        if sip.isdeleted(lyr) or QgsProject.instance().mapLayer(lyr.id()) is None:
            self._forget()
            return None
        return lyr

    def _forget(self, *_a):
        self.layer = None
        self._fids, self._sigs = {}, {}

    def _before_clear(self):
        self._clearing = True

    def _after_clear(self):
        self._clearing = False
        self._forget()

    def _will_remove(self, layer_id):
        if self.layer is not None and not sip.isdeleted(self.layer) and self.layer.id() == layer_id:
            self._forget()
            if not self._own_removal and not self._clearing:
                self.gone.emit()

    def ensure(self):
        """The layer on the map, made when missing."""
        lyr = self.live()
        if lyr is not None:
            return lyr
        lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=dev:string(64)&field=name:string(40)&field=status:string(12)"
                             "&field=src:string(10)&field=cog:double", tr("Vehicles"), "memory")
        lyr.setCustomProperty(VOLATILE, True)
        lyr.setCustomProperty("skipMemoryLayersCheck", 1)
        lyr.setRenderer(_renderer())
        lyr.setLabeling(_labeling())
        lyr.setLabelsEnabled(True)
        prj = QgsProject.instance()
        was = prj.isDirty()
        prj.addMapLayer(lyr, False)
        prj.layerTreeRoot().insertLayer(0, lyr)
        if not was:
            prj.setDirty(False)
        self.layer = lyr
        self._fids, self._sigs = {}, {}
        return lyr

    def remove(self):
        lyr = self.live()
        if lyr is None:
            return
        prj = QgsProject.instance()
        was = prj.isDirty()
        self._own_removal = True
        try:
            prj.removeMapLayer(lyr.id())
        finally:
            self._own_removal = False
        if not was:
            prj.setDirty(False)
        self._forget()

    def rename(self):
        lyr = self.live()
        if lyr is not None:
            lyr.setName(tr("Vehicles"))
            lyr.setRenderer(_renderer())

    def _strip(self, doc):
        """The project is being saved: take this layer's place out of the layer tree that is written."""
        lyr = self.layer
        if lyr is None or sip.isdeleted(lyr):
            return
        lid = lyr.id()
        root = doc.documentElement()
        for tag in ("maplayer", "layer-tree-layer", "item", "layer", "legendlayer", "legendlayerfile", "layerorder"):
            nodes = root.elementsByTagName(tag)
            doomed = []
            for i in range(nodes.count()):
                el = nodes.at(i).toElement()
                if (el.attribute("id") == lid or el.attribute("layerid") == lid or el.attribute("layer_id") == lid
                        or (tag in ("item", "layer") and el.text() == lid)
                        or (tag == "maplayer" and el.firstChildElement("id").text() == lid)):
                    doomed.append(el)
            for el in doomed:
                parent = el.parentNode()
                if not parent.isNull():
                    parent.removeChild(el)

    # ---- the vehicles
    def update(self, views):
        """Put the vehicles on the layer: new ones added, moved or changed ones changed, gone ones removed. Only what
        differs is touched, and nothing is repainted when nothing differs. Returns how many features changed."""
        lyr = self.ensure()
        pr = lyr.dataProvider()
        was = QgsProject.instance().isDirty()
        add, geoms, attrs, seen = [], {}, {}, set()
        idx = {n: lyr.fields().indexOf(n) for n in FIELDS}
        for v in views:
            if v["lat"] is None or v["lon"] is None:
                continue
            dev = v["dev"]
            seen.add(dev)
            sig = _sig(v)
            old = self._sigs.get(dev)
            if old == sig:
                continue
            if dev not in self._fids:
                f = QgsFeature(lyr.fields())
                f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(v["lon"], v["lat"])))
                f.setAttributes([dev, v["label"], v["status"] or "", v["source"] or "", float(v["cog"] or 0)])
                add.append((dev, f))
            else:
                fid = self._fids[dev]
                if old is None or old[:2] != sig[:2]:
                    geoms[fid] = QgsGeometry.fromPointXY(QgsPointXY(v["lon"], v["lat"]))
                if old is None or old[2:] != sig[2:]:
                    attrs[fid] = {idx["name"]: v["label"], idx["status"]: v["status"] or "", idx["src"]: v["source"] or "",
                                  idx["cog"]: float(v["cog"] or 0)}
            self._sigs[dev] = sig
        gone = [d for d in self._fids if d not in seen]
        changed = len(add) + len(geoms) + len(attrs) + len(gone)
        if not changed:
            return 0
        if gone:
            pr.deleteFeatures([self._fids.pop(d) for d in gone])
            for d in gone:
                self._sigs.pop(d, None)
        if add:
            ok, made = pr.addFeatures([f for _d, f in add])
            if ok:
                for (d, _f), m in zip(add, made):
                    self._fids[d] = m.id()
        if geoms:
            pr.changeGeometryValues(geoms)
        if attrs:
            pr.changeAttributeValues(attrs)
        lyr.updateExtents()
        lyr.triggerRepaint()
        if not was and QgsProject.instance().isDirty():
            QgsProject.instance().setDirty(False)
        return changed

    def clear(self):
        lyr = self.live()
        if lyr is not None and self._fids:
            lyr.dataProvider().deleteFeatures(list(self._fids.values()))
            self._fids, self._sigs = {}, {}
            lyr.updateExtents()
            lyr.triggerRepaint()


def to_map_crs(lon, lat, canvas):
    """A vehicle's place (EPSG:4326) in the map's own CRS."""
    xf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), canvas.mapSettings().destinationCrs(),
                                QgsProject.instance().transformContext())
    return xf.transform(QgsPointXY(lon, lat))
