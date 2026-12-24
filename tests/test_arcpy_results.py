r"""An arcpy script gets the result ArcGIS Pro gives, or is told that it does not (review 12-24: L19-06, -07, -08,
-11 to -17, -23, -26). Expected values are Esri's documented behaviour (the page is named at each case) or a hand
calculation; geodesic ones are checked with geographiclib or pyproj.

Run:  engine\bin\python-qgis.bat tests\test_arcpy_results.py
"""
import math
import os
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-arcres-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

import numpy as np  # noqa: E402
from osgeo import gdal, ogr, osr  # noqa: E402

from biruni import arcpy_compat  # noqa: E402

arcpy = arcpy_compat.install()
from biruni.arcpy_compat import _base  # noqa: E402
from biruni.arcpy_compat import data as D  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def case(fn):
    D.LAYERS.clear()
    arcpy.env.reset()
    arcpy.env.overwriteOutput = True
    _base.set_script_parameters(None)  # a new script run
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


def error_of(fn):
    try:
        fn()
    except (arcpy.ExecuteError, RuntimeError, TypeError, ValueError) as e:
        return str(e) or type(e).__name__
    return ""


def warnings_of(fn):
    got = []

    def hear(sev, text):
        if sev == 1:
            got.append(text)
    _base.add_handler(hear)
    try:
        fn()
    finally:
        _base.remove_handler(hear)
    return got


def sref(code):
    s = osr.SpatialReference()
    s.ImportFromEPSG(code)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


UTM = sref(32638)
ROOT = tempfile.mkdtemp(prefix="arcpy results ")
COUNTER = [0]


def folder():
    COUNTER[0] += 1
    d = os.path.join(ROOT, str(COUNTER[0]))
    os.makedirs(d)
    return d


def table(path, fields, rows, geom=ogr.wkbPoint, srs=UTM):
    """fields: [(name, type, width)], rows: [(wkt or None, [values])]"""
    ext = os.path.splitext(path)[1].lower()
    drv = ogr.GetDriverByName({".shp": "ESRI Shapefile", ".gpkg": "GPKG", ".dbf": "ESRI Shapefile"}[ext])
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE) if os.path.exists(path) else drv.CreateDataSource(path)
    lyr = ds.CreateLayer(os.path.splitext(os.path.basename(path))[0], srs if geom != ogr.wkbNone else None, geom,
                         ["ENCODING=UTF-8"] if ext in (".shp", ".dbf") else [])
    for name, t, w in fields:
        fd = ogr.FieldDefn(name, t)
        if w:
            fd.SetWidth(w)
        lyr.CreateField(fd)
    for wkt, values in rows:
        f = ogr.Feature(lyr.GetLayerDefn())
        for i, v in enumerate(values):
            if v is None:
                f.SetFieldNull(i)
            else:
                f.SetField(i, v)
        if wkt:
            f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        lyr.CreateFeature(f)
    ds = None
    return path


def rows_of(path, fields):
    with arcpy.da.SearchCursor(path, fields) as cur:
        return [tuple(r) for r in cur]


def square(x, y, s):
    return f"POLYGON(({x} {y},{x} {y + s},{x + s} {y + s},{x + s} {y},{x} {y}))"


S, I, R = ogr.OFTString, ogr.OFTInteger, ogr.OFTReal


def join_field_long_names():
    # L19-06. A shapefile cuts a field name to 10 characters; the joined values must land in that field.
    d = folder()
    t = table(os.path.join(d, "t.shp"), [("ID", I, 0)], [(f"POINT({i} 0)", [i]) for i in range(1, 4)])
    j = table(os.path.join(d, "j.gpkg"), [("ID", I, 0), ("population_total", I, 0), ("population_urban", I, 0)],
              [(None, [i, i * 100, i * 10]) for i in range(1, 4)], ogr.wkbNone)
    arcpy.management.JoinField(t, "ID", os.path.join(j, "j"), "ID", ["population_total", "population_urban"])
    names = [f.name for f in arcpy.ListFields(t)][-2:]
    check(rows_of(t, names) == [(100, 10), (200, 20), (300, 30)], f"JoinField long names: {rows_of(t, names)}")


def reclassify_integer_raster():
    # L19-07. Boundaries: desktop.arcgis.com Reclassify, "the higher end of the lower input range is inclusive".
    for dtype in (np.int32, np.uint8):
        r = arcpy.NumPyArrayToRaster(np.array([[0, 3, 5, 7, 10, 12]], dtype=dtype), arcpy.Point(0, 0), 1, 1)
        out = arcpy.sa.Reclassify(r, "VALUE", arcpy.sa.RemapRange([[0, 5, 1], [5, 10, 2]]), "NODATA")
        a = arcpy.RasterToNumPyArray(out, nodata_to_value=-1)
        check(a.tolist() == [[1, 1, 1, 2, 2, -1]], f"Reclassify {dtype.__name__}: {a.tolist()}")
    out = arcpy.sa.Reclassify(r, "VALUE", arcpy.sa.RemapValue([[0, 9], [3, "NODATA"]]))
    a = arcpy.RasterToNumPyArray(out, nodata_to_value=-1)
    check(a.tolist() == [[9, -1, 5, 7, 10, 12]], f"Reclassify RemapValue keeps the rest: {a.tolist()}")


def _cells(path):
    ds = gdal.Open(path)
    b = ds.GetRasterBand(1)
    return ds, b.ReadAsArray(), b.GetNoDataValue()


def rasterize_text_and_oid():
    # L19-08. Polygon to Raster: a string field gives an integer raster plus a string field in its table; the
    # default cell size is the shorter side of the extent / 250.
    d = folder()
    p = table(os.path.join(d, "p.shp"), [("NAME", S, 20), ("N", I, 0), ("W", I, 0), ("H", R, 0)],
              [(square(0, 0, 10), ["سكني", -9999, 2, 1.5]), (square(10, 0, 10), ["تجاري", 7, 1, 2.5]),
               (square(20, 0, 10), [None, None, 3, None])], ogr.wkbPolygon)
    out = os.path.join(d, "name.tif")
    arcpy.conversion.PolygonToRaster(p, "NAME", out, cellsize=10)
    ds, a, nd = _cells(out)
    rat = ds.GetRasterBand(1).GetDefaultRAT()
    codes = {}
    if rat is not None:
        for r in range(rat.GetRowCount()):
            codes[rat.GetValueAsInt(r, 0)] = rat.GetValueAsString(r, 1)
    got = [codes.get(int(v)) for v in a[0][:2]]
    check(got == ["سكني", "تجاري"] and a[0][2] == nd, f"text field codes: {a.tolist()} {codes}")
    for name in ("FID", "OBJECTID"):
        out = os.path.join(d, name + ".tif")
        arcpy.PolygonToRaster_conversion(p, name, out, cellsize=10)
        check(_cells(out)[1].tolist() == [[0, 1, 2]], f"{name}: {_cells(out)[1].tolist()}")
    out = os.path.join(d, "n.tif")
    arcpy.conversion.FeatureToRaster(p, "N", out, 10)
    ds, a, nd = _cells(out)
    check(a[0].tolist()[:2] == [-9999, 7] and nd != -9999 and a[0][2] == nd, f"integer field: {a.tolist()} nd={nd}")
    check(gdal.GetDataTypeName(ds.GetRasterBand(1).DataType) == "Int32", "integer field gives an integer raster")
    ds = None
    out = os.path.join(d, "h.tif")
    arcpy.conversion.PolygonToRaster(p, "H", out, cellsize=10)
    check(_cells(out)[1][0].tolist()[:2] == [1.5, 2.5], "float field")
    out = os.path.join(d, "default.tif")
    arcpy.conversion.PolygonToRaster(p, "N", out)
    check(abs(gdal.Open(out).GetGeoTransform()[1] - 10 / 250) < 1e-9, "default cell size: shorter side / 250")
    arcpy.env.cellSize = 5
    arcpy.conversion.PolygonToRaster(p, "N", out)
    check(gdal.Open(out).GetGeoTransform()[1] == 5, "env.cellSize")
    arcpy.env.cellSize = "MAXOF"
    over = table(os.path.join(d, "o.shp"), [("V", I, 0), ("PRI", I, 0)],
                 [(square(0, 0, 10), [1, 5]), (square(0, 0, 10), [2, 1])], ogr.wkbPolygon)
    out = os.path.join(d, "pri.tif")
    arcpy.conversion.PolygonToRaster(over, "V", out, "CELL_CENTER", "PRI", 10)
    check(_cells(out)[1].tolist() == [[1]], f"priority field: the larger wins {_cells(out)[1].tolist()}")
    check(error_of(lambda: arcpy.conversion.PolygonToRaster(p, "NOPE", out, cellsize=10)) != "", "unknown value field")
    w = warnings_of(lambda: arcpy.conversion.PolygonToRaster(p, "N", out, "MAXIMUM_AREA", cellsize=10))
    check(any("cell_assignment" in t for t in w), f"MAXIMUM_AREA warns: {w}")


def editor_rollback():
    # L19-11. Editor (arcpy.da): an exception in the with block discards the edits.
    d = folder()
    for name in ("e.shp", "e.gpkg"):
        p = table(os.path.join(d, name), [("V", I, 0)], [(f"POINT({i} 0)", [i]) for i in range(1, 5)])
        fc = p if name.endswith(".shp") else os.path.join(p, "e")
        before = rows_of(fc, ["OID@", "V", "SHAPE@XY"])
        try:
            with arcpy.da.Editor(d):
                with arcpy.da.UpdateCursor(fc, ["V"]) as cur:
                    for row in cur:
                        if row[0] == 1:
                            cur.deleteRow()
                        else:
                            cur.updateRow([row[0] * 100])
                with arcpy.da.InsertCursor(fc, ["V"]) as cur:
                    cur.insertRow([9])
                arcpy.management.CalculateField(fc, "V", "!V! + 1")
                raise KeyError("stop")
        except KeyError:
            pass
        after = rows_of(fc, ["OID@", "V", "SHAPE@XY"])
        check(after == before, f"{name}: rolled back after an exception {after}")
        edit = arcpy.da.Editor(d)
        edit.startEditing(False, False)
        edit.startOperation()
        arcpy.management.CalculateField(fc, "V", "!V! * 10")
        edit.stopOperation()
        edit.startOperation()
        arcpy.management.CalculateField(fc, "V", "0")
        edit.abortOperation()
        check([r[1] for r in rows_of(fc, ["OID@", "V"])] == [10, 20, 30, 40], f"{name}: abortOperation")
        edit.stopEditing(False)
        check(rows_of(fc, ["OID@", "V", "SHAPE@XY"]) == before, f"{name}: stopEditing(False)")
        with arcpy.da.Editor(d):
            arcpy.management.CalculateField(fc, "V", "!V! * 2")
        check([r[1] for r in rows_of(fc, ["OID@", "V"])] == [2, 4, 6, 8], f"{name}: a good session is saved")
    script = os.path.join(d, "s.py")
    p = table(os.path.join(d, "s.shp"), [("V", I, 0)], [("POINT(1 1)", [1])])
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(f"e = arcpy.da.Editor(r'{d}')\ne.startEditing()\n"
                 f"arcpy.management.CalculateField(r'{p}', 'V', '5')\nraise ValueError('x')\n")
    res = arcpy_compat.run_script(script)
    check(not res["ok"] and rows_of(p, ["V"]) == [(1,)], "a script that fails with an open session saves nothing")


def numpy_nulls():
    # L19-12. FeatureClassToNumPyArray: NaN for floating point, None for text, no null for integers; null_value is
    # applied before skip_nulls; a skip_nulls function receives the OID of each skipped row.
    d = folder()
    p = table(os.path.join(d, "n.gpkg"), [("I", I, 0), ("F", R, 0), ("T", S, 10), ("E", R, 0)],
              [("POINT(1 1)", [1, 1.5, "a", None]), ("POINT(2 2)", [None, None, None, None])])
    fc = os.path.join(p, "n")
    a = arcpy.da.FeatureClassToNumPyArray(fc, ["F", "T", "E"])
    check(math.isnan(a["F"][1]) and a["T"][1] == "None" and a["E"].dtype.kind == "f", f"NaN and None: {a}")
    msg = error_of(lambda: arcpy.da.FeatureClassToNumPyArray(fc, ["I"]))
    check("I" in msg and "null_value" in msg, f"a NULL integer is an error, not 0: {msg!r}")
    a = arcpy.da.TableToNumPyArray(fc, ["I", "F"], null_value=-9999)
    check(a["I"].tolist() == [1, -9999] and a["F"][1] == -9999, f"null_value: {a}")
    a = arcpy.da.TableToNumPyArray(fc, ["I", "F"], null_value={"I": -1})
    check(a["I"].tolist() == [1, -1] and math.isnan(a["F"][1]), f"null_value dict: {a}")
    seen = []
    a = arcpy.da.TableToNumPyArray(fc, ["I"], skip_nulls=lambda oid: seen.append(oid))
    check(a["I"].tolist() == [1] and len(seen) == 1, f"skip_nulls function: {a} {seen}")


def calculate_field():
    # L19-13. VB "&" joins text; Arcade Round rounds half up (developers.arcgis.com/arcade, math functions);
    # Floor/Ceil take decimal places; Text takes a number pattern.
    d = folder()
    p = table(os.path.join(d, "c.gpkg"), [("a", I, 0), ("b", I, 0), ("n", I, 0), ("x", R, 0), ("s", S, 40)],
              [("POINT(1 1)", [12, 0, None, 1234.5678, None])])
    fc = os.path.join(p, "c")

    def calc(expr, kind, field="s"):
        arcpy.management.CalculateField(fc, field, expr, kind)
        return rows_of(fc, [field])[0][0]

    for expr, want in (('[a] & [b]', "120"), ('"R & D [a]"', "R & D [a]"), ('[a] & "-" & [n]', "12-"),
                       ('[a] + [b] & "x"', "12x"), ('"say ""hi"" & go"', 'say "hi" & go')):
        got = calc(expr, "VB")
        check(got == want, f"VB {expr}: {got!r} want {want!r}")
    for expr, want in (("Round(2.5)", "3"), ("Round(-2.5)", "-2"), ("Round($feature.x, 2)", "1234.57"),
                       ("Floor($feature.x, 2)", "1234.56"), ("Ceil($feature.x, 1)", "1234.6"),
                       ("Text($feature.x, '#,###.00')", "1,234.57"), ("Text($feature.a, '000')", "012"),
                       ("Number('1,234.5', '#,###.#') * 2", "2469"), ("Text(Round(2.5))", "3")):
        got = calc(expr, "ARCADE")
        check(got in (want, want + ".0"), f"Arcade {expr}: {got!r} want {want!r}")
    check(error_of(lambda: calc("Text(Now(), 'Y-MM-DD')", "ARCADE")) != "", "an unread Text format is an error")


def rings_touching_at_a_corner():
    # L19-14. Two outer rings sharing one corner are two parts, not a shell and a hole.
    pts = lambda c: arcpy.Array([arcpy.Point(*p) for p in c])  # noqa: E731
    a = [(0, 0), (0, 10), (10, 10), (10, 0), (0, 0)]
    b = [(10, 10), (10, 20), (20, 20), (20, 10), (10, 10)]
    g = arcpy.Polygon(arcpy.Array([pts(a), pts(b)]))
    check(g.area == 200 and g.partCount == 2, f"corner touch: area {g.area}, parts {g.partCount}")
    hole = [(0, 0), (2, 5), (5, 2), (0, 0)]  # a hole whose first vertex is on the shell's corner
    g = arcpy.Polygon(arcpy.Array([pts(a), pts(hole)]))
    check(abs(g.area - (100 - 10.5)) < 1e-9 and g.partCount == 1, f"hole touching its shell: {g.area}")


def in_memory_workspace():
    # L19-15. "in_memory" and "memory" are workspaces, never a folder on disk.
    d = folder()
    os.chdir(d)
    arcpy.management.CreateFeatureclass("in_memory", "pts", "POINT", spatial_reference=32638)
    check(arcpy.Exists("in_memory\\pts") and not os.path.exists(os.path.join(d, "in_memory")), "CreateFeatureclass")
    arcpy.management.CreateTable("memory", "tbl")
    check(arcpy.Exists("memory\\tbl") and not os.path.exists(os.path.join(d, "memory")), "CreateTable")
    p = table(os.path.join(d, "m.shp"), [("V", I, 0)], [("POINT(1 1)", [1])])
    arcpy.conversion.FeatureClassToFeatureClass(p, "in_memory", "copy")
    arcpy.conversion.FeatureClassToGeodatabase([p], "in_memory")
    check(arcpy.Exists("in_memory\\copy") and arcpy.Exists("in_memory\\m")
          and not os.path.exists(os.path.join(d, "in_memory")), "conversion into in_memory")
    arcpy.management.Delete("in_memory")
    check(not arcpy.Exists("in_memory\\pts"), "Delete in_memory clears it")
    os.chdir(ROOT)


def geodesic_methods():
    # L19-16. angleAndDistanceTo / pointFromAngleAndDistance: GEODESIC distances are metres, angles from north.
    from geographiclib.geodesic import Geodesic
    wgs = arcpy.SpatialReference(4326)
    a = arcpy.PointGeometry(arcpy.Point(46.0, 24.0), wgs)
    p = a.pointFromAngleAndDistance(90, 100).firstPoint
    ref = Geodesic.WGS84.Direct(24.0, 46.0, 90, 100)
    check(abs(p.X - ref["lon2"]) < 1e-7 and abs(p.Y - ref["lat2"]) < 1e-7, f"direct 100 m east: {p.X}, {p.Y}")
    angle, dist = a.angleAndDistanceTo(arcpy.PointGeometry(arcpy.Point(46.5, 24.5), wgs))
    ref = Geodesic.WGS84.Inverse(24.0, 46.0, 24.5, 46.5)
    check(abs(dist - ref["s12"]) < 0.01 and abs(angle - ref["azi1"]) < 1e-5, f"inverse: {angle}, {dist}")
    utm = arcpy.SpatialReference(32638)
    q = arcpy.PointGeometry(arcpy.Point(500000, 2700000), utm)
    r = q.pointFromAngleAndDistance(0, 1000)
    _angle, dist = q.angleAndDistanceTo(r)
    check(abs(dist - 1000) < 0.01 and abs(r.firstPoint.Y - 2700000 - 999.6) < 0.05, f"UTM ground metres {dist}")
    angle, dist = q.angleAndDistanceTo(arcpy.PointGeometry(arcpy.Point(500003, 2700004), utm), "PLANAR")
    check(dist == 5 and abs(angle - math.degrees(math.atan2(3, 4))) < 1e-9, "PLANAR stays in map units")


def append_and_cursor_writes():
    # L19-23. Append with TEST: an error when the schemas do not match (Append tool reference, schema_type).
    d = folder()
    t = table(os.path.join(d, "t.gpkg"), [("NAME", S, 5), ("V", I, 0)], [("POINT(1 1)", ["a", 1])])
    fc = os.path.join(t, "t")
    bad = table(os.path.join(d, "bad.shp"), [("OTHER", S, 5)], [("POINT(2 2)", ["b"])])
    msg = error_of(lambda: arcpy.management.Append(bad, fc))
    check("000466" in msg and len(rows_of(fc, ["V"])) == 1, f"Append TEST with another schema: {msg!r}")
    src = table(os.path.join(d, "s.shp"), [("NAME", S, 20), ("V", S, 20)],
                [("POINT(2 2)", ["abcdefgh", "oops"]), ("POINT(3 3)", ["b", "7"])])
    w = warnings_of(lambda: arcpy.management.Append(src, fc, "NO_TEST"))
    check(any("V" in t_ and "1" in t_ for t_ in w), f"Append says which values were not written: {w}")
    check(any("NAME" in t_ for t_ in w), f"Append says which text is longer than the field: {w}")
    line = table(os.path.join(d, "l.gpkg"), [("NAME", S, 5), ("V", I, 0)],
                 [("LINESTRING(0 0,1 1)", ["l", 2])], ogr.wkbLineString)
    n = len(rows_of(fc, ["V"]))
    msg = error_of(lambda: arcpy.management.Append(os.path.join(line, "l"), fc, "NO_TEST"))
    check(msg != "" and len(rows_of(fc, ["V"])) == n, f"a line is not appended to points: {msg!r}")

    def insert():
        with arcpy.da.InsertCursor(fc, ["NAME"]) as cur:
            cur.insertRow(["much too long"])
    check(error_of(insert) != "" and len(rows_of(fc, ["V"])) == n, "InsertCursor refuses a text that does not fit")


def frequency_unknown_field():
    # L19-26. A field that does not exist is error 000728, not a shorter list.
    d = folder()
    p = table(os.path.join(d, "f.shp"), [("K", S, 5), ("V", I, 0)], [("POINT(1 1)", ["a", 1])])
    for args in ((["Knd"], None), (["K"], ["Vv"])):
        msg = error_of(lambda: arcpy.analysis.Frequency(p, os.path.join(d, "out.dbf"), *args))
        check("000728" in msg and not os.path.exists(os.path.join(d, "out.dbf")), f"Frequency {args}: {msg!r}")


def ignored_arguments():
    # L19-17. An argument that changes the result in Pro and is not carried out is named in a warning, once.
    d = folder()
    p = table(os.path.join(d, "p.shp"), [("V", I, 0)], [("POINT(1 1)", [2]), ("POINT(5 5)", [1])])
    out = os.path.join(d, "o.shp")
    area = _area(d)
    w = warnings_of(lambda: [arcpy.analysis.Clip(p, area, out, "5 Meters") for _ in range(2)])
    check(sum("cluster_tolerance" in t for t in w) == 1, f"once per tool and argument: {w}")
    w = warnings_of(lambda: arcpy.conversion.ExportFeatures(p, out, field_mapping="x"))
    check(any("field_mapping" in t and "ExportFeatures" in t for t in w), f"field_mapping: {w}")
    w = warnings_of(lambda: arcpy.conversion.ExportFeatures(p, out))
    check(w == [], f"nothing to say for defaults: {w}")
    arcpy.conversion.ExportFeatures(p, out, sort_field="V ASCENDING")
    check(rows_of(out, ["V"]) == [(1,), (2,)], f"sort_field is carried out: {rows_of(out, ['V'])}")
    w = warnings_of(lambda: setattr(arcpy.env, "extent", "0 0 1 1"))
    check(any("extent" in t for t in w), f"env.extent: {w}")
    with arcpy.da.SearchCursor(p, ["V"]):
        pass
    w = warnings_of(lambda: arcpy.da.SearchCursor(p, ["V"], datum_transformation="x"))
    check(any("datum_transformation" in t for t in w), f"cursor argument: {w}")
    r = arcpy.NumPyArrayToRaster(np.ones((3, 3)), arcpy.Point(500000, 2700000), 10, 10)
    w = warnings_of(lambda: arcpy.sa.Slope(r, z_unit="FOOT"))
    check(any("z_unit" in t for t in w), f"sa argument: {w}")
    q = table(os.path.join(d, "q.shp"), [("V", I, 0)], [("POINT(0 0)", [1])])
    arcpy.analysis.Near(q, _other(d), distance_unit="Kilometers")
    check(abs(rows_of(q, ["NEAR_DIST"])[0][0] - 1.0) < 1e-9, f"Near distance_unit: {rows_of(q, ['NEAR_DIST'])}")
    g = table(os.path.join(d, "g.shp"), [("V", I, 0)], [("POINT(46 24)", [1])], srs=sref(4326))
    w = warnings_of(lambda: arcpy.analysis.Near(g, g, method="GEODESIC"))
    check(any("method" in t for t in w), f"Near method: {w}")
    xl = os.path.join(d, "x.xlsx")
    ds = ogr.GetDriverByName("XLSX").CreateDataSource(xl)
    lyr = ds.CreateLayer("s")
    lyr.CreateField(ogr.FieldDefn("Field1", S))
    lyr.CreateField(ogr.FieldDefn("Field2", S))
    for a, b in (("title", "x"), ("code", "qty"), ("A1", "3")):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField(0, a)
        f.SetField(1, b)
        lyr.CreateFeature(f)
    ds = None
    # the writer keeps no header for its default names: the sheet is title x / code qty / A1 3
    t = os.path.join(d, "t.dbf")
    arcpy.conversion.ExcelToTable(xl, t, "s", field_names_row=2)
    check(rows_of(t, ["code", "qty"]) == [("A1", 3)], f"ExcelToTable header row: {rows_of(t, ['code', 'qty'])}")


def ignored_table_and_add_to_map():
    # every argument named in the table exists, and env.addOutputsToMap=False keeps outputs off the map
    import inspect

    from biruni.arcpy_compat import ignored
    for name, rules in ignored.RULES.items():
        head, _, tail = name.rpartition(".")
        if head == "Geometry":
            fn = getattr(arcpy.Geometry, tail) if tail != "densify" else arcpy.Polyline.densify
        elif head == "mp.Map":
            fn = arcpy.mp.Map.addLayer if hasattr(arcpy.mp, "Map") else None
        else:
            fn = getattr(getattr(arcpy, head), tail)
        if fn is None:
            continue
        fn = fn.__init__ if inspect.isclass(fn) else fn
        missing = [a for a in rules if a not in inspect.signature(fn).parameters]
        check(not missing, f"rules of {name}: {missing}") if missing else None
    d = folder()
    p = table(os.path.join(d, "p.shp"), [("V", I, 0)], [("POINT(1 1)", [1])])
    script = os.path.join(d, "s.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(f"arcpy.env.addOutputsToMap = False\narcpy.management.CopyFeatures(r'{p}', r'{d}\\c.shp')\n")
    res = arcpy_compat.run_script(script)
    check(res["ok"] and len(res["created"]) == 1 and res["to_map"] == [], f"addOutputsToMap: {res}")
    r = arcpy.NumPyArrayToRaster(np.ones((3, 3), np.int32), arcpy.Point(500000, 2700000), 10, 10)
    w = warnings_of(lambda: arcpy.conversion.RasterToPolygon(r, os.path.join(d, "poly.shp")))
    check(any("simplify" in m for m in w), f"RasterToPolygon default smoothing is said: {w}")


def _area(d):
    return table(os.path.join(d, "area.shp"), [], [(square(0, 0, 100), [])], ogr.wkbPolygon)


def _other(d):
    return table(os.path.join(d, "other.shp"), [], [("POINT(1000 0)", [])])


def speed_20000_rows():
    d = folder()
    n = 20000
    p = table(os.path.join(d, "big.gpkg"), [("ID", I, 0), ("V", R, 0)],
              [(f"POINT({i % 200} {i // 200})", [i, i * 0.5]) for i in range(n)])
    fc = os.path.join(p, "big")
    t0 = time.time()
    with arcpy.da.Editor(d):
        arcpy.management.CalculateField(fc, "V", "!V! + 1")
    arcpy.da.FeatureClassToNumPyArray(fc, ["ID", "V"])
    arcpy.management.CopyFeatures(fc, os.path.join(d, "copy.shp"))
    arcpy.management.Append(fc, os.path.join(d, "copy.shp"), "NO_TEST")
    arcpy.management.JoinField(os.path.join(d, "copy.shp"), "ID", fc, "ID", ["V"])
    print(f"20,000 rows: {time.time() - t0:.1f} s")
    check(time.time() - t0 < 120, "20,000 rows in good time")


for fn in (join_field_long_names, reclassify_integer_raster, rasterize_text_and_oid, editor_rollback, numpy_nulls,
           calculate_field, rings_touching_at_a_corner, in_memory_workspace, geodesic_methods,
           append_and_cursor_writes, frequency_unknown_field, ignored_arguments,
           ignored_table_and_add_to_map, speed_20000_rows):
    case(fn)

print(f"\n{len(failures)} failure(s)")
for f in failures:
    print("  " + f)
sys.stdout.flush()
os._exit(1 if failures else 0)
