r"""Diwan branches with the merge engine: columns that exist on one side only are reported and can be brought
across (all or nothing), a sync gives the same files and report as before otherwise, and the previous way is one
setting away.

Run:  engine\bin\python-qgis.bat tests\test_merge3_branch.py
"""
import os
import random
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.environ.get("QGIS_CUSTOM_CONFIG_PATH") or tempfile.mkdtemp()

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import QgsApplication  # noqa: E402

gdal.UseExceptions()
app = QgsApplication([], True)
app.initQgis()

from biruni import merge3  # noqa: E402
from biruni.diwan import branch  # noqa: E402
from biruni.diwan.store import Diwan, DiwanError  # noqa: E402
from biruni.merge3.roads import branch_road  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def square(x, north=10.0, south=0.0):
    return ogr.CreateGeometryFromWkt(f"POLYGON(({x} 0,{x + 5} {south},{x + 10} 0,{x + 10} 10,{x + 5} {north},"
                                     f"{x} 10,{x} 0))")


work = tempfile.mkdtemp()


def make(name, n=12):
    main = os.path.join(work, name + ".gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(main)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32638)
    lyr = ds.CreateLayer("parcels", srs, ogr.wkbPolygon)
    for col, t in (("owner", ogr.OFTString), ("area", ogr.OFTReal)):
        lyr.CreateField(ogr.FieldDefn(col, t))
    for i in range(n):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(square(i * 20))
        f.SetField("owner", f"owner {i + 1}")
        f.SetField("area", 100.0)
        lyr.CreateFeature(f)
    ds = lyr = None
    with Diwan(main) as d:
        d.enable(who="Office")
    br = os.path.join(work, name + "_branch.gpkg")
    branch.make_branch(main, br, "Field")
    return main, br


def change(path, fid, geom=None, **values):
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayerByName("parcels")
    f = lyr.GetFeature(fid)
    if geom is not None:
        f.SetGeometry(geom)
    for k, v in values.items():
        f.SetField(k, v)
    lyr.SetFeature(f)
    ds = lyr = None


def add_column(path, name, kind, values):
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE)
    ds.GetLayerByName("parcels").CreateField(ogr.FieldDefn(name, kind))
    ds = None
    for fid, v in values.items():
        change(path, fid, **{name: v})


def content(path):
    with Diwan(path) as d:
        uids = d.ids("parcels")
        return sorted((uids.get(fid), g, sorted(a.items())) for fid, g, a in d.rows("parcels"))


def columns_of(path):
    with Diwan(path) as d:
        return d._columns("parcels")[2]


# ---- the column the branch added (L22-10) ----------------------------------------------------------------------
main, br = make("cols")
add_column(br, "ملاحظات", ogr.OFTString, {1: "بئر", 2: "سور", 3: ""})
add_column(br, "floors", ogr.OFTInteger, {4: 3})
add_column(main, "deed_zone", ogr.OFTString, {5: "Z1"})
change(main, 1, owner="Office")
change(br, 1, geom=square(0, south=-3.0))
report = branch.sync(main, br, who="Office")
want = [{"table": "parcels", "name": "deed_zone", "in": "main", "values": 1},
        {"table": "parcels", "name": "ملاحظات", "in": "branch", "values": 2},
        {"table": "parcels", "name": "floors", "in": "branch", "values": 1}]
check(report["columns"] == want, f"the report names what is on one side only: {report['columns']}")
check("ملاحظات" not in columns_of(main) and "deed_zone" not in columns_of(br), "nothing is added by itself")
with Diwan(br) as d:
    row = {fid: a for fid, _g, a in d.rows("parcels")}[1]
check(row["ملاحظات"] == "بئر" and row["owner"] == "Office",
      "a feature joined from both sides keeps the branch's own column")

n = branch_road.bring_column(main, br, "parcels", "ملاحظات", into="main", who="Office")
with Diwan(main) as d:
    got = {fid: a.get("ملاحظات") for fid, _g, a in d.rows("parcels")}
    logged = d.con.execute("SELECT COUNT(*) FROM diwan_log WHERE how='column' AND attrs LIKE '%بئر%'").fetchone()[0]
check(n == 2 and got[1] == "بئر" and got[2] == "سور" and not got[3], f"the column arrives with its values ({n})")
check(logged == 1, "each value is a version in the main file's log")
branch_road.bring_column(main, br, "parcels", "floors", into="main", who="Office")
branch_road.bring_column(main, br, "parcels", "deed_zone", into="branch", who="Office")
report = branch_road.sync(main, br, who="Office")
check(report["columns"] == [] and not report["conflicts"], f"then nothing is left over: {report}")
report = branch.sync(main, br, who="Office")
check(report["to_main"] == report["to_branch"] == 0 and content(main) == content(br), "and the two files agree")

for bad in ("fid", "geom", "owner", "OWNER", "diwan_x", "gpkg_y", "a\tb", "nothing"):
    try:
        branch_road.bring_column(main, br, "parcels", bad)
        check(False, f"refused: {bad!r}")
    except DiwanError:
        check(True, f"refused: {bad!r}")

# all or nothing
add_column(br, "extra", ogr.OFTString, {1: "v"})
branch.sync(main, br)
before = content(main)
real = branch._apply


def boom(*_a, **_k):
    raise RuntimeError("injected")


branch._apply = boom
try:
    branch_road.bring_column(main, br, "parcels", "extra")
    check(False, "the failure is said")
except RuntimeError:
    check(True, "the failure is said")
branch._apply = real
check("extra" not in columns_of(main) and content(main) == before, "a failed write leaves no column behind")

# ---- a table on one side only ------------------------------------------------------------------------------------
ds = gdal.OpenEx(br, gdal.OF_VECTOR | gdal.OF_UPDATE)
lyr = ds.CreateLayer("notes", None, ogr.wkbNone)
lyr.CreateField(ogr.FieldDefn("text", ogr.OFTString))
f = ogr.Feature(lyr.GetLayerDefn())
f.SetField("text", "one")
lyr.CreateFeature(f)
ds = lyr = f = None
with Diwan(br) as d:
    d.enable(["notes"])
report = branch.sync(main, br)
check({"table": "notes", "name": "", "in": "branch", "values": 1} in report["columns"], "a table of one side is said")


# ---- the same result as before -------------------------------------------------------------------------------------
def scenario(seed, way):
    merge3.set_enabled("branch", way == "new")
    r = random.Random(seed)
    m, b = make(f"s{seed}_{way}", 6)
    for _ in range(r.randint(3, 14)):
        path, fid = r.choice((m, b)), r.randint(1, 6)
        how = r.random()
        with Diwan(path) as d:
            here = {f for f, _g, _a in d.rows("parcels")}
        if fid not in here:
            continue
        if how < 0.4:
            change(path, fid, geom=square((fid - 1) * 20, north=r.choice((12.0, 14.0)),
                                          south=r.choice((0.0, -2.0))))
        elif how < 0.9:
            change(path, fid, owner=r.choice("abc"), area=r.choice((1.0, 100.0)))
        else:
            ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE)
            ds.GetLayerByName("parcels").DeleteFeature(fid)
            ds = None
    rep = branch.sync(m, b, who="Office")
    rep.pop("columns", None)
    for c in rep["conflicts"]:
        c.pop("uid")
    rep["conflicts"].sort(key=repr)          # the order follows the features' random ids
    rows = [sorted((g, a) for _u, g, a in content(p)) for p in (m, b)]
    return rep, rows


differ, joined, conflicts = [], 0, 0
for seed in range(20):
    old, new = scenario(seed, "old"), scenario(seed, "new")
    if old != new:
        differ.append(seed)
    joined += new[0]["joined"]
    conflicts += len(new[0]["conflicts"])
check(not differ, f"20 random branch days: the same files and report both ways (differ: {differ})")
check(joined > 10 and conflicts > 3, f"... with joins ({joined}) and conflicts ({conflicts})")
check(not merge3._errors, f"no fallback ({merge3._errors})")

merge3.set_enabled("branch", False)
m, b = make("off", 3)
add_column(b, "floors", ogr.OFTInteger, {1: 2})
check(branch.sync(m, b)["columns"] == [], "switched off: the previous way, no list")
merge3.set_enabled("branch", True)
shutil.rmtree(work, ignore_errors=True)
print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
