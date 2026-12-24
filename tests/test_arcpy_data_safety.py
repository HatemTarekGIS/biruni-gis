r"""An arcpy script never deletes or rewrites more than it was told to, and never writes over its own input
(review 12-24: L19-01, L19-03, L19-18, L19-24, D-09).

Run:  engine\bin\python-qgis.bat tests\test_arcpy_data_safety.py
"""
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-arcsafe-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import gdal, ogr, osr  # noqa: E402

from biruni import arcpy_compat  # noqa: E402

arcpy = arcpy_compat.install()
from biruni.arcpy_compat import data as D  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def case(fn):
    """One case on a fresh map and fresh data; a crash is a failure of that case only."""
    QgsProject.instance().removeAllMapLayers()
    D.LAYERS.clear()
    arcpy.env.workspace = None
    arcpy.env.overwriteOutput = True
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


def error_of(fn):
    try:
        fn()
    except arcpy.ExecuteError as e:
        return str(e)
    except RuntimeError as e:
        return str(e)
    return ""


UTM = osr.SpatialReference()
UTM.ImportFromEPSG(32638)
ROOT = tempfile.mkdtemp(prefix="arcpy safe ")
COUNTER = [0]


def folder():
    COUNTER[0] += 1
    d = os.path.join(ROOT, str(COUNTER[0]))
    os.makedirs(d)
    return d


def make(path, layer=None, n=5, driver=None):
    """n points with NAME p0.., V 0.., KIND a/b (even/odd)."""
    ext = os.path.splitext(path.split("|")[0])[1].lower()
    driver = driver or {".shp": "ESRI Shapefile", ".gpkg": "GPKG", ".gdb": "OpenFileGDB"}[ext]
    drv = ogr.GetDriverByName(driver)
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE) if os.path.exists(path) else drv.CreateDataSource(path)
    lyr = ds.CreateLayer(layer or os.path.splitext(os.path.basename(path))[0], UTM, ogr.wkbPoint)
    for name, kind in (("NAME", ogr.OFTString), ("V", ogr.OFTInteger), ("KIND", ogr.OFTString)):
        lyr.CreateField(ogr.FieldDefn(name, kind))
    for i in range(n):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("NAME", f"p{i}")
        f.SetField("V", i)
        f.SetField("KIND", "a" if i % 2 == 0 else "b")
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({500000 + i} 2700000)"))
        lyr.CreateFeature(f)
    ds = None
    return path


def rows(path, layer=None, field="V"):
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)
    if ds is None:
        return None
    lyr = ds.GetLayerByName(layer) if layer else ds.GetLayer(0)
    return None if lyr is None else sorted((f.GetField(field) for f in lyr), key=repr)


def fields(path):
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)
    d = ds.GetLayer(0).GetLayerDefn()
    return [d.GetFieldDefn(i).GetName() for i in range(d.GetFieldCount())]


def on_map(path, name, layer=None, extra=""):
    q = QgsVectorLayer(path + (f"|layername={layer}" if layer else "") + extra, name, "ogr")
    assert q.isValid(), path
    QgsProject.instance().addMapLayer(q)
    return q


def map_layer(name):
    return arcpy.mp.ArcGISProject("CURRENT").listMaps()[0].listLayers(name)[0]


def count(x):
    return int(arcpy.management.GetCount(x)[0])


# ---------------------------------------------------------------- L19-01: the selection of a map layer

def selection_then_delete():
    p = make(os.path.join(folder(), "a.shp"))
    q = on_map(p, "parcels")
    lyr = map_layer("parcels")
    out = arcpy.management.SelectLayerByAttribute(lyr, "NEW_SELECTION", "V = 1")
    check(out[1] == "1" and sorted(q.selectedFeatureIds()) == [1], "the selection is stored in the map layer")
    check(count(lyr) == 1, "a following tool sees the selection")
    arcpy.management.DeleteFeatures(lyr)
    check(rows(p) == [0, 2, 3, 4], f"DeleteFeatures deletes only the selected feature ({rows(p)})")


def users_selection_is_used():
    p = make(os.path.join(folder(), "a.gpkg"), "a")
    q = on_map(p, "parcels", "a")
    q.selectByIds([1, 2])
    arcpy.management.CalculateField(map_layer("parcels"), "V", "100", "PYTHON3")
    check(rows(p) == [100, 100, 2, 3, 4], f"CalculateField changes the rows the user selected ({rows(p)})")


def empty_selection_is_empty():
    for label, do in (
        ("DeleteFeatures", lambda x: arcpy.management.DeleteFeatures(x)),
        ("DeleteRows", lambda x: arcpy.management.DeleteRows(x)),
        ("CalculateField", lambda x: arcpy.management.CalculateField(x, "V", "100", "PYTHON3")),
        ("CalculateGeometry", lambda x: arcpy.management.CalculateGeometryAttributes(x, [["V", "POINT_X"]])),
        ("UpdateCursor", lambda x: [None for _ in _delete_all(x)]),
        ("DeleteIdentical", lambda x: arcpy.management.DeleteIdentical(x, ["KIND"])),
    ):
        p = make(os.path.join(folder(), "a.shp"))
        q = on_map(p, "parcels")
        lyr = map_layer("parcels")
        arcpy.management.SelectLayerByAttribute(lyr, "NEW_SELECTION", "V > 999")
        do(lyr)
        do(lyr)
        do("parcels")
        check(rows(p) == [0, 1, 2, 3, 4] and count(lyr) == 0 and not q.selectedFeatureIds(),
              f"empty selection: {label} changes nothing ({rows(p)})")
        QgsProject.instance().removeAllMapLayers()
    p = make(os.path.join(folder(), "a.shp"))
    arcpy.management.MakeFeatureLayer(p, "tmp")
    arcpy.management.SelectLayerByAttribute("tmp", "NEW_SELECTION", "V > 999")
    arcpy.management.CopyFeatures("tmp", os.path.join(os.path.dirname(p), "copy.shp"))
    check(rows(os.path.join(os.path.dirname(p), "copy.shp")) == [], "empty selection: CopyFeatures copies nothing")
    arcpy.management.Append("tmp", p, "NO_TEST")
    check(rows(p) == [0, 1, 2, 3, 4], "empty selection: Append adds nothing")
    arcpy.management.SelectLayerByAttribute("tmp", "CLEAR_SELECTION")
    check(count("tmp") == 5, "CLEAR_SELECTION means no selection")


def _delete_all(x):
    with arcpy.da.UpdateCursor(x, ["V"]) as cur:
        for _row in cur:
            cur.deleteRow()
            yield 1


def empty_set_from_script():
    p = make(os.path.join(folder(), "a.shp"))
    arcpy.management.MakeFeatureLayer(p, "tmp")
    lyr = D.LAYERS["tmp"]
    lyr.setSelectionSet([], "NEW")
    arcpy.management.DeleteFeatures("tmp")
    check(rows(p) == [0, 1, 2, 3, 4], f"setSelectionSet([]) is an empty selection ({rows(p)})")
    on_map(p, "parcels")
    m = map_layer("parcels")
    m.setSelectionSet([])
    arcpy.management.DeleteFeatures(m)
    check(rows(p) == [0, 1, 2, 3, 4], "setSelectionSet([]) on a map layer is an empty selection")


def user_selects_after_empty():
    p = make(os.path.join(folder(), "a.shp"))
    q = on_map(p, "parcels")
    lyr = map_layer("parcels")
    arcpy.management.SelectLayerByAttribute(lyr, "NEW_SELECTION", "V > 999")
    q.selectByIds([2])
    check(count(lyr) == 1, "a later selection by the user replaces the empty one")
    arcpy.management.SelectLayerByAttribute(lyr, "CLEAR_SELECTION")
    check(count(lyr) == 5 and not q.selectedFeatureIds(), "CLEAR_SELECTION on a map layer")


def definition_query():
    for label, do, left in (
        ("DeleteFeatures", lambda x: arcpy.management.DeleteFeatures(x), [1, 3]),
        ("CalculateField", lambda x: arcpy.management.CalculateField(x, "V", "100", "PYTHON3"), [1, 100, 100, 100, 3]),
        ("UpdateCursor", lambda x: list(_delete_all(x)), [1, 3]),
    ):
        p = make(os.path.join(folder(), "a.gpkg"), "a")
        on_map(p, "parcels", "a").setSubsetString("\"KIND\" = 'a'")
        do(map_layer("parcels"))
        check(rows(p) == sorted(left, key=repr), f"definition query limits {label} ({rows(p)})")
        QgsProject.instance().removeAllMapLayers()
    p = make(os.path.join(folder(), "a.shp"))
    on_map(p, "parcels")
    m = map_layer("parcels")
    check(error_of(lambda: setattr(m, "definitionQuery", "no such thing ((")) != "",
          "a definition query the layer refuses is an error, not ignored")


def selection_and_definition_query():
    p = make(os.path.join(folder(), "a.gpkg"), "a")
    q = on_map(p, "parcels", "a")
    q.setSubsetString("\"KIND\" = 'a'")
    lyr = map_layer("parcels")
    arcpy.management.SelectLayerByAttribute(lyr, "NEW_SELECTION", "V > 1")
    check(count(lyr) == 2, f"selection inside the definition query ({count(lyr)})")
    arcpy.management.CalculateField(lyr, "NAME", "'x'", "PYTHON3")
    check(rows(p, field="NAME") == ["p0", "p1", "p3", "x", "x"] and len(q.selectedFeatureIds()) == 2,
          "the selection stays after a calculation")
    lyr.definitionQuery = "\"KIND\" = 'a'"
    check(len(q.selectedFeatureIds()) == 2, "setting the definition query keeps the selection")
    arcpy.management.DeleteFeatures(lyr)
    check(rows(p) == [0, 1, 3], f"only the selected rows of the query are deleted ({rows(p)})")
    arcpy.management.SelectLayerByAttribute(lyr, "NEW_SELECTION", "V > 999")
    arcpy.management.CalculateField(lyr, "V", "100", "PYTHON3")
    lyr.definitionQuery = ""
    arcpy.management.DeleteFeatures(lyr)
    check(rows(p) == [0, 1, 3], "the empty selection survives a calculation and a new query")


def selection_outlives_changes():
    for ext in (".shp", ".gpkg"):
        p = make(os.path.join(folder(), "a" + ext), "a")
        q = on_map(p, "parcels", "a" if ext == ".gpkg" else None)
        lyr = map_layer("parcels")
        arcpy.management.SelectLayerByAttribute(lyr, "NEW_SELECTION", "V < 2")
        arcpy.management.AddField(lyr, "NEW", "LONG")
        arcpy.management.CalculateField(lyr, "NEW", "1", "PYTHON3")
        arcpy.management.DeleteField(lyr, ["NEW"])
        check(len(q.selectedFeatureIds()) == 2, f"the selection stays after field changes ({ext})")
        list(_delete_all(lyr))
        arcpy.management.DeleteFeatures(lyr)
        arcpy.management.CalculateField(lyr, "V", "100", "PYTHON3")
        check(rows(p) == [2, 3, 4], f"after a cursor removed the selected rows nothing else is touched ({rows(p)})")
        QgsProject.instance().removeAllMapLayers()


def remembered_rows_follow_a_shapefile_renumbering():
    p = make(os.path.join(folder(), "a.shp"), n=6)
    q = on_map(p, "parcels")
    other = on_map(p, "again")
    arcpy.management.MakeFeatureLayer(p, "script", "V >= 0")
    arcpy.management.SelectLayerByAttribute("script", "NEW_SELECTION", "V IN (3, 4)")
    arcpy.management.MakeFeatureLayer("script", "cut")
    arcpy.management.SelectLayerByAttribute("script", "CLEAR_SELECTION")
    arcpy.management.SelectLayerByAttribute(map_layer("parcels"), "NEW_SELECTION", "V = 5")
    arcpy.management.SelectLayerByAttribute(map_layer("again"), "NEW_SELECTION", "V IN (0, 4)")
    with arcpy.da.UpdateCursor(p, ["V"], "V IN (0, 1)") as cur:
        for _row in cur:
            cur.deleteRow()
    check(sorted(q.getFeature(i)["V"] for i in q.selectedFeatureIds()) == [5], "a map selection follows its row")
    check(sorted(other.getFeature(i)["V"] for i in other.selectedFeatureIds()) == [4],
          "a second map layer on the file keeps only its surviving selected row")
    arcpy.management.DeleteFeatures("cut")
    check(rows(p) == [2, 5], f"a script layer still means the rows it was made from ({rows(p)})")
    arcpy.management.DeleteIdentical(p, ["KIND"])
    arcpy.management.DeleteFeatures(map_layer("parcels"))
    check(rows(p) == [2], f"the selection still means its row after two renumberings ({rows(p)})")


def geometry_type_part_of_a_file():
    d = folder()
    p = os.path.join(d, "mix.gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(p)
    lyr = ds.CreateLayer("mix", UTM, ogr.wkbUnknown)
    lyr.CreateField(ogr.FieldDefn("V", ogr.OFTInteger))
    for i, wkt in enumerate(("POINT(1 1)", "POINT(2 2)", "LINESTRING(0 0,1 1)")):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("V", i)
        f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        lyr.CreateFeature(f)
    ds = None
    on_map(p, "points", "mix", "|geometrytype=Point")
    arcpy.management.DeleteFeatures(map_layer("points"))
    check(rows(p) == [2], f"a map layer of one geometry type deletes only its own features ({rows(p)})")


def layer_id_source():
    d = folder()
    p = make(os.path.join(d, "two.gpkg"), "first")
    make(p, "second")
    q = QgsVectorLayer(p + "|layerid=1", "second", "ogr")
    QgsProject.instance().addMapLayer(q)
    arcpy.management.DeleteFeatures(map_layer("second"))
    check(rows(p, "first") == [0, 1, 2, 3, 4] and rows(p, "second") == [], "layerid=1 is the second table")


def truncate_and_workspace():
    p = make(os.path.join(folder(), "a.shp"))
    on_map(p, "parcels").selectByIds([1])
    check(error_of(lambda: arcpy.management.TruncateTable(map_layer("parcels"))) != "" and len(rows(p)) == 5,
          "TruncateTable refuses a layer with a selection")
    d = folder()
    gdb = os.path.join(d, "w.gdb")
    make(gdb, "one")
    check(error_of(lambda: arcpy.management.DeleteFeatures(gdb)) != "" and rows(gdb, "one") == [0, 1, 2, 3, 4],
          "a workspace is not a table: nothing is deleted from its first table")
    g = arcpy.mp.Layer(None, QgsProject.instance().layerTreeRoot().addGroup("g"))
    arcpy.env.workspace = d
    check(error_of(lambda: arcpy.management.DeleteFeatures(g)) != "" and rows(gdb, "one") == [0, 1, 2, 3, 4],
          "a group layer is not a table")
    QgsProject.instance().layerTreeRoot().removeAllChildren()


def unsaved_edits():
    p = make(os.path.join(folder(), "a.gpkg"), "a")
    q = on_map(p, "parcels", "a")
    q.startEditing()
    q.changeAttributeValue(1, q.fields().indexOf("V"), 50)
    check(error_of(lambda: arcpy.management.DeleteFeatures(map_layer("parcels"))) != "" and len(rows(p)) == 5,
          "a layer with unsaved edits is not written under them")
    q.rollBack()


# ---------------------------------------------------------------- L19-18: names of the contents list

def toc_names():
    p = make(os.path.join(folder(), "a.shp"))
    q = on_map(p, "roads layer")
    check(arcpy.Exists("roads layer") and count("roads layer") == 5, "a layer is found by its contents name")
    arcpy.management.SelectLayerByAttribute("roads layer", "NEW_SELECTION", "V < 2")
    check(len(q.selectedFeatureIds()) == 2 and count("roads layer") == 2, "selection by contents name")
    with arcpy.da.SearchCursor("roads layer", ["V"]) as cur:
        check(sorted(r[0] for r in cur) == [0, 1], "a cursor on a contents name honours the selection")
    other = make(os.path.join(folder(), "b.shp"))
    on_map(other, "roads layer")
    err = error_of(lambda: arcpy.management.DeleteFeatures("roads layer"))
    check("roads layer" in err and len(rows(p)) == 5 and len(rows(other)) == 5, "an ambiguous name is an error")


def toc_and_workspace_disagree():
    d = folder()
    mine = make(os.path.join(d, "roads.shp"))
    theirs = make(os.path.join(folder(), "other.shp"))
    on_map(theirs, "roads")
    arcpy.env.workspace = d
    err = error_of(lambda: arcpy.management.DeleteFeatures("roads"))
    check(err != "" and len(rows(mine)) == 5 and len(rows(theirs)) == 5,
          "a name that means a map layer and another dataset of the workspace is an error")


def delete_tool_on_a_map_layer():
    p = make(os.path.join(folder(), "a.shp"))
    on_map(p, "parcels")
    for item in (map_layer("parcels"), "parcels"):
        check(error_of(lambda: arcpy.management.Delete(item)) != "" and os.path.exists(p),
              "Delete on a map layer does not erase its data")


# ---------------------------------------------------------------- L19-03: unknown field names

def delete_identical_fields():
    for bad in (["Shpae"], ["Shape", "KNID"], [], ""):
        p = make(os.path.join(folder(), "a.shp"))
        err = error_of(lambda: arcpy.management.DeleteIdentical(p, bad))
        check(("000728" in err or "000735" in err) and len(rows(p)) == 5, f"DeleteIdentical({bad!r}) deletes nothing")
    p = make(os.path.join(folder(), "a.shp"))
    arcpy.management.DeleteIdentical(p, ["FID", "KIND"])
    check(len(rows(p)) == 5, "with the object id in the list nothing is identical")
    arcpy.management.DeleteIdentical(p, ["KIND"])
    check(rows(p) == [0, 1], "DeleteIdentical still deletes duplicates")


def delete_field_names():
    p = make(os.path.join(folder(), "a.shp"))
    for args in ((["NAME", "KNID"],), (["NMAE"], "KEEP_FIELDS"), ([], "KEEP_FIELDS"), (["NAME"], "KEEP_FEILDS")):
        err = error_of(lambda: arcpy.management.DeleteField(p, *args))
        check(err != "" and fields(p) == ["NAME", "V", "KIND"], f"DeleteField{args} deletes no field")
    arcpy.management.DeleteField(p, ["FID", "Shape", "V"], "KEEP_FIELDS")
    check(fields(p) == ["V"], "KEEP_FIELDS may name the object id and the shape")


def join_field_names():
    d = folder()
    p = make(os.path.join(d, "a.shp"))
    j = make(os.path.join(d, "j.shp"))
    for args in (("V", j, "V", ["NAME", "NOPE"]), ("NOPE", j, "V"), ("V", j, "NOPE")):
        err = error_of(lambda: arcpy.management.JoinField(p, *args))
        check("000728" in err and fields(p) == ["NAME", "V", "KIND"], f"JoinField{args[2:]} changes nothing")


def long_shapefile_name():
    p = make(os.path.join(folder(), "a.shp"))
    arcpy.management.AddField(p, "LongFieldName_one", "LONG")
    arcpy.management.CalculateField(p, "LongFieldName_one", "1", "PYTHON3")
    arcpy.management.CalculateField(p, "LongFieldName_two", "2", "PYTHON3", field_type="LONG")
    check(rows(p, field="LongFieldN") == [1] * 5, "a cut field name never writes into another field")


# ---------------------------------------------------------------- D-09: the output is an input

def output_is_input():
    for ext in (".shp", ".gpkg", ".gdb"):
        d = folder()
        p = make(os.path.join(d, "a" + ext), "a")
        fc = p if ext == ".shp" else os.path.join(p, "a")
        for label, do in (
            ("CopyFeatures", lambda: arcpy.management.CopyFeatures(fc, fc)),
            ("Select", lambda: arcpy.analysis.Select(fc, fc, "V > 1")),
            ("CopyRows", lambda: arcpy.management.CopyRows(fc, fc)),
            ("Sort", lambda: arcpy.management.Sort(fc, fc, "V")),
            ("Merge", lambda: arcpy.management.Merge([fc], fc)),
            ("Buffer", lambda: arcpy.analysis.Buffer(fc, fc, "1 Meters")),
            ("CheckGeometry", lambda: arcpy.management.CheckGeometry(fc, fc)),
            ("CreateFeatureclass", lambda: arcpy.management.CreateFeatureclass(
                os.path.dirname(fc), os.path.basename(fc), template=fc)),
        ):
            err = error_of(do)
            check("000725" in err and rows(p) == [0, 1, 2, 3, 4], f"{label} onto its input ({ext}) is refused")
    d = folder()
    p = make(os.path.join(d, "a.shp"))
    arcpy.env.workspace = d
    for label, do in (
        ("relative name", lambda: arcpy.management.CopyFeatures("A.SHP", p)),
        ("layer on the output", lambda: (arcpy.management.MakeFeatureLayer(p, "l"),
                                         arcpy.management.CopyFeatures("l", "a"))),
        ("FeatureClassToShapefile", lambda: arcpy.conversion.FeatureClassToShapefile([p], d)),
        ("FeatureClassToFeatureClass", lambda: arcpy.conversion.FeatureClassToFeatureClass(p, d, "a")),
        ("table over the shapefile's dbf", lambda: arcpy.conversion.TableToTable(p, d, "a")),
        ("Copy folder onto itself", lambda: arcpy.management.Copy(d, d)),
    ):
        err = error_of(do)
        check(err != "" and rows(p) == [0, 1, 2, 3, 4], f"{label}: the input survives ({err[:60]!r})")
    b = make(os.path.join(d, "b.shp"), n=2)
    check(error_of(lambda: arcpy.conversion.TableToTable(b, d, "a")) != "" and len(rows(p) or []) == 5,
          "writing a table never deletes a shapefile of that name")
    arcpy.management.CopyFeatures(p, "c.shp")
    arcpy.management.CopyFeatures(p, "c.shp")
    check(len(rows(os.path.join(d, "c.shp"))) == 5, "another output is still overwritten")


def raster_output_is_input():
    import numpy as np

    d = folder()
    p = os.path.join(d, "dem.tif")
    ds = gdal.GetDriverByName("GTiff").Create(p, 20, 20, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((500000, 10, 0, 2700200, 0, -10))
    ds.SetProjection(UTM.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.tile(np.arange(20, dtype=np.float32) + 100, (20, 1)))
    ds = None
    with open(p, "rb") as f:
        before = f.read()
    for label, do in (
        ("CopyRaster", lambda: arcpy.management.CopyRaster(p, p)),
        ("Resample", lambda: arcpy.management.Resample(p, p, "5")),
        ("Clip", lambda: arcpy.management.Clip(p, "500000 2700000 500100 2700100", p)),
        ("Slope.save", lambda: arcpy.sa.Slope(p).save(p)),
        ("algebra.save", lambda: ((arcpy.sa.Raster(p) * 2) + 1).save(p)),
        ("Con.save", lambda: arcpy.sa.Con(arcpy.sa.Raster(p) > 105, 1, 0).save(p)),
        ("Raster.save", lambda: arcpy.sa.Raster(p).save(p)),
    ):
        err = error_of(do)
        with open(p, "rb") as f:
            same = f.read() == before
        check("000725" in err and same, f"{label} over its input is refused and the file is unchanged")
    out = os.path.join(d, "slope.tif")
    arcpy.sa.Slope(p).save(out)
    check(os.path.isfile(out), "a different output is written")


for c in (selection_then_delete, users_selection_is_used, empty_selection_is_empty, empty_set_from_script,
          user_selects_after_empty, definition_query, selection_and_definition_query,
          selection_outlives_changes, remembered_rows_follow_a_shapefile_renumbering,
          geometry_type_part_of_a_file, layer_id_source,
          truncate_and_workspace, unsaved_edits, toc_names, toc_and_workspace_disagree, delete_tool_on_a_map_layer,
          delete_identical_fields, delete_field_names, join_field_names, long_shapefile_name, output_is_input,
          raster_output_is_input):
    case(c)

QgsProject.instance().removeAllMapLayers()
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
