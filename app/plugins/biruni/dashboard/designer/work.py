"""The designer's background work. Every function runs in a ``ui_kit.jobs.JobRunner`` task: it touches only its ``args`` (plain data
and snapshots made on the main thread) and returns plain data."""
import copy
import math
import time

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest, QgsGeometry, QgsProject, QgsWkbTypes,
                       Qgis)

from .. import profiler as pf
from .. import templates_catalog as tc

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
MAP_FEATURES = 1500
MAP_SECONDS = 4.0
SKIP_MAP = ("map",)


# ---- profiles and proposals -------------------------------------------------------------------------------------------------
def profile_job(args, feedback=None):
    """args: {snaps: [Snap], personal: {lid: [names]}, publishable: {lid: [names] | None}, zones: lid | None}
    -> {profiles, proposals, seconds}. One pass over each layer; proposals from the profiles alone."""
    t0 = time.monotonic()
    profiles = []
    for snap in args["snaps"]:
        if feedback is not None and feedback.isCanceled():
            return None
        profiles.append(pf.profile_layer({"snap": snap, "personal": (args.get("personal") or {}).get(snap.lid, ()),
                                          "publishable": (args.get("publishable") or {}).get(snap.lid),
                                          "max_features": args.get("max_features", pf.MAX_FEATURES),
                                          "max_seconds": args.get("max_seconds", pf.MAX_SECONDS)}, feedback))
    proposals = tc.propose(profiles, args.get("zones")) if profiles else []
    return {"profiles": profiles, "proposals": proposals, "seconds": time.monotonic() - t0}


# ---- the numbers of a design ------------------------------------------------------------------------------------------------
class SnapLayer:
    """What the dashboard engine needs of a layer, over a snapshot (a thread may use it; the layer itself it may not)."""

    def __init__(self, snap):
        self._snap = snap
        self._crs = QgsCoordinateReferenceSystem.fromWkt(snap.crs_wkt) if snap.crs_wkt else QgsCoordinateReferenceSystem()

    def id(self):
        return self._snap.lid

    def name(self):
        return self._snap.name

    def fields(self):
        return self._snap.source.fields()

    def crs(self):
        return self._crs

    def getFeatures(self, req=None):
        return self._snap.source.getFeatures(req) if req is not None else self._snap.source.getFeatures()

    def geometryType(self):
        return {"point": Qgis.GeometryType.Point, "line": Qgis.GeometryType.Line,
                "polygon": Qgis.GeometryType.Polygon}.get(self._snap.geometry_kind, Qgis.GeometryType.Null)

    def featureCount(self):
        return self._snap.rows()


class ShimProject(QgsProject):
    """A project that knows only the snapshots (made on the main thread; the worker only calls ``mapLayer``)."""

    def __init__(self, snaps):
        super().__init__()
        self._shim = {s.lid: SnapLayer(s) for s in snaps}

    def mapLayer(self, lid):
        return self._shim.get(lid)


def compute_job(args, feedback=None):
    """args: {definition, snaps: [Snap], shim: ShimProject, only: [ids] | None, rows_cap}
    -> {widgets: {id: data}, errors: {id: text}, seconds}. Uses the dashboard engine itself, so the canvas shows what the
    viewer will get (map cards are drawn from ``shapes_job``; pictures are not read)."""
    from ..data import Computer

    t0 = time.monotonic()
    d = copy.deepcopy(args["definition"])
    comp = Computer(d, args["shim"])
    comp.no_thumbs = True
    only = args.get("only")
    ids = [w["id"] for w in d.get("widgets") or [] if w.get("type") not in SKIP_MAP and (only is None or w["id"] in only)]
    out = {"widgets": {w["id"]: {} for w in d.get("widgets") or [] if w.get("type") in SKIP_MAP and (only is None or w["id"] in only)},
           "errors": {}}
    for wid in ids:
        if feedback is not None and feedback.isCanceled():
            return None
        r = comp.compute(only=[wid])
        out["widgets"].update(r["widgets"])
        out["errors"].update(r["errors"])
    out["seconds"] = time.monotonic() - t0
    return out


# ---- the pictures of maps ---------------------------------------------------------------------------------------------------
def _flat(coords, c):
    out = []
    for p in coords:
        out.append(p[0] * c)
        out.append(p[1])
    return out


def _parts(g, kind, c):
    """The drawable parts of a (WGS84) geometry: a list of flat rings [x0, y0, x1, y1, ...] already scaled by cos(latitude)."""
    wkb = QgsWkbTypes.flatType(g.wkbType())
    out = []
    if kind == "fill":
        polys = g.asMultiPolygon() if QgsWkbTypes.isMultiType(wkb) else [g.asPolygon()]
        for poly in polys:
            if poly:
                out.append(_flat(poly[0], c))
    elif kind == "line":
        lines = g.asMultiPolyline() if QgsWkbTypes.isMultiType(wkb) else [g.asPolyline()]
        out += [_flat(line, c) for line in lines if line]
    else:
        pts = g.asMultiPoint() if QgsWkbTypes.isMultiType(wkb) else [g.asPoint()]
        out += [[p.x() * c, p.y()] for p in pts]
    return out


def shapes_job(args, feedback=None):
    """args: {jobs: [{wid, entries: [{snap, where, field, kind}]}]}  (one entry per map layer).
    -> {wid: {bbox, layers: [{kind, items: [[category, parts]], cats, range}]}} with at most MAP_FEATURES per layer."""
    until = time.monotonic() + MAP_SECONDS
    out = {}
    for job in args["jobs"]:
        layers, boxes = [], []
        for ent in job["entries"]:
            if feedback is not None and feedback.isCanceled():
                return None
            snap = ent["snap"]
            kind = {"polygon": "fill", "line": "line"}.get(snap.geometry_kind, "point")
            if snap.geometry_kind == "none":
                continue
            src_fields = snap.source.fields()
            field = ent.get("field") if ent.get("field") and src_fields.lookupField(ent["field"]) >= 0 else None
            req = QgsFeatureRequest()
            if field:
                req.setSubsetOfAttributes([src_fields.lookupField(field)])
            else:
                req.setSubsetOfAttributes([])
            if ent.get("where"):
                req.setFilterExpression(ent["where"])
            crs = QgsCoordinateReferenceSystem.fromWkt(snap.crs_wkt)
            tr = QgsCoordinateTransform(crs, WGS84, snap.transform_context) if crs.isValid() and crs != WGS84 else None
            step = max(1, math.ceil(max(snap.rows(feedback), 1) / MAP_FEATURES))
            geoms, cats = [], []
            for i, f in enumerate(snap.source.getFeatures(req)):
                if i % 256 == 0 and (time.monotonic() > until or (feedback is not None and feedback.isCanceled())):
                    break
                if i % step:
                    continue
                g = QgsGeometry(f.geometry())
                if g.isEmpty():
                    continue
                if tr is not None:
                    try:
                        g.transform(tr)
                    except Exception:  # noqa: BLE001 - one bad geometry is only skipped
                        continue
                geoms.append(g)
                cats.append(f[field] if field else None)
            if not geoms:
                continue
            xs0 = min(g.boundingBox().xMinimum() for g in geoms)
            xs1 = max(g.boundingBox().xMaximum() for g in geoms)
            ys0 = min(g.boundingBox().yMinimum() for g in geoms)
            ys1 = max(g.boundingBox().yMaximum() for g in geoms)
            c = math.cos(math.radians((ys0 + ys1) / 2))
            tol = math.hypot(xs1 - xs0, ys1 - ys0) / 500.0 if kind != "point" else 0.0
            items = []
            for g, cat in zip(geoms, cats):
                if tol:
                    s = g.simplify(tol)
                    g = s if not s.isEmpty() else g
                parts = _parts(g, kind, c)
                if parts:
                    items.append([_cat(cat), parts])
            boxes.append((xs0 * c, ys0, xs1 * c, ys1))
            num = [x[0] for x in items if isinstance(x[0], (int, float))]
            if ent.get("style") == "graduated" and num:
                layers.append({"kind": kind, "items": items, "cats": [], "range": [min(num), max(num)]})
            else:
                top = {}
                for it in items:
                    top[it[0]] = top.get(it[0], 0) + 1
                layers.append({"kind": kind, "items": items, "cats": sorted(top, key=lambda k: -top[k])[:8], "range": None})
        if layers:
            out[job["wid"]] = {"bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                                        max(b[3] for b in boxes)], "layers": layers}
    return out


def _cat(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    s = str(v)
    return s if s != "NULL" else None
