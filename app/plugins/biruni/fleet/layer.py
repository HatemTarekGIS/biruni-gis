"""The "Vehicles" layer: one memory layer in EPSG:4326 (QGIS transforms it to the map). Each vehicle is an icon of its type
(fleet/icons, top view, nose up) in its own colour, turned to its course, with a small status badge at the corner that
does not turn; faded when the place is predicted or the vehicle is quiet. Zoomed far out the icons give way to plain dots.
The label is the vehicle's name as plain text from a field: nothing a phone sent is ever evaluated as an expression. The
colour and the badge are plain text fields ("r,g,b,a") read by a data-defined property, never an expression.

The layer is the panel's, not the project's: it never marks the project as changed, its place in the layer tree is left
out of a saved project, the autosave and "Save temporary layers" leave it alone (custom property biruni/volatile), and a
project change or the user deleting it never leaves the panel with a dead object. QGIS writes the layer element itself
(the writeProject signal comes before the layers are written, so it cannot be stopped), so project.drop_volatile_layers() removes the empty copy that comes
back when the file is read.
"""
import os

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
    QgsSvgMarkerSymbolLayer,
    QgsSymbolLayer,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QPointF, pyqtSignal
from qgis.PyQt.QtGui import QColor

from ..i18n import tr
from .vehicle_types import LABELS, TYPES, clean_color, clean_type, default_color

VOLATILE = "biruni/volatile"
COLORS = {"moving": "#1E9E5A", "stopped": "#E0A020", "parked": "#3B6FD1", "silent": "#8A8F98", "off_shift": "#B3B9C2",
          "none": "#B3B9C2"}
FIELDS = ("dev", "name", "status", "src", "cog", "vtype", "fill", "badge")
ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons").replace("\\", "/")
SIZE_ICON, SIZE_BADGE, SIZE_DOT = 9.0, 3.0, 3.0     # millimetres
BADGE_OFFSET = (3.7, -3.7)                          # the badge sits at the icon's upper right, whatever the course
LABEL_DROP = 3.7                                    # mm below the icon's centre (offset y: down is positive)
DOT_SCALE = 200_000                                 # beyond this (zoomed out) plain dots replace the icons
ALPHA_PREDICTED, ALPHA_QUIET = 115, 140             # about 45 % and 55 %
_FILL_CACHE = {}


def icon_path(vtype):
    return f"{ICON_DIR}/{vtype if vtype in TYPES else 'generic'}.svg"


def color_text(color, alpha=255):
    """"r,g,b,a": what a data-defined colour reads from a plain text field (never an expression)."""
    key = (color, alpha)
    t = _FILL_CACHE.get(key)
    if t is None:
        c = QColor(color)
        t = f"{c.red()},{c.green()},{c.blue()},{alpha}"
        if len(_FILL_CACHE) < 4096:
            _FILL_CACHE[key] = t
    return t


def vehicle_color(v):
    return clean_color(v.get("color")) or default_color(v["dev"])


def fill_text(v):
    """The icon's body colour: the vehicle's own, faded when the place is predicted or the vehicle is quiet."""
    a = ALPHA_PREDICTED if v["source"] == "predicted" else 255
    if v["status"] in ("silent", "off_shift"):
        a = min(a, ALPHA_QUIET) if a == 255 else a - 15
    return color_text(vehicle_color(v), a)


def badge_text(status):
    return color_text(COLORS.get(status, COLORS["none"]))


def _icon_symbol(vtype):
    svg = QgsSvgMarkerSymbolLayer(icon_path(vtype), SIZE_ICON, 0.0)
    svg.setFillColor(QColor("#1F77B4"))
    svg.setStrokeColor(QColor("#FFFFFF"))
    svg.setStrokeWidth(0.4)
    svg.setDataDefinedProperty(QgsSymbolLayer.Property.FillColor, QgsProperty.fromField("fill"))
    svg.setDataDefinedProperty(QgsSymbolLayer.Property.Angle, QgsProperty.fromField("cog"))   # on the layer: the badge stays put
    badge = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, SIZE_BADGE)
    badge.setColor(QColor(COLORS["none"]))
    badge.setStrokeColor(QColor("#FFFFFF"))
    badge.setStrokeWidth(0.35)
    badge.setOffset(QPointF(*BADGE_OFFSET))
    badge.setDataDefinedProperty(QgsSymbolLayer.Property.FillColor, QgsProperty.fromField("badge"))
    return QgsMarkerSymbol([svg, badge])


def _dot_symbol():
    dot = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, SIZE_DOT)
    dot.setColor(QColor("#1F77B4"))
    dot.setStrokeColor(QColor(COLORS["none"]))
    dot.setStrokeWidth(0.6)
    dot.setDataDefinedProperty(QgsSymbolLayer.Property.FillColor, QgsProperty.fromField("fill"))
    dot.setDataDefinedProperty(QgsSymbolLayer.Property.StrokeColor, QgsProperty.fromField("badge"))
    return QgsMarkerSymbol([dot])


def _renderer():
    """One rule per vehicle type (the icon), a rule for a vehicle whose type is not set, and beyond DOT_SCALE one rule of
    plain dots. Colour, course and the status badge come from fields the panel computes."""
    root = QgsRuleBasedRenderer.Rule(None)
    for t in TYPES:
        root.appendChild(QgsRuleBasedRenderer.Rule(_icon_symbol(t), 0, DOT_SCALE, f"\"vtype\" = '{t}'", tr(LABELS[t])))
    known = ", ".join(f"'{t}'" for t in TYPES)       # not an ELSE rule: that one would also be "not the dots rule"
    root.appendChild(QgsRuleBasedRenderer.Rule(_icon_symbol(""), 0, DOT_SCALE, f"\"vtype\" NOT IN ({known})", tr(LABELS[""])))
    root.appendChild(QgsRuleBasedRenderer.Rule(_dot_symbol(), DOT_SCALE, 0, "", tr("Zoomed out")))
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
    pal.placement = Qgis.LabelPlacement.OverPoint     # below the icon, so it never covers the badge at the upper right
    pal.quadOffset = QgsPalLayerSettings.QuadrantPosition.QuadrantBelow
    pal.yOffset = LABEL_DROP
    return QgsVectorLayerSimpleLabeling(pal)


def _sig(v, cog):
    return (round(v["lat"], 6), round(v["lon"], 6), v["status"] or "", v["source"] or "", round(cog), v["label"],
            clean_type(v.get("vtype")), vehicle_color(v))


class VolatileLayer(QObject):
    """One memory layer that belongs to the panel, not to the project (see the top of this file). `gone` is emitted when the
    user deletes it. A subclass says how to make it (_make) and where it goes in the layer tree (_place)."""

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

    def _make(self):
        raise NotImplementedError

    def _place(self, lyr):
        QgsProject.instance().layerTreeRoot().insertLayer(0, lyr)

    def ensure(self):
        """The layer on the map, made when missing."""
        lyr = self.live()
        if lyr is not None:
            return lyr
        lyr = self._make()
        lyr.setCustomProperty(VOLATILE, True)
        lyr.setCustomProperty("skipMemoryLayersCheck", 1)
        prj = QgsProject.instance()
        was = prj.isDirty()
        prj.addMapLayer(lyr, False)
        self._place(lyr)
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

class VehicleLayer(VolatileLayer):
    """The vehicles: an icon by type in the vehicle's colour turned to its course, and a status badge."""

    def __init__(self):
        super().__init__()
        self._cog = {}                  # dev -> the last course it moved with: a stopped vehicle keeps pointing where it went

    def _forget(self, *_a):
        super()._forget()
        self._cog = {}

    def _make(self):
        lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=dev:string(64)&field=name:string(40)&field=status:string(12)"
                             "&field=src:string(10)&field=cog:double&field=vtype:string(12)&field=fill:string(20)"
                             "&field=badge:string(20)", tr("Vehicles"), "memory")
        lyr.setRenderer(_renderer())
        lyr.setLabeling(_labeling())
        lyr.setLabelsEnabled(True)
        return lyr

    def rename(self):
        lyr = self.live()
        if lyr is not None:
            lyr.setName(tr("Vehicles"))
            lyr.setRenderer(_renderer())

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
            if v["cog"] is not None:
                self._cog[dev] = float(v["cog"])
            cog = self._cog.get(dev, 0.0)
            sig = _sig(v, cog)
            old = self._sigs.get(dev)
            if old == sig:
                continue
            if dev not in self._fids:
                f = QgsFeature(lyr.fields())
                f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(v["lon"], v["lat"])))
                f.setAttributes([dev, v["label"], v["status"] or "", v["source"] or "", cog, sig[6], fill_text(v),
                                 badge_text(v["status"])])
                add.append((dev, f))
            else:
                fid = self._fids[dev]
                if old is None or old[:2] != sig[:2]:
                    geoms[fid] = QgsGeometry.fromPointXY(QgsPointXY(v["lon"], v["lat"]))
                if old is None or old[2:] != sig[2:]:
                    attrs[fid] = {idx["name"]: v["label"], idx["status"]: v["status"] or "", idx["src"]: v["source"] or "",
                                  idx["cog"]: cog, idx["vtype"]: sig[6], idx["fill"]: fill_text(v),
                                  idx["badge"]: badge_text(v["status"])}
            self._sigs[dev] = sig
        gone = [d for d in self._fids if d not in seen]
        changed = len(add) + len(geoms) + len(attrs) + len(gone)
        if not changed:
            return 0
        if gone:
            pr.deleteFeatures([self._fids.pop(d) for d in gone])
            for d in gone:
                self._sigs.pop(d, None)
                self._cog.pop(d, None)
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
            self._fids, self._sigs, self._cog = {}, {}, {}
            lyr.updateExtents()
            lyr.triggerRepaint()


def to_map_crs(lon, lat, canvas):
    """A vehicle's place (EPSG:4326) in the map's own CRS."""
    xf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), canvas.mapSettings().destinationCrs(),
                                QgsProject.instance().transformContext())
    return xf.transform(QgsPointXY(lon, lat))
