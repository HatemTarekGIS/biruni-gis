"""The live trail of each vehicle: where it was during the last few minutes, drawn behind its icon and fading with age.

TrailBook is pure Python (no Qt): it keeps the confirmed positions the service received (never a predicted place), breaks
the line wherever the phone was silent for longer than trips.HOP_MAX_MS or told of a gap, a pause or the end of the shift,
and never keeps more than MAX_POINTS per vehicle and MAX_TOTAL overall. What it keeps is rebuilt by FleetModel.rebuild()
after a restart, because that replays the day's records through feed(). Feeding the same item twice changes nothing.

TrailLayer is the second volatile layer ("Vehicle trails", kept under "Vehicles", never saved with the project): one line
feature per vehicle and age bucket, its colour a plain text field ("r,g,b,a") read by a data-defined property, never an
expression. Only what differs from the last drawing is touched.
"""
import math
from collections import deque

from qgis.core import (
    QgsFeature,
    QgsGeometry,
    QgsLineSymbol,
    QgsPointXY,
    QgsProject,
    QgsProperty,
    QgsSimpleLineSymbolLayer,
    QgsSettings,
    QgsSingleSymbolRenderer,
    QgsSymbolLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from ..i18n import tr
from . import trips
from .layer import VolatileLayer, color_text

MIN_MINUTES, MAX_MINUTES, DEFAULT_MINUTES = 5, 240, 30
MAX_POINTS = 120                # per vehicle
MAX_TOTAL = 300_000             # over all vehicles
MIN_STEP_M = 3.0                # a fix closer than this to the one before adds nothing (a parked phone jitters)
BUCKETS = 4
ALPHAS = (230, 170, 110, 60)    # newest to oldest
EVERY_MS, EVERY_BIG_MS, BIG = 5_000, 15_000, 1_500     # how often the layer is redrawn, and above how many vehicles
EXTENT_ONLY_ABOVE = 2_000       # above this many vehicles only those in the map and the selected one get a trail
SETTING_ON, SETTING_MIN = "biruni/fleet/trail_on", "biruni/fleet/trail_minutes"


# ---- settings (two scalars in QgsSettings)
def clamp_minutes(m):
    try:
        m = int(m)
    except (TypeError, ValueError):
        return DEFAULT_MINUTES
    return max(MIN_MINUTES, min(MAX_MINUTES, m))


def load_settings():
    s = QgsSettings()
    on = s.value(SETTING_ON, True)
    on = on if isinstance(on, bool) else str(on).lower() not in ("false", "0", "")
    return on, clamp_minutes(s.value(SETTING_MIN, DEFAULT_MINUTES))


def save_settings(on, minutes):
    s = QgsSettings()
    s.setValue(SETTING_ON, bool(on))
    s.setValue(SETTING_MIN, clamp_minutes(minutes))


# ---- the data
def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


class TrailBook:
    def __init__(self, minutes=DEFAULT_MINUTES):
        self.minutes = clamp_minutes(minutes)
        self._d = {}                    # dev -> deque of (t, lon, lat, break_before)
        self._cut = {}                  # dev -> a break is due before the next point
        self._n = 0
        self._limit = MAX_POINTS

    @property
    def window_ms(self):
        return self.minutes * 60_000

    def set_window(self, minutes):
        self.minutes = clamp_minutes(minutes)

    def clear(self):
        self._d, self._cut, self._n, self._limit = {}, {}, 0, MAX_POINTS

    def devices(self):
        return list(self._d)

    def count(self):
        return self._n

    # ---- intake
    def feed(self, item, arrival_ms=None):
        """One cleaned item of the service: a position adds a point; a gap, a pause or the end of a shift breaks the line."""
        if not isinstance(item, dict):
            return
        dev, t = item.get("id"), _num(item.get("t"))
        if not isinstance(dev, str) or t is None or t < 1:
            return
        k, g = item.get("k"), item.get("g")
        if k in ("gap", "g") or g == 1 or ((k in ("shev", "e") or g == 2) and item.get("ev") in ("end", "pause")):
            if dev in self._d:
                self._cut[dev] = True
            return
        if k in ("beat", "b", "shev", "e") or g in (2, 3):
            return
        lat, lon = _num(item.get("lat")), _num(item.get("lon"))
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return
        dq = self._d.get(dev)
        if dq is None:
            if len(self._d) >= 5000:
                return
            dq = self._d[dev] = deque()
        brk = bool(self._cut.pop(dev, False))
        if dq:
            t0, lon0, lat0, _b = dq[-1]
            if t <= t0:
                return                  # older or the same: a resent item or a replay
            if t - t0 > trips.HOP_MAX_MS:
                brk = True
            elif not brk and trips.metres(lat0, lon0, lat, lon) < MIN_STEP_M:
                return
        else:
            brk = True
        dq.append((t, lon, lat, brk))
        self._n += 1
        while len(dq) > self._limit:
            dq.popleft()
            self._n -= 1
        if self._n > MAX_TOTAL:
            self._shrink()

    def _shrink(self):
        """Over the total cap: every vehicle keeps its newest share of it."""
        self._limit = max(8, MAX_TOTAL // max(1, len(self._d)))
        for dq in self._d.values():
            while len(dq) > self._limit:
                dq.popleft()
                self._n -= 1

    # ---- output
    def buckets(self, dev, now_ms):
        """{bucket: [polyline, ...]} for the last `minutes` before now_ms (on the phone's clock); bucket 0 is the newest
        quarter of the window. A polyline is a list of (lon, lat); one never crosses a break."""
        dq = self._d.get(dev)
        if not dq:
            return {}
        win = self.window_ms
        lo = now_ms - win
        out = {}
        cur, cur_b = [], -1
        prev = None
        for t, lon, lat, brk in dq:
            if t < lo or t > now_ms + 120_000:
                prev = None             # outside the window: the line starts again inside it
                if len(cur) >= 2:
                    out.setdefault(cur_b, []).append(cur)
                    cur, cur_b = [], -1
                continue
            b = min(BUCKETS - 1, max(0, int((now_ms - t) * BUCKETS / win)))
            if brk or prev is None:
                if len(cur) >= 2:
                    out.setdefault(cur_b, []).append(cur)
                cur, cur_b = [(lon, lat)], b
            elif b != cur_b:
                # the segment to this point belongs to this bucket: close the older one at the previous point
                if len(cur) >= 2:
                    out.setdefault(cur_b, []).append(cur)
                cur, cur_b = [prev, (lon, lat)], b
            else:
                cur.append((lon, lat))
            prev = (lon, lat)
        if len(cur) >= 2:
            out.setdefault(cur_b, []).append(cur)
        return out

    def forget_before(self, now_ms):
        """Drop what is older than the window (the layer would not draw it anyway); keeps memory small for parked vehicles."""
        lo = now_ms - self.window_ms
        for dev in list(self._d):
            dq = self._d[dev]
            while dq and dq[0][0] < lo:
                dq.popleft()
                self._n -= 1
            if not dq:
                del self._d[dev]
                self._cut.pop(dev, None)


# ---- the layer
def _trail_symbol():
    sl = QgsSimpleLineSymbolLayer(QColor("#1F77B4"), 0.9)
    sl.setPenCapStyle(Qt.PenCapStyle.RoundCap)
    sl.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
    sl.setDataDefinedProperty(QgsSymbolLayer.Property.StrokeColor, QgsProperty.fromField("color"))
    return QgsLineSymbol([sl])


class TrailLayer(VolatileLayer):
    """The "Vehicle trails" layer. `anchor` says which layer it goes under (the vehicles' one) when there is one."""

    def __init__(self, anchor=None):
        super().__init__()
        self._anchor = anchor

    def _make(self):
        lyr = QgsVectorLayer("MultiLineString?crs=EPSG:4326&field=dev:string(64)&field=bucket:integer&field=color:string(20)",
                             tr("Vehicle trails"), "memory")
        lyr.setRenderer(QgsSingleSymbolRenderer(_trail_symbol()))
        return lyr

    def _place(self, lyr):
        root = QgsProject.instance().layerTreeRoot()
        under = self._anchor() if self._anchor is not None else None
        node = root.findLayer(under.id()) if under is not None else None
        parent = node.parent() if node is not None else None
        if node is not None and parent is not None:
            parent.insertLayer(parent.children().index(node) + 1, lyr)
        else:
            root.insertLayer(0, lyr)

    def rename(self):
        lyr = self.live()
        if lyr is not None:
            lyr.setName(tr("Vehicle trails"))

    def update(self, items):
        """items: {(dev, bucket): (polylines, color text)}. What is no longer there is removed, what is the same is left
        alone. Returns how many features changed."""
        lyr = self.ensure()
        pr = lyr.dataProvider()
        was = QgsProject.instance().isDirty()
        add, geoms, attrs = [], {}, {}
        ci = lyr.fields().indexOf("color")
        for key, (polys, col) in items.items():
            gsig = hash(tuple(tuple(p) for p in polys))
            old = self._sigs.get(key)
            if old == (gsig, col):
                continue
            geom = QgsGeometry.fromMultiPolylineXY([[QgsPointXY(x, y) for x, y in p] for p in polys])
            if key not in self._fids:
                f = QgsFeature(lyr.fields())
                f.setGeometry(geom)
                f.setAttributes([key[0], key[1], col])
                add.append((key, f))
            else:
                fid = self._fids[key]
                if old is None or old[0] != gsig:
                    geoms[fid] = geom
                if old is None or old[1] != col:
                    attrs[fid] = {ci: col}
            self._sigs[key] = (gsig, col)
        gone = [k for k in self._fids if k not in items]
        changed = len(add) + len(geoms) + len(attrs) + len(gone)
        if not changed:
            return 0
        if gone:
            pr.deleteFeatures([self._fids.pop(k) for k in gone])
            for k in gone:
                self._sigs.pop(k, None)
        if add:
            ok, made = pr.addFeatures([f for _k, f in add])
            if ok:
                for (k, _f), m in zip(add, made):
                    self._fids[k] = m.id()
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


REACH_DEG = 0.03       # about 3 km: farther than this from the last confirmed point, the line is not drawn to the icon


def trail_items(book, views, now_ms, only=None):
    """What the layer should show now: {(dev, bucket): (polylines, color text)} for each vehicle of `views` that has a
    trail (`only`: a set of devices, or None for all). The window is read on each vehicle's own clock."""
    from .layer import vehicle_color

    out = {}
    for v in views:
        dev = v["dev"]
        if only is not None and dev not in only:
            continue
        local = now_ms - (v.get("offset_ms") or 0.0)
        base = vehicle_color(v)
        got = book.buckets(dev, local)
        newest = got.get(0)
        if newest and v.get("lat") is not None and v.get("status") == "moving":
            last = newest[-1][-1]
            here = (v["lon"], v["lat"])
            if here != last and abs(here[0] - last[0]) + abs(here[1] - last[1]) < REACH_DEG:
                newest[-1] = newest[-1] + [here]      # a copy: the book keeps only what was confirmed
        for b, polys in got.items():
            out[(dev, b)] = (polys, color_text(base, ALPHAS[b]))
    return out
