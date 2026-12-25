"""The selection work: runs in a worker (JobRunner) on a snapshot and returns plain data, or runs here and now through
``matching_ids`` for tests and saved conditions. Nothing in this file touches a widget or keeps a layer."""
import math
import time
from array import array

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsExpression,
                       QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest, QgsFeedback,
                       QgsGeometry, QgsProject, QgsRectangle, QgsSpatialIndex)

CHECK = 1000            # features between two looks at the cancel flag and the clock
SPLIT = 200             # up to this many reference features: one box query each; above: one spatial index
MAX_REF = 300_000
PREVIEW_MAX = 2000
BIG = 1_000_000         # above this many matches the map shows nothing
SEGMENTS = 16           # buffer arcs: 16 segments a quarter keep the distance within 0.15 percent
EPS = 1e-7
_NO_GEOMETRY = QgsFeatureRequest.Flag.NoGeometry if hasattr(QgsFeatureRequest, "Flag") else Qgis.FeatureRequestFlag.NoGeometry


class SelectError(Exception):
    """A reason the work cannot be done; the text is a code the window turns into words."""


def _rect(t):
    return QgsRectangle(t[0], t[1], t[2], t[3])


def _tests(rel, a, b):
    """True when geometry ``a`` (a target) stands in relation ``rel`` to ``b`` (a reference), QgsGeometry both."""
    if rel in ("intersect", "near", "apart"):
        return a.intersects(b)
    if rel == "inside":
        return a.within(b)
    if rel == "contain":
        return a.contains(b)
    return a.touches(b)


def _engine_tests(rel, engine, a):
    """The same with a prepared engine of the reference: ``engine`` is the reference, ``a`` a target QgsGeometry."""
    c = a.constGet()
    if rel in ("intersect", "near", "apart"):
        return engine.intersects(c)
    if rel == "inside":
        return engine.contains(c)
    if rel == "contain":
        return engine.within(c)
    return engine.touches(c)


class _Buffers:
    """Distances on the ground: a reference geometry goes to WGS 84, to an azimuthal equidistant projection centred
    on its 4 degree tile (one transform per tile), is buffered in metres and goes on to the target's CRS."""

    def __init__(self, ref_crs, target_crs, context):
        self.wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        self.to_wgs = QgsCoordinateTransform(ref_crs, self.wgs, context) if ref_crs != self.wgs else None
        self.target = target_crs
        self.context = context
        self.tiles = {}

    def _tile(self, lon, lat):
        key = (math.floor((lon + 180.0) / 4.0), math.floor((lat + 90.0) / 4.0))
        pair = self.tiles.get(key)
        if pair is None:
            lon0 = min(180.0, key[0] * 4.0 - 178.0)
            lat0 = max(-89.0, min(89.0, key[1] * 4.0 - 88.0))
            aeqd = QgsCoordinateReferenceSystem.fromProj(
                f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
            pair = (QgsCoordinateTransform(self.wgs, aeqd, self.context),
                    QgsCoordinateTransform(aeqd, self.target, self.context))
            self.tiles[key] = pair
        return pair

    def buffer(self, geom, metres):
        """``geom`` in the reference CRS -> its buffer in the target CRS (a QgsGeometry, maybe empty)."""
        g = QgsGeometry(geom)
        if self.to_wgs is not None:
            g.transform(self.to_wgs)
        c = g.boundingBox().center()
        fwd, back = self._tile(c.x(), c.y())
        g.transform(fwd)
        out = g.buffer(metres, SEGMENTS)
        out.transform(back)
        return out


class _Run:
    def __init__(self, args, feedback):
        self.snap = args["snap"]
        self.ref = args.get("ref")
        self.loc = args.get("loc")
        self.expr = args.get("expression") or ""
        self.context = args.get("context")
        self._needs_geometry = False
        self.ref_ids = args.get("ref_ids")
        self.ref_view = args.get("ref_view")
        self.strategy = args.get("strategy")
        self.fb = feedback
        self.until = time.monotonic() + args.get("max_seconds", 120.0)
        self.scanned = 0
        self.partial = False
        self.stopped = False
        self.ref_n = 0
        self.crs = QgsCoordinateReferenceSystem.fromWkt(self.snap.crs_wkt)
        self.has_geometry = self.snap.geometry_kind != "none"
        self._cols = None
        self.refs = None
        self.index = None

    # -- bookkeeping ----------------------------------------------------------------------------------------
    def tick(self):
        self.scanned += 1
        if self.scanned % CHECK == 0:
            if self.fb.isCanceled():
                self.stopped = True
            elif time.monotonic() > self.until:
                self.stopped = self.partial = True
            elif self.snap.count > 0:
                self.fb.setProgress(min(99.0, 100.0 * self.scanned / self.snap.count))
        return not self.stopped

    def _request(self, rect, geometry):
        req = QgsFeatureRequest()
        if rect is not None:
            req.setFilterRect(rect)
        if self.expr:
            req.setFilterExpression(self.expr)
            if self.context is not None:       # $area, @layer, @project_… as in the engine's own selection
                req.setExpressionContext(self.context)
            if self._cols is None:
                parsed = QgsExpression(self.expr)
                self._cols = sorted(parsed.referencedColumns())
                self._needs_geometry = parsed.needsGeometry()
            if QgsFeatureRequest.ALL_ATTRIBUTES not in self._cols:
                req.setSubsetOfAttributes(self._cols, self.snap.source.fields())
        else:
            req.setNoAttributes()
        if not geometry and not (self.expr and self._needs_geometry):
            req.setFlags(_NO_GEOMETRY)
        return req

    # -- the reference --------------------------------------------------------------------------------------
    def _prepare_refs(self):
        ref = self.ref
        if ref is None:
            raise SelectError("no_reference")
        req = QgsFeatureRequest()
        req.setSubsetOfAttributes([], ref.source.fields())
        if self.ref_ids is not None:
            req.setFilterFids(list(self.ref_ids))
        if self.ref_view:
            req.setFilterRect(_rect(self.ref_view))
        ref_crs = QgsCoordinateReferenceSystem.fromWkt(ref.crs_wkt)
        if not ref_crs.isValid():
            ref_crs = self.crs
        same = ref_crs == self.crs
        ct = None if same else QgsCoordinateTransform(ref_crs, self.crs, ref.transform_context)
        metres = float(self.loc.get("distance") or 0.0) if self.loc["relation"] == "near" else 0.0
        buf = _Buffers(ref_crs, self.crs, ref.transform_context) if metres > 0 else None
        refs = []
        for f in ref.source.getFeatures(req):
            if not self.tick():
                break
            g = f.geometry()
            if g.isNull() or g.isEmpty():
                continue
            if buf is not None:
                g = buf.buffer(g, metres)
            elif ct is not None:
                g.transform(ct)
            if g.isNull() or g.isEmpty():
                continue
            refs.append(g)
            if len(refs) > MAX_REF:
                raise SelectError("ref_too_large")
        self.refs = refs
        self.ref_n = len(refs)

    def _build_index(self):
        idx = QgsSpatialIndex(QgsSpatialIndex.Flag.FlagStoreFeatureGeometries)
        for i, g in enumerate(self.refs):
            f = QgsFeature(i)
            f.setGeometry(g)
            idx.addFeature(f)
        self.index = idx

    # -- the matches ----------------------------------------------------------------------------------------
    def matches(self, rect=None, geometry=False):
        """(fid, geometry or None) of every feature that matches. ``rect`` limits the target to a box; ``geometry``
        asks for the geometry also when no location part needs it."""
        if self.loc is None:
            yield from self._data_only(rect if self.has_geometry else None, geometry and self.has_geometry)
            return
        if self.refs is None:
            self._prepare_refs()
        rel = self.loc["relation"]
        if not self.refs:
            if rel == "apart":
                yield from self._data_only(rect, True)
            return
        use_index = rel == "apart" or self.strategy == "index" or (self.strategy is None and len(self.refs) > SPLIT)
        yield from (self._by_index(rect) if use_index else self._by_boxes(rect))

    def _data_only(self, rect, geometry):
        for f in self.snap.source.getFeatures(self._request(rect, geometry)):
            if not self.tick():
                return
            yield f.id(), (f.geometry() if geometry else None)

    def _by_boxes(self, rect):
        rel = self.loc["relation"]
        engines = []
        for g in self.refs:
            e = QgsGeometry.createGeometryEngine(g.constGet())
            e.prepareGeometry()
            engines.append((g, e))
        seen = set()
        for g, engine in engines:
            box = g.boundingBox()
            if rect is not None:
                if not box.intersects(rect):
                    continue
                box = box.intersect(rect)
            box.grow(EPS)
            for f in self.snap.source.getFeatures(self._request(box, True)):
                if not self.tick():
                    return
                fid = f.id()
                if fid in seen:
                    continue
                tg = f.geometry()
                if tg.isNull() or tg.isEmpty():
                    continue
                if _engine_tests(rel, engine, tg):
                    seen.add(fid)
                    yield fid, tg

    def _by_index(self, rect):
        rel = self.loc["relation"]
        if self.index is None:
            self._build_index()
        box = rect
        if rel != "apart":
            union = QgsRectangle()
            union.setNull()
            for g in self.refs:
                union.combineExtentWith(g.boundingBox())
            box = union if rect is None else (union.intersect(rect) if union.intersects(rect) else None)
            if box is None:
                return
            box.grow(EPS)
        idx = self.index
        for f in self.snap.source.getFeatures(self._request(box, True)):
            if not self.tick():
                return
            tg = f.geometry()
            if tg.isNull() or tg.isEmpty():
                continue
            hit = False
            for cid in idx.intersects(tg.boundingBox()):
                if _tests(rel, tg, idx.geometry(cid)):
                    hit = True
                    break
            if hit != (rel == "apart"):
                yield f.id(), tg

    # -- the picture ----------------------------------------------------------------------------------------
    def wkb_for_map(self, geoms, view):
        """Geometries in the target's CRS -> WKB bytes in the map's CRS, simplified to the map's resolution."""
        map_crs = QgsCoordinateReferenceSystem.fromWkt(view.get("map_crs_wkt") or "")
        ct = QgsCoordinateTransform(self.crs, map_crs, self.snap.transform_context) \
            if map_crs.isValid() and self.crs.isValid() and map_crs != self.crs else None
        mupp = float(view.get("mupp") or 0.0)
        out = []
        for g in geoms:
            g2 = QgsGeometry(g)
            if ct is not None:
                g2.transform(ct)
            if mupp > 0 and g2.type() != Qgis.GeometryType.Point:
                s = g2.simplify(mupp)
                if not s.isNull() and not s.isEmpty():
                    g2 = s
            out.append(bytes(g2.asWkb()))
        return out


def expression_context(layer):
    """What an expression is evaluated in when ``layer`` is filtered. Build it on the main thread."""
    return QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))


def select_work(args, feedback):
    """The work of one count: -> {"ids": array('q'), "n", "total", "partial", "geoms": [wkb], "ref_n", "seconds"}.

    args: snap (target Snap), expression (the data part, text or ""), loc (None or {"relation", "distance"}),
    ref (Snap), ref_ids (selected reference ids or None), ref_view (box in the reference's CRS or None),
    view ({"rect": box in the target's CRS, "map_crs_wkt", "mupp"} or None: the map shows the matches),
    context (expression_context of the target, or None),
    strategy (None, "boxes" or "index": for tests), max_seconds."""
    t0 = time.monotonic()
    run = _Run(args, feedback)
    view = args.get("view")
    want = bool(view) and run.has_geometry
    box = _rect(view["rect"]) if want else None
    ids, prev = array("q"), []
    for fid, g in run.matches():
        ids.append(fid)
        if want and g is not None and len(prev) < PREVIEW_MAX and g.boundingBox().intersects(box):
            prev.append(g)
    n = len(ids)
    if want and run.loc is None and 0 < n <= BIG and not run.stopped:
        prev = []
        for _fid, g in run.matches(box, True):
            if g is not None:
                prev.append(g)
                if len(prev) >= PREVIEW_MAX:
                    break
    elif n > BIG:
        prev = []
    return {"ids": ids, "n": n, "total": run.snap.rows(feedback), "partial": run.partial,
            "geoms": run.wkb_for_map(prev[:PREVIEW_MAX], view) if want and prev else [], "ref_n": run.ref_n,
            "seconds": time.monotonic() - t0}


def matching_ids(snap, expression="", loc=None, ref=None, ref_ids=None, ref_view=None, strategy=None):
    """The ids ``select_work`` finds, here and now (main thread: only for small layers and tests)."""
    layer = QgsProject.instance().mapLayer(snap.lid) if expression else None
    out = select_work({"snap": snap, "expression": expression, "loc": loc, "ref": ref, "ref_ids": ref_ids,
                       "context": expression_context(layer) if layer is not None else None,
                       "ref_view": ref_view, "strategy": strategy}, QgsFeedback())
    return set(out["ids"]), out
