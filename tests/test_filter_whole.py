r"""A filter never means "the whole layer" (review 12-24: L12-01, L12-02, L12-12): rewriting fields, copying data into
the project, packaging, and repairing a data source.

Run:  engine\bin\python-qgis.bat tests\test_filter_whole.py
"""
import os
import shutil
import sys
import tempfile
import traceback
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-filter-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from biruni import project_package as pkg, relink, table_tools as tt  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def raises(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return str(e) or type(e).__name__
    return ""


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__} stopped: {e!r}")
    prj.removeAllMapLayers()


work = tempfile.mkdtemp(prefix="biruni فلتر ")
prj = QgsProject.instance()
ALL = [(f"p{i}", i) for i in range(10)]


def folder(name):
    d = os.path.join(work, name)
    os.makedirs(d, exist_ok=True)
    return d


def memory():
    m = QgsVectorLayer("Point?crs=EPSG:32638&field=name:string&field=v:integer", "m", "memory")
    fs = []
    for i in range(10):
        f = QgsFeature(m.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + i, 2700000)))
        f.setAttributes([f"p{i}", i])
        fs.append(f)
    m.dataProvider().addFeatures(fs)
    return m


def make(path, driver="GPKG", layer=None):
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = driver
    o.fileEncoding = "UTF-8"
    if layer:
        o.layerName = layer
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(memory(), path, QgsCoordinateTransformContext(), o)
    assert err == QgsVectorFileWriter.WriterError.NoError, msg
    return path + (f"|layername={layer}" if layer else "")


def load(uri, name, flt="\"v\" < 3"):
    lyr = QgsVectorLayer(uri, name, "ogr")
    assert lyr.isValid(), uri
    if flt:
        assert lyr.setSubsetString(flt)
    prj.addMapLayer(lyr)
    return lyr


def rows(uri_or_layer):
    lyr = QgsVectorLayer(uri_or_layer, "r", "ogr") if isinstance(uri_or_layer, str) else uri_or_layer
    return sorted(((f["name"], f["v"]) for f in lyr.getFeatures()), key=lambda r: str(r[1]))


def shows_three(lyr):
    return lyr.subsetString() == "\"v\" < 3" and lyr.featureCount() == 3 and rows(lyr) == ALL[:3]


# ---- L12-01: rewriting the fields ----------------------------------------------------------------------------------------
def rewrite():
    for kind, driver, name, table in (("gpkg", "GPKG", "a.gpkg", "t"), ("shapefile", "ESRI Shapefile", "a.shp", None),
                                      ("geodatabase", "OpenFileGDB", "a.gdb", "t")):
        uri = make(os.path.join(folder("rw " + kind), name), driver, table)
        lyr = load(uri, kind)
        tt.rewrite_fields(lyr, ["v", "name"])
        check(rows(uri) == ALL, f"L12-01 {kind}: every row keeps its values: {rows(uri)[:5]}")
        names = [f.name() for f in lyr.fields() if f.name() in ("v", "name")]
        check(names == ["v", "name"] and shows_three(lyr),
              f"{kind}: the new order, the filter still on: {names} {lyr.featureCount()} {rows(lyr)[:4]}")
        prj.removeAllMapLayers()

    uri = make(os.path.join(folder("rw names"), "a.gpkg"))
    lyr = load(uri, "names")
    msg = raises(lambda: tt.rewrite_fields(lyr, ["name", "v"], {"v": "value"}))
    check(bool(msg) and rows(uri) == ALL and shows_three(lyr), f"renaming the field the filter uses is refused: {msg}")
    tt.rewrite_fields(lyr, ["v", "name"], {"name": "title"})
    check(sorted(f["title"] for f in QgsVectorLayer(uri, "r", "ogr").getFeatures()) == [a for a, _ in ALL]
          and lyr.featureCount() == 3, "renaming another field keeps every value and the filter")
    prj.removeAllMapLayers()

    uri = make(os.path.join(folder("rw half"), "a.gpkg"))
    lyr = load(uri, "half")
    real = tt._check_all_copied

    def stop(*_a):
        raise RuntimeError("stopped halfway")

    tt._check_all_copied = stop
    try:
        msg = raises(lambda: tt.rewrite_fields(lyr, ["v", "name"]))
    finally:
        tt._check_all_copied = real
    check("halfway" in msg and rows(uri) == ALL and [f.name() for f in QgsVectorLayer(uri, "r", "ogr").fields()]
          == ["fid", "name", "v"] and shows_three(lyr), "a failure halfway leaves the old table and the filter")
    prj.removeAllMapLayers()

    uri = make(os.path.join(folder("rw twin"), "a.gpkg"))
    lyr, other = load(uri, "one"), load(uri, "two", "")
    other.startEditing()
    other.changeAttributeValue(1, other.fields().indexOf("name"), "typed")
    msg = raises(lambda: tt.rewrite_fields(lyr, ["v", "name"]))
    check("two" in msg and other.isModified() and rows(uri) == ALL, f"unsaved edits of the same table stop it: {msg}")
    other.rollBack()

    m = memory()
    m.setSubsetString("v < 3")
    msg = raises(lambda: tt.rewrite_fields(m, ["v", "name"]))
    m.setSubsetString("")
    check(bool(msg) and rows(m) == ALL, "a filtered temporary layer is refused, its rows stay")


# ---- L12-02: copying into the project -------------------------------------------------------------------------------------
def consolidate():
    root = folder("prj")
    gpkg = os.path.join(root, "prj.gpkg")
    uri = make(os.path.join(folder("outside"), "a.gpkg"))
    lyr = load(uri, "parcels")
    res = pkg.consolidate_layers([lyr], root, gpkg, os.path.join(root, "data"))
    new = lyr.source().split("|subset")[0]
    check(res[0].status == "copied" and rows(new) == ALL, f"L12-02: the copy holds every row: {res} {len(rows(new))}")
    check(shows_three(lyr), f"the layer keeps its filter: {lyr.subsetString()!r} {lyr.featureCount()}")

    lyr2 = load(uri, "only")
    asked = []
    pkg.consolidate_layers([lyr2], root, gpkg, os.path.join(root, "data"),
                           ask=lambda names: asked.extend(names) or "filtered")
    check(asked == ["only"] and rows(lyr2) == ALL[:3] and lyr2.subsetString() == "",
          "asked, and only the filtered rows when the user says so")

    lyr3 = load(uri, "no")
    res = pkg.consolidate_layers([lyr3], root, gpkg, os.path.join(root, "data"), ask=lambda _n: None)
    check(res == [] and lyr3.source().startswith(uri), "Cancel copies nothing")

    mem = memory()
    mem.setSubsetString("v < 3")
    prj.addMapLayer(mem)
    pkg.store_memory_layers([mem], gpkg)
    check(rows(mem.source().split("|subset")[0]) == ALL and mem.featureCount() == 3,
          "a filtered temporary layer is stored with every row")

    uri = make(os.path.join(folder("outside2"), "b.gpkg"))
    lyr = load(uri, "editing", "")
    lyr.startEditing()
    lyr.changeAttributeValue(1, lyr.fields().indexOf("name"), "UNSAVED")
    res = pkg.consolidate_layers([lyr], root, gpkg, os.path.join(root, "data"))
    check(res[0].status == "failed" and rows(uri) == ALL and lyr.isModified() and lyr.source().startswith(uri),
          f"unsaved edits are not saved into the user's file unasked: {res}")
    res = pkg.consolidate_layers([lyr], root, gpkg, os.path.join(root, "data"), ask_save=lambda _n: True)
    check(res[0].status == "copied" and ("UNSAVED", 0) in rows(uri) and ("UNSAVED", 0) in rows(lyr),
          "saved and copied when the user says so")


# ---- L12-02: the package -------------------------------------------------------------------------------------------------
def package():
    root = folder("pack")
    qgs = os.path.join(root, "pack.qgs")
    lyr = load(make(os.path.join(folder("outside3"), "a.gpkg")), "parcels")
    mem = memory()
    mem.setName("scratch")
    mem.setSubsetString("v < 3")
    prj.addMapLayer(mem)
    assert prj.write(qgs)

    def pack(name, **kw):
        out = os.path.join(work, name)
        pkg.build_package(root, os.path.join(work, name + ".zip"), qgs, [lyr, mem], **kw)
        with zipfile.ZipFile(os.path.join(work, name + ".zip")) as z:
            z.extractall(out)
        p = QgsProject()
        assert p.read(os.path.join(out, "pack", "pack.qgs"))
        got = {}
        for x in p.mapLayers().values():
            got[x.name()] = (x.subsetString(), x.featureCount(),
                             len(rows(x.source().split("|subset")[0])) if x.isValid() else -1)
        return got

    got = pack("all")
    check(got == {"parcels": ("\"v\" < 3", 3, 10), "scratch": ("v < 3", 3, 10)},
          f"L12-02: the package holds every row and keeps the filters: {got}")
    check(shows_three(lyr), "the open map is not changed")
    got = pack("some", ask=lambda _n: "filtered")
    check(got == {"parcels": ("", 3, 3), "scratch": ("", 3, 3)}, f"only the filtered rows when asked: {got}")
    lyr.startEditing()
    lyr.changeAttributeValue(1, lyr.fields().indexOf("name"), "UNSAVED")
    msg = raises(lambda: pkg.build_package(root, os.path.join(work, "no.zip"), qgs, [lyr]))
    check("parcels" in msg and not os.path.exists(os.path.join(work, "no.zip")) and lyr.isModified(),
          f"unsaved edits under a filter stop the package: {msg}")
    lyr.rollBack()


# ---- L12-12: repairing a data source ---------------------------------------------------------------------------------------
def repair():
    good = os.path.join(folder("moved"), "a.gpkg")
    make(good, layer="t")
    gone = os.path.join(work, "gone", "a.gpkg") + "|layername=t|subset=\"v\" < 3"
    lyr = QgsVectorLayer(gone, "parcels", "ogr")
    prj.addMapLayer(lyr)
    match = relink.Match(path=good, layer_name="t")
    ok, why = relink.relink_project_layer(lyr, match)
    check(ok and not why and shows_three(lyr), f"L12-12: the filter stays: {ok} {why!r} {lyr.subsetString()!r}")

    lyr = QgsVectorLayer(os.path.join(work, "gone", "a.gpkg") + "|layername=t|subset=\"zz\" = 1", "other", "ogr")
    prj.addMapLayer(lyr)
    item = relink.MissingItem(kind="project", name="other", old_path="x", layer=lyr)
    item.choice, item.approved = match, True
    res = relink.relink_items([item])
    check(res["relinked"] == ["other"] and res["warnings"] and "zz" in res["warnings"][0][1]
          and lyr.featureCount() == 10 and lyr.customProperty("biruni/lost_filter") == "\"zz\" = 1",
          f"a filter the new source cannot take is reported and remembered: {res['warnings']}")

    shp = os.path.join(folder("moved shp"), "s.shp")
    make(shp, "ESRI Shapefile")
    lyr = QgsVectorLayer(os.path.join(work, "gone", "s.shp") + "|subset=\"v\" < 3", "shp", "ogr")
    prj.addMapLayer(lyr)
    ok, why = relink.relink_project_layer(lyr, relink.Match(path=shp))
    check(ok and not why and shows_three(lyr), f"a shapefile too: {ok} {why!r} {lyr.subsetString()!r}")


for part in (rewrite, consolidate, package, repair):
    section(part)
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
