"""Take a service layer offline, edit it anywhere, then sync the edits back.

    take_offline()  copies a feature service layer into a GeoPackage: the features, the server's object id of
                    each one, and a snapshot of what was downloaded (attributes, geometry, last-edited date)
    pending()       what changed in the GeoPackage since: added, changed and deleted features (no network)
    sync()          sends the edits with applyEdits, after checking each changed / deleted feature against the
                    server: a feature that someone else changed in the meantime (editor tracking date, or its
                    attributes / geometry when the layer has no editor tracking) is a conflict and is not sent
                    unless the user chose to keep their version ("mine") or the server's ("theirs"). Changes made
                    on the server to features not edited here are brought into the GeoPackage.
    keep_as_layer() the features of a copy as an ordinary layer (for copies that cannot be synced)

The data on the server is never guessed at:

    identity    The GeoPackage's own key (biruni_fid) never takes a server field's name, and the server's object id
                stays in its own column. The snapshot remembers which row each object id came with: a split or pasted
                row carrying the same id is a new feature, never a second version of the old one.
    retries     Edits go in batches. Each batch is written to a journal before it is sent, and its results are
                written to the GeoPackage as soon as they arrive. A batch with no answer is checked against the
                server before anything is sent again: by GlobalID where the layer takes GlobalIDs from the client,
                otherwise by looking for exactly what was sent among the features that are new since. When that does
                not settle it, sync stops with a question (Undecided).

Only the GeoPackage and the REST API are used (requests through rest.Client), so it works the same with
ArcGIS Server, Portal and ArcGIS Online, and it can be tested against a local stand-in server."""
import contextlib
import datetime as _dt
import hashlib
import json
import math
import os
import threading
import uuid
from dataclasses import dataclass, field

from osgeo import gdal, ogr, osr
from qgis.core import QgsCircularString, QgsGeometry, QgsPoint

from ..safe_write import refuse_same, safe_output
from .rest import REFUSED_CODES, RestError, capabilities, edit_rights, oid_field

META = "biruni_sync_layers"
BASE = "biruni_sync_base"
JOURNAL = "biruni_sync_journal"
SKIP, MINE, THEIRS = "skip", "mine", "theirs"
SEND, HOLD = "send", "hold"      # the answer to Undecided
FORMAT = 2                       # copies without it were made by a version that lost track of object ids
CHUNK = 200                      # features per applyEdits request

_TYPES = {
    "esriFieldTypeOID": ogr.OFTInteger64, "esriFieldTypeSmallInteger": ogr.OFTInteger,
    "esriFieldTypeInteger": ogr.OFTInteger, "esriFieldTypeBigInteger": ogr.OFTInteger64,
    "esriFieldTypeSingle": ogr.OFTReal, "esriFieldTypeDouble": ogr.OFTReal,
    "esriFieldTypeString": ogr.OFTString, "esriFieldTypeGUID": ogr.OFTString, "esriFieldTypeGlobalID": ogr.OFTString,
    "esriFieldTypeXML": ogr.OFTString, "esriFieldTypeDate": ogr.OFTDateTime,
    # these arrive as text and must go back as the same text
    "esriFieldTypeDateOnly": ogr.OFTString, "esriFieldTypeTimeOnly": ogr.OFTString,
    "esriFieldTypeTimestampOffset": ogr.OFTString,
}
_GEOM = {"esriGeometryPoint": ogr.wkbPoint, "esriGeometryMultipoint": ogr.wkbMultiPoint,
         "esriGeometryPolyline": ogr.wkbMultiLineString, "esriGeometryPolygon": ogr.wkbMultiPolygon}
_SERVER_FIELDS = ("shape__area", "shape__length", "shape_area", "shape_length", "shape.starea()", "shape.stlength()",
                  "st_area(shape)", "st_length(shape)")

_WRITE_FAILED = "The GeoPackage could not be written. Close other programs that use it and try again."
_busy, _busy_lock = set(), threading.Lock()


class OfflineError(Exception):
    """``template`` is the English text to translate, ``args`` what goes into it."""

    def __init__(self, template, **args):
        super().__init__(template.format(**args) if args else template)
        self.template, self.args_by_name = template, args

    def text(self, tr):
        s = tr(self.template)
        return s.format(**self.args_by_name) if self.args_by_name else s


class OldCopy(OfflineError):
    """A copy made before the object ids were tracked safely: it is never synced."""

    def __init__(self):
        super().__init__("This offline copy was made by an older version of Biruni and cannot be synced safely. "
                         "Nothing was sent. Keep your edits as an ordinary layer, then download the layer again "
                         "into a new file.")


class Undecided(OfflineError):
    """An earlier send got no answer and the server cannot tell whether these features arrived."""

    def __init__(self, count, found):
        super().__init__("The connection dropped while {count} new features were being sent. The server has {found} "
                         "new features that may or may not be them. Nothing was sent now. Look at the service, then "
                         "choose whether to send them again.", count=count, found=found)
        self.count, self.found = count, found


@dataclass
class SyncReport:
    added: int = 0
    changed: int = 0
    deleted: int = 0
    pulled: int = 0                                  # features brought in from the server
    recovered: int = 0                               # sent earlier without an answer, found on the server
    conflicts: list = field(default_factory=list)    # (local fid, server object id, reason)
    errors: list = field(default_factory=list)       # (what, message)
    refused: list = field(default_factory=list)      # edits the service does not allow (add / update / delete)
    held: list = field(default_factory=list)         # (what, fid or oid): waiting for another edit that did not go

    def text(self, tr=lambda s: s):
        parts = [tr("{n} added").format(n=self.added), tr("{n} changed").format(n=self.changed),
                 tr("{n} deleted").format(n=self.deleted)]
        if self.recovered:
            parts.append(tr("{n} had already arrived").format(n=self.recovered))
        if self.pulled:
            parts.append(tr("{n} updated from the server").format(n=self.pulled))
        n = len(self.conflicts)
        parts.append((tr("{n} conflict") if n == 1 else tr("{n} conflicts")).format(n=n))
        if self.errors:
            parts.append(tr("{n} failed").format(n=len(self.errors)))
        if self.refused:
            parts.append(tr("{n} not allowed by the service").format(n=len(self.refused)))
        if self.held:
            parts.append(tr("{n} held back").format(n=len(self.held)))
        return ", ".join(parts)


# ---- geometry: Esri JSON <-> OGR ------------------------------------------------------------------------------------
def _area2(ring):
    return sum(x0 * y1 - x1 * y0 for (x0, y0, *_), (x1, y1, *_) in zip(ring, ring[1:] + ring[:1]))


def _inside(pt, ring):
    x, y = pt[0], pt[1]
    c = False
    for (x0, y0, *_), (x1, y1, *_) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / ((y1 - y0) or 1e-300) + x0:
            c = not c
    return c


def _polygons(rings):
    """Esri rings -> [[outer, hole, ...], ...] (clockwise rings are outer rings)."""
    rings = [r for r in rings if len(r) >= 4]
    outers = [[r] for r in rings if _area2(r) < 0]
    if not outers:
        return [[r] for r in rings]
    for h in (r for r in rings if _area2(r) >= 0):
        host = next((o for o in sorted(outers, key=lambda o: abs(_area2(o[0]))) if _inside(h[0], o[0])), None)
        if host is None:
            outers.append([h])
        else:
            host.append(h)
    return outers


def _coords(g):
    """The vertices of an Esri geometry in one shape (None when empty), Z and M as they are."""
    if not g:
        return None
    if "x" in g:
        if g.get("x") is None or g.get("x") == "NaN":
            return None
        return [g["x"], g["y"]] + [g[k] for k in ("z", "m") if k in g]
    if "points" in g:
        return g["points"] or None
    if "paths" in g:
        return g["paths"] or None
    if "rings" in g:
        return _polygons(g["rings"]) or None
    return None


def _num(v):
    return math.nan if v is None or v == "NaN" else float(v)


def _add_vertex(line, v, has_z, has_m):
    rest = [_num(x) for x in v[2:]] + [math.nan, math.nan]
    if has_z and has_m:
        line.AddPointZM(v[0], v[1], rest[0], rest[1])
    elif has_z:
        line.AddPoint(v[0], v[1], rest[0])
    elif has_m:
        line.AddPointM(v[0], v[1], rest[0])
    else:
        line.AddPoint_2D(v[0], v[1])


def _new_geom(kind, has_z, has_m):
    g = ogr.Geometry(kind)
    if has_z:
        g.Set3D(True)
    if has_m:
        g.SetMeasured(True)
    return g


def esri_to_ogr(g, has_z=False, has_m=False):
    """Esri JSON geometry -> OGR geometry (None when empty)."""
    c = _coords(g)
    if c is None:
        return None
    has_z, has_m = g.get("hasZ", has_z or "z" in g), g.get("hasM", has_m or "m" in g)

    def line(kind, vertices):
        out = _new_geom(kind, has_z, has_m)
        for v in vertices:
            _add_vertex(out, v, has_z, has_m)
        return out

    def point(v):
        return line(ogr.wkbPoint, [v])

    if "x" in g:
        return point([g["x"], g["y"]] + ([g.get("z")] if has_z else []) + ([g.get("m")] if has_m else []))
    kind = (ogr.wkbMultiPoint if "points" in g else
            ogr.wkbMultiLineString if "paths" in g else ogr.wkbMultiPolygon)
    out = _new_geom(kind, has_z, has_m)
    for part in c:
        if "points" in g:
            out.AddGeometry(point(part))
        elif "paths" in g:
            out.AddGeometry(line(ogr.wkbLineString, part))
        else:
            poly = _new_geom(ogr.wkbPolygon, has_z, has_m)
            for ring in part:
                poly.AddGeometry(line(ogr.wkbLinearRing, ring))
            out.AddGeometry(poly)
    return out


def _curve(part):
    """The vertices of one curve ring or path, true curves turned into straight segments."""
    out = [part[0]]
    for seg in part[1:]:
        if isinstance(seg, (list, tuple)):
            out.append(seg)
            continue
        x0, y0 = out[-1][:2]
        if "c" in seg:                        # a circular arc: [end, a point on the way]
            end, mid = seg["c"]
            arc = QgsCircularString(QgsPoint(x0, y0), QgsPoint(mid[0], mid[1]), QgsPoint(end[0], end[1]))
            out.extend([p.x(), p.y()] for p in list(arc.curveToLine().vertices())[1:])
        elif "b" in seg:                      # a cubic Bezier: [end, control, control]
            end, c1, c2 = seg["b"]
            for k in range(1, 33):
                t = k / 32
                w = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
                out.append([sum(a * p[i] for a, p in zip(w, ((x0, y0), c1, c2, end))) for i in (0, 1)])
        else:                                 # an elliptic arc: no service sends one unasked
            from ..i18n import tr

            raise ValueError(tr("The service sent a kind of curve that cannot be read."))
    return out


def esri_to_qgs(g):
    """A query answer's geometry -> QgsGeometry (null when empty): parts and holes as the server means them."""
    if not isinstance(g, dict):
        return QgsGeometry()
    for curved, plain in (("curveRings", "rings"), ("curvePaths", "paths")):
        if g.get(curved):
            g = {plain: [_curve(p) for p in g[curved]]}
    shape = esri_to_ogr(g)
    if shape is None:
        return QgsGeometry()
    shape.FlattenTo2D()
    if not g.get("points") and ogr.GT_Flatten(shape.GetGeometryType()) != ogr.wkbPoint and shape.GetGeometryCount() == 1:
        shape = shape.GetGeometryRef(0).Clone()     # one part is a plain polygon or line
    out = QgsGeometry()
    out.fromWkb(bytes(shape.ExportToIsoWkb()))
    return out


def ogr_to_esri(geom):
    """OGR geometry -> Esri JSON geometry (outer rings clockwise, holes counter-clockwise), with Z and M."""
    if geom is None or geom.IsEmpty():
        return None
    if geom.HasCurveGeometry():
        geom = geom.GetLinearGeometry()
    has_z, has_m = bool(geom.Is3D()), bool(geom.IsMeasured())

    def clean(v):
        return None if math.isnan(v) else v

    def vertices(line):
        return [[line.GetX(i), line.GetY(i)] + ([clean(line.GetZ(i))] if has_z else []) +
                ([clean(line.GetM(i))] if has_m else []) for i in range(line.GetPointCount())]

    def parts():
        return [geom.GetGeometryRef(i) for i in range(geom.GetGeometryCount())]

    kind = ogr.GT_Flatten(geom.GetGeometryType())
    flags = dict({"hasZ": True} if has_z else {}, **({"hasM": True} if has_m else {}))
    if kind == ogr.wkbPoint:
        v = vertices(geom)[0]
        out = {"x": v[0], "y": v[1]}
        if has_z:
            out["z"] = v[2]
        if has_m:
            out["m"] = v[-1]
        return out
    if kind == ogr.wkbMultiPoint:
        return dict(flags, points=[vertices(p)[0] for p in parts()])
    if kind == ogr.wkbLineString:
        return dict(flags, paths=[vertices(geom)])
    if kind == ogr.wkbMultiLineString:
        return dict(flags, paths=[vertices(p) for p in parts()])
    if kind not in (ogr.wkbPolygon, ogr.wkbMultiPolygon):
        return None
    rings = []
    for poly in ([geom] if kind == ogr.wkbPolygon else parts()):
        for k in range(poly.GetGeometryCount()):
            r = vertices(poly.GetGeometryRef(k))
            rings.append(r if (_area2(r) < 0) == (k == 0) else list(reversed(r)))
    return dict(flags, rings=rings)


def geom_hash(esri):
    """Order-stable fingerprint of a geometry (coordinates rounded to a millimetre-ish 1e-6 of a unit)."""
    if not esri:
        return ""

    def rnd(v):
        if isinstance(v, list):
            return [rnd(x) for x in v]
        if v is None or v == "NaN" or (isinstance(v, float) and math.isnan(v)):
            return None
        return round(float(v), 6) if isinstance(v, (int, float)) else v
    c = _coords(esri)
    return hashlib.sha1(json.dumps(rnd(c) if c else None).encode()).hexdigest()


# ---- values ---------------------------------------------------------------------------------------------------------
def _ms_to_dt(ms):
    return _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc) + _dt.timedelta(milliseconds=ms)


def _norm(v):
    """Comparable form of an attribute value (OGR or JSON)."""
    if v is None:
        return None
    if isinstance(v, float):
        return round(v, 9)
    return v


def _read_value(f, idx, ftype):
    if not f.IsFieldSetAndNotNull(idx):
        return None
    if ftype in (ogr.OFTDateTime, ogr.OFTDate):
        y, mo, d, h, mi, s, tz = f.GetFieldAsDateTime(idx)
        dt = _dt.datetime(y, mo, d, h, mi, int(s), int(round((s - int(s)) * 1e6)), tzinfo=_dt.timezone.utc)
        return int(round(dt.timestamp() * 1000))
    if ftype == ogr.OFTTime:
        return f.GetFieldAsString(idx)
    if ftype in (ogr.OFTInteger, ogr.OFTInteger64):
        return f.GetFieldAsInteger64(idx)
    if ftype == ogr.OFTReal:
        return f.GetFieldAsDouble(idx)
    return f.GetFieldAsString(idx)


def _write_value(f, name, ftype, v):
    if v is None:
        f.SetFieldNull(name)
    elif ftype in (ogr.OFTDateTime, ogr.OFTDate) and isinstance(v, (int, float)):
        dt = _ms_to_dt(v)
        f.SetField(name, dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second + dt.microsecond / 1e6, 100)
    else:
        f.SetField(name, v)


def _close(a, b, ftype):
    """``a`` (sent) and ``b`` (stored by the server) are the same value, allowing for what a database does to it."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        tol = 999 if ftype == "esriFieldTypeDate" else 1e-6 * max(1.0, abs(a))
        return abs(a - b) <= tol
    if b is None:
        return a in (None, "")
    return str(a).rstrip() == str(b).rstrip()


def _close_shape(a, b, tol):
    if isinstance(a, list) or isinstance(b, list):
        return isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and \
            all(_close_shape(x, y, tol) for x, y in zip(a, b))
    a, b = (None if v is None or v == "NaN" or v != v else v for v in (a, b))
    return a is b if a is None or b is None else abs(a - b) <= tol


def _same_as_sent(meta, sent, feature, tol, partial=False):
    """The server's ``feature`` holds what was sent. ``partial``: only what was sent is compared (an update); else
    there must be something to compare (an add with no values proves nothing)."""
    types = {fd["name"]: fd["type"] for fd in meta["fields"] if fd["editable"]}
    have = feature.get("attributes") or {}
    compared = False
    for name, v in (sent.get("attributes") or {}).items():
        if name not in types or (v is None and not partial):
            continue
        if not _close(v, have.get(name), types[name]):
            return False
        compared = True
    shape, there = _coords(sent.get("geometry")), _coords(feature.get("geometry"))
    if shape is not None:
        return there is not None and _close_shape(shape, there, tol)
    return partial or (there is None and compared)


# ---- the GeoPackage -------------------------------------------------------------------------------------------------
def _open(path, update=True):
    gdal.PushErrorHandler("CPLQuietErrorHandler")
    try:
        ds = ogr.Open(path, 1 if update else 0)
    except RuntimeError:   # GDAL exceptions switched on elsewhere in the application
        ds = None
    finally:
        gdal.PopErrorHandler()
    if ds is None:
        raise OfflineError("cannot open {path}", path=path)
    return ds


def _close_dataset(ds):
    """Closed now, not when the last Python reference goes: a second connection must not find it still writing."""
    getattr(ds, "Close", ds.FlushCache)()


def _ok(err):
    if err not in (0, None):
        raise OfflineError(_WRITE_FAILED)


@contextlib.contextmanager
def _writing(path):
    """The GeoPackage open for one all-or-nothing change."""
    ds = _open(path)
    try:
        _ok(ds.StartTransaction())
    except BaseException:
        _close_dataset(ds)
        raise
    try:
        yield ds
        _ok(ds.CommitTransaction())
    except RuntimeError as e:
        ds.RollbackTransaction()
        raise OfflineError(_WRITE_FAILED) from e
    except BaseException:
        ds.RollbackTransaction()
        raise
    finally:
        _close_dataset(ds)


_TABLES = {
    META: (("layer", ogr.OFTString), ("url", ogr.OFTString), ("connection", ogr.OFTString),
           ("oid_field", ogr.OFTString), ("fields", ogr.OFTString), ("edit_fields", ogr.OFTString),
           ("geometry_type", ogr.OFTString), ("where", ogr.OFTString), ("wkid", ogr.OFTInteger),
           ("downloaded", ogr.OFTInteger64), ("version", ogr.OFTInteger), ("gid_field", ogr.OFTString),
           ("has_z", ogr.OFTInteger), ("has_m", ogr.OFTInteger)),
    BASE: (("layer", ogr.OFTString), ("oid", ogr.OFTInteger64), ("local", ogr.OFTString), ("server", ogr.OFTString),
           ("local_geom", ogr.OFTString), ("server_geom", ogr.OFTString), ("edit_date", ogr.OFTInteger64),
           ("fid_row", ogr.OFTInteger64), ("gid", ogr.OFTString), ("stale", ogr.OFTInteger)),
    JOURNAL: (("layer", ogr.OFTString), ("kind", ogr.OFTString), ("batch", ogr.OFTString),
              ("fid_row", ogr.OFTInteger64), ("oid", ogr.OFTInteger64), ("gid", ogr.OFTString),
              ("data", ogr.OFTString)),
}


def _table(ds, name):
    """One of our own tables, made (and brought up to date) when missing."""
    lyr = ds.GetLayerByName(name)
    if lyr is None:
        lyr = ds.CreateLayer(name, geom_type=ogr.wkbNone)
    defn = lyr.GetLayerDefn()
    for column, kind in _TABLES[name]:
        if defn.GetFieldIndex(column) < 0:
            _ok(lyr.CreateField(ogr.FieldDefn(column, kind)))
    if name == BASE:         # asked for once per feature: without it a big layer takes hours
        ds.ExecuteSQL(f'CREATE INDEX IF NOT EXISTS "{BASE}_oid" ON "{BASE}" (layer, oid)')
    return lyr


def _mine(ds, name, table, oid=None):
    """[feature] of our table ``name`` that belongs to the layer ``table`` (only those of one object id)."""
    lyr = ds.GetLayerByName(name)
    if lyr is None:
        return []
    only = "" if oid is None else f" AND oid = {int(oid)}"
    lyr.SetAttributeFilter("layer = '{}'".format(table.replace("'", "''")) + only)
    lyr.ResetReading()
    out = list(lyr)
    lyr.SetAttributeFilter(None)
    return out


def _delete_rows(ds, name, table, match=lambda f: True, oid=None):
    lyr = ds.GetLayerByName(name)
    for fid in [f.GetFID() for f in _mine(ds, name, table, oid) if match(f)]:
        _ok(lyr.DeleteFeature(fid))


def _add_row(ds, name, values):
    lyr = _table(ds, name)
    f = ogr.Feature(lyr.GetLayerDefn())
    for k, v in values.items():
        if v is not None:
            f.SetField(k, v)
    _ok(lyr.CreateFeature(f))


def _get(f, name, default=None):
    i = f.GetFieldIndex(name)
    return f.GetField(i) if i >= 0 and f.IsFieldSetAndNotNull(i) else default


def offline_layers(path):
    """Layers of a GeoPackage that were taken offline -> {table name: metadata dict}."""
    try:
        ds = _open(path, update=False)
    except OfflineError:
        return {}
    meta = ds.GetLayerByName(META)
    out = {}
    if meta is not None:
        for f in meta:
            out[f["layer"]] = _meta_dict(f)
    return out


def _meta_dict(f):
    return {"layer": f["layer"], "url": f["url"], "connection": f["connection"], "oid_field": f["oid_field"],
            "fields": json.loads(f["fields"] or "[]"), "edit_fields": json.loads(f["edit_fields"] or "{}"),
            "geometry_type": f["geometry_type"], "wkid": _get(f, "wkid"), "downloaded": _get(f, "downloaded"),
            "where": f["where"] or "1=1", "version": _get(f, "version", 0), "gid_field": _get(f, "gid_field", ""),
            "has_z": bool(_get(f, "has_z", 0)), "has_m": bool(_get(f, "has_m", 0))}


def _meta_of(path, table):
    meta = offline_layers(path).get(table)
    if meta is None:
        raise OfflineError("{table} was not taken offline from a service", table=table)
    return meta


def _current_meta(path, table):
    meta = _meta_of(path, table)
    if meta["version"] < FORMAT:
        raise OldCopy()
    return meta


def _server_wkid(info):
    sr = (info.get("extent") or {}).get("spatialReference") or info.get("sourceSpatialReference") or {}
    return sr.get("latestWkid") or sr.get("wkid")


def _srs(wkid):
    s = osr.SpatialReference()
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if wkid:
        code = {102100: 3857, 102113: 3857}.get(int(wkid), int(wkid))
        if s.ImportFromEPSG(code) != 0:
            return None
        return s
    return None


def _tolerance(meta):
    """How far a server may move a vertex it stores (its coordinate grid): about a millimetre."""
    s = _srs(meta.get("wkid"))
    return 1e-8 if s is not None and s.IsGeographic() else 1e-3


def _zm(meta):
    return dict({"returnZ": "true"} if meta["has_z"] else {}, **({"returnM": "true"} if meta["has_m"] else {}))


def _free_name(wanted, taken):
    name, i = wanted, 1
    while name.lower() in taken:
        i += 1
        name = f"{wanted}_{i}"
    return name


def take_offline(client, layer_url, path, table=None, where="1=1", progress=None):
    """Copy a feature service layer into the GeoPackage at path (created if needed) -> table name.
    The layer's own coordinate system is kept so the edits go back unchanged. ``progress(n)`` may raise to stop:
    nothing is written then."""
    layer_url = layer_url.rstrip("/")
    info = client.info(layer_url)
    caps = capabilities(info)
    if "query" not in caps and caps:
        raise OfflineError("This layer cannot be queried, so it cannot be taken offline.")
    oid = oid_field(info)
    if not oid or not any(f.get("name") == oid and f.get("type") in _TYPES for f in info.get("fields") or []):
        raise OfflineError("This layer has no object id field.")
    wkid = _server_wkid(info)
    table = table or _safe(info.get("name") or "layer")
    exists = os.path.exists(path)
    if exists:
        _refuse_if_unsafe_to_replace(path, table)   # before the download: nothing is lost, nothing is wasted
    has_z, has_m = bool(info.get("hasZ")), bool(info.get("hasM"))
    meta = {"layer": table, "url": layer_url, "connection": client.conn.name, "oid_field": oid, "wkid": wkid,
            "geometry_type": info.get("geometryType") or "", "where": where, "has_z": has_z, "has_m": has_m,
            "gid_field": info.get("globalIdField") or ""}
    feats = client.query_all(layer_url, where=where, out_sr=wkid, info=info, progress=progress, extra=_zm(meta))
    if progress:
        progress(len(feats))     # the last chance to cancel before the file is touched
    if any((f.get("attributes") or {}).get(oid) is None for f in feats):
        raise OfflineError("The server did not send the object id ({column}) of every feature, so the layer was not "
                           "taken offline.", column=oid)
    try:
        _write_copy(path, exists, table, info, meta, feats)
    except BaseException:
        if not exists:
            with contextlib.suppress(OSError):
                os.remove(path)
        raise
    return table


def _write_copy(path, exists, table, info, meta, feats):
    oid = meta["oid_field"]
    gtype = _GEOM.get(info.get("geometryType"), ogr.wkbNone)
    if gtype != ogr.wkbNone:
        gtype = ogr.GT_SetZ(gtype) if meta["has_z"] else gtype
        gtype = ogr.GT_SetM(gtype) if meta["has_m"] else gtype
    ds = _open(path) if exists else ogr.GetDriverByName("GPKG").CreateDataSource(path)
    replacing = ds.GetLayerByName(table) is not None
    build = _free_name(table + "__new", set()) if replacing else table
    if replacing and ds.GetLayerByName(build) is not None:
        ds.DeleteLayer(build)
    server_fields = [f for f in info.get("fields") or [] if _TYPES.get(f.get("type")) is not None]
    taken = {f["name"].lower() for f in server_fields}
    lyr = ds.CreateLayer(build, srs=_srs(meta["wkid"]), geom_type=gtype, options=[
        "FID=" + _free_name("biruni_fid", taken), "GEOMETRY_NAME=" + _free_name("geom", taken)])
    fields = []
    for fd in server_fields:
        name = fd["name"]
        t = _TYPES[fd["type"]]
        d = ogr.FieldDefn(name, t)
        if t == ogr.OFTString and fd["type"] == "esriFieldTypeString" and fd.get("length") and fd["length"] < 100000:
            d.SetWidth(int(fd["length"]))
        if fd.get("alias") and fd["alias"] != name:
            d.SetAlternativeName(fd["alias"])
        gdal.PushErrorHandler("CPLQuietErrorHandler")
        try:
            err = lyr.CreateField(d)
        except RuntimeError:
            err = 1
        finally:
            gdal.PopErrorHandler()
        defn = lyr.GetLayerDefn()
        i = defn.GetFieldIndex(name)
        if err or i < 0 or defn.GetFieldDefn(i).GetName() != name:
            lyr = None
            ds.DeleteLayer(build)
            raise OfflineError("The column {column} of the service cannot be made in a GeoPackage, so the layer was "
                               "not taken offline.", column=name)
        editable = fd.get("editable", True) is not False and fd.get("type") not in (
            "esriFieldTypeOID", "esriFieldTypeGlobalID") and name != oid and name.lower() not in _SERVER_FIELDS
        fields.append({"name": name, "type": fd["type"], "ogr": t, "editable": editable})
    defn = lyr.GetLayerDefn()
    rows = []
    _ok(lyr.StartTransaction())
    for feat in feats:
        f = ogr.Feature(defn)
        attrs = feat.get("attributes") or {}
        for fd in fields:
            _write_value(f, fd["name"], fd["ogr"], attrs.get(fd["name"]))
        if gtype != ogr.wkbNone:
            g = esri_to_ogr(feat.get("geometry"), meta["has_z"], meta["has_m"])
            if g is not None:
                f.SetGeometry(g)
        _ok(lyr.CreateFeature(f))
        rows.append((f.GetFID(), feat))
    _ok(lyr.CommitTransaction())
    lyr = None

    ef = dict(info.get("editFieldsInfo") or {})
    if meta["gid_field"]:
        ef["globalIdField"] = meta["gid_field"]
    meta.update(fields=[{k: v for k, v in x.items() if k != "ogr"} for x in fields], edit_fields=ef)
    for name in _TABLES:
        _table(ds, name)
    # the facts row is what makes this an offline copy: taken out first, written last
    for name in (META, BASE, JOURNAL):
        _delete_rows(ds, name, table)
    if replacing:
        ds.DeleteLayer(table)
        ds.ExecuteSQL(f'ALTER TABLE "{build}" RENAME TO "{table}"')
    f = defn = None
    _close_dataset(ds)
    with _writing(path) as ds:
        # read back from the GeoPackage so later comparisons see the same values and geometries
        lyr = ds.GetLayerByName(table)
        for fid, feat in rows:
            _record(ds, table, meta, lyr, fid, feat)
        _add_row(ds, META, {
            "layer": table, "url": meta["url"], "connection": meta["connection"], "oid_field": oid,
            "fields": json.dumps(meta["fields"]), "edit_fields": json.dumps(ef),
            "geometry_type": meta["geometry_type"], "where": meta["where"],
            "wkid": int(meta["wkid"]) if meta["wkid"] else None, "downloaded": _now_ms(), "version": FORMAT,
            "gid_field": meta["gid_field"], "has_z": int(meta["has_z"]), "has_m": int(meta["has_m"])})


def _refuse_if_unsafe_to_replace(path, table):
    """Taking a layer offline again rebuilds its table. That must never throw away work: refuse when the table has
    edits that were not sent to the service yet, or when it is not an offline copy at all (someone else's data)."""
    ds = _open(path, update=False)
    present = ds.GetLayerByName(table) is not None
    ds = None
    if not present:
        return
    meta = offline_layers(path).get(table)
    if meta is None:
        raise OfflineError("This file already has a table with this name that is not an offline copy. "
                           "Choose another file or another name.")
    old = meta["version"] < FORMAT
    try:
        unsent = pending(path, table, legacy=old).count
    except OfflineError:
        unsent = 1          # it cannot be told: treated as work
    if unsent:
        raise OfflineError("This file holds an offline copy of this layer with edits that were not sent yet. "
                           "Choose another file." if old else
                           "This file holds an offline copy of this layer with edits that were not sent yet. "
                           "Sync it first, or choose another file.")


def keep_as_layer(path, table, new_path):
    """The features of the layer ``table`` as they are now, in a new GeoPackage that is an ordinary layer."""
    refuse_same([new_path], [path])
    with safe_output(new_path) as out:
        ds = gdal.VectorTranslate(out.tmp, path, format="GPKG", layers=[table])
        if ds is None:
            raise OfflineError(_WRITE_FAILED)
        ds = None
    return out.path


def _safe(name):
    s = "".join(c if c.isalnum() or c == "_" else "_" for c in name).strip("_") or "layer"
    return s if not s[0].isdigit() else "l_" + s


def _now_ms():
    import time
    return int(time.time() * 1000)


def _local_rows(ds, table, meta):
    """{fid: (server oid or None, {field: value}, esri geometry)} of the GeoPackage layer."""
    lyr = ds.GetLayerByName(table)
    if lyr is None:
        raise OfflineError("the layer {table} is not in this GeoPackage", table=table)
    defn = lyr.GetLayerDefn()
    idx = {defn.GetFieldDefn(i).GetName(): (i, defn.GetFieldDefn(i).GetType()) for i in range(defn.GetFieldCount())}
    oid = meta["oid_field"]
    # without the id every row would look new; without an editable column the server's values would be emptied
    for name in [oid] + [fd["name"] for fd in meta["fields"] if fd["editable"]]:
        if name not in idx:
            raise OfflineError("The column {column} was removed or renamed in this copy. Nothing was sent.",
                               column=name)
    out = {}
    lyr.ResetReading()
    for f in lyr:
        out[f.GetFID()] = _row(f, idx, oid)
    return out, idx


def _row(f, idx, oid):
    vals = {n: _read_value(f, i, t) for n, (i, t) in idx.items()}
    return vals.get(oid), vals, ogr_to_esri(f.GetGeometryRef())


def _editable_values(meta, vals):
    return {fd["name"]: _norm(vals.get(fd["name"])) for fd in meta["fields"] if fd["editable"]}


def _entry(ds, table, oid, fid, local, server, local_geom, server_geom, edit_date=None, gid=None, stale=False):
    """The snapshot of one feature: the row it lives in, what that row held and what the server held."""
    _delete_rows(ds, BASE, table, oid=oid)
    _add_row(ds, BASE, {"layer": table, "oid": int(oid), "fid_row": fid, "local": json.dumps(local),
                        "server": json.dumps(server), "local_geom": local_geom, "server_geom": server_geom,
                        "edit_date": None if edit_date is None else int(edit_date), "gid": gid,
                        "stale": int(stale)})


def _record(ds, table, meta, lyr, fid, sf):
    """The snapshot of the row ``fid`` that now holds the server's feature ``sf``."""
    _o, vals, geom = _row(lyr.GetFeature(fid), _columns(lyr), meta["oid_field"])
    sattrs = sf.get("attributes") or {}
    edit_date = (meta["edit_fields"] or {}).get("editDateField")
    _entry(ds, table, sattrs[meta["oid_field"]], fid, _editable_values(meta, vals), _editable_values(meta, sattrs),
           geom_hash(geom), geom_hash(sf.get("geometry")), sattrs.get(edit_date) if edit_date else None,
           sattrs.get(meta["gid_field"]) if meta["gid_field"] else None)


def _columns(lyr):
    defn = lyr.GetLayerDefn()
    return {defn.GetFieldDefn(i).GetName(): (i, defn.GetFieldDefn(i).GetType()) for i in range(defn.GetFieldCount())}


def _base(ds, table):
    if ds.GetLayerByName(BASE) is None:
        raise OfflineError("The record of what was downloaded is missing from this GeoPackage, so nothing can be "
                           "sent. Download the layer again into a new file.")
    out = {}
    for f in _mine(ds, BASE, table):
        out[f["oid"]] = {"local": json.loads(f["local"] or "{}"), "server": json.loads(f["server"] or "{}"),
                         "local_geom": f["local_geom"] or "", "server_geom": f["server_geom"] or "",
                         "edit_date": _get(f, "edit_date"), "fid": _get(f, "fid_row"), "gid": _get(f, "gid"),
                         "stale": bool(_get(f, "stale", 0))}
    return out


@dataclass
class Pending:
    adds: list = field(default_factory=list)       # local fids
    updates: list = field(default_factory=list)    # (local fid, server oid)
    deletes: list = field(default_factory=list)    # server oids
    held: list = field(default_factory=list)       # local fids the user chose not to send
    copies: dict = field(default_factory=dict)     # fid of an add -> server oid of the feature it was made from

    @property
    def count(self):
        return len(self.adds) + len(self.updates) + len(self.deletes) + len(self.held)


def pending(path, table, legacy=False):
    """What was added, changed and deleted in the GeoPackage since it was taken offline (or last synced).
    ``legacy``: only to count the work in a copy of an older format, which is never sent."""
    meta = _meta_of(path, table) if legacy else _current_meta(path, table)
    ds = _open(path, update=False)
    rows, _idx = _local_rows(ds, table, meta)
    base = _base(ds, table)
    held = {_get(f, "fid_row") for f in _mine(ds, JOURNAL, table) if f["kind"] == "held"}
    p = Pending(held=sorted(held & set(rows)))
    gid_field = meta["gid_field"]
    rewritten = [fid for o, b in base.items() for fid in [b["fid"]] if fid in rows and rows[fid][0] != o]
    if rewritten:
        raise OfflineError("The object id ({column}) of {count} features was changed in this copy. Nothing was sent. "
                           "Put the old values back, or keep your edits as an ordinary layer and download the layer "
                           "again.", column=meta["oid_field"], count=len(rewritten))
    claims = {}                                    # oid -> the rows that carry it
    for fid, (oid, _vals, _geom) in sorted(rows.items()):
        if fid in held:
            continue
        if oid is None or oid not in base:
            p.adds.append(fid)
        else:
            claims.setdefault(oid, []).append(fid)
    for oid, fids in claims.items():
        b = base[oid]
        own = b["fid"] if b["fid"] in fids else None
        if own is None:                            # the row it came with is gone (cut and paste, merge)
            own = next((f for f in fids if not (gid_field and b["gid"]) or rows[f][1].get(gid_field) == b["gid"]),
                       None)
        for fid in fids:
            if fid != own:
                p.adds.append(fid)
                p.copies[fid] = oid
        if own is None:
            continue
        _o, vals, geom = rows[own]
        if _editable_values(meta, vals) != {k: _norm(v) for k, v in b["local"].items()} or \
                geom_hash(geom) != b["local_geom"]:
            p.updates.append((own, oid))
    claimed = {o for o, fids in claims.items() if any(f not in p.copies for f in fids)}
    p.adds.sort()
    p.updates.sort()
    p.deletes = sorted(set(base) - claimed)
    return p


# ---- talking to the server ------------------------------------------------------------------------------------------
def _fetch(client, meta, info, oids):
    """{oid: feature} for these object ids (a feature that is missing from the answer is really gone)."""
    url, oid = meta["url"], meta["oid_field"]
    step = min(CHUNK, int(info.get("maxRecordCount") or CHUNK) or CHUNK)
    out = {}
    for k in range(0, len(oids), step):
        ids = ",".join(str(o) for o in oids[k:k + step])
        d = client.query(url, objectIds=ids, outFields="*", returnGeometry="true", outSR=meta["wkid"] or "",
                         **_zm(meta))
        for f in d.get("features") or []:
            out[(f.get("attributes") or {}).get(oid)] = f
        missing = [o for o in oids[k:k + step] if o not in out]
        if missing:
            there = client.query(url, objectIds=",".join(str(o) for o in missing), returnIdsOnly="true")
            if there.get("objectIds"):
                raise OfflineError("The server did not send every feature that was asked for. Nothing was sent.")
    return out


def _all_ids(client, url):
    return set(client.query(url, where="1=1", returnIdsOnly="true").get("objectIds") or [])


# ---- what the server answered ----------------------------------------------------------------------------------------
def _ack_add(ds, table, meta, item, new_oid, gid):
    """The server has this feature: the row gets its id at once, so it is never an add again."""
    lyr = ds.GetLayerByName(table)
    row = lyr.GetFeature(item["fid"])
    if row is not None:
        row.SetField(meta["oid_field"], new_oid)
        if meta["gid_field"] and row.GetFieldIndex(meta["gid_field"]) >= 0:   # a copy never keeps the old one
            if gid:
                row.SetField(meta["gid_field"], gid)
            else:
                row.SetFieldNull(meta["gid_field"])
        _ok(lyr.SetFeature(row))
    if item.get("replaces") is not None:
        _delete_rows(ds, BASE, table, oid=item["replaces"])
    sent = item["feature"]
    _entry(ds, table, new_oid, item["fid"], item["local"], _editable_values(meta, sent["attributes"]),
           item["local_geom"], geom_hash(sent.get("geometry")), gid=gid, stale=True)


def _ack_update(ds, table, meta, item, base):
    o = item["oid"]
    b = base[o]
    sent = item["feature"]
    server = dict(b["server"])
    server.update({k: v for k, v in sent["attributes"].items() if k in server})
    shape = sent.get("geometry")
    _entry(ds, table, o, item["fid"], item["local"], server,
           b["local_geom"] if item.get("shape_kept") else item["local_geom"],
           geom_hash(shape) if shape is not None else b["server_geom"], gid=b["gid"], stale=True)


def _journal_data(item):
    return json.dumps({k: item.get(k) for k in ("feature", "local", "local_geom", "replaces", "shape_kept")})


def _forget(ds, table, fids, kinds=("add", "update")):
    _delete_rows(ds, JOURNAL, table, lambda f: f["kind"] in kinds and _get(f, "fid_row") in fids)


def _send(client, path, table, meta, kind, chunk, batch, base, rep, use_gids):
    """One applyEdits request: written down first, its results recorded as soon as they arrive. -> failed items."""
    url, oid = meta["url"], meta["oid_field"]
    if kind != "delete":
        with _writing(path) as ds:
            _forget(ds, table, {i["fid"] for i in chunk})
            for i in chunk:
                _add_row(ds, JOURNAL, {"layer": table, "kind": kind, "batch": batch, "fid_row": i["fid"],
                                       "oid": i.get("oid"), "gid": i.get("gid"), "data": _journal_data(i)})
    try:
        if kind == "add":
            res = client.apply_edits(url, adds=[i["feature"] for i in chunk], use_global_ids=use_gids)
        elif kind == "update":
            res = client.apply_edits(url, updates=[i["feature"] for i in chunk])
        else:
            res = client.apply_edits(url, deletes=[i["oid"] for i in chunk])
    except RestError as e:
        if e.code in REFUSED_CODES and kind != "delete":
            with _writing(path) as ds:
                _forget(ds, table, {i["fid"] for i in chunk})
        raise
    results = res.get(kind + "Results") or []
    failed = []
    with _writing(path) as ds:
        for n, item in enumerate(chunk):
            r = results[n] if n < len(results) else None
            what = f"{kind} {item['oid'] if item.get('oid') is not None else item['fid']}"
            if r is None:                 # no word about it: it stays in the journal and is checked next time
                rep.errors.append((what, "the server did not answer for this feature"))
                failed.append(item)
            elif not r.get("success"):
                rep.errors.append((what, (r.get("error") or {}).get("description") or "failed"))
                failed.append(item)
                if kind != "delete" and not item.get("gid"):   # a GlobalID is kept: the same one is tried again
                    _forget(ds, table, {item["fid"]})
            elif kind == "add":
                rep.added += 1
                _ack_add(ds, table, meta, item, r.get("objectId"), item.get("gid") or r.get("globalId"))
                _forget(ds, table, {item["fid"]})
            elif kind == "update":
                rep.changed += 1
                _ack_update(ds, table, meta, item, base)
                _forget(ds, table, {item["fid"]})
            else:
                rep.deleted += 1
                _delete_rows(ds, BASE, table, oid=item["oid"])
    return failed


def _reconcile(client, path, table, meta, info, unsure, rep):
    """Settles every send that got no answer before anything else is sent -> object ids found to be ours."""
    ds = _open(path, update=False)
    entries, batches = [], {}
    for f in _mine(ds, JOURNAL, table):
        if f["kind"] == "batch":
            batches[f["batch"]] = set(json.loads(f["data"] or "[]"))
        elif f["kind"] in ("add", "update"):
            item = json.loads(f["data"])
            item.update(kind=f["kind"], fid=_get(f, "fid_row"), oid=_get(f, "oid"), gid=_get(f, "gid"),
                        batch=f["batch"])
            entries.append(item)
    ds = None
    ours = set()
    if not entries:
        return ours
    ds = _open(path, update=False)
    base = _base(ds, table)
    rows, _idx = _local_rows(ds, table, meta)
    ds = None
    url, oid, tol = meta["url"], meta["oid_field"], _tolerance(meta)
    adds = [e for e in entries if e["kind"] == "add"]

    def arrived(item, new_oid, gid):
        with _writing(path) as ds:
            _ack_add(ds, table, meta, item, new_oid, gid)
            _forget(ds, table, {item["fid"]})
        rep.recovered += 1
        ours.add(new_oid)

    # by GlobalID: certain either way; one that did not arrive stays written down and is sent with the same id
    known = [e for e in adds if e["gid"]]
    step = min(100, int(info.get("maxRecordCount") or 100) or 100)
    for k in range(0, len(known), step):
        part = known[k:k + step]
        ids = ",".join("'{}'".format(e["gid"].replace("'", "''")) for e in part)
        d = client.query(url, where=f"{meta['gid_field']} IN ({ids})", outFields="*")
        there = {str((f.get("attributes") or {}).get(meta["gid_field"])).upper(): f for f in d.get("features") or []}
        for e in part:
            f = there.get(e["gid"].upper())
            if f is not None:
                arrived(e, f["attributes"][oid], e["gid"])
            elif e["fid"] not in rows:
                with _writing(path) as ds:
                    _forget(ds, table, {e["fid"]})

    # without one: look for exactly what was sent among the features that were not there before the send
    unknown = [e for e in adds if not e["gid"]]
    if unknown:
        now = _all_ids(client, url)
        new = {e["batch"]: now - batches.get(e["batch"], set()) - set(base) - ours for e in unknown}
        found = _fetch(client, meta, info, sorted(set().union(*new.values())))
        taken, lost = set(), []
        for e in unknown:
            match = next((o for o in sorted(new[e["batch"]] - taken)
                          if o in found and _same_as_sent(meta, e["feature"], found[o], tol)), None)
            if match is None:
                lost.append(e)
                continue
            taken.add(match)
            if e["fid"] in rows:
                arrived(e, match, None)
            else:            # deleted here since: nothing is deleted on the server on the strength of a likeness
                with _writing(path) as ds:
                    _forget(ds, table, {e["fid"]})
        lost = [e for e in lost if e["fid"] in rows]
        others = set().union(*new.values()) - taken
        if lost and others:
            if unsure not in (SEND, HOLD):
                raise Undecided(len(lost), len(others))
        with _writing(path) as ds:
            _forget(ds, table, {e["fid"] for e in unknown})
            if lost and others and unsure == HOLD:
                for e in lost:
                    _add_row(ds, JOURNAL, {"layer": table, "kind": "held", "fid_row": e["fid"]})

    # an update is safe to send again; it only must not look like somebody else's change
    updates = [e for e in entries if e["kind"] == "update" and e["oid"] in base]
    if updates:
        current = _fetch(client, meta, info, sorted({e["oid"] for e in updates}))
        with _writing(path) as ds:
            for e in updates:
                f = current.get(e["oid"])
                if f is not None and e["fid"] in rows and _same_as_sent(meta, e["feature"], f, tol, partial=True):
                    _ack_update(ds, table, meta, e, base)
                    rep.recovered += 1
                    ours.add(e["oid"])
            _forget(ds, table, {e["fid"] for e in updates}, kinds=("update",))
    return ours


# ---- sync -----------------------------------------------------------------------------------------------------------
@contextlib.contextmanager
def _one_at_a_time(path, table):
    key = (os.path.normcase(os.path.realpath(path)), table)
    with _busy_lock:
        if key in _busy:
            raise OfflineError("This copy is being synced already.")
        _busy.add(key)
    try:
        yield
    finally:
        with _busy_lock:
            _busy.discard(key)


def sync(client, path, table, policy=SKIP, pull=True, progress=None, unsure=None):
    """Send the GeoPackage's edits to the service and bring the server's changes in -> SyncReport.

    ``progress(done, total)`` is called between requests and may raise to stop: what was sent is recorded, the rest
    stays pending. ``unsure`` answers Undecided: SEND the features again or HOLD them in the copy."""
    meta = _current_meta(path, table)
    with _one_at_a_time(path, table):
        try:
            return _sync(client, path, table, meta, policy, pull, progress, unsure)
        except RuntimeError as e:          # GDAL exceptions switched on elsewhere in the application
            if type(e) is not RuntimeError:
                raise
            raise OfflineError(_WRITE_FAILED) from e


def _sync(client, path, table, meta, policy, pull, progress, unsure):
    url, oid, gid_field = meta["url"], meta["oid_field"], meta["gid_field"]
    info = client.info(url)
    if oid_field(info) != oid:
        raise OfflineError("The object id field of this service changed since the download, so nothing was sent. "
                           "Keep your edits as an ordinary layer and download the layer again.")
    rights = edit_rights(info)
    rep = SyncReport()
    ours = _reconcile(client, path, table, meta, info, unsure, rep)
    p = pending(path, table)
    ds = _open(path, update=False)
    rows, _idx = _local_rows(ds, table, meta)
    base = _base(ds, table)
    gids = {_get(f, "fid_row"): _get(f, "gid") for f in _mine(ds, JOURNAL, table) if f["kind"] == "add"}
    ds = None
    edit_date = (meta["edit_fields"] or {}).get("editDateField")
    use_gids = bool(gid_field and info.get("supportsApplyEditsWithGlobalIds"))

    # what the server holds now for every feature changed or deleted here
    check = sorted({o for _f, o in p.updates} | set(p.deletes))
    current = _fetch(client, meta, info, check) if check else {}

    def replaced(o):
        s, b = current.get(o), base[o]
        return s is not None and gid_field and b["gid"] and (s.get("attributes") or {}).get(gid_field) != b["gid"]

    def conflict(o):
        b = base[o]
        s = current.get(o)
        if s is None:
            return "deleted on the server"
        if replaced(o):
            return "another feature on the server now has this number"
        sattrs = s.get("attributes") or {}
        if edit_date and b["edit_date"] is not None and sattrs.get(edit_date) is not None:
            if int(sattrs[edit_date]) != int(b["edit_date"]):
                who = sattrs.get((meta["edit_fields"] or {}).get("editorField") or "", "")
                return "changed on the server" + (f" by {who}" if who else "")
            return None
        now = _editable_values(meta, sattrs)
        types = {fd["name"]: fd["type"] for fd in meta["fields"]}
        same = all(_close(v, now.get(k), types.get(k)) if b["stale"] else _norm(v) == now.get(k)
                   for k, v in b["server"].items())
        if not same or geom_hash(s.get("geometry")) != b["server_geom"]:
            return "changed on the server"
        return None

    def add_item(fid, replaces=None):
        _o, vals, geom = rows[fid]
        attrs = _push_attrs(meta, vals)
        gid = None
        if use_gids:
            gid = gids.get(fid) or "{%s}" % str(uuid.uuid4()).upper()
            attrs[gid_field] = gid
        return {"fid": fid, "gid": gid, "replaces": replaces, "feature": {"attributes": attrs, "geometry": geom},
                "local": _editable_values(meta, vals), "local_geom": geom_hash(geom)}

    adds, updates, deletes, theirs, resurrect = [], [], [], [], []
    moved = {o for fid, o in p.updates if geom_hash(rows[fid][2]) != base[o]["local_geom"]}
    split = {o for o in p.copies.values() if o in moved}     # their new parts and the original go together or not
    blocked = set()
    for fid, o in p.updates:
        why = conflict(o)
        if why and (policy != MINE or replaced(o)):
            blocked.add(o)
            if policy == THEIRS:
                theirs.append(o)
            else:
                rep.conflicts.append((fid, o, why))
            continue
        _o, vals, geom = rows[fid]
        if why == "deleted on the server":        # "mine": the feature comes back as a new one
            if rights["add"]:
                resurrect.append(add_item(fid, replaces=o))
            else:
                rep.refused.append(("add", fid))
            continue
        b = base[o]
        attrs = {k: v for k, v in _push_attrs(meta, vals).items() if _norm(v) != _norm(b["local"].get(k))}
        reshaped = o in moved
        if not rights["update"] or (o in split and not (rights["add"] and rights["geometry"])):
            rep.refused.append(("update", fid))
            blocked.add(o)
            continue
        if reshaped and not rights["geometry"]:
            rep.refused.append(("geometry", fid))
            if not attrs:
                continue
        attrs[oid] = o
        item = {"fid": fid, "oid": o, "feature": {"attributes": attrs}, "local": _editable_values(meta, vals),
                "local_geom": geom_hash(geom), "shape_kept": reshaped and not rights["geometry"]}
        if reshaped and rights["geometry"]:
            item["feature"]["geometry"] = geom
        updates.append(item)

    kept = []                                      # parts whose original takes the server's version
    for fid in p.adds:
        o = p.copies.get(fid)
        if o in split and o in blocked:
            (kept if o in theirs else rep.held).append(("add", fid))
        elif not rights["add"]:
            rep.refused.append(("add", fid))
        else:
            adds.append(add_item(fid))
    adds += resurrect
    for o in p.deletes:
        if o not in current:                      # already gone on the server
            deletes.append({"oid": o, "gone": True})
            continue
        why = conflict(o)
        if why and (policy != MINE or replaced(o)):
            if policy == THEIRS:
                theirs.append(o)
            else:
                rep.conflicts.append((None, o, why + " (deleted here)"))
            continue
        if not rights["delete"]:
            rep.refused.append(("delete", o))
            continue
        deletes.append({"oid": o})
    if kept:
        with _writing(path) as ds:
            for _what, fid in kept:
                _add_row(ds, JOURNAL, {"layer": table, "kind": "held", "fid_row": fid})
        rep.held += kept

    real = [d for d in deletes if not d.get("gone")]
    if (adds or updates or real) and not any(rights.values()):
        raise OfflineError("The service does not allow editing: the changes stay in the GeoPackage.")
    total, done = len(adds) + len(updates) + len(real), 0
    batch = uuid.uuid4().hex
    if adds and not use_gids:      # what exists now, to tell later which features a lost answer may have added
        before = sorted(_all_ids(client, url))
        with _writing(path) as ds:
            _add_row(ds, JOURNAL, {"layer": table, "kind": "batch", "batch": batch, "data": json.dumps(before)})

    def send(kind, items):
        nonlocal done
        failed = []
        for k in range(0, len(items), CHUNK):
            if progress:
                progress(done, total)
            chunk = items[k:k + CHUNK]
            failed += _send(client, path, table, meta, kind, chunk, batch, base, rep, use_gids)
            done += len(chunk)
        return failed

    failed = send("add", adds)
    broken = {p.copies.get(i["fid"]) for i in failed} & split      # a new part did not go: keep the original whole
    rep.held += [("update", i["fid"]) for i in updates if i["oid"] in broken and "geometry" in i["feature"]]
    updates = [i for i in updates if not (i["oid"] in broken and "geometry" in i["feature"])]
    failed += send("update", updates)
    # a feature merged into another is deleted only when the other one got its new shape
    unsent = [i["feature"].get("geometry") for i in failed]
    unsent += [rows[fid][2] for what, fid in rep.held + rep.refused if what in ("add", "update", "geometry")]
    unsent += [rows[fid][2] for fid, _o, _why in rep.conflicts if fid is not None]
    unsent = [g for g in (esri_to_ogr(s, meta["has_z"], meta["has_m"]) for s in unsent) if g is not None]
    safe = []
    for d in real:
        shape = esri_to_ogr(current[d["oid"]].get("geometry"), meta["has_z"], meta["has_m"])
        if shape is not None and any(shape.Intersects(g) for g in unsent):
            rep.held.append(("delete", d["oid"]))
            total -= 1
        else:
            safe.append(d)
    send("delete", safe)
    if progress:
        progress(done, total)
    gone_already = {d["oid"] for d in deletes if d.get("gone")}
    rep.deleted += len(gone_already)
    with _writing(path) as ds:
        _delete_rows(ds, BASE, table, lambda f: f["oid"] in gone_already)
        if not any(f["kind"] == "add" for f in _mine(ds, JOURNAL, table)):
            _delete_rows(ds, JOURNAL, table, lambda f: f["kind"] == "batch")

    sent_now = ({d["oid"] for d in safe} | ours) - set(theirs)
    ds = _open(path, update=False)
    base = _base(ds, table)
    ds = None
    stale = {o for o, b in base.items() if b["stale"]}
    sent_now |= stale
    _pull(client, path, table, meta, info, rep, base, theirs, sent_now, pull)
    return rep


def _pull(client, path, table, meta, info, rep, base, theirs, sent_now, everything_too):
    """Bring the server's versions in: the features just sent (ids, editor tracking), "theirs" and, with
    ``everything_too``, every feature changed on the server and not edited here."""
    url, oid = meta["url"], meta["oid_field"]
    p = pending(path, table)
    locally = ({o for _f, o in p.updates} | set(p.deletes)) - set(theirs)
    conflicted = {c[1] for c in rep.conflicts}
    refresh, gone = set(theirs), []
    if everything_too:
        server = {f["attributes"][oid]: f for f in client.query_all(
            url, where=meta["where"], info=info, out_sr=meta["wkid"], extra=_zm(meta))}
        for o, f in server.items():
            if o in locally or o in conflicted:
                continue
            b = base.get(o)
            if b is None or b["stale"] or geom_hash(f.get("geometry")) != b["server_geom"] or \
                    _editable_values(meta, f.get("attributes") or {}) != {k: _norm(v) for k, v in b["server"].items()}:
                refresh.add(o)
        # a feature just sent may lie outside the download's own filter: it stays
        gone = [o for o in base if o not in server and o not in locally and o not in conflicted
                and not (o in sent_now and meta["where"] != "1=1")]
    else:
        refresh |= sent_now - locally
        server = _fetch(client, meta, info, sorted(refresh)) if refresh else {}
        gone = [o for o in theirs if o not in server]
    refresh &= set(server)
    rep.pulled = len(refresh - sent_now) + len(set(gone) - sent_now)
    with _writing(path) as ds:
        lyr = ds.GetLayerByName(table)
        columns = _columns(lyr)

        def row_of(o):
            """The row the snapshot says this feature lives in (never another row that only carries its number)."""
            b = base.get(o)
            f = lyr.GetFeature(b["fid"]) if b and b["fid"] is not None else None
            if f is None or not f.IsFieldSetAndNotNull(oid) or f.GetFieldAsInteger64(oid) != o:
                return None
            return f

        for o in sorted(refresh):
            sf = server[o]
            f = row_of(o)
            new = f is None
            if new:
                f = ogr.Feature(lyr.GetLayerDefn())
            attrs = sf.get("attributes") or {}
            for fd in meta["fields"]:
                if fd["name"] in attrs and fd["name"] in columns:
                    _write_value(f, fd["name"], _TYPES.get(fd["type"]), attrs[fd["name"]])
            g = esri_to_ogr(sf.get("geometry"), meta["has_z"], meta["has_m"])
            if g is not None and lyr.GetGeomType() != ogr.wkbNone:
                f.SetGeometry(g)
            _ok(lyr.CreateFeature(f) if new else lyr.SetFeature(f))
            _record(ds, table, meta, lyr, f.GetFID(), sf)
        for o in gone:
            f = row_of(o)
            if f is not None:
                _ok(lyr.DeleteFeature(f.GetFID()))
        gone = set(gone)
        _delete_rows(ds, BASE, table, lambda f: f["oid"] in gone)


def _push_attrs(meta, vals):
    return {fd["name"]: vals.get(fd["name"]) for fd in meta["fields"] if fd["editable"]}


def check_service(client, url):
    """-> (rights dict, sentence) for the UI before taking a layer offline or syncing."""
    try:
        info = client.info(url)
    except RestError as e:
        return {}, str(e)
    from .rest import edit_rights_text
    return edit_rights(info), edit_rights_text(info)
