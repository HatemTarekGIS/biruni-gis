import json
import math
import os
import re
import shutil

from qgis.core import (Qgis, QgsAbstractGeometry, QgsAbstractGeometryTransformer, QgsCircularString, QgsCompoundCurve, QgsCurvePolygon, QgsFeature,
                       QgsField, QgsFields, QgsGeometry, QgsLineString, QgsPoint, QgsPointXY,
                       QgsProcessingContext, QgsProcessingException, QgsProcessingParameterBoolean,
                       QgsProcessingParameterCrs, QgsProcessingParameterEnum, QgsProcessingParameterFile,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterNumber,
                       QgsProcessingParameterString, QgsSpatialIndex, QgsVectorFileWriter, QgsVectorLayer,
                       QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .. import metres, safe_write
from ..i18n import tr
from ..survey import dxf as dxfmod
from .base import BiruniAlgorithm

SPLIT = ["One layer per geometry type", "One layer per CAD layer"]
KINDS = {  # kind: (title, geometry)
    "polygons": ("Polygons", "polygon"),
    "lines": ("Lines", "line"),
    "points": ("Points", "point"),
    "blocks": ("Blocks", "point"),
    "texts": ("Texts", "point"),
}
ORDER = ["polygons", "lines", "points", "blocks", "texts"]
BASE_FIELDS = {
    "polygons": [("cad_layer", "s"), ("handle", "s"), ("color", "i"), ("label", "s"), ("texts", "i"),
                 ("area", "d"), ("perimeter", "d"), ("source", "s")],
    "lines": [("cad_layer", "s"), ("handle", "s"), ("color", "i"), ("entity", "s"), ("length", "d")],
    "points": [("cad_layer", "s"), ("handle", "s"), ("color", "i")],
    "blocks": [("cad_layer", "s"), ("handle", "s"), ("color", "i"), ("block", "s"), ("rotation", "d"),
               ("scale_x", "d"), ("scale_y", "d")],
    "texts": [("cad_layer", "s"), ("handle", "s"), ("color", "i"), ("text", "s"), ("style", "s"),
              ("height", "d"), ("rotation", "d"), ("entity", "s"), ("in_polygon", "b")],
}
_TYPES = {"s": QMetaType.Type.QString, "d": QMetaType.Type.Double, "i": QMetaType.Type.Int,
          "b": QMetaType.Type.Bool}


def _arc_points(cx, cy, r, a1, a2):
    """Start, middle and end of a counter-clockwise arc from angle a1 to a2 (degrees)."""
    if a2 <= a1:
        a2 += 360
    am = (a1 + a2) / 2
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in (a1, am, a2)]


def poly_curve(verts, closed):
    """QgsCompoundCurve through DXF vertices (x, y, bulge); arcs are true arcs."""
    curve = QgsCompoundCurve()
    run = []
    segs = list(zip(verts, verts[1:]))
    if closed:
        segs.append((verts[-1], verts[0]))

    def flush():
        if len(run) >= 2:
            curve.addCurve(QgsLineString([QgsPoint(x, y) for x, y in run]))

    run.append((verts[0][0], verts[0][1]))
    for a, b in segs:
        if abs(a[2]) > 1e-12:
            flush()
            m = dxfmod.bulge_midpoint(a, b, a[2])
            curve.addCurve(QgsCircularString(QgsPoint(a[0], a[1]), QgsPoint(*m), QgsPoint(b[0], b[1])))
            run[:] = [(b[0], b[1])]
        else:
            run.append((b[0], b[1]))
    flush()
    return curve


def _polygon(curve):
    cp = QgsCurvePolygon()
    cp.setExteriorRing(curve)
    return QgsGeometry(cp)


def entity_geometry(e, close_tol):
    """(kind, geometry, source) for one parsed entity, or None."""
    if e.kind == "poly":
        verts, closed = dxfmod.normalize_polyline(e.verts, e.closed, close_tol)
        if len(verts) < 2:
            return None
        if closed and len(verts) >= 2:
            g = _polygon(poly_curve(verts, True))
            if g.area() > 1e-12:
                return "polygons", g, "closed polyline"
            return "lines", QgsGeometry(poly_curve(verts, True)), None   # collapsed ring: never a polygon
        return "lines", QgsGeometry(poly_curve(verts, False)), None
    if e.kind == "line":
        (x1, y1, _), (x2, y2, _) = e.verts
        if x1 == x2 and y1 == y2:
            return None
        return "lines", QgsGeometry(QgsLineString([QgsPoint(x1, y1), QgsPoint(x2, y2)])), None
    if e.kind == "arc":
        cx, cy = e.center
        pts = _arc_points(cx, cy, e.radius, *e.angles)
        if e.mirrored:
            pts = [(-x, y) for x, y in pts]
        return "lines", QgsGeometry(QgsCircularString(*(QgsPoint(x, y) for x, y in pts))), None
    if e.kind == "circle":
        cx, cy = e.center
        if e.mirrored:
            cx = -cx
        r = e.radius
        ring = QgsCircularString()
        ring.setPoints([QgsPoint(cx + r, cy), QgsPoint(cx, cy + r), QgsPoint(cx - r, cy),
                        QgsPoint(cx, cy - r), QgsPoint(cx + r, cy)])
        cc = QgsCompoundCurve()
        cc.addCurve(ring)
        return "polygons", _polygon(cc), "circle"
    if e.kind == "point":
        return "points", QgsGeometry(QgsPoint(e.x, e.y)), None
    if e.kind == "text":
        return "texts", QgsGeometry(QgsPoint(e.x, e.y)), None
    if e.kind == "insert":
        return "blocks", QgsGeometry(QgsPoint(e.x, e.y)), None
    return None


class _Heights(QgsAbstractGeometryTransformer):
    def __init__(self, zs):
        super().__init__()
        self.zs = zs

    def transformPoint(self, x, y, z, m):  # noqa: N802
        return True, x, y, self.zs.get((x, y), z), m


def with_heights(g, e):
    """The geometry with the entity's heights (a flat entity stays flat)."""
    if not e.zs and not e.z:
        return g
    a = g.constGet().clone()
    a.addZValue(0.0 if e.zs else e.z)
    if e.zs:
        a.transform(_Heights(e.zs))
    return QgsGeometry(a)


class _Scale(QgsAbstractGeometryTransformer):
    def __init__(self, k):
        super().__init__()
        self.k = k

    def transformPoint(self, x, y, z, m):  # noqa: N802
        return True, x * self.k, y * self.k, z * self.k, m


def unit_name(insunits):
    return {1: tr("inches"), 2: tr("feet"), 3: tr("miles"), 4: tr("millimetres"), 5: tr("centimetres"),
            6: tr("metres"), 7: tr("kilometres"), 10: tr("yards"), 14: tr("decimetres"),
            21: tr("US survey feet")}.get(insunits, str(insunits))


def unit_factor(insunits, crs):
    """What one drawing unit is in the coordinate system's units, or None when they agree or one says nothing."""
    drawing, system = dxfmod.UNIT_METRES.get(insunits), metres.unit_metres(crs)
    if not drawing or not system or abs(drawing / system - 1) < 1e-5:
        return None
    return drawing / system


def _ring(curve):
    """A ring of a polygon as a polygon of its own."""
    return _polygon(curve.clone())


def safe_table(name):
    s = re.sub(r"[^\w]+", "_", name, flags=re.UNICODE).strip("_")
    return s or "layer"


def parse_layer_filter(raw):
    """Parse SELECTED_LAYERS into a list of layer names, or None when all layers should be imported."""
    if raw is None:
        return None
    if isinstance(raw, (list, tuple, set)):
        names = [str(x).strip() for x in raw if str(x).strip()]
        return names or None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                names = [str(x).strip() for x in data if str(x).strip()]
                return names or None
        except ValueError:
            pass
    parts = [p.strip() for p in re.split(r"[\r\n,;]+", text) if p.strip()]
    return parts or None


def scan_cad_layers(path, encoding="", close_tol=0.001, feedback=None):
    """Inspect a DXF or DWG drawing and return per-CAD-layer entity counts before import."""
    if not path or not os.path.exists(path):
        raise ValueError(tr("Could not read {p}").format(p=path))
    temp_dir = None
    src = path
    try:
        if path.lower().endswith(".dwg"):
            from ..dwg import core as dwg

            src = dwg.to_dxf(path, feedback=feedback)
            temp_dir = os.path.dirname(src)
        drawing = dxfmod.read(src, encoding)
        by_layer = {}
        for idx, e in enumerate(drawing.entities):
            if feedback is not None and idx % 1000 == 0 and feedback.isCanceled():
                return None
            r = entity_geometry(e, close_tol)
            if r is None:
                continue
            kind = r[0]
            rec = by_layer.setdefault(e.layer, {"name": e.layer, "total": 0, "polygons": 0, "lines": 0,
                                                "points": 0, "blocks": 0, "texts": 0, "other": 0})
            rec[kind] += 1
            rec["total"] += 1
        if drawing.other_handles:
            from osgeo import gdal

            with gdal.ExceptionMgr(useExceptions=True):
                old = gdal.GetConfigOption("DXF_INLINE_BLOCKS")
                gdal.SetConfigOption("DXF_INLINE_BLOCKS", "FALSE")
                try:
                    ds = gdal.OpenEx(src, gdal.OF_VECTOR)
                    lyr = ds.GetLayerByName("entities") or ds.GetLayer(0) if ds is not None else None
                    if lyr is not None:
                        for f in lyr:
                            h = (f.GetField("EntityHandle") or "").upper()
                            if h not in drawing.other_handles:
                                continue
                            cname = drawing.others[h][1]
                            rec = by_layer.setdefault(cname, {"name": cname, "total": 0, "polygons": 0, "lines": 0,
                                                              "points": 0, "blocks": 0, "texts": 0, "other": 0})
                            rec["other"] += 1
                            rec["total"] += 1
                    ds = None
                except RuntimeError:
                    pass
                finally:
                    gdal.SetConfigOption("DXF_INLINE_BLOCKS", old)
        layers = sorted(by_layer.values(), key=lambda x: (-x["total"], x["name"].lower()))
        return {
            "version": drawing.version or "R12",
            "encoding": drawing.encoding,
            "total_entities": sum(x["total"] for x in layers),
            "skipped_paper": drawing.skipped_paper,
            "insunits": drawing.insunits,
            "layers": layers,
        }
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


def _stored(path, table):
    """Features really in ``table`` (-1: it cannot be read); the file is closed again at once."""
    from osgeo import gdal

    with gdal.ExceptionMgr(useExceptions=False):
        ds = gdal.OpenEx(path, gdal.OF_VECTOR)
        lyr = ds.GetLayerByName(table) if ds is not None else None
        n = lyr.GetFeatureCount() if lyr is not None else -1
        del lyr
        ds = None
    return n


class CadToGis(BiruniAlgorithm):
    ID = "cadtogis"
    NAME = "CAD to GIS"
    GROUP = "Survey & CAD"
    GROUP_ID = "survey"
    HELP = ("Converts an AutoCAD drawing (DXF) into GIS layers in one GeoPackage: closed polylines and circles "
            "become polygons (also polylines that return to their start without the 'closed' flag), texts inside "
            "a polygon become its 'label', block inserts become points with the block name and its attributes "
            "as fields, and arcs stay true arcs. Lines drawn separately can also be joined into polygons. "
            "Choose one layer per geometry type, or one per CAD layer. Arabic texts, including Arabic keyboard "
            "SHX fonts (xarb), are decoded. AutoCAD DWG drawings (R13 to 2018) are read too: they are turned "
            "into DXF first with LibreDWG, shipped with the program.")

    INPUT, CRS, SPLIT, LABELS, BUILD, CURVES, CLOSE_TOL, ENCODING, SELECTED_LAYERS, SCALE, OUTPUT = (
        "INPUT", "CRS", "SPLIT", "LABELS", "BUILD_POLYGONS", "KEEP_CURVES", "CLOSE_TOLERANCE", "ENCODING",
        "SELECTED_LAYERS", "SCALE_UNITS", "OUTPUT")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFile(
            self.INPUT, tr("CAD drawing"),
            fileFilter="AutoCAD (*.dxf *.DXF *.dwg *.DWG);;DXF (*.dxf *.DXF);;DWG (*.dwg *.DWG);;All files (*.*)"))
        self.addParameter(QgsProcessingParameterCrs(self.CRS, tr("Coordinate system of the drawing"),
                                                    "ProjectCrs"))
        self.addParameter(QgsProcessingParameterEnum(self.SPLIT, tr("Layers"), [tr(s) for s in SPLIT],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterString(
            self.SELECTED_LAYERS, tr("CAD layers to import (empty = all layers)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.LABELS, tr("Put the texts inside each polygon into its 'label' field"), defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.BUILD, tr("Also build polygons from separate lines that enclose areas"), defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(
            self.CURVES, tr("Keep arcs as true curves"), defaultValue=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.CLOSE_TOL, tr("Treat a polyline as closed when its ends are this close"),
            Qgis.ProcessingNumberParameterType.Double, 0.001, minValue=0.0))
        self.addParameter(QgsProcessingParameterEnum(
            self.ENCODING, tr("Text encoding"), [tr(e[1]) for e in dxfmod.ENCODINGS], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.SCALE, tr("Convert the drawing's units to the units of the coordinate system"), defaultValue=False))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.OUTPUT, tr("GeoPackage"), "GeoPackage (*.gpkg)"))

    # ---- reading ---------------------------------------------------------
    def _read(self, path, encoding, feedback):
        try:
            drawing = dxfmod.read(path, encoding)
        except ValueError:
            raise QgsProcessingException(tr("Binary DXF files are not supported: save the drawing as an ASCII "
                                            "DXF, or use DWG / DXF Import."))
        except OSError as e:
            raise QgsProcessingException(tr("Could not read {p}").format(p=f"{path}: {e}"))
        return drawing

    def _from_dwg(self, path, feedback):
        """The DXF of a DWG drawing, through LibreDWG."""
        from ..dwg import core as dwg

        ver = dwg.version_of(path)
        try:
            out = dwg.to_dxf(path, feedback=feedback)
        except dwg.DwgError as e:
            why = str(e)
            if why == "missing":
                raise QgsProcessingException(tr("LibreDWG, which reads DWG drawings, is not installed with the "
                                                "program: save the drawing as DXF, or use DWG / DXF Import."))
            if why == "not dwg":
                raise QgsProcessingException(tr("This is not a DWG drawing."))
            if why == "too old":
                raise QgsProcessingException(tr("DWG drawings older than R13 cannot be read: save it as DXF."))
            if why == "cancelled":
                raise QgsProcessingException(tr("Cancelled."))
            if why == "timeout":
                raise QgsProcessingException(tr("LibreDWG did not finish reading the drawing in time: save it as "
                                                "DXF, or use DWG / DXF Import."))
            raise QgsProcessingException(tr("The DWG drawing could not be read: {e}").format(e=why))
        if not hasattr(self, "_temp"):
            self._temp = []
        self._temp.append(os.path.dirname(out))   # the DXF's own work folder: removed when the run ends
        feedback.pushInfo(tr("DWG drawing (AutoCAD {v}) read with LibreDWG.").format(v=dwg.NAMES.get(ver, ver)))
        return out

    def _gdal_others(self, path, handles, feedback, got=None):
        """Geometries of the entity types read by GDAL (splines, ellipses, hatches…)."""
        from osgeo import gdal, ogr

        out = []
        if not handles:
            return out
        with gdal.ExceptionMgr(useExceptions=True):
            old = gdal.GetConfigOption("DXF_INLINE_BLOCKS")
            gdal.SetConfigOption("DXF_INLINE_BLOCKS", "FALSE")
            try:
                ds = gdal.OpenEx(path, gdal.OF_VECTOR)
                lyr = ds.GetLayerByName("entities") or ds.GetLayer(0)
                for f in lyr:
                    h = (f.GetField("EntityHandle") or "").upper()
                    if h not in handles:
                        continue
                    g = f.GetGeometryRef()
                    if g is None:
                        continue
                    qg = QgsGeometry()
                    qg.fromWkb(bytes(g.ExportToIsoWkb()))
                    if qg.isNull():
                        continue
                    if all(not v.z() for v in qg.constGet().vertices()):
                        qg.get().dropZValue()
                    if got is not None:
                        got.add(h)
                    sub = f.GetField("SubClasses") or ""
                    out.append((f.GetField("Layer") or "0", h, qg, sub))
                ds = None
            except RuntimeError as e:
                feedback.pushWarning(str(e))
            finally:
                gdal.SetConfigOption("DXF_INLINE_BLOCKS", old)
        return out

    # ---- main ------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        self._temp = []
        try:
            return self._process(parameters, context, feedback)
        finally:
            for folder in self._temp:
                shutil.rmtree(folder, ignore_errors=True)
            self._temp = []

    def _process(self, parameters, context, feedback):
        path = self.parameterAsFile(parameters, self.INPUT, context)
        crs = self.parameterAsCrs(parameters, self.CRS, context)
        per_layer = self.parameterAsEnum(parameters, self.SPLIT, context) == 1
        labels = self.parameterAsBool(parameters, self.LABELS, context)
        build = self.parameterAsBool(parameters, self.BUILD, context)
        curves = self.parameterAsBool(parameters, self.CURVES, context)
        close_tol = self.parameterAsDouble(parameters, self.CLOSE_TOL, context)
        encoding = dxfmod.ENCODINGS[self.parameterAsEnum(parameters, self.ENCODING, context)][0]
        selected_names = parse_layer_filter(self.parameterAsString(parameters, self.SELECTED_LAYERS, context))
        selected_set = {n.casefold() for n in selected_names} if selected_names else None
        out_path = self.parameterAsFileOutput(parameters, self.OUTPUT, context)
        if not path or not os.path.exists(path):
            raise QgsProcessingException(tr("Could not read {p}").format(p=path))
        if path.lower().endswith(".dwg"):
            path = self._from_dwg(path, feedback)

        drawing = self._read(path, encoding, feedback)
        if drawing.open_section in ("ENTITIES", "BLOCKS", "TABLES", "HEADER"):
            raise QgsProcessingException(tr("The drawing file is incomplete (it ends in its middle), so nothing was "
                                            "imported and nothing was changed. Get a whole copy of the file."))
        notes = []      # what the user has to be told when the import is over

        def warn(text):
            notes.append(text)
            feedback.pushWarning(text)

        if not drawing.complete:
            warn(tr("The drawing file looks incomplete (it has no end mark): check that nothing is missing."))
        if drawing.detected:
            warn(tr("The drawing says its texts are Western European, but they are Arabic: they were read as "
                    "Windows-1256."))
        factor = unit_factor(drawing.insunits, crs)
        scale = factor if factor and self.parameterAsBool(parameters, self.SCALE, context) else 1.0
        if factor:
            unit = unit_name(drawing.insunits)
            if scale == 1.0:
                warn(tr("The drawing says its unit is {u}, not the unit of the coordinate system: nothing was "
                        "converted. If the drawing really is in {u}, import it again with the units converted."
                        ).format(u=unit))
            else:
                feedback.pushInfo(tr("The drawing's coordinates were converted from {u}.").format(u=unit))
        feedback.pushInfo(tr("Drawing {v}, text encoding {e}, {n} entities.").format(
            v=drawing.version or "R12", e=drawing.encoding, n=len(drawing.entities)))
        if drawing.skipped_paper:
            feedback.pushInfo(tr("{n} paper-space entities (layout sheets) were skipped.").format(
                n=drawing.skipped_paper))

        # records: kind -> list of dicts(geometry, cad_layer, values)
        recs = {k: [] for k in KINDS}
        attr_tags = {}      # cad layer (or "") -> ordered tags
        skipped_layer_entities = 0
        all_layers = set()
        kept_layers = set()
        n_entities = max(len(drawing.entities), 1)
        for k, e in enumerate(drawing.entities):
            if k % 500 == 0:
                if feedback.isCanceled():
                    return {}
                feedback.setProgress(40.0 * k / n_entities)
            all_layers.add(e.layer)
            if selected_set is not None and e.layer.casefold() not in selected_set:
                skipped_layer_entities += 1
                continue
            r = entity_geometry(e, close_tol)
            if r is None:
                drawing.skipped[e.dxf_type + " " + tr("(no length or size)")] += 1
                continue
            kept_layers.add(e.layer)
            kind, g, source = r
            g = with_heights(g, e)
            vals = {"cad_layer": e.layer, "handle": e.handle, "color": e.color,
                    "elevation": None if e.zs else e.z}
            if kind == "polygons":
                vals["source"] = source
            elif kind == "lines":
                vals["entity"] = e.dxf_type
            elif kind == "texts":
                vals.update(text=e.text, style=e.style, height=e.height, rotation=e.rotation, entity=e.dxf_type,
                            in_polygon=False)
            elif kind == "blocks":
                vals.update(block=e.block, rotation=e.rotation, scale_x=e.scale[0], scale_y=e.scale[1])
                key = e.layer if per_layer else ""
                tags = attr_tags.setdefault(key, [])
                for t in e.attribs:
                    if t not in tags:
                        tags.append(t)
                vals["_attribs"] = e.attribs
            recs[kind].append({"g": g, "v": vals})

        read = set()
        for layer, handle, g, sub in self._gdal_others(path, drawing.other_handles, feedback, read):
            layer = drawing.others[handle][1]     # our reading of the name: GDAL only knows the header's code page
            all_layers.add(layer)
            if selected_set is not None and layer.casefold() not in selected_set:
                skipped_layer_entities += 1
                continue
            kept_layers.add(layer)
            height = {round(v.z(), 9) for v in g.constGet().vertices()} if g.constGet().is3D() else {0.0}
            vals = {"cad_layer": layer, "handle": handle, "color": None,
                    "elevation": height.pop() if len(height) == 1 else None}
            gt = QgsWkbTypes.geometryType(g.wkbType())
            name = sub.split(":")[-1].replace("AcDb", "").upper() or "OTHER"
            if gt == Qgis.GeometryType.Polygon:
                vals["source"] = name.lower()
                recs["polygons"].append({"g": g, "v": vals})
            elif gt == Qgis.GeometryType.Line:
                vals["entity"] = name
                recs["lines"].append({"g": g, "v": vals})

        for handle in drawing.other_handles - read:
            drawing.skipped[drawing.others[handle][0]] += 1
        if drawing.skipped:
            warn(tr("Not imported, because these entities cannot be read: {list}.").format(
                list=", ".join(f"{k}: {n}" for k, n in sorted(drawing.skipped.items()))))
        if recs["blocks"]:
            feedback.pushInfo(tr("Block inserts are imported as points: the drawing inside a block is not."))

        if selected_set is not None:
            if not any(recs.values()):
                raise QgsProcessingException(tr("None of the chosen CAD layers were found in the drawing."))
            feedback.pushInfo(tr("Imported {k} of {m} CAD layers ({n} entities skipped from other layers).").format(
                k=len(kept_layers), m=len(all_layers), n=skipped_layer_entities))

        self._drop_repeated_hatches(recs, feedback)
        if build:
            self._build_polygons(recs, per_layer, feedback)

        if labels and recs["texts"] and recs["polygons"]:
            self._assign_labels(recs)
        if scale != 1.0:
            move = _Scale(scale)
            for rows in recs.values():
                for r in rows:
                    a = r["g"].constGet().clone()
                    a.transform(move)
                    r["g"] = QgsGeometry(a)
                    for key in ("elevation", "height"):
                        if r["v"].get(key):
                            r["v"][key] *= scale
        heights = sum(1 for rows in recs.values() for r in rows if r["g"].constGet().is3D())
        if heights:
            feedback.pushInfo(tr("{n} entities have heights: kept in the geometry and in the 'elevation' field."
                                 ).format(n=heights))

        for r in recs["polygons"]:
            r["v"]["area"] = r["g"].area()
            r["v"]["perimeter"] = r["g"].length()
        for r in recs["lines"]:
            r["v"]["length"] = r["g"].length()
        if not curves:
            for kind in ("polygons", "lines"):
                for r in recs[kind]:
                    if r["g"].constGet().hasCurvedSegments():
                        r["g"] = QgsGeometry(r["g"].constGet().segmentize(
                            0.0001, QgsAbstractGeometry.SegmentationToleranceType.MaximumDifference))

        if crs.isValid() and crs.isGeographic():
            reach = 0.0
            for kind in recs:
                for r in recs[kind]:
                    bb = r["g"].boundingBox()
                    reach = max(reach, abs(bb.xMinimum()), abs(bb.xMaximum()), abs(bb.yMinimum()), abs(bb.yMaximum()))
            if reach > 360:
                warn(tr("The coordinate system is in degrees, but the drawing's coordinates reach "
                                        "{v:,.0f}: it is probably in metres. Choose a projected coordinate system "
                                        "(for example the UTM zone of the site), or the layers will be in the wrong "
                                        "place.").format(v=reach))
        if feedback.isCanceled():
            return {}
        tables = self._write(recs, attr_tags, per_layer, crs, out_path, context, feedback)
        if not tables:
            raise QgsProcessingException(tr("Nothing to convert was found in the drawing."))
        group = os.path.splitext(os.path.basename(path))[0]
        for table, display, count in tables:
            lyr = QgsVectorLayer(f"{out_path}|layername={table}", display, "ogr")
            if not lyr.isValid():
                continue
            context.temporaryLayerStore().addMapLayer(lyr)
            details = QgsProcessingContext.LayerDetails(display, context.project(), self.OUTPUT)
            try:
                details.groupName = group
                details.layerSortKey = len(tables) - [t[0] for t in tables].index(table)
            except AttributeError:
                pass
            context.addLayerToLoadOnCompletion(lyr.id(), details)
        summary = ", ".join(f"{display}: {count}" for _t, display, count in tables)
        feedback.pushInfo(summary)
        counts = {k: len(v) for k, v in recs.items()}
        return {self.OUTPUT: out_path, "LAYERS": [t[0] for t in tables], "SKIPPED_ENTITIES": skipped_layer_entities,
                "NOTES": notes,
                **{k.upper(): n for k, n in counts.items()}}

    def _drop_repeated_hatches(self, recs, feedback):
        """A hatched parcel is its outline and its hatch: one polygon, not two. The hatch also says which inner
        outlines are holes; such an outline (with no hatch and no text of its own) is kept as a line."""
        rows = recs["polygons"]
        hatches = [r for r in rows if r["v"].get("source") == "hatch"]
        if not hatches:
            return
        outlines = [r for r in rows if r["v"].get("source") != "hatch"]
        index = QgsSpatialIndex()
        for i, r in enumerate(outlines):
            index.addFeature(i, r["g"].boundingBox())

        def outline(ring, layer):
            """The outline on ``layer`` that is this ring."""
            box, area = ring.boundingBox(), ring.area()
            tol = max(box.width(), box.height()) * 0.002
            for i in index.intersects(box):
                r = outlines[i]
                if r["v"]["cad_layer"] != layer or abs(r["g"].area() - area) > area * 0.005:
                    continue
                b = r["g"].boundingBox()
                if (abs(b.xMinimum() - box.xMinimum()) <= tol and abs(b.xMaximum() - box.xMaximum()) <= tol
                        and abs(b.yMinimum() - box.yMinimum()) <= tol and abs(b.yMaximum() - box.yMaximum()) <= tol):
                    return r
            return None

        drop, hatched, holes = set(), set(), []
        for h in hatches:
            found = []
            for part in h["g"].asGeometryCollection():
                polygon = part.constGet()
                ring = polygon.exteriorRing()
                if ring is None:
                    break
                r = outline(_ring(ring), h["v"]["cad_layer"])
                if r is None:
                    break
                found.append((r, [polygon.interiorRing(i) for i in range(polygon.numInteriorRings())]))
            else:
                drop.add(id(h))
                for r, inner in found:
                    if id(r) not in hatched:
                        hatched.add(id(r))
                        holes.extend((r, _ring(x)) for x in inner)
        texts = QgsSpatialIndex()
        for i, t in enumerate(recs["texts"]):
            texts.addFeature(i, t["g"].boundingBox())
        for r, ring in holes:
            island = outline(ring, r["v"]["cad_layer"])
            shape = r["g"].constGet().clone()
            if not isinstance(shape, QgsCurvePolygon):
                continue
            source = island["g"] if island else ring
            shape.addInteriorRing(source.constGet().exteriorRing().clone())
            r["g"] = QgsGeometry(shape)
            if island and island is not r and id(island) not in hatched and not any(
                    source.intersects(recs["texts"][i]["g"]) for i in texts.intersects(source.boundingBox())):
                drop.add(id(island))
                recs["lines"].append({"g": QgsGeometry(source.constGet().exteriorRing().clone()), "v": {
                    "cad_layer": island["v"]["cad_layer"], "handle": island["v"]["handle"],
                    "color": island["v"]["color"], "entity": "HOLE", "elevation": island["v"].get("elevation")}})
        recs["polygons"] = [r for r in rows if id(r) not in drop]
        n = sum(1 for h in hatches if id(h) in drop)
        if n:
            feedback.pushInfo(tr("{n} hatches repeat an outline on their layer: each shape was imported once.").format(
                n=n))

    def _build_polygons(self, recs, per_layer, feedback):
        groups = {}
        for r in recs["lines"]:
            groups.setdefault(r["v"]["cad_layer"], []).append(r["g"])
        made = 0
        for layer, geoms in groups.items():
            lines = [QgsGeometry(g.constGet().segmentize()) if g.constGet().hasCurvedSegments() else g
                     for g in geoms]
            noded = QgsGeometry.unaryUnion(lines)
            if noded.isNull():
                continue
            poly = QgsGeometry.polygonize([noded])
            existing = [r["g"] for r in recs["polygons"] if r["v"]["cad_layer"] == layer]
            for part in poly.asGeometryCollection():
                if part.area() <= 1e-9:
                    continue
                if any(abs(part.area() - e.area()) < 1e-6 and part.equals(e) for e in existing):
                    continue
                recs["polygons"].append({"g": part, "v": {"cad_layer": layer, "handle": "", "color": None,
                                                          "source": "built from lines"}})
                made += 1
        feedback.pushInfo(tr("{n} polygons built from lines.").format(n=made))

    def _assign_labels(self, recs):
        polys = recs["polygons"]
        index = QgsSpatialIndex()
        engines = {}
        for i, r in enumerate(polys):
            f = QgsFeature(i)
            f.setGeometry(r["g"])
            index.addFeature(f)
            r["_texts"] = []
        for t in recs["texts"]:
            p = t["g"].asPoint() if not t["g"].isNull() else None
            if p is None:
                continue
            best = None
            for i in index.intersects(t["g"].boundingBox()):
                g = polys[i]["g"]
                if i not in engines:
                    eg = QgsGeometry.createGeometryEngine(g.constGet())
                    eg.prepareGeometry()
                    engines[i] = eg
                if engines[i].contains(t["g"].constGet()):
                    a = g.area()
                    if a > 0 and (best is None or a < polys[best]["g"].area()):
                        best = i
            if best is not None:
                polys[best]["_texts"].append(t["v"]["text"])
                t["v"]["in_polygon"] = True
        for r in polys:
            texts = r.pop("_texts", [])
            r["v"]["texts"] = len(texts)
            r["v"]["label"] = " | ".join(texts) if texts else None

    def _write(self, recs, attr_tags, per_layer, crs, out_path, context, feedback):
        buckets = []    # (table, display, kind, records, attribute tags)
        for kind in ORDER:
            if not recs[kind]:
                continue
            if per_layer:
                by_layer = {}
                for r in recs[kind]:
                    by_layer.setdefault(r["v"]["cad_layer"], []).append(r)
                for layer in sorted(by_layer):
                    buckets.append((f"{safe_table(layer)}_{kind}", f"{layer} - {tr(KINDS[kind][0])}", kind,
                                    by_layer[layer], attr_tags.get(layer, [])))
            else:
                buckets.append((kind, tr(KINDS[kind][0]), kind, recs[kind], attr_tags.get("", [])))
        if not buckets:
            return []          # nothing to write: whatever is at out_path stays
        had_old = os.path.exists(out_path)
        lost = {}              # table -> features the engine refused

        def complete(path):    # a write that failed on closing shows only in the file
            if feedback.isCanceled():
                raise OSError(tr("Cancelled."))
            for table, _display, count in tables:
                if _stored(path, table) != count:
                    raise OSError(tr("{file} was not written completely.").format(file=os.path.basename(path)))

        tables = []
        try:
            with safe_write.safe_output(out_path, check=complete) as out:
                self._write_tables(buckets, crs, out.tmp, context, tables, lost)
                if lost and had_old:    # a short table never replaces a good file
                    raise QgsProcessingException(tr(
                        "{n} features could not be written. The existing {file} was not changed. Choose another name "
                        "for the output.").format(n=sum(lost.values()), file=os.path.basename(out_path)))
        except OSError as e:
            raise QgsProcessingException(str(e))
        for table, n in lost.items():
            feedback.pushWarning(tr("{n} features could not be written to {table}.").format(n=n, table=table))
        return tables

    def _write_tables(self, buckets, crs, out_path, context, tables, lost):
        used = set()
        first = True
        for table, display, kind, rows, tags in buckets:
            base, k = table, 2
            while table.lower() in used:
                table = f"{base}_{k}"
                k += 1
            used.add(table.lower())
            fields = QgsFields()
            base_fields = list(BASE_FIELDS[kind])
            has_z = any(r["g"].constGet().is3D() for r in rows)
            if has_z:
                base_fields.append(("elevation", "d"))
            for name, t in base_fields:
                fields.append(QgsField(name, _TYPES[t]))
            tag_fields = {}
            if kind == "blocks":
                taken = {n.lower() for n, _ in base_fields} | {"fid"}
                for tag in tags:
                    fname = re.sub(r"[^\w]+", "_", tag, flags=re.UNICODE).strip("_") or "attr"
                    if fname.lower() in taken:
                        fname = "attr_" + fname
                    while fname.lower() in taken:
                        fname += "_"
                    taken.add(fname.lower())
                    tag_fields[tag] = fname
                    fields.append(QgsField(fname, QMetaType.Type.QString))
            geom_kind = KINDS[kind][1]
            curved = any(r["g"].constGet().hasCurvedSegments() for r in rows)
            if geom_kind == "polygon":
                multi = any(r["g"].isMultipart() for r in rows)
                wkb = (Qgis.WkbType.MultiSurface if multi else Qgis.WkbType.CurvePolygon) if curved else \
                    (Qgis.WkbType.MultiPolygon if multi else Qgis.WkbType.Polygon)
            elif geom_kind == "line":
                multi = any(r["g"].isMultipart() for r in rows)
                wkb = (Qgis.WkbType.MultiCurve if multi else Qgis.WkbType.CompoundCurve) if curved else \
                    (Qgis.WkbType.MultiLineString if multi else Qgis.WkbType.LineString)
            else:
                wkb = Qgis.WkbType.Point
            if has_z:
                wkb = QgsWkbTypes.addZ(wkb)
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "GPKG"
            opts.layerName = table
            opts.fileEncoding = "UTF-8"
            opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile if first
                                         else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer)
            writer = QgsVectorFileWriter.create(out_path, fields, wkb, crs, context.transformContext(), opts)
            if writer is None or writer.hasError():
                raise QgsProcessingException(writer.errorMessage() if writer else out_path)
            first = False
            try:
                for r in rows:
                    f = QgsFeature(fields)
                    g = r["g"]
                    if has_z and not g.constGet().is3D():
                        a = g.constGet().clone()
                        a.addZValue(0.0)
                        g = QgsGeometry(a)
                    if g.wkbType() != wkb:
                        coerced = g.coerceToType(wkb)
                        g = coerced[0] if coerced else g
                    f.setGeometry(g)
                    for name, _t in base_fields:
                        f.setAttribute(name, r["v"].get(name))
                    for tag, fname in tag_fields.items():
                        f.setAttribute(fname, r["v"].get("_attribs", {}).get(tag))
                    if not writer.addFeature(f):
                        lost[table] = lost.get(table, 0) + 1
            finally:
                del writer     # closed even when a write dies, so the half file can go
            tables.append((table, display, len(rows) - lost.get(table, 0)))
