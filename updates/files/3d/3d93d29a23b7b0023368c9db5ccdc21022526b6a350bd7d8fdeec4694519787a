import csv
import datetime as dt
import io
import math
import os
import xml.etree.ElementTree as ET

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureSink,
                       QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProcessingException,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFile, QgsProcessingParameterNumber,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, QTime, Qt

from ..gps.analysis import ELE_THRESHOLD_M, analyse, simplify_points, smooth_points
from ..gps.nmea import NmeaParser
from ..i18n import tr
from ..safe_files import UnsafeFile, safe_xml_parse
from ..smart_table import normalise_text
from .base import BiruniAlgorithm

TIME_FIELDS = ("time", "timestamp", "datetime", "date_time", "begin", "when", "utc", "الوقت", "التاريخ")
ELE_FIELDS = ("ele", "elevation", "alt", "altitude", "z", "الارتفاع", "ارتفاع")
# the field a GPX "track_points" / "route_points" layer groups its points by (one value per track or route)
GROUP_FIELDS = ("track_fid", "route_fid")
CSV_LAT_FIELDS = ("lat", "latitude", "y", "خط العرض", "العرض")
CSV_LON_FIELDS = ("lon", "lng", "long", "longitude", "x", "خط الطول", "الطول")
CSV_SPEED_FIELDS = ("speed", "speed_kmh", "speed_kph", "السرعة")
CSV_TRACK_FIELDS = ("track", "track_id", "track_name", "name", "segment", "المسار")
MAX_TEXT_TRACK_BYTES = 64 * 1024 * 1024   # 64 MB cap for NMEA/CSV text files


def _to_datetime(v):
    """A time as a naive datetime in UTC (what the tool writes), or None."""
    if v is None or (hasattr(v, "isNull") and v.isNull()):
        return None
    if isinstance(v, QDateTime):
        return v.toUTC().toPyDateTime().replace(tzinfo=None) if v.isValid() else None
    if isinstance(v, dt.datetime):
        return v.astimezone(dt.timezone.utc).replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        sec = v / 1000.0 if v > 1e11 else float(v)
        try:
            return dt.datetime.fromtimestamp(sec, dt.timezone.utc).replace(tzinfo=None)
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(v, str) and v.strip():
        s = normalise_text(v).strip()
        if not s:
            return None
        try:
            t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return t.astimezone(dt.timezone.utc).replace(tzinfo=None) if t.tzinfo else t
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return dt.datetime.strptime(s[:19], fmt)
            except ValueError:
                continue
        try:
            num = float(s)
            return _to_datetime(num)
        except ValueError:
            return None
    return None


def _to_float(v):
    if v is None or isinstance(v, bool) or (hasattr(v, "isNull") and v.isNull()):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    s = normalise_text(str(v)).strip()
    if not s:
        return None
    try:
        x = float(s.replace(",", "."))
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def _qdt(t):
    """A naive UTC datetime as a QDateTime in UTC (a date-time field the Temporal Controller can use)."""
    if t is None:
        return None
    return QDateTime(QDate(t.year, t.month, t.day), QTime(t.hour, t.minute, t.second), Qt.TimeSpec.UTC)


def split_tracks(points):
    """Points [(group, time, lat, lon[, speed[, alt]])] -> [(group, [(time, lat, lon, speed, alt)])],
    groups in the order of the file."""
    order, groups = [], {}
    for row in points:
        g, t, la, lo = row[0], row[1], row[2], row[3]
        spd = row[4] if len(row) >= 5 else None
        alt = row[5] if len(row) >= 6 else None
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append((t, la, lo, spd, alt))
    return [(g, groups[g]) for g in order]


def _read_text_limited(path):
    if not os.path.isfile(path):
        raise ValueError(tr("File not found: {p}").format(p=path))
    if os.path.getsize(path) > MAX_TEXT_TRACK_BYTES:
        raise ValueError(tr("Track file is larger than {mb} MB.").format(mb=MAX_TEXT_TRACK_BYTES // (1024 * 1024)))
    with open(path, "rb") as f:
        raw = f.read(MAX_TEXT_TRACK_BYTES + 1)
    if len(raw) > MAX_TEXT_TRACK_BYTES:
        raise ValueError(tr("Track file is larger than {mb} MB.").format(mb=MAX_TEXT_TRACK_BYTES // (1024 * 1024)))
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _looks_like_nmea(text):
    for ln in text.splitlines()[:40]:
        s = ln.strip()
        if not s:
            continue
        return s.startswith(("$GP", "$GN", "$GL", "$GA", "$GB", "$BD", "!"))
    return False


def parse_nmea_file(path):
    """Read an NMEA 0183 log using gps.nmea.NmeaParser -> (raw_rows, track_names, skipped)."""
    text = _read_text_limited(path)
    parser = NmeaParser()
    fixes = parser.feed(text) + parser.flush()
    rows = []
    skipped = 0
    for fx in fixes:
        if not fx.valid or fx.lat is None or fx.lon is None:
            skipped += 1
            continue
        t = _to_datetime(fx.time)
        rows.append((0, t, float(fx.lat), float(fx.lon), fx.speed_kmh, fx.alt))
    return rows, {}, skipped


def parse_csv_file(path):
    """Read a CSV track file (lat, lon, optional time/alt/speed/track) -> (raw_rows, track_names, skipped)."""
    text = _read_text_limited(path)
    if not text.strip():
        return [], {}, 0
    sample = text[:20000]
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delim = max(",;\t|", key=sample.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
    all_rows = [r for r in reader if any(c.strip() for c in r)]
    if len(all_rows) < 2:
        return [], {}, 0
    headers = [normalise_text(h).strip().lower() for h in all_rows[0]]

    def find_col(cands):
        for c in cands:
            if c in headers:
                return headers.index(c)
        return None

    lat_i = find_col(CSV_LAT_FIELDS)
    lon_i = find_col(CSV_LON_FIELDS)
    if lat_i is None or lon_i is None:
        raise ValueError(tr("CSV file must have latitude and longitude columns (e.g. lat, lon)."))
    time_i = find_col(TIME_FIELDS)
    alt_i = find_col(ELE_FIELDS)
    spd_i = find_col(CSV_SPEED_FIELDS)
    trk_i = find_col(CSV_TRACK_FIELDS)

    rows, names, skipped = [], {}, 0
    for r in all_rows[1:]:
        if lat_i >= len(r) or lon_i >= len(r):
            skipped += 1
            continue
        lat = _to_float(r[lat_i])
        lon = _to_float(r[lon_i])
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            skipped += 1
            continue
        t = _to_datetime(r[time_i]) if time_i is not None and time_i < len(r) else None
        alt = _to_float(r[alt_i]) if alt_i is not None and alt_i < len(r) else None
        spd = _to_float(r[spd_i]) if spd_i is not None and spd_i < len(r) else None
        grp = r[trk_i].strip() if trk_i is not None and trk_i < len(r) and r[trk_i].strip() else 0
        if grp != 0 and grp not in names:
            names[grp] = grp
        rows.append((grp, t, lat, lon, spd, alt))
    return rows, names, skipped


def _tag(el):
    return el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag


def parse_tcx_file(path):
    """Read a Garmin Training Center XML (.tcx) file safely -> (raw_rows, track_names, skipped)."""
    try:
        root = safe_xml_parse(path)
    except (UnsafeFile, ET.ParseError, OSError) as e:
        raise ValueError(tr("Could not read TCX file: {e}").format(e=e)) from e

    rows, names, skipped = [], {}, 0
    gid = 0
    containers = [el for el in root.iter() if _tag(el) in ("Activity", "Course")]
    if not containers:
        containers = [root]
    for cont in containers:
        cname = ""
        for ch in cont:
            tg = _tag(ch)
            if tg in ("Name", "Id") and (ch.text or "").strip():
                cname = ch.text.strip()
                break
        if not cname and cont.attrib.get("Sport"):
            cname = cont.attrib["Sport"].strip()
        tracks = [el for el in cont.iter() if _tag(el) == "Track"]
        for t_idx, trk in enumerate(tracks, 1):
            gid += 1
            if cname:
                names[gid] = cname if len(tracks) == 1 else f"{cname} ({t_idx})"
            for tp in trk:
                if _tag(tp) != "Trackpoint":
                    continue
                t_val = alt_val = lat_val = lon_val = None
                for ch in tp:
                    tg = _tag(ch)
                    if tg == "Time":
                        t_val = _to_datetime(ch.text)
                    elif tg == "AltitudeMeters":
                        alt_val = _to_float(ch.text)
                    elif tg == "Position":
                        for pc in ch:
                            ptg = _tag(pc)
                            if ptg == "LatitudeDegrees":
                                lat_val = _to_float(pc.text)
                            elif ptg == "LongitudeDegrees":
                                lon_val = _to_float(pc.text)
                if lat_val is None or lon_val is None or not (-90 <= lat_val <= 90 and -180 <= lon_val <= 180):
                    skipped += 1
                    continue
                rows.append((gid, t_val, lat_val, lon_val, None, alt_val))
    return rows, names, skipped


def _fill_times(pts):
    """A few blank time cells must not take the times of the whole track. pts: [(time, lat, lon, speed, height)].
    -> (points in time order, {id of each estimated time}, points left out), or None when most have no time."""
    timed = [i for i, p in enumerate(pts) if p[0] is not None]
    if len(timed) == len(pts):
        return sorted(pts, key=lambda p: p[0]), set(), 0
    if len(timed) < 2 or 2 * len(timed) < len(pts):
        return None
    times = [pts[i][0] for i in timed]
    if any(b < a for a, b in zip(times, times[1:])):       # not in file order: a blank one has no place
        return sorted((pts[i] for i in timed), key=lambda p: p[0]), set(), len(pts) - len(timed)
    out, estimated = [pts[timed[0]]], set()
    for a, b in zip(timed, timed[1:]):
        run = [0.0]
        for p, q in zip(pts[a:b], pts[a + 1:b + 1]):
            run.append(run[-1] + math.hypot(q[1] - p[1], (q[2] - p[2]) * math.cos(math.radians(p[1]))))
        for k in range(a + 1, b):
            share = run[k - a] / run[-1] if run[-1] else (k - a) / (b - a)
            t = pts[a][0] + (pts[b][0] - pts[a][0]) * share
            estimated.add(id(t))
            out.append((t,) + tuple(pts[k][1:]))
        out.append(pts[b])
    return out, estimated, timed[0] + len(pts) - 1 - timed[-1]


class AnalyseTrack(BiruniAlgorithm):
    ID = "analysetrack"
    NAME = "Import and analyse a GPS track"
    GROUP = "GPS & field"
    GROUP_ID = "gps"
    HELP = ("Reads tracks recorded with a phone or GPS receiver (GPX, NMEA, CSV, TCX, KML/KMZ or GeoJSON) and "
            "produces one line per track with its statistics - distance, duration, moving time, average and "
            "maximum speed, climb and descent with an elevation noise threshold - plus the track points and stops. "
            "Optional smoothing and Douglas-Peucker simplification can reduce GPS jitter.")

    INPUT, POINTS, TRACK, STOPS = "INPUT", "POINTS", "TRACK", "STOPS"
    ELE_THRESHOLD, SIMPLIFY_M, SMOOTH_WINDOW = "ELE_THRESHOLD", "SIMPLIFY_M", "SMOOTH_WINDOW"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFile(
            self.INPUT, tr("Track file"),
            fileFilter="Track files (*.gpx *.nmea *.nma *.txt *.csv *.tcx *.kml *.kmz *.geojson *.json);;"
                       "GPX (*.gpx);;NMEA (*.nmea *.nma *.txt);;CSV (*.csv);;TCX (*.tcx);;"
                       "KML (*.kml *.kmz);;GeoJSON (*.geojson *.json);;All files (*.*)"))
        self.addParameter(QgsProcessingParameterNumber(
            self.ELE_THRESHOLD, tr("Elevation noise threshold for climb/descent (m)"),
            Qgis.ProcessingNumberParameterType.Double, ELE_THRESHOLD_M, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SIMPLIFY_M, tr("Simplify track tolerance in metres (0 = off)"),
            Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SMOOTH_WINDOW, tr("Smooth track window in points (0 = off, e.g. 3 or 5)"),
            Qgis.ProcessingNumberParameterType.Integer, 0, minValue=0, maxValue=21))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.TRACK, tr("Track"), Qgis.ProcessingSourceType.VectorLine))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.POINTS, tr("Track points"), Qgis.ProcessingSourceType.VectorPoint))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.STOPS, tr("Stops"), Qgis.ProcessingSourceType.VectorPoint))

    def _open_ogr(self, path):
        if path.lower().endswith(".gpx"):
            lyr = QgsVectorLayer(f"{path}|layername=track_points", "pts", "ogr")
            if lyr.isValid() and lyr.featureCount() > 0:
                return lyr
            lyr = QgsVectorLayer(f"{path}|layername=route_points", "pts", "ogr")
            if lyr.isValid() and lyr.featureCount() > 0:
                return lyr
        lyr = QgsVectorLayer(path, "pts", "ogr")
        return lyr if lyr.isValid() else None

    def _read_input(self, path, context):
        ext = os.path.splitext(path)[1].lower()
        if ext in (".nmea", ".nma"):
            return parse_nmea_file(path)
        if ext == ".txt":
            text = _read_text_limited(path)
            if _looks_like_nmea(text):
                return parse_nmea_file(path)
            return parse_csv_file(path)
        if ext == ".csv":
            return parse_csv_file(path)
        if ext == ".tcx":
            return parse_tcx_file(path)

        src = self._open_ogr(path)
        if src is None:
            raise QgsProcessingException(tr("Could not read {p}").format(p=path))
        to_wgs = QgsCoordinateTransform(src.crs(), QgsCoordinateReferenceSystem("EPSG:4326"),
                                        context.transformContext())
        names = [f.name() for f in src.fields()]
        tfield = next((n for n in names if n.lower() in TIME_FIELDS), None)
        efield = next((n for n in names if n.lower() in ELE_FIELDS), None)
        gfield = next((n for n in names if n in GROUP_FIELDS), None)
        raw, skipped = [], 0
        for f in src.getFeatures():
            g = f.geometry()
            if g.isNull() or g.isEmpty():
                skipped += 1
                continue
            group = f[gfield] if gfield else None
            alt_attr = _to_float(f[efield]) if efield else None
            has_z = QgsWkbTypes.hasZ(g.wkbType())
            for v in g.vertices():  # points, or the vertices of a line without times
                p = to_wgs.transform(QgsPointXY(v.x(), v.y()))
                t = _to_datetime(f[tfield]) if tfield else None
                alt = alt_attr if alt_attr is not None else (float(v.z()) if has_z and math.isfinite(v.z()) else None)
                raw.append((group, t, p.y(), p.x(), None, alt))
        return raw, self._track_names(path, gfield), skipped

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        path = self.parameterAsFile(parameters, self.INPUT, context)
        if not path or not os.path.isfile(path):
            raise QgsProcessingException(tr("Could not read {p}").format(p=path))
        ele_thr = self.parameterAsDouble(parameters, self.ELE_THRESHOLD, context)
        simplify_m = self.parameterAsDouble(parameters, self.SIMPLIFY_M, context)
        smooth_w = self.parameterAsInt(parameters, self.SMOOTH_WINDOW, context)
        try:
            raw, names_by_group, skipped = self._read_input(path, context)
        except ValueError as e:
            raise QgsProcessingException(str(e)) from e
        if skipped:
            feedback.pushWarning(tr("{n} invalid or empty records were skipped.").format(n=skipped))
        if not raw:
            raise QgsProcessingException(tr("The file contains no track points."))
        tracks = split_tracks(raw)
        stem = os.path.splitext(os.path.basename(path))[0]

        crs = QgsCoordinateReferenceSystem("EPSG:4326")
        pf = QgsFields()
        for n, t in (("time", QMetaType.Type.QDateTime), ("lat", QMetaType.Type.Double),
                     ("lon", QMetaType.Type.Double), ("alt_m", QMetaType.Type.Double),
                     ("speed_kmh", QMetaType.Type.Double), ("track", QMetaType.Type.Int)):
            pf.append(QgsField(n, t))
        psink, pid = self.parameterAsSink(parameters, self.POINTS, context, pf, Qgis.WkbType.Point, crs)
        tf = QgsFields()
        for n, t in (("name", QMetaType.Type.QString), ("start", QMetaType.Type.QDateTime),
                     ("end", QMetaType.Type.QDateTime), ("duration_min", QMetaType.Type.Double),
                     ("moving_min", QMetaType.Type.Double), ("distance_km", QMetaType.Type.Double),
                     ("avg_kmh", QMetaType.Type.Double), ("moving_avg_kmh", QMetaType.Type.Double),
                     ("max_kmh", QMetaType.Type.Double), ("climb_m", QMetaType.Type.Double),
                     ("descent_m", QMetaType.Type.Double), ("points", QMetaType.Type.Int),
                     ("stops", QMetaType.Type.Int), ("track", QMetaType.Type.Int)):
            tf.append(QgsField(n, t))
        tsink, tid = self.parameterAsSink(parameters, self.TRACK, context, tf, Qgis.WkbType.LineString, crs)
        sf = QgsFields()
        for n, t in (("start", QMetaType.Type.QDateTime), ("end", QMetaType.Type.QDateTime),
                     ("minutes", QMetaType.Type.Double), ("track", QMetaType.Type.Int)):
            sf.append(QgsField(n, t))
        ssink, sid = self.parameterAsSink(parameters, self.STOPS, context, sf, Qgis.WkbType.Point, crs)

        total_m = total_climb = total_descent = 0.0
        total_stops = total_pts = made = 0
        untimed = False
        n_estimated = n_left_out = 0
        for group, pts in tracks:
            if feedback.isCanceled():
                break
            if len(pts) < 2:
                feedback.pushWarning(tr("A track with a single point was left out."))
                continue
            made += 1
            filled = _fill_times(pts)
            timed, estimated = filled is not None, set()
            if timed:
                pts, estimated, left = filled
                n_estimated += len(estimated)
                n_left_out += left
            else:
                untimed = True
                base = dt.datetime(2000, 1, 1)
                pts = [(base, la, lo, v, alt) for _, la, lo, v, alt in pts]
            if smooth_w >= 3:
                pts = smooth_points(pts, smooth_w)
            if simplify_m > 0:
                pts = simplify_points(pts, simplify_m)
            st = analyse(pts, ele_threshold_m=ele_thr)
            for (t, la, lo, _spd, alt), v in zip(pts, st.speeds):
                o = QgsFeature(pf)
                o.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lo, la)))
                known = timed and id(t) not in estimated    # an estimated time is not written as measured
                o.setAttributes([_qdt(t) if known else None, la, lo, alt, v if known else None, made])
                psink.addFeature(o, QgsFeatureSink.Flag.FastInsert)
            if len(tracks) == 1:
                name = stem
            else:
                name = names_by_group.get(group) or f"{stem} - {made}"
            o = QgsFeature(tf)
            o.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(p[2], p[1]) for p in pts]))
            o.setAttributes([name, _qdt(st.start) if timed else None, _qdt(st.end) if timed else None,
                             round(st.duration_s / 60, 1) if timed else None,
                             round(st.moving_s / 60, 1) if timed else None,
                             round(st.distance_m / 1000, 3), st.avg_kmh if timed else None,
                             st.moving_avg_kmh if timed else None, st.max_kmh if timed else None,
                             st.climb_m if st.has_elevation else None,
                             st.descent_m if st.has_elevation else None,
                             st.points, len(st.stops) if timed else None, made])
            tsink.addFeature(o, QgsFeatureSink.Flag.FastInsert)
            for s_ in (st.stops if timed else []):
                o = QgsFeature(sf)
                o.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(s_.lon, s_.lat)))
                o.setAttributes([_qdt(s_.start), _qdt(s_.end), s_.minutes, made])
                ssink.addFeature(o, QgsFeatureSink.Flag.FastInsert)
            total_m += st.distance_m
            total_stops += len(st.stops) if timed else 0
            total_pts += len(pts)
            if st.has_elevation:
                total_climb += st.climb_m
                total_descent += st.descent_m
        if untimed:
            feedback.pushWarning(tr("The points have no time: only the distance can be measured."))
        if n_estimated:
            feedback.pushWarning(tr("Points without a time between timed points: {n}. Their time was estimated from "
                                    "the distance, and is left empty in the points layer.").format(n=n_estimated))
        if n_left_out:
            feedback.pushWarning(tr("Points without a time that could not be placed in time were left out: {n}.")
                                 .format(n=n_left_out))
        if not made:
            raise QgsProcessingException(tr("The file contains no track with two points or more."))
        if made > 1:
            feedback.pushInfo(tr("{n} tracks found in the file: each one is a line of its own.").format(n=made))

        feedback.pushInfo(tr("{n} points, {km} km, {stops} stops.").format(
            n=total_pts, km=round(total_m / 1000, 3), stops=total_stops))
        return {self.TRACK: tid, self.POINTS: pid, self.STOPS: sid, "DISTANCE_KM": round(total_m / 1000, 3),
                "STOP_COUNT": total_stops, "TRACK_COUNT": made, "CLIMB_M": round(total_climb, 1),
                "DESCENT_M": round(total_descent, 1), "SKIPPED": skipped}

    @staticmethod
    def _track_names(path, gfield):
        """{track number in the file: its name} of a GPX file (empty for the other formats)."""
        if not gfield or not path.lower().endswith(".gpx"):
            return {}
        layer = QgsVectorLayer(f"{path}|layername={'tracks' if gfield == 'track_fid' else 'routes'}", "t", "ogr")
        if not layer.isValid() or layer.fields().indexOf("name") < 0:
            return {}
        return {f.id(): str(f["name"]) for f in layer.getFeatures() if f["name"] not in (None, "")
                and str(f["name"]) != "NULL"}
