"""Export recorded GPS tracks or any point/line layer (with times) to GPX 1.1 and KML 2.2."""
import datetime as dt
import math
import os
import tempfile
import xml.etree.ElementTree as ET

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QDateTime

from ..crs import heights
from ..i18n import tr
from .analysis import simplify_points, smooth_points
from .recorder import ROLE_KEY

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
TIME_NAMES = ("time", "timestamp", "datetime", "date_time", "start", "begin", "when", "created_at", "utc")
GROUP_NAMES = ("track_id", "track", "track_fid", "route_fid", "segment", "line_id")
NAME_NAMES = ("name", "title", "track_name", "label", "الاسم")
ELE_NAMES = ("alt", "altitude", "ele", "elevation", "height", "z", "الارتفاع")


def _to_utc_datetime(v):
    if v is None:
        return None
    if hasattr(v, "isNull") and v.isNull():
        return None
    if isinstance(v, QDateTime):
        return v.toUTC().toPyDateTime().replace(tzinfo=None) if v.isValid() else None
    if isinstance(v, dt.datetime):
        return v.astimezone(dt.timezone.utc).replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, str) and v.strip():
        s = v.strip()
        try:
            t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return t.astimezone(dt.timezone.utc).replace(tzinfo=None) if t.tzinfo else t
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return dt.datetime.strptime(s[:19], fmt)
            except ValueError:
                continue
    return None


def _to_float(v):
    if v is None or isinstance(v, bool):
        return None
    if hasattr(v, "isNull") and v.isNull():
        return None
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _clean_str(v):
    if v is None or (hasattr(v, "isNull") and v.isNull()):
        return ""
    s = str(v).strip()
    return "" if s.upper() == "NULL" else s


def _pick_field(fields, explicit, candidates):
    names = [f.name() for f in fields]
    if explicit and explicit in names:
        return explicit
    low = {n.lower(): n for n in names}
    for c in candidates:
        if c in low:
            return low[c]
    return None


def _find_companion_points(layer, prj=None):
    """When exporting the recorded gps_tracks layer, look for the project's gps_points layer so each vertex keeps
    its exact timestamp and altitude."""
    if not isinstance(layer, QgsVectorLayer) or layer.customProperty(ROLE_KEY) != "tracks":
        return None
    prj = prj or QgsProject.instance()
    for lyr in prj.mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and lyr.isValid() and lyr.customProperty(ROLE_KEY) == "points":
            return lyr
    return None


def _height_note(layer, ele_field):
    """What the elevations of an export are measured from, in words. The numbers themselves go out as they are."""
    kind, text = heights.kind_of(layer)
    # a coordinate system speaks for the geometry's Z, not for a number in a column
    if ele_field and kind in (heights.EGM96, heights.EGM2008, heights.ELLIPSOID, heights.NATIONAL) \
            and not layer.customProperty(heights.KIND_PROPERTY):
        text = heights.kind_text(heights.AS_GIVEN)
    return text


def extract_layer_tracks(layer, time_field="", group_field="", name_field="", ele_field="",
                         transform_context=None, simplify_m=0.0, smooth_window=0, prj=None):
    """Read a QGIS point or line vector layer into a list of tracks:
    ``[{"name": str, "points": [(time_utc|None, lat, lon, alt|None)]}]`` and skipped count -> (tracks, skipped).
    Each track also carries "heights": what its elevations are measured from."""
    if layer is None or not layer.isValid():
        raise ValueError(tr("Choose a valid point or line layer."))
    gtype = layer.geometryType()
    if gtype not in (Qgis.GeometryType.Point, Qgis.GeometryType.Line):
        raise ValueError(tr("Only point and line layers can be exported as GPS tracks."))

    ctx = transform_context or QgsProject.instance().transformContext()
    xf = QgsCoordinateTransform(layer.crs(), WGS84, ctx) if layer.crs().isValid() else None
    fields = layer.fields()
    tfield = _pick_field(fields, time_field, TIME_NAMES)
    gfield = _pick_field(fields, group_field, GROUP_NAMES)
    nfield = _pick_field(fields, name_field, NAME_NAMES)
    efield = _pick_field(fields, ele_field, ELE_NAMES)

    tracks = []
    skipped = 0

    # Special case: recorded gps_tracks layer with companion gps_points layer
    comp = _find_companion_points(layer, prj) if gtype == Qgis.GeometryType.Line else None
    if comp is not None and fields.indexOf("track_id") >= 0 and comp.fields().indexOf("track_id") >= 0:
        by_id = {}
        comp_xf = QgsCoordinateTransform(comp.crs(), WGS84, ctx) if comp.crs().isValid() else None
        for pf in comp.getFeatures():
            g = pf.geometry()
            if g.isNull() or g.isEmpty():
                continue
            pt = g.asPoint()
            p = comp_xf.transform(QgsPointXY(pt.x(), pt.y())) if comp_xf else pt
            tid = _clean_str(pf["track_id"])
            t = _to_utc_datetime(pf["time"]) if comp.fields().indexOf("time") >= 0 else None
            alt = _to_float(pf["alt"]) if comp.fields().indexOf("alt") >= 0 else None
            by_id.setdefault(tid, []).append((t, p.y(), p.x(), alt))
        for f in layer.getFeatures():
            tid = _clean_str(f["track_id"])
            name = _clean_str(f[nfield]) if nfield else (tid or layer.name())
            pts = by_id.get(tid)
            if pts and len(pts) >= 2:
                if all(p[0] is not None for p in pts):
                    pts.sort(key=lambda p: p[0])
                tracks.append({"name": name or layer.name(), "points": pts})
                continue
            g = f.geometry()
            if g.isNull() or g.isEmpty():
                skipped += 1
                continue
            t0 = _to_utc_datetime(f[tfield]) if tfield else None
            alt0 = _to_float(f[efield]) if efield else None
            lpts = _line_points(g, xf, t0, alt0)
            if lpts:
                tracks.append({"name": name or layer.name(), "points": lpts})
            else:
                skipped += 1
    elif gtype == Qgis.GeometryType.Point:
        order, grouped, names = [], {}, {}
        for f in layer.getFeatures():
            g = f.geometry()
            if g.isNull() or g.isEmpty():
                skipped += 1
                continue
            grp = _clean_str(f[gfield]) if gfield else ""
            if grp not in grouped:
                grouped[grp] = []
                order.append(grp)
            if nfield and grp not in names:
                nm = _clean_str(f[nfield])
                if nm:
                    names[grp] = nm
            t = _to_utc_datetime(f[tfield]) if tfield else None
            alt_attr = _to_float(f[efield]) if efield else None
            has_z = QgsWkbTypes.hasZ(g.wkbType())
            for v in g.vertices():
                p = xf.transform(QgsPointXY(v.x(), v.y())) if xf else QgsPointXY(v.x(), v.y())
                alt = alt_attr if alt_attr is not None else (float(v.z()) if has_z and math.isfinite(v.z()) else None)
                grouped[grp].append((t, p.y(), p.x(), alt))
        for idx, grp in enumerate(order, 1):
            pts = grouped[grp]
            if not pts:
                continue
            if all(p[0] is not None for p in pts):
                pts.sort(key=lambda p: p[0])
            nm = names.get(grp) or (grp if grp else (layer.name() if len(order) == 1 else f"{layer.name()} - {idx}"))
            tracks.append({"name": nm, "points": pts})
    else:
        for idx, f in enumerate(layer.getFeatures(), 1):
            g = f.geometry()
            if g.isNull() or g.isEmpty():
                skipped += 1
                continue
            t0 = _to_utc_datetime(f[tfield]) if tfield else None
            alt0 = _to_float(f[efield]) if efield else None
            nm = _clean_str(f[nfield]) if nfield else ""
            if not nm:
                nm = f"{layer.name()} - {idx}" if layer.featureCount() > 1 else layer.name()
            parts = _geom_line_parts(g)
            for p_idx, part in enumerate(parts, 1):
                lpts = _vertices_to_points(part, xf, t0, alt0)
                if lpts:
                    pname = nm if len(parts) == 1 else f"{nm} ({p_idx})"
                    tracks.append({"name": pname, "points": lpts})

    # Optional smoothing & simplification (operate on 5-tuples internally)
    if (smooth_window and int(smooth_window) >= 3) or (simplify_m and float(simplify_m) > 0):
        for trk in tracks:
            pts5 = [(t, la, lo, None, alt) for t, la, lo, alt in trk["points"]]
            if smooth_window and int(smooth_window) >= 3:
                pts5 = smooth_points(pts5, int(smooth_window))
            if simplify_m and float(simplify_m) > 0:
                pts5 = simplify_points(pts5, float(simplify_m))
            trk["points"] = [(t, la, lo, alt) for t, la, lo, _v, alt in pts5]
    note = _height_note(comp, "alt") if comp is not None else _height_note(layer, efield)
    for trk in tracks:
        if any(p[3] is not None for p in trk["points"]):
            trk["heights"] = note
    return tracks, skipped


def _heights_line(tracks):
    notes = []
    for trk in tracks:
        if trk.get("heights") and trk["heights"] not in notes:
            notes.append(trk["heights"])
    return tr("Elevations are written as stored. {what}.").format(what="; ".join(notes)) if notes else ""


def _geom_line_parts(g):
    if g.isMultipart():
        return list(g.asGeometryCollection())
    return [g]


def _vertices_to_points(g, xf, t0, alt0):
    has_z = QgsWkbTypes.hasZ(g.wkbType())
    pts = []
    for v in g.vertices():
        p = xf.transform(QgsPointXY(v.x(), v.y())) if xf else QgsPointXY(v.x(), v.y())
        z = float(v.z()) if has_z and math.isfinite(v.z()) else alt0
        # one time for a whole line is its start: on every vertex it would read as infinite speed
        pts.append((None if pts else t0, p.y(), p.x(), z))
    return pts


def _line_points(g, xf, t0, alt0):
    return _vertices_to_points(g, xf, t0, alt0)


def _fmt_time(t):
    if t is None:
        return None
    if t.tzinfo is not None:
        t = t.astimezone(dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write(path, data_bytes):
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    fd, part = tempfile.mkstemp(prefix=".biruni_exp_", suffix=".part", dir=folder or None)
    os.close(fd)
    try:
        with open(part, "wb") as f:
            f.write(data_bytes)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass


def write_gpx(tracks, path, creator="Biruni GIS"):
    """Write tracks [{"name": str, "points": [(time|None, lat, lon, alt|None)]}] as GPX 1.1."""
    non_empty = [t for t in (tracks or []) if t.get("points")]
    if not non_empty:
        raise ValueError(tr("There are no track points to export."))
    ns = "http://www.topografix.com/GPX/1/1"
    root = ET.Element("gpx", {"version": "1.1", "creator": creator, "xmlns": ns})
    line = _heights_line(non_empty)
    if line:
        ET.SubElement(ET.SubElement(root, "metadata"), "desc").text = line
    for idx, trk in enumerate(non_empty, 1):
        te = ET.SubElement(root, "trk")
        ne = ET.SubElement(te, "name")
        ne.text = trk.get("name") or f"Track {idx}"
        seg = ET.SubElement(te, "trkseg")
        for pt in trk["points"]:
            t, la, lo = pt[0], pt[1], pt[2]
            alt = pt[3] if len(pt) >= 4 else None
            pe = ET.SubElement(seg, "trkpt", {"lat": f"{float(la):.7f}", "lon": f"{float(lo):.7f}"})
            if alt is not None and math.isfinite(float(alt)):
                ee = ET.SubElement(pe, "ele")
                ee.text = f"{float(alt):.2f}"
            ts = _fmt_time(t)
            if ts:
                tme = ET.SubElement(pe, "time")
                tme.text = ts
    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    _atomic_write(path, xml_bytes)
    return path


def write_kml(tracks, path, doc_name="Biruni GIS Tracks", include_points=True):
    """Write tracks [{"name": str, "points": [(time|None, lat, lon, alt|None)]}] as KML 2.2."""
    non_empty = [t for t in (tracks or []) if t.get("points")]
    if not non_empty:
        raise ValueError(tr("There are no track points to export."))
    kml = ET.Element("kml", {"xmlns": "http://www.opengis.net/kml/2.2"})
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = doc_name
    line = _heights_line(non_empty)
    if line:
        ET.SubElement(doc, "description").text = line

    st = ET.SubElement(doc, "Style", {"id": "biruniTrack"})
    ls_style = ET.SubElement(st, "LineStyle")
    ET.SubElement(ls_style, "color").text = "ff747c0e"  # KML AABBGGRR (#0E7C74)
    ET.SubElement(ls_style, "width").text = "3"

    for idx, trk in enumerate(non_empty, 1):
        name = trk.get("name") or f"Track {idx}"
        pts = trk["points"]
        folder = ET.SubElement(doc, "Folder")
        ET.SubElement(folder, "name").text = name

        pm = ET.SubElement(folder, "Placemark")
        ET.SubElement(pm, "name").text = name
        ET.SubElement(pm, "styleUrl").text = "#biruniTrack"
        times = [p[0] for p in pts if p[0] is not None]
        if times:
            ts = ET.SubElement(pm, "TimeSpan")
            ET.SubElement(ts, "begin").text = _fmt_time(min(times))
            ET.SubElement(ts, "end").text = _fmt_time(max(times))
        if len(pts) >= 2:
            ls = ET.SubElement(pm, "LineString")
            ET.SubElement(ls, "tessellate").text = "1"
            coords = []
            for p in pts:
                alt = p[3] if len(p) >= 4 else None
                if alt is not None and math.isfinite(float(alt)):
                    coords.append(f"{float(p[2]):.7f},{float(p[1]):.7f},{float(alt):.2f}")
                else:
                    coords.append(f"{float(p[2]):.7f},{float(p[1]):.7f},0")
            ET.SubElement(ls, "coordinates").text = " ".join(coords)
        else:
            p0 = pts[0]
            alt0 = p0[3] if len(p0) >= 4 and p0[3] is not None and math.isfinite(float(p0[3])) else 0.0
            pt_el = ET.SubElement(pm, "Point")
            ET.SubElement(pt_el, "coordinates").text = f"{float(p0[2]):.7f},{float(p0[1]):.7f},{float(alt0):.2f}"

        if include_points and times:
            pfolder = ET.SubElement(folder, "Folder")
            ET.SubElement(pfolder, "name").text = f"{name} (points)"
            for k, p in enumerate(pts, 1):
                ppm = ET.SubElement(pfolder, "Placemark")
                ET.SubElement(ppm, "name").text = str(k)
                if p[0] is not None:
                    ts = ET.SubElement(ppm, "TimeStamp")
                    ET.SubElement(ts, "when").text = _fmt_time(p[0])
                alt = p[3] if len(p) >= 4 and p[3] is not None and math.isfinite(float(p[3])) else 0.0
                pt_el = ET.SubElement(ppm, "Point")
                ET.SubElement(pt_el, "coordinates").text = f"{float(p[2]):.7f},{float(p[1]):.7f},{float(alt):.2f}"

    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(kml, encoding="utf-8")
    _atomic_write(path, xml_bytes)
    return path
