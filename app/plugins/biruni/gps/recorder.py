"""Writes tracks into the project: GPS points, the track line with its
statistics, and the stops. Layers live in the project database (project
folder) or in temporary layers that are kept when the map is saved."""
import bisect
import collections
import datetime as dt
import os
import uuid

from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsLineSymbol,
                       QgsMarkerSymbol, QgsPointXY, QgsProject, QgsSingleSymbolRenderer, QgsVectorFileWriter,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, Qt, QTime

from ..crs import heights
from ..i18n import tr
from .analysis import analyse, distance_area
from .. import team

ROLE_KEY = "biruni/gps-role"
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")

LAYERS = {  # role: (table, geometry, [(field, type)])
    "points": ("gps_points", "Point", [
        ("track_id", "s"), ("time", "t"), ("lat", "d"), ("lon", "d"), ("alt", "d"), ("speed_kmh", "d"),
        ("course", "d"), ("satellites", "i"), ("hdop", "d"), ("accuracy_m", "d"), ("geoid_sep", "d"),
        ("alt_ref", "s")]),
    "tracks": ("gps_tracks", "LineString", [
        ("track_id", "s"), ("name", "s"), ("start", "t"), ("end", "t"), ("duration_min", "d"),
        ("moving_min", "d"), ("distance_km", "d"), ("avg_kmh", "d"), ("moving_avg_kmh", "d"),
        ("max_kmh", "d"), ("points", "i"), ("stops", "i"), ("source", "s")]),
    "stops": ("gps_stops", "Point", [
        ("track_id", "s"), ("start", "t"), ("end", "t"), ("minutes", "d"), ("lat", "d"), ("lon", "d")]),
}
TITLES = {"points": "GPS points", "tracks": "GPS tracks", "stops": "GPS stops"}
_TYPES = {"s": QMetaType.Type.QString, "d": QMetaType.Type.Double, "i": QMetaType.Type.Int,
          "t": QMetaType.Type.QDateTime}


def _fields(spec):
    f = QgsFields()
    for name, t in spec:
        f.append(QgsField(name, _TYPES[t]))
    return f


def _iso(t):
    return t.astimezone().replace(microsecond=0).isoformat(sep=" ") if t else ""


def to_qdatetime(t):
    """A datetime as a QDateTime in UTC (a naive one is taken as UTC), or None."""
    if t is None:
        return None
    if t.tzinfo is not None:
        t = t.astimezone(dt.timezone.utc)
    return QDateTime(QDate(t.year, t.month, t.day), QTime(t.hour, t.minute, t.second), Qt.TimeSpec.UTC)


def _cell(layer, name, value):
    """A value ready for the field: times go as date-times in UTC into the date-time fields the layers are made
    with, and as the text they always were into the text fields of a project database from an older version."""
    if isinstance(value, dt.datetime) or (value is None and name in ("time", "start", "end")):
        idx = layer.fields().indexOf(name)
        if idx >= 0 and layer.fields().at(idx).type() == QMetaType.Type.QDateTime:
            return to_qdatetime(value)
        return _iso(value)
    return value


def _feature(layer, geometry, values):
    """Feature with attributes set by field name (GeoPackage layers start with an "fid" field)."""
    f = QgsFeature(layer.fields())
    f.setGeometry(geometry)
    for name, value in values.items():
        f.setAttribute(name, _cell(layer, name, value))
    return f


def _named(layer, values):
    fields = layer.fields()
    return {fields.indexOf(k): _cell(layer, k, v) for k, v in values.items() if fields.indexOf(k) >= 0}


def _style(role, layer, accent="#0E7C74"):
    if role == "points":
        sym = QgsMarkerSymbol.createSimple({"name": "circle", "color": "#5B6670", "size": "1.2",
                                            "outline_style": "no"})
    elif role == "tracks":
        sym = QgsLineSymbol.createSimple({"color": accent, "width": "0.9", "capstyle": "round",
                                          "joinstyle": "round"})
    else:
        sym = QgsMarkerSymbol.createSimple({"name": "circle", "color": "#F59E0B", "size": "4",
                                            "outline_color": "#ffffff", "outline_width": "0.5"})
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def height_ref(fix):
    """What a fix's height is measured from: the phone's browser does not say; a receiver's GGA height is above sea
    level on its own geoid when it sends the separation."""
    if "browser" in getattr(fix, "sentences", ()):
        return heights.PHONE
    return heights.RECEIVER if getattr(fix, "geoid_sep", None) else heights.AS_GIVEN


def height_alias(kind):
    """The label of the "alt" column for a layer whose heights are of this kind."""
    return {heights.PHONE: tr("Phone height (m), reference uncertain"),
            heights.RECEIVER: tr("Height above sea level (m), receiver's geoid"),
            heights.MIXED: tr("Altitude (m), reference differs between tracks")}.get(kind, tr("Altitude (m)"))


def _label_heights(layer, kind):
    """Records on the points layer what its heights are (labels only: no number changes)."""
    have = layer.customProperty(heights.KIND_PROPERTY)
    if have in (kind, heights.MIXED):
        return
    if have or layer.featureCount() > 0:      # older points of another kind, or of one nobody recorded
        kind = heights.MIXED
    index = layer.fields().indexOf("alt")
    if index >= 0:
        ours = {""} | {height_alias(k) for k in (heights.PHONE, heights.RECEIVER, heights.MIXED, heights.AS_GIVEN)}
        if layer.attributeAlias(index) in ours:
            layer.setFieldAlias(index, height_alias(kind))
    layer.setCustomProperty(heights.KIND_PROPERTY, kind)


def ensure_layers():
    """The three GPS layers of the current project (created when missing)."""
    from ..project import project_gpkg

    prj = QgsProject.instance()
    found = {lyr.customProperty(ROLE_KEY): lyr for lyr in prj.mapLayers().values()
             if isinstance(lyr, QgsVectorLayer) and lyr.customProperty(ROLE_KEY)}
    gpkg = project_gpkg() or _beside_project(prj)
    group = None
    for role, (table, geom, spec) in LAYERS.items():
        if role in found and found[role].isValid():
            continue
        name = tr(TITLES[role])
        layer = None
        if gpkg:
            candidate = QgsVectorLayer(f"{gpkg}|layername={table}", name, "ogr")
            if not candidate.isValid():
                mem = QgsVectorLayer(f"{geom}?crs=EPSG:4326", table, "memory")
                mem.dataProvider().addAttributes(_fields(spec).toList())
                mem.updateFields()
                opts = QgsVectorFileWriter.SaveVectorOptions()
                opts.driverName, opts.layerName = "GPKG", table
                opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                                             if os.path.exists(gpkg)
                                             else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
                QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, prj.transformContext(), opts)
                candidate = QgsVectorLayer(f"{gpkg}|layername={table}", name, "ogr")
            if candidate.isValid():
                layer = candidate
        if layer is None:
            layer = QgsVectorLayer(f"{geom}?crs=EPSG:4326", name, "memory")
            layer.dataProvider().addAttributes(_fields(spec).toList())
            layer.updateFields()
        layer.setCustomProperty(ROLE_KEY, role)
        _style(role, layer)
        if group is None:
            root = prj.layerTreeRoot()
            group = root.findGroup(tr("GPS")) or root.insertGroup(0, tr("GPS"))
        prj.addMapLayer(layer, False)
        group.insertLayer(0 if role != "points" else len(group.children()), layer)
        found[role] = layer
    return found


def _beside_project(prj):
    """"<project> - GPS.gpkg" beside a saved project that is not a Biruni folder: a track on disk, not in memory."""
    path = prj.fileName()
    folder = os.path.dirname(path)
    if not path or not os.path.isdir(folder):
        return None
    return os.path.join(folder, os.path.splitext(os.path.basename(path))[0] + " - GPS.gpkg")


class TrackRecorder:
    """Records one track at a time from incoming fixes."""

    MAX_ACCURACY_M = 30.0   # ignore fixes worse than this
    MIN_STEP_M = 1.0        # ignore jitter smaller than this ...
    MAX_GAP_S = 10          # ... unless this long has passed (keeps stops measurable)

    def __init__(self):
        self.layers = None
        self.track_id = None
        self.name = ""
        self.points = []        # (time, lat, lon, speed)
        self.line_fid = None
        self.source = ""
        self.t0 = None
        self._late_n = 0
        self._skews = collections.deque(maxlen=20)     # PC clock minus fix time of the last live fixes (seconds)

    def heard(self, fix):
        """A live (not queued) fix arrived now: how far this computer's clock is from the phone's."""
        if fix.valid and fix.time is not None:
            self._skews.append((dt.datetime.now(dt.timezone.utc) - self._utc(fix.time)).total_seconds())

    def _ahead(self):
        """Seconds this computer's clock is ahead of the positions'; 0 when it is not, or nothing was heard."""
        return max(0.0, min(self._skews, default=0.0))     # the smallest delay is the nearest to the clocks' gap

    @property
    def recording(self):
        return self.track_id is not None

    @property
    def temporary(self):
        """True when the tracks are only in temporary layers, which are lost unless they are saved to a file."""
        return any(lyr.providerType() == "memory" for lyr in (self.layers or {}).values())

    def start(self, name, source=""):
        self.layers = ensure_layers()
        self.track_id = uuid.uuid4().hex[:8]
        self.name = name
        self.source = source
        self.points = []
        self.line_fid = None
        self._da = distance_area()
        self.distance_m = 0.0
        self.t0 = dt.datetime.now(dt.timezone.utc)
        self._late_n = 0

    @staticmethod
    def _utc(t):
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)

    def _add_point_feature(self, fix):
        lyr = self.layers["points"]
        values = {
            "track_id": self.track_id, "time": fix.time, "lat": fix.lat, "lon": fix.lon, "alt": fix.alt,
            "speed_kmh": fix.speed_kmh, "course": fix.course, "satellites": fix.satellites, "hdop": fix.hdop,
            "accuracy_m": fix.accuracy_m}
        if fix.alt is not None:
            kind = height_ref(fix)
            _label_heights(lyr, kind)
            values.update({"geoid_sep": fix.geoid_sep, "alt_ref": kind})
        # a layer made before these columns keeps its own schema
        values = {k: v for k, v in values.items() if lyr.fields().indexOf(k) >= 0}
        f = _feature(lyr, QgsGeometry.fromPointXY(QgsPointXY(fix.lon, fix.lat)), values)
        ok, out = lyr.dataProvider().addFeatures([f])
        if ok:
            team.notify_added(lyr, out)
        return lyr

    def add(self, fix):
        if not self.recording or not fix.valid:
            return False
        if fix.accuracy_m is not None and fix.accuracy_m > self.MAX_ACCURACY_M:
            return False
        t = self._utc(fix.time)
        if self.t0 is not None and (t - self.t0).total_seconds() < -5 - self._ahead():     # old queued positions
            return False
        if self.points and t <= self._utc(self.points[-1][0]):
            return self._insert(fix)
        if self.points:
            t0, la0, lo0, _ = self.points[-1]
            step = self._da.measureLine(QgsPointXY(lo0, la0), QgsPointXY(fix.lon, fix.lat))
            if step < self.MIN_STEP_M and (t - self._utc(t0)).total_seconds() < self.MAX_GAP_S:
                return False
            self.distance_m += step
        self.points.append((fix.time, fix.lat, fix.lon, fix.speed_kmh))
        lyr = self._add_point_feature(fix)
        if len(self.points) < 50 or len(self.points) % 5 == 0:  # statistics are O(n): refresh less often
            self._update_line()
        lyr.triggerRepaint()
        return True

    def _insert(self, fix):
        """Insert a late fix in time order, keeping distance_m and duplicate/step filters consistent."""
        t = self._utc(fix.time)
        times = [self._utc(p[0]) for p in self.points]
        idx = bisect.bisect_left(times, t)
        if idx > 0 and abs((t - times[idx - 1]).total_seconds()) < 0.5:
            return False
        if idx < len(times) and abs((times[idx] - t).total_seconds()) < 0.5:
            return False
        step_prev = 0.0
        if idx > 0:
            t_prev, la_prev, lo_prev, _ = self.points[idx - 1]
            step_prev = self._da.measureLine(QgsPointXY(lo_prev, la_prev), QgsPointXY(fix.lon, fix.lat))
            if step_prev < self.MIN_STEP_M and (t - self._utc(t_prev)).total_seconds() < self.MAX_GAP_S:
                return False
        if idx == 0:
            nxt = self.points[0]
            self.distance_m += self._da.measureLine(QgsPointXY(fix.lon, fix.lat), QgsPointXY(nxt[2], nxt[1]))
        elif idx < len(self.points):
            nxt = self.points[idx]
            d_old = self._da.measureLine(QgsPointXY(lo_prev, la_prev), QgsPointXY(nxt[2], nxt[1]))
            d_after = self._da.measureLine(QgsPointXY(fix.lon, fix.lat), QgsPointXY(nxt[2], nxt[1]))
            self.distance_m += step_prev + d_after - d_old
        else:
            self.distance_m += step_prev
        self.points.insert(idx, (fix.time, fix.lat, fix.lon, fix.speed_kmh))
        lyr = self._add_point_feature(fix)
        self._late_n += 1
        if self._late_n % 25 == 0:
            self._update_line()
        lyr.triggerRepaint()
        return True

    def _line_geometry(self):
        return QgsGeometry.fromPolylineXY([QgsPointXY(p[2], p[1]) for p in self.points])

    def _update_line(self, stats=None):
        if len(self.points) < 2:
            return
        lyr = self.layers["tracks"]
        st = stats or analyse(self.points)
        attrs = {"track_id": self.track_id, "name": self.name, "start": st.start, "end": st.end,
                 "duration_min": round(st.duration_s / 60, 1), "moving_min": round(st.moving_s / 60, 1),
                 "distance_km": round(st.distance_m / 1000, 3), "avg_kmh": st.avg_kmh,
                 "moving_avg_kmh": st.moving_avg_kmh, "max_kmh": st.max_kmh, "points": st.points,
                 "stops": len(st.stops), "source": self.source}
        if self.line_fid is None:
            f = _feature(lyr, self._line_geometry(), attrs)
            ok, out = lyr.dataProvider().addFeatures([f])
            self.line_fid = out[0].id() if ok and out else None
            if self.line_fid is not None:
                self.line_fid = team.notify_added(lyr, out).get(self.line_fid, self.line_fid)
        else:
            pr = lyr.dataProvider()
            pr.changeGeometryValues({self.line_fid: self._line_geometry()})
            pr.changeAttributeValues({self.line_fid: _named(lyr, attrs)})
            team.notify_changed(lyr, [self.line_fid])
        lyr.triggerRepaint()

    def stop(self):
        """Finish the track; returns its statistics (None if nothing was recorded)."""
        if not self.recording:
            return None
        st = analyse(self.points) if self.points else None
        if st and len(self.points) >= 2:
            self._update_line(st)
            lyr = self.layers["stops"]
            feats = []
            for s in st.stops:
                feats.append(_feature(lyr, QgsGeometry.fromPointXY(QgsPointXY(s.lon, s.lat)), {
                    "track_id": self.track_id, "start": s.start, "end": s.end, "minutes": s.minutes,
                    "lat": s.lat, "lon": s.lon}))
            if feats:
                ok, out = lyr.dataProvider().addFeatures(feats)
                if ok:
                    team.notify_added(lyr, out)
                lyr.triggerRepaint()
        self.track_id = None
        return st


def default_track_name():
    return tr("Track {d}").format(d=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))


def write_gpx_points(points, path):
    """Not used by the UI; handy for tests: write (time, lat, lon) as GPX."""
    with open(path, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0"?><gpx version="1.1" creator="Biruni GIS"><trk><trkseg>')
        for t, la, lo, *_ in points:
            f.write(f'<trkpt lat="{la}" lon="{lo}"><time>{t.strftime("%Y-%m-%dT%H:%M:%SZ")}</time></trkpt>')
        f.write("</trkseg></trk></gpx>")
    return os.path.exists(path)
