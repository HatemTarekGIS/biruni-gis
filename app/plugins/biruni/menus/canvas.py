"""Extend the map tool's menu after all contextMenuAboutToShow providers have run."""
from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QPoint
from qgis.PyQt.QtWidgets import QApplication

from .. import astrolabe, coords
from ..i18n import tr
from ..version import APP_NAME
from . import plate
from .built import glyph, populate
from .classify import ActionCatalog
from .hook import EngineMenuHook, shift_pressed
from .host import host_for
from .spec import MenuSpec, Row, Section

STOCK = ActionCatalog({"coordinate": ("", "Copy Coordinate", "")}, ("QgsMapCanvas", "QgisApp"), {}, ())


class CanvasMenu(EngineMenuHook):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mapCanvas())
        self.host = host_for(plugin)
        self.host.owners["canvas"] = self
        STOCK.reverse_map()
        self.parent().contextMenuAboutToShow.connect(self.context)

    def context(self, menu, event):
        if shift_pressed():
            return
        pos, point = event.pos(), event.mapPoint()
        self.position = pos.x(), pos.y()
        self.point = point.x(), point.y()
        menu.aboutToShow.connect(self.ready)

    def ready(self):
        menu = self.sender()
        menu.aboutToShow.disconnect(self.ready)
        self.prepare(menu)

    def teardown(self):
        self.parent().contextMenuAboutToShow.disconnect(self.context)
        self.host.owners.pop("canvas", None)
        super().teardown()
        self.deleteLater()

    def here(self, x, y):
        astrolabe.get(self.host.plugin).open(QPoint(x, y))

    def toggle(self):
        astrolabe.toggle(self.host.plugin)

    def copy(self, x, y, wkt, label):
        # Conversion (including projection grid lookup) belongs to the command, never the popup.
        from qgis.core import QgsCoordinateReferenceSystem
        crs = QgsCoordinateReferenceSystem.fromWkt(wkt)
        try:
            point = QgsCoordinateTransform(crs, coords.WGS84, QgsProject.instance()).transform(x, y)
            text = dict(coords.formats(point.x(), point.y()))[label]
            if text:
                QApplication.clipboard().setText(text)
                return
        except (QgsCsException, ValueError, OverflowError, IndexError):
            pass
        self.host.plugin.iface.messageBar().pushInfo(APP_NAME, tr("Unavailable"))

    def populate(self, menu):
        self.guard_native(menu)
        canvas = self.parent()
        crs = canvas.mapSettings().destinationCrs()
        x, y = self.point
        places = 6 if crs.isGeographic() else 2
        layer = self.host.plugin.iface.activeLayer()
        self.ids = (layer.id(),) if layer else ()
        count = layer.selectedFeatureCount() if isinstance(layer, QgsVectorLayer) else 0
        status = tr("{n} features selected in {layer}.").format(
            n=plate.isolate(count), layer=plate.isolate(layer.name())) if count else tr("{n} selected").format(
                n=plate.isolate(0))
        scale = tr("Scale {s}").format(s=plate.isolate(f"1:{canvas.scale():,.0f}"))
        title = plate.isolate(f"{x:.{places}f}, {y:.{places}f}")
        header = plate.PlateFacts("compass", title, (plate.isolate(crs.authid()), scale), caption=status)
        wkt = crs.toWkt()
        formats = tuple(Row(label, plate.isolate(label) if label in ("UTM", "MGRS") else tr(label),
                            "copy", run="canvas.copy", args=(x, y, wkt, label)) for label in coords.TITLES)
        rows = (Row("here", tr("Astrolabe here"), "compass", run="canvas.here", args=self.position),
                Row("identify", cid="identify"), Row("new_stop", tr("Save this view"), cid="new_stop"),
                Row("zoom_selection", tr("Zoom to selection"), cid="zoom_selection",
                    reason="" if count else tr("Select some features first.")),
                Row("copy_as", tr("Copy as…"), "copy", children=formats,
                    reason="" if crs.isValid() else tr("Unavailable")))
        native, addons = [], []
        for action in menu.actions():
            menu.removeAction(action)
            (native if STOCK.classify(action) or action.objectName().startswith("mAction") else addons).append(action)
        populate(menu, self.host, "canvas", MenuSpec((Section("", rows),), header))
        tokens = plate.colours(self.host.plugin.theme)
        for action in native:
            child = action.menu()
            if action.icon().isNull() and child is not None and child.parent() is menu:
                child.setIcon(glyph("copy", tokens))
        menu.addActions(native)
        if any(not a.isSeparator() for a in addons):
            child = menu.addMenu(tr("Add-ons"))
            child.setIcon(glyph("puzzle", tokens))
            child.addActions(addons)


def install(plugin):
    return CanvasMenu(plugin).teardown
