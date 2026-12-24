"""A layer edited in another coordinate system than the map: say so when the edit starts.

A point snapped on the map is turned back into the layer's own system before it is stored. For some pairs that trip
does not return to the same place (a datum grid is used one way only, or the transformation is only a ballpark), so
the stored vertex is a fraction of a millimetre or more from the one that was snapped to. Nothing shows it on the
screen. When editing starts, the layer's system is tried against the map's on five points near the map centre; if the
round trip is off by more than a millionth of a metre, or the conversion cannot be made exactly, one bar item says
so and offers to switch the map to the layer's system. Pairs inside the WGS84 family are exact and stay silent.
"""
import math

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMessageLog, QgsPointXY,
                       QgsProject, QgsSettings, QgsUnitTypes, QgsVectorLayer)
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QApplication, QPushButton

from .i18n import tr
from .ui_kit import safe
from .version import APP_NAME
from .safe_text import bar_text

SETTING = "biruni/edit-crs/warn"
LIMIT_M = 1e-6          # about 700 times the noise of an exact pair, 40 times below the smallest gap seen in practice
WAIT_MS = 400           # a layer a tool of ours opens and commits in one call is no longer editable by then
UNDO_SECONDS = 15
BAR_SECONDS = 30
_STEP_M = 1000.0        # distance of the four outer sample points from the first
_DEGREE_M = 111320.0


def enabled():
    return QgsSettings().value(SETTING, True, type=bool)


def set_enabled(on):
    QgsSettings().setValue(SETTING, bool(on))


# ---- the measurement (no window, no layer data) ----------------------------------------------------------------
def _metres_per_unit(crs):
    if crs.isGeographic():
        return _DEGREE_M
    return 1.0 / QgsUnitTypes.fromUnitToUnitFactor(Qgis.DistanceUnit.Meters, crs.mapUnits())


def _sample(layer_crs, context, lonlat):
    """The sample centre in the layer's system. A point outside the area the system was made for is replaced by the
    centre of that area."""
    area = layer_crs.bounds()
    if lonlat is None or (not area.isEmpty() and not area.contains(QgsPointXY(*lonlat))):
        if area.isEmpty():
            return None
        lonlat = (area.center().x(), area.center().y())
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    return QgsCoordinateTransform(wgs, layer_crs, context).transform(QgsPointXY(*lonlat))


def round_trip_m(layer_crs, project_crs, context, lonlat, info=None):
    """Largest distance, in metres of the layer's system, between a point and the same point sent to the map's system
    and back. ``lonlat`` is where to measure, as (longitude, latitude). None when the conversion fails; ``info``
    (a dict) gets "ballpark" = True when the engine had to fall back on an approximate transformation."""
    try:
        centre = _sample(layer_crs, context, lonlat)
        if centre is None:
            return None
        there = QgsCoordinateTransform(layer_crs, project_crs, context)
        back = QgsCoordinateTransform(project_crs, layer_crs, context)
        step = _STEP_M / _metres_per_unit(layer_crs)
        worst = 0.0
        for dx, dy in ((0, 0), (step, 0), (-step, 0), (0, step), (0, -step)):
            p = QgsPointXY(centre.x() + dx, centre.y() + dy)
            q = back.transform(there.transform(p))
            if not (math.isfinite(q.x()) and math.isfinite(q.y())):
                return None
            worst = max(worst, math.hypot(q.x() - p.x(), q.y() - p.y()))
        if info is not None and (there.fallbackOperationOccurred() or back.fallbackOperationOccurred()):
            info["ballpark"] = True
        return worst * _metres_per_unit(layer_crs)
    except Exception:  # noqa: BLE001 - QgsCsException and anything the engine raises: "cannot be converted"
        return None


def verdict(layer_crs, project_crs, context, lonlat):
    """("snap", metres), ("convert", None) or None when the pair is fine."""
    info = {}
    metres = round_trip_m(layer_crs, project_crs, context, lonlat, info=info)
    if metres is None or info.get("ballpark"):
        return "convert", None
    if metres > LIMIT_M:
        return "snap", metres
    return None


def _millimetres(metres):
    mm = metres * 1000.0
    text = f"{mm:.2g}"
    return f"{mm:.0f}" if "e" in text else text


def _label(crs):
    if crs.authid():
        return f"{crs.description()} ({crs.authid()})" if crs.description() else crs.authid()
    return crs.description() or crs.toProj()


def _short(crs):
    return crs.authid() or crs.description() or tr("custom system")


# ---- the guard -------------------------------------------------------------------------------------------------
class _Relay(QObject):
    """One layer's signal: holds the layer's id, never the layer, and lives and dies with it (its parent)."""

    def __init__(self, guard, lid, parent):
        super().__init__(parent)
        self.guard, self.lid = guard, lid

    def started(self):
        self.guard.started(self.lid)


class _Act(QObject):
    """What one bar button does. Lives and dies with the bar item (its parent)."""

    def __init__(self, guard, name, parent, arg=None):
        super().__init__(parent)
        self.guard, self.name, self.arg = guard, name, arg

    def fire(self, *_checked):
        self.guard.act(self.name, self.arg)


class EditCrsGuard(QObject):
    def __init__(self, iface=None, project=None, wait=WAIT_MS):
        super().__init__()
        self.iface = iface
        self.project = project or QgsProject.instance()
        self.relays = {}           # layer id -> _Relay
        self.told = set()          # layer ids already warned about in this session
        self.pairs = set()         # (layer's system, map's system): one word about each is enough
        self.said = []             # (kind, [layer ids]): what was shown, for the tests
        self._queue = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(wait)
        self._timer.timeout.connect(self._tick)

    def install(self):
        self.project.layersAdded.connect(self._added)
        self.project.layersRemoved.connect(self._gone)
        self._added(list(self.project.mapLayers().values()))

    def uninstall(self):
        self._timer.stop()
        for sig, slot in ((self.project.layersAdded, self._added), (self.project.layersRemoved, self._gone)):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass
        for relay in self.relays.values():
            if safe.alive(relay):
                relay.deleteLater()
        self.relays.clear()
        self._queue.clear()

    def _log(self):
        import traceback

        QgsMessageLog.logMessage(traceback.format_exc(), APP_NAME, Qgis.MessageLevel.Critical)

    def _added(self, layers):
        try:
            for lyr in layers:
                if isinstance(lyr, QgsVectorLayer) and lyr.isSpatial() and lyr.id() not in self.relays:
                    relay = self.relays[lyr.id()] = _Relay(self, lyr.id(), lyr)
                    lyr.editingStarted.connect(relay.started)
                    if lyr.isEditable():
                        relay.started()
        except Exception:  # noqa: BLE001 - a slot that raises takes the whole program down (PyQt aborts)
            self._log()

    def _gone(self, ids):
        for lid in ids:
            self.relays.pop(lid, None)
            self.told.discard(lid)
            if lid in self._queue:
                self._queue.remove(lid)

    def started(self, lid):
        if lid not in self._queue:
            self._queue.append(lid)
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self):
        try:
            self._look()
        except Exception:  # noqa: BLE001
            self._log()

    # ---- looking -----------------------------------------------------------------------------------------------
    def _centre(self):
        """The map centre as (longitude, latitude), or None."""
        canvas = self.iface.mapCanvas() if self.iface is not None else None
        crs = self.project.crs()
        if canvas is None or not crs.isValid():
            return None
        try:
            p = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"),
                                       self.project.transformContext()).transform(canvas.center())
        except Exception:  # noqa: BLE001
            return None
        return (p.x(), p.y()) if math.isfinite(p.x()) and math.isfinite(p.y()) else None

    def _look(self):
        queue, self._queue = self._queue, []
        if not enabled():
            return
        target = self.project.crs()
        if not target.isValid():
            return
        context = self.project.transformContext()
        where = None
        found = []                 # (layer, kind, metres)
        for lid in queue:
            lyr = self.project.mapLayer(lid)
            if lyr is None or lid in self.told or not lyr.isValid() or not lyr.isSpatial() or not lyr.isEditable():
                continue
            crs = lyr.crs()
            if not crs.isValid() or crs == target:
                continue
            if (crs.toWkt(), target.toWkt()) in self.pairs:
                continue
            if where is None:
                where = self._centre() or False
            result = verdict(crs, target, context, where or None)
            if result is not None:
                found.append((lyr, result[0], result[1]))
        if not found:
            return
        self.told.update(lyr.id() for lyr, _kind, _m in found)
        self.pairs.update((lyr.crs().toWkt(), target.toWkt()) for lyr, _kind, _m in found)
        self._say(found, target)

    # ---- the bar -----------------------------------------------------------------------------------------------
    def _say(self, found, target):
        first, kind, metres = found[0]
        snaps = [m for _l, k, m in found if k == "snap"]
        worst = _millimetres(max(snaps)) if snaps else ""
        if len(found) == 1:
            if kind == "snap":
                text = tr("«{l}» uses {a} and the map uses {b}: a point snapped on the map can be stored {d} mm from "
                          "the vertex. Edit in the layer's own system.").format(l=first.name(), a=_short(first.crs()),
                                                                           b=_short(target), d=worst)
            else:
                text = tr("«{l}» ({a}) cannot be converted exactly to the map's system ({b}) here. Edit it in its own "
                          "system.").format(l=first.name(), a=_short(first.crs()), b=_short(target))
        elif snaps:
            text = tr("«{l}» and {n} more layers use another coordinate system than the map: snapped points can be "
                      "stored up to {d} mm away.").format(l=first.name(), n=len(found) - 1, d=worst)
        else:
            text = tr("«{l}» and {n} more layers cannot be converted exactly to the map's system. Edit them in their "
                      "own systems.").format(l=first.name(), n=len(found) - 1)
        buttons = []
        if all(lyr.crs() == first.crs() for lyr, _k, _m in found):
            buttons.append((tr("Match"), "match", first.id()))
        buttons.append((tr("Do not warn again"), "silence", None))
        self._show("snap" if snaps else "convert", [lyr.id() for lyr, _k, _m in found], text, buttons,
                   Qgis.MessageLevel.Warning, BAR_SECONDS)

    def _show(self, kind, ids, text, buttons, level, seconds):
        self.said.append((kind, ids))
        bar = self.iface.messageBar() if self.iface is not None else None
        if bar is None:
            return
        if QApplication.isRightToLeft():
            text += "‏"      # the bar is laid out left to right: without it the full stop jumps to the front
        item = bar.createMessage(APP_NAME, bar_text(text))
        if item is None:
            return
        for label, name, arg in buttons:
            act = _Act(self, name, item, arg)
            b = QPushButton(label)
            b.clicked.connect(act.fire)
            b.clicked.connect(item.dismiss)
            item.layout().addWidget(b)
        bar.pushWidget(item, level, seconds)

    # ---- what the person decides -------------------------------------------------------------------------------
    def act(self, name, arg):
        try:
            if name == "match":
                self.match(self.project.mapLayer(arg))
            elif name == "silence":
                self.silence()
            elif name == "undo":
                self.undo(arg)
        except Exception:  # noqa: BLE001
            self._log()

    def match(self, lyr):
        """Make the map use the layer's system. The data is not touched."""
        if lyr is None or not lyr.crs().isValid():
            return False
        before = self.project.crs()
        self.project.setCrs(lyr.crs())
        self._show("matched", [lyr.id()], tr("The map now uses {c}.").format(c=_label(lyr.crs())),
                   [(tr("Undo"), "undo", before)], Qgis.MessageLevel.Info, UNDO_SECONDS)
        return True

    def undo(self, crs):
        if crs is not None and crs.isValid():
            self.project.setCrs(crs)

    def silence(self):
        set_enabled(False)


_instance = None


def install(plugin):
    global _instance
    if _instance is None:
        _instance = EditCrsGuard(plugin.iface)
        _instance.install()
    return uninstall


def uninstall():
    global _instance
    if _instance is not None:
        _instance.uninstall()
        _instance = None
