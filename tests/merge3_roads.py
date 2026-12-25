"""For the tests of merge3's copy roads: a QGIS application, real files and small helpers. Every test process has
its own profile folders, set by whoever runs it."""
import hashlib
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QGIS_CUSTOM_CONFIG_PATH", tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication.instance() or QgsApplication([], True)
app.initQgis()

from osgeo import gdal, ogr, osr  # noqa: E402

gdal.UseExceptions()

from biruni.diwan.store import Diwan  # noqa: E402

work = tempfile.mkdtemp(prefix="merge3_roads_")
failures, passed = [], [0]


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    passed[0] += 1
    if not cond:
        failures.append(msg)


def section(fn):
    print(f"-- {fn.__name__}", flush=True)
    try:
        fn()
    except Exception:  # noqa: BLE001 - one broken part must not hide the others
        traceback.print_exc()
        check(False, f"{fn.__name__} raised")


def done():
    print(f"{passed[0] - len(failures)} passed, {len(failures)} failed")
    sys.stdout.flush()
    os._exit(1 if failures else 0)


def srs(code=32637):
    s = osr.SpatialReference()
    s.ImportFromEPSG(code)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def square_wkt(x, y, w=10, h=None):
    h = w if h is None else h
    return f"POLYGON(({x} {y},{x + w} {y},{x + w} {y + h},{x} {y + h},{x} {y}))"


def gpkg(path, gtype, rows, fields, epsg=32637, layer="t"):
    """``rows``: [(wkt or None, {column: value})]; ``fields``: [(name, OGR type)]."""
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer(layer, srs(epsg) if epsg else None, gtype)
    for name, kind in fields:
        lyr.CreateField(ogr.FieldDefn(name, kind))
    lyr.StartTransaction()
    for wkt, a in rows:
        f = ogr.Feature(lyr.GetLayerDefn())
        if wkt:
            f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        for k, v in a.items():
            if v is not None:
                f.SetField(k, v)
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    lyr = ds = None
    return path


def diwan_file(name, gtype, rows, fields, **kw):
    path = gpkg(os.path.join(work, name + ".gpkg"), gtype, rows, fields, **kw)
    with Diwan(path) as d:
        d.enable()
    return path


def edit_copy(path, fn, layer=None):
    """Another program edits a file."""
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayerByName(layer) if layer else ds.GetLayer(0)
    fn(lyr)
    lyr = ds = None


def main_rows(path, table="t", wkt=False):
    """{n: {column: value}} of the main table (``wkt``: {n: shape})."""
    ds = gdal.OpenEx(path, gdal.OF_VECTOR)
    out = {}
    for f in ds.GetLayerByName(table):
        a = {f.GetFieldDefnRef(i).GetName(): (f.GetField(i) if f.IsFieldSetAndNotNull(i) else None)
             for i in range(f.GetFieldCount())}
        key = a.get("n", f.GetFID())
        out[key] = (f.GetGeometryRef().ExportToWkt() if f.GetGeometryRef() else None) if wkt else a
    return out


def run_return(road, path, copy, table="t"):
    plan = road.plan_return(path, table, copy, work)
    applied = road.apply_return(path, table, plan, "me")
    plan.close()
    return applied


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class Feedback:
    def __init__(self, cancel_after=None):
        self.left = cancel_after

    def isCanceled(self):
        if self.left is None:
            return False
        self.left -= 1
        return self.left < 0

    def setProgress(self, _v):
        pass
