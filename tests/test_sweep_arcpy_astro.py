r"""Sweep of review 12-24, part 4: the astrolabe's split and undo, the charter with no layer and its counts, and the
small arcpy leftovers (L19-09, L19-25, L19-27 to L19-30, the slope arguments of L18-17).

Run:  engine\bin\python-qgis.bat tests\test_sweep_arcpy_astro.py
"""
import os
import sys
import tempfile
import traceback
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-sweep-arcpy-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer)  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()

import numpy as np  # noqa: E402
from osgeo import gdal, osr  # noqa: E402

from biruni import arcpy_compat  # noqa: E402

failures = []
work = tempfile.mkdtemp(prefix="biruni arcpy كنس ")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def case(fn):
    QgsProject.instance().removeAllMapLayers()
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


def memory(uri, wkts, name="m"):
    lyr = QgsVectorLayer(uri, name, "memory")
    feats = []
    for i, wkt in enumerate(wkts):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes([i + 1][:len(lyr.fields())])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


# ---- astrolabe ------------------------------------------------------------------------------------------------------
def split_into_a_single_part_layer():
    from biruni.astrolabe.layers import commit

    path = os.path.join(work, "one.gpkg")
    from qgis.core import QgsVectorFileWriter

    src = memory("Polygon?crs=EPSG:32638&field=no:integer",
                 ["Polygon((0 0, 30 0, 30 30, 0 30, 0 0))"])
    options = QgsVectorFileWriter.SaveVectorOptions()
    QgsVectorFileWriter.writeAsVectorFormatV3(src, path, QgsProject.instance().transformContext(), options)
    lyr = QgsVectorLayer(path, "parcels", "ogr")
    QgsProject.instance().addMapLayer(lyr)
    fid = next(lyr.getFeatures()).id()
    geom = QgsGeometry.fromWkt("MultiPolygon(((0 0, 10 0, 10 30, 0 30, 0 0)), ((20 0, 30 0, 30 30, 20 30, 20 0)))")
    out = types.SimpleNamespace(changed=[types.SimpleNamespace(layer=lyr.id(), fid=fid, geom=geom, attrs=None)],
                                added=[], made=False, last=[], sel=None, target_layers=[])
    source = types.SimpleNamespace(project=QgsProject.instance(), crs=lyr.crs())
    commit([{"v": "split"}], [out], source, None, None)
    parts = [f.geometry().isMultipart() and len(f.geometry().asGeometryCollection()) > 1 for f in lyr.getFeatures()]
    ok = lyr.commitChanges()
    check(ok, f"a split that leaves two pieces can be saved: {lyr.commitErrors() if not ok else ''}")
    check(lyr.featureCount() == 2 and not any(parts), f"each piece is its own feature: {lyr.featureCount()}")
    check(sum(f.geometry().area() for f in lyr.getFeatures()) == 600, "no piece is lost")


def undo_only_the_command():
    from biruni.astrolabe.controller import Astrolabe
    from biruni.astrolabe import controller

    lyr = memory("Point?crs=EPSG:32638&field=no:integer", ["Point(0 0)"])
    lyr.startEditing()
    cls = next(v for v in vars(controller).values() if isinstance(v, type) and hasattr(v, "undo_last"))
    said = []
    me = types.SimpleNamespace(last_result=None, _message=lambda text, *a, **k: said.append(text))

    def command():
        lyr.beginEditCommand("Astrolabe")
        lyr.addFeature(QgsFeature(lyr.fields()))
        lyr.endEditCommand()
        result = {"layers": [], "edited": [lyr]}
        if hasattr(cls, "_remember"):
            cls._remember(me, result)
        else:
            me.last_result = result

    command()
    cls.undo_last(me)
    check(lyr.featureCount() == 1 and not said, "Undo takes the command back")

    command()
    lyr.beginEditCommand("mine")
    lyr.addFeature(QgsFeature(lyr.fields()))
    lyr.endEditCommand()
    cls.undo_last(me)
    check(lyr.featureCount() == 3 and said, f"Undo does not take back what the user did after: {lyr.featureCount()}")

    lyr.rollBack()
    lyr.startEditing()
    del said[:]
    command()
    lyr.undoStack().undo()              # the user takes the command back with Ctrl+Z, then edits
    lyr.beginEditCommand("mine")
    lyr.addFeature(QgsFeature(lyr.fields()))
    lyr.endEditCommand()
    cls.undo_last(me)
    check(lyr.featureCount() == 2 and said, f"an edit that replaced the command is kept: {lyr.featureCount()}")
    lyr.rollBack()
    del Astrolabe


# ---- charter --------------------------------------------------------------------------------------------------------
def charter_with_no_layer():
    from biruni.charter import dialog as cw

    said = []
    win = types.SimpleNamespace(say=lambda t, **k: said.append(t), save_all=lambda: None, ask=False)
    me = types.SimpleNamespace(layer=None, win=win, charter={}, lists={}, save=lambda: None,
                               _path=lambda *a, **k: os.path.join(work, "x.json"))
    for fn in (cw.RulesPage.count, cw.SharePage.export, cw.SharePage.save_phone_form, cw.SharePage.use_phone_form):
        del said[:]
        try:
            fn(me)
            check(bool(said) and "layer" in said[0].lower(), f"{fn.__qualname__} asks for a layer: {said}")
        except Exception as e:  # noqa: BLE001
            check(False, f"{fn.__qualname__} with no layer: {type(e).__name__}: {e}")
    check(not os.path.exists(os.path.join(work, "x.json")), "nothing is written")


def charter_counts_past_the_list():
    from biruni.charter import health as ch

    check_ = types.SimpleNamespace(id="a", field="f", title="t", level="error", kind="rule")
    item = ch.HealthItem(check_)
    for i in range(ch.MAX_FIDS + 7):
        ch.note(item, i)
    check(item.count == ch.MAX_FIDS + 7 and len(item.fids) == ch.MAX_FIDS,
          f"the count goes past the {ch.MAX_FIDS} features that are listed: {item.count}")


# ---- arcpy ----------------------------------------------------------------------------------------------------------
def raster(name, epsg, x0, y0, cell, arr):
    path = os.path.join(work, name)
    bands = arr.shape[0] if arr.ndim == 3 else 1
    ds = gdal.GetDriverByName("GTiff").Create(path, arr.shape[-1], arr.shape[-2], bands, gdal.GDT_Float32)
    ds.SetGeoTransform((x0, cell, 0, y0, 0, -cell))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    for b in range(bands):
        ds.GetRasterBand(b + 1).WriteArray(arr[b] if arr.ndim == 3 else arr)
    ds = None
    return path


def cursor_in_another_system():
    arcpy.management.CreateFeatureclass(work, "pts.shp", "POINT", spatial_reference=arcpy.SpatialReference(32638))
    path = os.path.join(work, "pts.shp")
    with arcpy.da.InsertCursor(path, ["SHAPE@XY"]) as c:
        c.insertRow([(500000.0, 2700000.0)])
    wgs = arcpy.SpatialReference(4326)
    for token in ("SHAPE@XY", "SHAPE@X", "SHAPE@Y"):
        with arcpy.da.UpdateCursor(path, [token], spatial_reference=wgs) as c:
            for row in c:
                c.updateRow(row)
        with arcpy.da.SearchCursor(path, ["SHAPE@XY"]) as c:
            x, y = next(iter(c))[0]
        check(abs(x - 500000) < 0.01 and abs(y - 2700000) < 0.01,
              f"{token} read in degrees and written back stays in place: {x:.3f}, {y:.3f}")


def every_part_of_a_line():
    line = arcpy.Polyline(arcpy.Array([arcpy.Array([arcpy.Point(0, 0), arcpy.Point(10, 0)]),
                                       arcpy.Array([arcpy.Point(100, 0), arcpy.Point(110, 0)])]))
    p = line.positionAlongLine(15).firstPoint
    check((p.X, p.Y) == (105, 0), f"15 m along the two parts is in the second: {p.X}")
    check(line.positionAlongLine(0.5, True).firstPoint.X == 10, "half way is the end of the first part, not the gap")
    _pt, along, dist, _right = line.queryPointAndDistance(arcpy.Point(105, 1))
    check(abs(along - 15) < 1e-9 and abs(dist - 1) < 1e-9, f"the nearest point is found on any part: {along}, {dist}")
    seg = line.segmentAlongLine(5, 15)
    check(seg.partCount == 2 and abs(seg.length - 10) < 1e-9,
          f"a piece across two parts has no line over the gap: {seg.partCount} parts, {seg.length}")


def clip_by_a_raster_in_another_system():
    big = raster("big.tif", 32638, 500000, 2701000, 10, np.ones((100, 100), "float32"))
    to = osr.CoordinateTransformation(*[_srs(c) for c in (32638, 4326)])
    lon, lat, _ = to.TransformPoint(500200, 2700800)
    small = raster("small_deg.tif", 4326, lon, lat, 0.0001, np.ones((20, 20), "float32"))
    out = os.path.join(work, "clipped.tif")
    arcpy.management.Clip(big, "#", out, small)
    ds = gdal.Open(out)
    gt, w = ds.GetGeoTransform(), ds.RasterXSize
    check(400000 < gt[0] < 600000 and 10 <= w <= 40,
          f"the template's area is taken in the raster's system: {gt[0]}, {w}")


def _srs(code):
    s = osr.SpatialReference()
    s.ImportFromEPSG(code)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def raster_bands_and_windows():
    two = raster("two.tif", 32638, 500000, 2700040, 10, np.stack([np.full((4, 4), 1.0), np.full((4, 4), 2.0)]))
    said = []
    from biruni.arcpy_compat import _base

    _base.WARNED.clear()
    handler = lambda severity, text: said.append(text)  # noqa: E731
    _base.add_handler(handler)
    try:
        arcpy.sa.Raster(two) * 2
    finally:
        _base.remove_handler(handler) if hasattr(_base, "remove_handler") else None
    said = said or [m for m in str(arcpy.GetMessages()).splitlines()]
    check(any("band" in t.lower() for t in said), f"raster math says that only band 1 is used: {said}")

    rows = np.repeat(np.arange(4, dtype="float32")[:, None], 4, axis=1)     # row 0 is the top one
    path = raster("rows.tif", 32638, 500000, 2700040, 10, rows)
    got = arcpy.RasterToNumPyArray(path, arcpy.Point(500000, 2700020))
    check(got.shape == (2, 4) and got[-1, 0] == 1, f"from a lower left corner only the rows above it: {got.tolist()}")


def words_in_a_condition():
    arcpy.management.CreateFeatureclass(work, "names.shp", "POINT", spatial_reference=arcpy.SpatialReference(32638))
    path = os.path.join(work, "names.shp")
    arcpy.management.AddField(path, "name", "TEXT")
    with arcpy.da.InsertCursor(path, ["name"]) as c:
        for n in ("[A]", "A", "OID", "it's [B]"):
            c.insertRow([n])
    for where, want in (("name = '[A]'", "[A]"), ("name = 'OID'", "OID"), ("\"name\" = 'it''s [B]'", "it's [B]"),
                        ("[name] = 'A'", "A")):
        got = [r[0] for r in arcpy.da.SearchCursor(path, ["name"], where)]
        check(got == [want], f"{where}: the words inside quotes are not rewritten: {got}")


def helper_modules_are_read_again():
    folder = os.path.join(work, "scripts")
    os.makedirs(folder, exist_ok=True)

    def write(name, text):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    write("main.py", "import arcpy\nimport my_helper_7e\nprint(my_helper_7e.VALUE)\n")
    sys.dont_write_bytecode = True
    got = []
    for value in ("first", "second"):
        write("my_helper_7e.py", f"VALUE = '{value}'\n")
        arcpy_compat.run_script(os.path.join(folder, "main.py"), [], lambda s, t: got.append(t), workspace=work)
    check([t for t in got if t in ("first", "second")] == ["first", "second"],
          f"a changed helper module is read again on the next run: {got}")


def temporary_copies_stay_out_of_the_map():
    from biruni.arcpy_compat import _base, data as D

    arcpy.management.CreateFeatureclass(work, "pins.shp", "POINT", spatial_reference=arcpy.SpatialReference(32638))
    with arcpy.da.InsertCursor(os.path.join(work, "pins.shp"), ["SHAPE@XY"]) as c:
        for x in (1.0, 2.0):
            c.insertRow([(x, x)])
    arcpy.management.MakeFeatureLayer(os.path.join(work, "pins.shp"), "pins", "FID < 1")
    del _base.CREATED[:]
    path, _name = D.materialize("pins")
    check(os.path.exists(path) and not _base.CREATED, f"a working copy is not an output for the map: {_base.CREATED}")


def slope_arguments_are_named():
    from biruni.arcpy_compat import _base

    dem = raster("dem.tif", 32638, 500000, 2700040, 10, np.arange(16, dtype="float32").reshape(4, 4))
    for tool, kw in (("Slope", {"z_unit": "FOOT"}), ("Aspect", {"method": "GEODESIC"})):
        said = []
        _base.WARNED.clear()
        handler = lambda severity, text: said.append(text)  # noqa: E731
        _base.add_handler(handler)
        getattr(arcpy.ddd, tool)(dem, os.path.join(work, tool + ".tif"), **kw)
        said = said or str(arcpy.GetMessages()).splitlines()
        check(any(next(iter(kw)) in t for t in said), f"ddd.{tool} says that {next(iter(kw))} is not applied: {said}")


for fn in (split_into_a_single_part_layer, undo_only_the_command, charter_with_no_layer,
           charter_counts_past_the_list):
    print(f"== {fn.__name__}", flush=True)
    case(fn)

arcpy = arcpy_compat.install()
arcpy.env.workspace = work
arcpy.env.overwriteOutput = True
for fn in (cursor_in_another_system, every_part_of_a_line, clip_by_a_raster_in_another_system,
           raster_bands_and_windows, words_in_a_condition, temporary_copies_stay_out_of_the_map,
           slope_arguments_are_named):
    print(f"== {fn.__name__}", flush=True)
    case(fn)
arcpy_compat.uninstall()
print("== helper_modules_are_read_again", flush=True)
case(helper_modules_are_read_again)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures)))
QgsProject.instance().removeAllMapLayers()
sys.stdout.flush()
app.exitQgis()
sys.exit(1 if failures else 0)
