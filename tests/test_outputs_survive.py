r"""A writer never destroys the old result before the new one is proven (review 12-24: D-01, L02-1, G1-03, G1-04,
G1-09, G1-14, D-07, D-15).

Run:  engine\bin\python-qgis.bat tests\test_outputs_survive.py [export|gdb|arcgis|shparc|cad|dxf|indoor ...]
"""
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
import weakref
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-outputs-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransformContext,  # noqa: E402
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProcessingFeedback, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
import processing  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni ملف #")
prj = QgsProject.instance()


def folder(name):
    d = os.path.join(work, name)
    os.makedirs(d, exist_ok=True)
    return d


def mem(name, n=3, geom="Point", extra=""):
    m = QgsVectorLayer(f"{geom}?crs=EPSG:32638&field=name:string&field=v:integer{extra}" if geom != "None"
                       else f"None?field=name:string&field=v:integer{extra}", name, "memory")
    fs = []
    for i in range(n):
        f = QgsFeature(m.fields())
        if geom == "Point":
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + i, 2700000 + i % 3)))
        f.setAttributes([f"p{i}", i] + [f"x{i // 100}"] * (len(m.fields()) - 2))
        fs.append(f)
    m.dataProvider().addFeatures(fs)
    m.updateExtents()
    return m


def save(layer, path, driver="GPKG", table=None):
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = driver
    if table:
        o.layerName = table
    if os.path.exists(path) and table:
        o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsCoordinateTransformContext(), o)
    assert err == QgsVectorFileWriter.WriterError.NoError, msg
    return path


def count(path):
    """Features stored, read with GDAL so that nothing stays open."""
    from osgeo import gdal

    file, _sep, table = path.partition("|layername=")
    with gdal.ExceptionMgr(useExceptions=False):
        ds = gdal.OpenEx(file, gdal.OF_VECTOR)
        if ds is None:
            return -1
        lyr = ds.GetLayerByName(table) if table else ds.GetLayer(0)
        n = lyr.GetFeatureCount() if lyr is not None else -1
        ds = None
    return n


def litter(d):
    return [n for n in os.listdir(d) if n.startswith(".biruni")]


class Log(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushInfo(self, t):  # noqa: N802
        self.lines.append(t)

    def pushWarning(self, t):  # noqa: N802
        self.lines.append(t)

    def reportError(self, t, fatal=False):  # noqa: N802
        self.lines.append(t)

    def text(self):
        return "\n".join(self.lines)


def run(alg, params, feedback=None):
    """-> (result or None, error text, log)"""
    fb = feedback or Log()
    ctx = QgsProcessingContext()
    ctx.setProject(prj)
    try:
        return processing.run(alg, params, context=ctx, feedback=fb), "", fb.text()
    except Exception as e:  # noqa: BLE001
        return None, str(e), fb.text()


class Failing:
    """QgsVectorFileWriter whose writeAsVectorFormatV3 dies half way (a full disk) for the layers ``which`` picks."""

    def __init__(self, module, which=lambda layer: True):
        self.module, self.which = module, which

    def __enter__(self):
        real, which = QgsVectorFileWriter, self.which

        class Writer(real):
            @staticmethod
            def writeAsVectorFormatV3(layer, path, tc, opts):  # noqa: N802
                if not which(layer):
                    return real.writeAsVectorFormatV3(layer, path, tc, opts)
                if not os.path.isdir(path) and not path.endswith(".gdb"):
                    with open(path, "wb") as f:
                        f.write(b"half")
                return real.WriterError.ErrFeatureWriteFailed, "disk full", "", ""

        self.module.QgsVectorFileWriter = Writer
        return self

    def __exit__(self, *exc):
        self.module.QgsVectorFileWriter = QgsVectorFileWriter


# ---- Export Layers to a folder (D-01) --------------------------------------------------------------------------
FORMAT = {"GPKG": 0, "SHP": 1, "GeoJSON": 2, "KML": 3, "CSV": 4, "XLSX": 5, "DXF": 6, "GDB": 7}


def export(layers, out, fmt, **kw):
    return run("biruni:exportlayers", {"LAYERS": layers, "FORMAT": FORMAT[fmt], "SELECTED": False, "FOLDER": out}, **kw)


def test_export():
    import importlib

    el = importlib.import_module("biruni.algorithms.export_layers")
    # the geodatabase in the folder holds the very data being exported
    d = folder("own")
    gdb = os.path.join(d, "export.gdb")
    save(mem("survey", 50), gdb, "OpenFileGDB", "survey")
    lyr = prj.addMapLayer(QgsVectorLayer(gdb + "|layername=survey", "survey", "ogr"))
    res, err, log = export([lyr.id()], d, "GDB")
    check(res is None and count(gdb + "|layername=survey") == 50,
          f"GDB: the open map's own geodatabase is refused and stays whole ({count(gdb)}; {err[:80]})")
    prj.removeAllMapLayers()
    # an older delivery in the folder
    for fmt, ext in (("GDB", "gdb"), ("GPKG", "gpkg")):
        d = folder("older " + ext)
        old = os.path.join(d, f"export.{ext}")
        save(mem("old_work", 40), old, "OpenFileGDB" if fmt == "GDB" else "GPKG", "old_work")
        res, err, log = export([mem("new_work", 3)], d, fmt)
        prev = os.path.join(d, f"export (previous).{ext}")
        check(res is not None and count(old + "|layername=new_work") == 3 and count(prev + "|layername=old_work") == 40
              and os.path.basename(prev) in log and not litter(d),
              f"{fmt}: the earlier delivery is kept as export (previous).{ext} and the log says so ({err[:80]})")
        # one layer fails: the old container stays
        with Failing(el, lambda x: x.name() == "bad"):
            res, err, log = export([mem("good", 5), mem("bad", 5)], d, fmt)
        check(res is None and count(old + "|layername=new_work") == 3 and "bad" in err and not litter(d),
              f"{fmt}: a failed layer keeps the old file and is named ({err[:120]})")
        # cancel
        fb = Log()

        def stop(_v, fb=fb):
            fb.cancel()

        fb.progressChanged.connect(stop)
        res, err, log = export([mem("a", 5), mem("b", 5)], d, fmt, feedback=fb)
        check(count(old + "|layername=new_work") == 3 and not litter(d), f"{fmt}: Cancel keeps the old file")
    # one file per layer: a layer that fails leaves its old file alone
    for fmt, ext, driver in (("SHP", "shp", "ESRI Shapefile"), ("GeoJSON", "geojson", "GeoJSON"),
                             ("KML", "kml", "KML"), ("CSV", "csv", "CSV"), ("XLSX", "xlsx", "XLSX")):
        d = folder("per " + ext)
        export([mem("roads", 4), mem("poles", 2)], d, fmt)
        with open(os.path.join(d, f"roads.{ext}"), "rb") as f:
            before = f.read()
        with Failing(el, lambda x: x.name() == "roads"):
            res, err, log = export([mem("roads", 9), mem("poles", 6)], d, fmt)
        with open(os.path.join(d, f"roads.{ext}"), "rb") as f:
            after = f.read()
        check(res is not None and before == after and "roads" in log and not litter(d),
              f"{fmt}: a failed layer keeps its old file, the others are written ({err[:100]})")
        res, err, log = export([mem("roads", 9), mem("poles", 6)], d, fmt)
        check(res is not None and os.path.exists(os.path.join(d, f"roads (previous).{ext}")) and "(previous)" in log
              and not litter(d), f"{fmt}: the replaced file is kept and logged ({err[:100]})")
    # a layer of the map reads one of the per-layer files (a different layer is being exported under that name)
    d = folder("loaded shp")
    p = os.path.join(d, "roads.shp")
    save(mem("roads", 7), p, "ESRI Shapefile")
    prj.addMapLayer(QgsVectorLayer(p, "as delivered", "ogr"))
    res, err, log = export([mem("aaa", 1), mem("roads", 2)], d, "SHP")
    check(res is None and count(p) == 7 and not os.path.exists(os.path.join(d, "aaa.shp")),
          f"SHP: a file the map reads is refused before anything is written ({err[:80]})")
    prj.removeAllMapLayers()
    # tables have no .shp; a table named like a shapefile in the folder must not take its attributes
    d = folder("tables")
    export([mem("parcels", 6)], d, "SHP")
    res, err, log = export([mem("parcels", 2, "None")], d, "SHP")
    check(res is not None and count(os.path.join(d, "parcels.shp")) == 6 and count(os.path.join(d, "parcels_2.dbf")) == 2,
          f"SHP: a table beside a shapefile of its name gets its own name ({err[:100]})")
    res, err, log = export([mem("owners", 2, "None")], d, "SHP")
    res, err, log = export([mem("owners", 3, "None")], d, "SHP")
    check(res is not None and count(os.path.join(d, "owners.dbf")) == 3 and not litter(d),
          f"SHP: a table is exported again over its old file ({err[:120]})")
    # DXF
    d = folder("dxf export")
    dxf = os.path.join(d, "export.dxf")
    with open(dxf, "w") as f:
        f.write("yesterday's drawing")
    a = prj.addMapLayer(mem("pts", 4))
    res, err, log = export([a.id()], d, "DXF")
    prev = os.path.join(d, "export (previous).dxf")
    check(res is not None and os.path.getsize(dxf) > 500 and os.path.exists(prev) and "(previous)" in log
          and not litter(d), f"DXF: the earlier drawing is kept ({err[:100]})")
    prj.removeAllMapLayers()


# ---- Export Layers to File Geodatabase (D-07) ------------------------------------------------------------------
def test_gdb():
    from biruni import export_gdb

    d = folder("delivery")
    gdb = os.path.join(d, "delivery.gdb")
    export_gdb.export_layers_to_gdb([mem("parcels", 10), mem("roads", 4)], gdb)
    missing = QgsVectorLayer(os.path.join(d, "gone.shp"), "gone", "ogr")
    rep = export_gdb.export_layers_to_gdb([mem("parcels", 2), missing], gdb)
    check(count(gdb + "|layername=parcels") == 10 and count(gdb + "|layername=roads") == 4 and not litter(d),
          "a re-export with a missing layer leaves the complete old geodatabase")
    res, err, log = run("biruni:exportgdb", {"LAYERS": [mem("parcels", 2)], "OUTPUT": gdb})
    check(res is not None and count(gdb + "|layername=parcels") == 2, f"a complete re-export replaces it ({err[:80]})")
    del rep
    new = os.path.join(d, "first.gdb")
    rep = export_gdb.export_layers_to_gdb([mem("parcels", 2), missing], new)
    check(count(new + "|layername=parcels") == 2 and rep.skipped, "with no old geodatabase the good layers are written")
    lyr = prj.addMapLayer(QgsVectorLayer(gdb + "|layername=parcels", "parcels", "ogr"))
    res, err, log = run("biruni:exportgdb", {"LAYERS": [mem("other", 2)], "OUTPUT": gdb})
    check(res is None and count(gdb + "|layername=parcels") == 2 and "open in this map" in err,
          f"a geodatabase the map reads is refused in words ({err[:100]})")
    del lyr
    prj.removeAllMapLayers()
    # the dialog says which layer failed and that the old file stayed
    from qgis.PyQt.QtWidgets import QMessageBox

    prj.addMapLayer(mem("parcels", 7))
    prj.addMapLayer(mem("bad", 7))
    real = export_gdb.QMessageBox.question
    export_gdb.QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
    dlg = export_gdb.ExportGdbDialog()
    dlg.out_edit.setText(gdb)
    with Failing(export_gdb, lambda x: x.name() == "bad"):
        dlg.start_export()
        for _i in range(600):
            app.processEvents()
            if dlg._task is None:
                break
            time.sleep(0.05)
    export_gdb.QMessageBox.question = real
    check(count(gdb + "|layername=parcels") == 2 and "was not changed" in dlg.status.text() and "bad" in dlg.status.text(),
          f"the dialog names the failed layer and keeps the old file ({dlg.status.text()[:90]})")
    prj.removeAllMapLayers()


# ---- Save to ArcGIS Pro (L02-1) --------------------------------------------------------------------------------
def connections(path):
    """[(dataset, database folder or file)] of the data connections of a .aprx / .mapx."""
    docs = []
    if path.endswith(".aprx"):
        with zipfile.ZipFile(path) as z:
            docs = [json.loads(z.read(n)) for n in z.namelist() if n.endswith(".json")]
    else:
        with open(path, encoding="utf-8") as f:
            docs = [json.load(f)]
    out, todo = [], list(docs)
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            if x.get("type") == "CIMStandardDataConnection":
                db = x["workspaceConnectionString"].split("DATABASE=")[1]
                out.append((x["dataset"], os.path.normpath(os.path.join(os.path.dirname(path), db))))
            todo += list(x.values())
        elif isinstance(x, list):
            todo += x
    return sorted(out)


def whole(path):
    """Every connection of the document finds its data."""
    c = connections(path)
    return bool(c) and all(count(f"{db}|layername={ds.replace('main.', '')}") > 0 for ds, db in c)


def test_arcgis():
    from biruni.arcgis import writer

    d = folder("pro")
    doc = os.path.join(d, "job.aprx")
    data = os.path.join(d, "job_data.gdb")
    prj.addMapLayer(mem("survey", 3))
    writer.write_aprx(doc, prj, copy_data=True)
    check(whole(doc) and count(data + "|layername=survey") == 3, "first save: data in job_data.gdb")
    # again, from the same session: the old geodatabase is replaced, one previous copy stays
    prj.addMapLayer(mem("marks", 2))
    rep = writer.write_aprx(doc, prj, copy_data=True)
    check(whole(doc) and len(connections(doc)) == 2 and not litter(d)
          and count(os.path.join(d, "job_data (previous).gdb") + "|layername=survey") == 3,
          "second save from the same session: rebuilt, the previous one kept")
    # the normal loop: the map now reads job_data.gdb, gets one more temporary layer and is saved over itself
    prj.removeAllMapLayers()
    a = prj.addMapLayer(QgsVectorLayer(data + "|layername=survey", "survey", "ogr"))
    list(a.getFeatures())
    prj.addMapLayer(mem("extra", 5))
    try:
        rep = writer.write_aprx(doc, prj, copy_data=True)
        err = ""
    except Exception as e:  # noqa: BLE001
        err = repr(e)
    check(not err and count(data + "|layername=survey") == 3, f"the geodatabase the map reads is left whole {err[:100]}")
    check(not err and whole(doc) and len(connections(doc)) == 2, f"the saved project opens with every layer ({connections(doc)})")
    second = os.path.join(d, "job_data_2.gdb")
    check(not err and count(second + "|layername=extra") == 5 and any("job_data_2" in n for n in rep.warnings),
          "new data went beside it, and the report says so")
    check(any(f"{os.path.basename(second)}/extra" == t for _n, t in rep.copied) if not err else False,
          "the report names the geodatabase really written")
    prj.removeAllMapLayers()
    # a failed save keeps the old document and data
    d = folder("pro fail")
    doc, data = os.path.join(d, "m.mapx"), os.path.join(d, "m_data.gdb")
    prj.addMapLayer(mem("survey", 3))
    writer.write_mapx(doc, prj, copy_data=True)
    with Failing(writer):
        try:
            writer.write_mapx(doc, prj, copy_data=True)
        except writer.WriteError:
            pass
    check(count(data + "|layername=survey") == 3 and whole(doc) and not litter(d),
          "a save whose copy fails leaves the old data")
    real_dump = writer._dump
    writer._dump = lambda doc: (_ for _ in ()).throw(OSError("disk full"))
    prj.removeAllMapLayers()
    prj.addMapLayer(mem("other", 1))
    try:
        writer.write_mapx(doc, prj, copy_data=True)
    except OSError:
        pass
    finally:
        writer._dump = real_dump
    check(count(data + "|layername=survey") == 3 and whole(doc) and not litter(d),
          "a document that cannot be written takes the new geodatabase back")
    # another program holds the old geodatabase (ArcGIS Pro)
    held = next(os.path.join(data, n) for n in os.listdir(data) if n.endswith(".gdbtable"))
    with open(held, "rb"):
        rep = writer.write_mapx(doc, prj, copy_data=True)
    check(count(data + "|layername=survey") == 3 and whole(doc) and connections(doc)[0][1].endswith("m_data_2.gdb")
          and any("m_data_2" in n for n in rep.warnings) and not litter(d),
          f"a held geodatabase is left alone and the document points at the new one ({connections(doc)})")
    prj.removeAllMapLayers()
    # a filter on a layer that has to be copied: every row is copied and the live layer is not touched
    d = folder("pro filter")
    p = save(mem("f", 10), os.path.join(d, "f.geojson"), "GeoJSON")
    f = prj.addMapLayer(QgsVectorLayer(p, "f", "ogr"))
    f.setSubsetString('"v" < 3')
    touched = []
    f.subsetStringChanged.connect(lambda: touched.append(f.subsetString()))
    writer.write_mapx(os.path.join(d, "n.mapx"), prj, copy_data=True)
    check(count(os.path.join(d, "n_data.gdb") + "|layername=f") == 10 and f.featureCount() == 3 and not touched,
          f"a filtered layer is copied whole without its filter being lifted ({touched}, {f.featureCount()})")
    prj.removeAllMapLayers()


# ---- Shapefile with Arcs (G1-03, G1-04, D-15) ------------------------------------------------------------------
PARCEL = "CURVEPOLYGON(COMPOUNDCURVE((0 0, 100 0), CIRCULARSTRING(100 0, 120 50, 100 100), (100 100, 0 100, 0 0)))"


def parcels(extra="", wkt=PARCEL, values=()):
    lyr = QgsVectorLayer(f"CurvePolygon?crs=EPSG:32638&field=owner:string{extra}", "Parcels", "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt(wkt))
    f.setAttributes(["a", *values])
    lyr.dataProvider().addFeatures([f])
    return lyr


class Bar:
    def __init__(self):
        self.said = []

    def pushMessage(self, *a, **k):  # noqa: N802
        self.said.append(a[1])


class Plugin:
    class iface:  # noqa: N801
        bar = Bar()

        @classmethod
        def messageBar(cls):  # noqa: N802
            return cls.bar

        @classmethod
        def mainWindow(cls):  # noqa: N802
            return None



def attrs(path, name):
    from osgeo import ogr

    ds = ogr.Open(path)
    v = ds.GetLayer(0).GetNextFeature().GetField(name)
    ds = None
    return v


def test_shparc():
    from biruni.shparc import io, ui

    d = folder("arcs")
    shp = os.path.join(d, "a.shp")
    rep = io.export(parcels(), shp)
    check(not rep["error"], "first export")
    rep = io.export(parcels(), shp)
    check(not rep["error"] and count(shp) == 1 and io.remembers(shp) and not litter(d),
          f"export over the same file at once ({rep['error'][:80]})")
    with open(shp, "rb") as f:
        before = f.read()
    real = io.QgsVectorFileWriter

    class Full(real):
        @staticmethod
        def create(*a):
            w = real.create(*a)
            w.addFeature = lambda f: False
            return w

    io.QgsVectorFileWriter = Full
    rep = io.export(parcels(), shp)
    io.QgsVectorFileWriter = real
    with open(shp, "rb") as f:
        after = f.read()
    check(rep["error"] and before == after and io.remembers(shp) and count(shp) == 1 and not litter(d),
          "a write that fails leaves yesterday's shapefile and its arcs")
    with open(os.path.join(d, "a.dbf"), "rb"):       # Excel has the .dbf open
        rep = io.export(parcels(), shp)
    two = os.path.join(d, "a_2.shp")
    check(not rep["error"] and count(shp) == 1 and io.remembers(shp) and count(two) == 1 and io.remembers(two)
          and rep.get("path") == two and not litter(d),
          f"a held .dbf: the old file stays whole, the new one gets a number ({rep['error'][:80]} {os.listdir(d)})")
    lyr = prj.addMapLayer(QgsVectorLayer(shp, "plain", "ogr"))
    list(lyr.getFeatures())
    rep = io.export(lyr, shp)
    check("open in this map" in rep["error"] and count(shp) == 1, f"export over the open layer is refused ({rep['error'][:80]})")
    # restore the arcs, then save back to the same file: what the dialog offers
    ui.ask_restore = lambda *a: "temporary"      # it asks before it replaces the layer (G1-05)
    back = ui.add(Plugin(), shp, replace=lyr)
    rep = io.export(back, shp)
    check(not rep["error"] and rep.get("path") == shp and count(shp) == 1,
          f"restore the arcs and save back to the same file ({rep['error'][:80]} {rep.get('path', '')[-12:]})")
    # G1-04: the measures follow the shape
    f = next(back.getFeatures())
    bigger = QgsGeometry.fromWkt(PARCEL.replace("0 100, 0 0", "-50 100, 0 0"))
    back.dataProvider().changeGeometryValues({f.id(): bigger})
    rep = io.export(back, shp)
    check(abs(attrs(shp, "AREA_TRUE") - bigger.area()) < 1e-3 and abs(attrs(shp, "PERIM_TRUE") - bigger.length()) < 1e-3,
          f"an edited parcel gets new measures ({attrs(shp, 'AREA_TRUE')} / {bigger.area():.3f})")
    part = parcels("&field=AREA_TRUE:double", values=[1.0])
    shp2 = os.path.join(d, "b.shp")
    io.export(part, shp2)
    g = next(part.getFeatures()).geometry()
    check(abs(attrs(shp2, "AREA_TRUE") - g.area()) < 1e-3 and abs(attrs(shp2, "PERIM_TRUE") - g.length()) < 1e-3,
          f"a layer that has AREA_TRUE only: each value in its column ({attrs(shp2, 'AREA_TRUE')}, {attrs(shp2, 'PERIM_TRUE')})")
    line = QgsVectorLayer("LineString?crs=EPSG:32638&field=LEN_TRUE:double", "l", "memory")
    f = QgsFeature(line.fields())
    f.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 30 40)"))
    f.setAttributes([999.0])
    line.dataProvider().addFeatures([f])
    shp3 = os.path.join(d, "c.shp")
    io.export(line, shp3)
    check(abs(attrs(shp3, "LEN_TRUE") - 50) < 1e-6, f"a stale LEN_TRUE is recalculated ({attrs(shp3, 'LEN_TRUE')})")
    prj.removeAllMapLayers()


# ---- CAD to GIS (G1-09) ------------------------------------------------------------------------------------------
def dxf_text(points):
    body = "".join(f"0\nPOINT\n8\nP\n10\n{x}\n20\n{y}\n30\n0\n" for x, y in points)
    return f"0\nSECTION\n2\nENTITIES\n{body}0\nENDSEC\n0\nEOF\n"


def test_cad():
    from biruni.algorithms import cad_to_gis as cg

    d = folder("cad")
    out = os.path.join(d, "site.gpkg")
    src, empty = os.path.join(d, "in.dxf"), os.path.join(d, "empty.dxf")
    for p, pts in ((src, [(1, 1), (2, 2), (3, 3)]), (empty, [])):
        with open(p, "w") as f:
            f.write(dxf_text(pts))

    def convert(source):
        return run("biruni:cadtogis", {"INPUT": source, "CRS": QgsCoordinateReferenceSystem("EPSG:32638"),
                                       "OUTPUT": out})

    def old():
        if os.path.exists(out):
            os.remove(out)
        save(mem("my_work", 8), out, "GPKG", "my_work")

    old()
    res, err, log = convert(empty)
    check(res is None and count(out + "|layername=my_work") == 8, f"an empty drawing leaves the old GeoPackage ({err[:60]})")
    real = cg.QgsVectorFileWriter

    class Dies(real):
        @staticmethod
        def create(*a):
            w = real.create(*a)

            def full(f):
                raise OSError("disk full")

            w.addFeature = full
            return w

    class Refuses(real):
        @staticmethod
        def create(*a):
            w = real.create(*a)
            me, n = weakref.ref(w), [0]       # no cycle: the writer must close when the tool drops it

            def some(f):
                n[0] += 1
                return real.addFeature(me(), f) if n[0] != 2 else False

            w.addFeature = some
            return w

    old()
    cg.QgsVectorFileWriter = Dies
    res, err, log = convert(src)
    cg.QgsVectorFileWriter = real
    check(res is None and count(out + "|layername=my_work") == 8 and not litter(d),
          "a conversion that dies half way leaves the old GeoPackage")
    old()
    cg.QgsVectorFileWriter = Refuses
    res, err, log = convert(src)
    cg.QgsVectorFileWriter = real
    check(res is None and count(out + "|layername=my_work") == 8 and "1" in err and not litter(d),
          f"refused rows keep the old GeoPackage and are counted ({err[:120]})")
    os.remove(out)
    cg.QgsVectorFileWriter = Refuses
    res, err, log = convert(src)
    cg.QgsVectorFileWriter = real
    check(res is not None and count(out + "|layername=points") == 2 and "could not be written" in log and "Points: 2" in log,
          f"with no old file the table is written and the missing rows are said ({err[:80]})")
    old()
    res, err, log = convert(src)
    check(res is not None and count(out + "|layername=points") == 3 and count(out + "|layername=my_work") == -1
          and not litter(d), f"a good conversion replaces the file ({err[:80]})")


# ---- DXF export (G1-14) ----------------------------------------------------------------------------------------
def test_dxf():
    from biruni.dwg import ui

    d = folder("dxf save")
    out = os.path.join(d, "plan.dxf")
    lyr = prj.addMapLayer(mem("pts", 4))
    ui.export_layers_dxf([lyr], out)
    with open(out, "rb") as f:
        before = f.read()
    real = ui._fix_dxf_codepage

    def cut(path, code):                  # the disk filled up: the end of the drawing never arrived
        with open(path, "r+b") as f:
            f.truncate(300)

    ui._fix_dxf_codepage = cut
    try:
        ui.export_layers_dxf([lyr], out)
        refused = False
    except (OSError, ui.core.DwgError):
        refused = True
    ui._fix_dxf_codepage = real
    with open(out, "rb") as f:
        after = f.read()
    check(refused and before == after and not litter(d) and os.listdir(d) == ["plan.dxf"],
          f"a drawing cut short never replaces the old one ({os.listdir(d)})")
    ui.export_layers_dxf([prj.addMapLayer(mem("pts2", 900))], out)
    with open(out, "rb") as f:
        check(len(f.read()) > len(before), "a whole drawing replaces it")


# ---- indoor map outputs ----------------------------------------------------------------------------------------
def test_indoor():
    from biruni.indoor import store

    d = folder("indoor")
    gpkg = os.path.join(d, "indoor.gpkg")
    crs = QgsCoordinateReferenceSystem("EPSG:32638")
    store.write_gpkg(gpkg, crs, [], {}, [])
    with open(gpkg, "rb") as f:
        before = f.read()
    try:
        store.write_gpkg(gpkg, crs, [], {"n": {}}, [])          # dies while writing
    except Exception:  # noqa: BLE001
        pass
    check(os.path.exists(gpkg) and open(gpkg, "rb").read() == before,
          "a failed indoor run keeps the old indoor.gpkg")
    store.write_gpkg(gpkg, crs, [], {}, [])
    check(os.path.exists(os.path.join(d, "indoor (previous).gpkg")), "the replaced indoor.gpkg is kept")
    lyr = prj.addMapLayer(QgsVectorLayer(gpkg + "|layername=units", "units", "ogr"))
    try:
        store.write_gpkg(gpkg, crs, [], {}, [])
        msg = ""
    except ValueError as e:
        msg = str(e)
    check("open in this map" in msg, f"a loaded indoor.gpkg is refused in words ({msg[:60]})")
    del lyr
    prj.removeAllMapLayers()
    z = os.path.join(d, "imdf.zip")
    with open(z, "wb") as f:
        f.write(b"yesterday")

    class Level:
        footprint = QgsGeometry.fromWkt("POLYGON((500000 2700000, 500010 2700000, 500010 2700010, 500000 2700000))")
        units, doors = [], []

    real = store.zipfile.ZipFile.writestr

    def full(self, *a, **k):
        raise OSError("disk full")

    store.zipfile.ZipFile.writestr = full
    try:
        store.write_imdf(z, crs, [(0, "g", 0.0, Level)], "v")
    except OSError:
        pass
    store.zipfile.ZipFile.writestr = real
    check(open(z, "rb").read() == b"yesterday", "a failed IMDF write keeps the old archive")
    why = store.write_imdf(z, crs, [(0, "g", 0.0, Level)], "v")
    check(why is None and zipfile.is_zipfile(z) and not litter(d),
          f"a good IMDF write replaces it ({why} {os.listdir(d)})")


wanted = sys.argv[1:] or ["export", "gdb", "arcgis", "shparc", "cad", "dxf", "indoor"]
for name in wanted:
    prj.removeAllMapLayers()
    print(f"---- {name}", flush=True)
    try:
        globals()["test_" + name]()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{name}: stopped with an error")
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
os._exit(1 if failures else 0)
