r"""A safety copy of the values of a field before it is deleted, and bringing the field back.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_column_keep.py
BIRUNI_SLOW=1 adds the 500,000-row run.
"""
import ast
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time

import project_ui_testlib as lib  # noqa: E402  (runs next to this file)

lib.boot("en")
from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, QTime  # noqa: E402

from biruni import column_keep as ck  # noqa: E402
from biruni.project_ui import ask  # noqa: E402
from biruni.project_ui.column_keep_ui import ColumnCopiesDialog  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
app = QgsApplication.instance()
ROOT = tempfile.mkdtemp(prefix="biruni_ck_")
COPIES = os.path.join(ROOT, "copies")
ck.copies_dir = lambda: COPIES
PLUGIN = os.path.join(lib.HERE, "..", "app", "plugins", "biruni")
prj = QgsProject.instance()
guard = ck.ColumnKeep(None, prj)
guard.install()
ALL = ["ar", "num", "day", "ts", "ok"]


def spin():
    for _ in range(5):
        app.processEvents()


def copy_files():
    return sorted(n for n in os.listdir(COPIES) if n.endswith(".sqlite")) if os.path.isdir(COPIES) else []


def leftovers():
    return sorted(os.listdir(COPIES)) if os.path.isdir(COPIES) else []


def clear_copies():
    shutil.rmtree(COPIES, ignore_errors=True)


def make_mem(n, geom="Point"):
    mem = QgsVectorLayer(f"{geom}?crs=EPSG:32638&field=key:integer&field=ar:string(40)&field=num:double&field=day:date"
                         "&field=ts:datetime&field=ok:boolean&field=other:string(20)", "m", "memory")
    feats = []
    for i in range(n):
        f = QgsFeature(mem.fields())
        f.setAttributes([i, None if i % 7 == 0 else f"مالك {i}", None if i % 11 == 0 else i * 1.25,
                         None if i % 13 == 0 else QDate(2020, 1, 1).addDays(i),
                         None if i % 5 == 0 else QDateTime(QDate(2021, 1, 1).addDays(i % 300),
                                                           QTime(i % 24, i % 60, i % 60)),
                         None if i % 17 == 0 else i % 2 == 0, f"o{i}"])
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({i} {i % 9})"))
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    return mem


def write(mem, path, driver):
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.fileEncoding = driver, "UTF-8"
    if driver == "GPKG":
        o.layerName = "t"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsProject.instance().transformContext(), o)
    return path


def gpkg(name, n=1000):
    return write(make_mem(n), os.path.join(ROOT, name + ".gpkg"), "GPKG")


def shapefile(name, n=40):
    mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=key:integer&field=fld:string(20)&field=other:string(20)", "m",
                         "memory")
    feats = []
    for i in range(n):
        f = QgsFeature(mem.fields())
        f.setAttributes([i, f"v{i}", f"o{i}"])
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i}.8 0,{i}.8 1,{i} 1,{i} 0))"))
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    os.makedirs(os.path.join(ROOT, name))
    return write(mem, os.path.join(ROOT, name, "p.shp"), "ESRI Shapefile")


def opened(path, name):
    lyr = QgsVectorLayer(path, name, "ogr")
    assert lyr.isValid(), path
    prj.addMapLayer(lyr)
    return lyr


def snapshot(lyr, names):
    return {f.id(): [f[n] for n in names] for f in lyr.getFeatures()}


def by_key(lyr, name):
    return {f["key"]: f[name] for f in lyr.getFeatures()}


def delete_fields(lyr, names, features=(), add=0, stop=True):
    lyr.startEditing()
    lyr.deleteAttributes([lyr.fields().indexOf(n) for n in names])
    if features:
        lyr.deleteFeatures(list(features))
    for i in range(add):
        f = QgsFeature(lyr.fields())
        f.setAttributes([None] * lyr.fields().count())
        f.setAttribute("key", 1000 + i)
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 5,{i}.5 5,{i}.5 6,{i} 5))" if lyr.geometryType() == 2
                                          else f"POINT({i} 5)"))
        lyr.addFeature(f)
    ok = lyr.commitChanges(stop)
    spin()
    return ok


def refused(fn):
    try:
        fn()
    except RuntimeError as e:
        return str(e)
    return ""


POSITIONAL = ("This copy cannot be put back by itself: rows were added or removed since, and this kind of file has no "
              "row numbers of its own. Open it as a table and join it by a field you trust.")

# ---- 1. GeoPackage: the copy, then the field back ----------------------------------------------------------------------
lyr = opened(gpkg("g1"), "g1")
orig = snapshot(lyr, ALL)
types = {n: (lyr.fields().field(n).type(), lyr.fields().field(n).length()) for n in ALL}
check(delete_fields(lyr, ALL), "1. five fields deleted and saved")
files = copy_files()
check(len(files) == 1 and guard.said[-1][0] == "kept", f"1. one copy, and the person is told {guard.said[-1:]}")
c = ck.list_copies()[0]
check(c.rows == 1000 and c.names == ALL and c.stable, f"1. the copy holds 1,000 rows of {c.names}")
con = sqlite3.connect(c.path)
rows = {r[0]: list(r[1:]) for r in con.execute("SELECT * FROM v")}
con.close()
bad = sum(1 for fid, vals in orig.items() for a, b in zip(vals, rows.get(fid, [])) if ck._pack(a) != b)
check(bad == 0 and len(rows) == 1000, f"1. every stored value equals the original, NULL included ({bad} differ of 5,000)")
check(not leftovers() or all(n.endswith(".sqlite") for n in leftovers()), "1. no half-written file is left")
rep = ck.restore(c, lyr)
check(all((lyr.fields().field(n).type(), lyr.fields().field(n).length()) == types[n] for n in ALL),
      "2. the types and lengths of the fields come back")
back = snapshot(lyr, ALL)
same = sum(1 for fid, vals in orig.items() for a, b in zip(vals, back.get(fid, [])) if a == b)
check(same == 5000 and rep.restored == 5000 and rep.missing == 0 and rep.empty == 0,
      f"2. 1,000 of 1,000 rows get their values back ({same} of 5,000 values equal; {rep.restored} restored)")
check(rep.unconverted == 0, "2. no value had to be dropped for its type")

# ---- 3. rows deleted and added after the copy ---------------------------------------------------------------------------
lyr = opened(gpkg("g3"), "g3")
orig = snapshot(lyr, ALL)
delete_fields(lyr, ALL)
c = ck.list_copies()[0]
lyr.startEditing()
lyr.deleteFeatures([f.id() for f in lyr.getFeatures() if f["key"] < 10])
lyr.commitChanges(False)
for i in range(5):
    f = QgsFeature(lyr.fields())
    f.setAttributes([None] * lyr.fields().count())
    f.setAttribute("key", 5000 + i)
    f.setGeometry(QgsGeometry.fromWkt(f"POINT({i} 77)"))
    lyr.addFeature(f)
lyr.commitChanges()
spin()
rep = ck.restore(c, lyr)
check(rep.rows == 990 and rep.missing == 10 and rep.empty == 5, f"3. restored 990, missing 10, 5 new rows {rep.rows, rep.missing, rep.empty}")
new = [f for f in lyr.getFeatures() if f["key"] >= 5000]
check(len(new) == 5 and all(f[n] is None for f in new for n in ALL), "3. the new rows are empty, not filled with another row's values")

# ---- 4. shapefile: the rows are told apart by place -----------------------------------------------------------------------
GONE = [3, 8, 9, 15, 16, 30, 39]


def own_value(lyr, name="fld"):
    return sum(1 for f in lyr.getFeatures() if f[name] == f"v{f['key']}"), sum(1 for f in lyr.getFeatures() if f["key"] < 1000)


lyr = opened(shapefile("s4"), "s4")
delete_fields(lyr, ["fld"], GONE)
c = ck.list_copies()[0]
check(c.meta["exact"] and not c.stable and c.rows == 40 and c.meta["deleted"] == GONE and c.meta["sample"],
      "4. the copy of a shapefile knows the rows deleted with the field")
rep = ck.restore(c, lyr)
good, total = own_value(lyr)
check(total == 33 and good == 33 and rep.missing == 7 and rep.rows == 33,
      f"4. field and 7 rows deleted in one save: {good} of {total} surviving rows get their own value")
check(all(f["other"] == f"o{f['key']}" for f in lyr.getFeatures()), "4. the other fields were not touched")

clear_copies()
lyr = opened(shapefile("s4b"), "s4b")
delete_fields(lyr, ["fld"], GONE, add=3)
rep = ck.restore(ck.list_copies()[0], lyr)
new = [f for f in lyr.getFeatures() if f["key"] >= 1000]
good, total = own_value(lyr)
check(good == 33 and rep.empty == 3 and len(new) == 3 and all(f["fld"] is None for f in new),
      f"4. 7 rows deleted and 3 added with the field: {good} of 33 own values, the 3 new rows empty")

clear_copies()
lyr = opened(shapefile("s4c"), "s4c")
delete_fields(lyr, ["fld"], GONE, stop=False)           # the session goes on: the file is not packed yet
check(lyr.isEditable() and not lyr.isModified(), "4. save and go on: the layer is still being edited")
check("Save or discard" in refused(lambda: ck.restore(ck.list_copies()[0], lyr)), "4. an edited layer is refused")
lyr.rollBack()
spin()
rep = ck.restore(ck.list_copies()[0], lyr)
good, total = own_value(lyr)
check(good == 33 and total == 33, f"4. after the session ended: {good} of {total} own values")

clear_copies()
lyr = opened(shapefile("s4d"), "s4d")
delete_fields(lyr, ["fld"], GONE, stop=False)
guard.bring_back(lyr)
spin()
good, total = own_value(lyr)
check(guard.said[-1][0] == "back" and good == 33 and total == 33 and not lyr.isEditable(),
      f"4. the button of the bar ends the unchanged session and brings the field back ({guard.said[-1][0]})")

# ---- 5. a later change of the rows: refused, never guessed ------------------------------------------------------------------
clear_copies()
lyr = opened(shapefile("s5"), "s5")
delete_fields(lyr, ["fld"], GONE)
c = ck.list_copies()[0]
lyr.startEditing()
lyr.deleteFeatures([next(lyr.getFeatures()).id()])
lyr.commitChanges()
spin()
said = refused(lambda: ck.restore(c, lyr))
check(said == POSITIONAL and "fld" not in lyr.fields().names(), "5. one more row deleted later: refused, nothing written")
tbl = ck.table_layer(c)
check(tbl.isValid() and tbl.featureCount() == 40 and tbl.fields().names()[:2] == ["old_row", "fld"],
      f"5. Open as a table: a valid layer with {tbl.featureCount()} rows")
check(sorted(f["fld"] for f in tbl.getFeatures()) == sorted(f"v{i}" for i in range(40)), "5. the table holds every value")

clear_copies()
lyr = opened(shapefile("s5b"), "s5b")
delete_fields(lyr, ["fld"], GONE)
c = ck.list_copies()[0]
lyr.startEditing()
f = QgsFeature(lyr.fields())
f.setAttributes([77, "x"])
f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 3,1 3,1 4,0 3))"))
lyr.addFeature(f)
lyr.commitChanges()
spin()
check(refused(lambda: ck.restore(c, lyr)) == POSITIONAL, "5. one row added later: refused")

clear_copies()
lyr = opened(shapefile("s5c"), "s5c")
delete_fields(lyr, ["fld"], GONE)
c = ck.list_copies()[0]
lyr.startEditing()                                # the same count, but a shape that was read before the save is not the same
lyr.changeGeometry(0, QgsGeometry.fromWkt("POLYGON((50 50,51 50,51 51,50 50))"))
lyr.commitChanges()
spin()
check(refused(lambda: ck.restore(c, lyr)) == POSITIONAL, "5. a row whose shape was replaced later: refused")

for n, at in ((79, 70), (500, 498), (500, 499)):     # one row out and one in: the same count, the end of the table moved
    clear_copies()
    lyr = opened(shapefile(f"s5d{n}_{at}", n), "s5d")
    delete_fields(lyr, ["fld"])
    c = ck.list_copies()[0]
    lyr.startEditing()
    lyr.deleteFeature(at)
    f = QgsFeature(lyr.fields())
    f.setAttributes([77, "x"])
    f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 3,1 3,1 4,0 3))"))
    lyr.addFeature(f)
    lyr.commitChanges()
    spin()
    check(lyr.featureCount() == n and refused(lambda: ck.restore(c, lyr)) == POSITIONAL,
          f"5. row {at} of {n} deleted and another added later: refused")

# ---- other formats where the row is its place ------------------------------------------------------------------------------------
clear_copies()
mem = QgsVectorLayer("Point?field=key:integer&field=fld:string(20)", "m", "memory")
for i in range(20):
    f = QgsFeature(mem.fields())
    f.setAttributes([i, f"v{i}"])
    f.setGeometry(QgsGeometry.fromWkt(f"POINT({i} 1)"))
    mem.dataProvider().addFeatures([f])
lyr = opened(write(mem, os.path.join(ROOT, "j1.geojson"), "GeoJSON"), "j1")
delete_fields(lyr, ["fld"])
check(ck.list_copies() and not ck.list_copies()[0].stable and ck.list_copies()[0].meta["exact"], "5b. GeoJSON: a field alone")
rep = ck.restore(ck.list_copies()[0], lyr)
check(all(f["fld"] == f"v{f['key']}" for f in lyr.getFeatures()) and rep.rows == 20, "5b. GeoJSON: the field comes back on its rows")
clear_copies()
lyr = opened(write(mem, os.path.join(ROOT, "j2.geojson"), "GeoJSON"), "j2")
delete_fields(lyr, ["fld"], [2, 5])
check(not ck.list_copies()[0].meta["exact"] and refused(lambda: ck.restore(ck.list_copies()[0], lyr)) == POSITIONAL,
      "5b. GeoJSON: a row deleted with the field: its places are not known, refused")

# ---- 6. what makes no copy ---------------------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(gpkg("g6"), "g6")
lyr.startEditing()
lyr.deleteAttribute(lyr.fields().indexOf("other"))
lyr.beforeCommitChanges.emit(True)                # a save that starts and then does not happen
check(len(copy_files()) == 1, "6. the copy is made when the save starts")
lyr.rollBack()
spin()
check(len(leftovers()) == 0, "6. rollback: the copy is removed")
lyr.startEditing()
lyr.addAttribute(QgsField("tmp", QMetaType.Type.QString, "", 10))
lyr.deleteAttribute(lyr.fields().indexOf("tmp"))
lyr.commitChanges()
spin()
check(len(leftovers()) == 0, "6. a field added and deleted in one session: no copy")
mem6 = QgsVectorLayer("Point?field=a:int&field=b:int", "mem6", "memory")
prj.addMapLayer(mem6)
mem6.startEditing()
mem6.deleteAttribute(0)
mem6.commitChanges()
check(len(leftovers()) == 0, "6. a memory layer: no copy")
ck.set_enabled(False)
lyr = opened(gpkg("g6b"), "g6b")
delete_fields(lyr, ["other"])
check(len(leftovers()) == 0 and not ck.enabled(), "6. setting off: no copy")
ck.set_enabled(True)
check(ck.enabled(), "6. the setting is on by default and can be switched back")

# ---- 6b. a layer with a filter: the filter must not hide rows from the copy ---------------------------------------------------------------
clear_copies()
path = gpkg("g6c")
lyr = QgsVectorLayer(path + "|subset=key < 10", "g6c", "ogr")
prj.addMapLayer(lyr)
check(lyr.featureCount() == 10, "6b. the layer shows 10 of 1,000 rows")
delete_fields(lyr, ["other"])
c = ck.list_copies()[0]
check(c.rows == 1000, f"6b. the copy holds all {c.rows} rows, not only the filtered ones")
check("filter" in refused(lambda: ck.restore(c, lyr)), "6b. restoring under a filter is refused")
lyr.setSubsetString("")
rep = ck.restore(c, lyr)
check(all(f["other"] == f"o{f['key']}" for f in lyr.getFeatures()) and rep.rows == 1000, "6b. without the filter all 1,000 rows come back")

# ---- 7. direct deletions (the team code) -------------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(gpkg("g7"), "g7")
pr = lyr.dataProvider()
idx = pr.fields().indexOf("other")
kept = ck.keep_direct(lyr, [idx])
check(kept is not None and kept.path and kept.confirmed and len(copy_files()) == 1 and guard.said[-1][0] != "write",
      "7. keep_direct makes one copy")
pr.deleteAttributes([idx])
lyr.updateFields()
rep = ck.restore(ck.list_copies()[0], lyr)
check(all(f["other"] == f"o{f['key']}" for f in lyr.getFeatures()), "7. a field deleted straight in the data comes back")
with open(os.path.join(PLUGIN, "team", "node.py"), encoding="utf-8") as f:
    lines = f.read().splitlines()
at = [i for i, line in enumerate(lines) if line.strip().endswith("pr.deleteAttributes([idx])")]
check(len(at) == 1 and lines[at[0] - 1].strip() == "column_keep.keep_direct(lyr, [idx])",
      "7. team/node.py calls keep_direct on the line before deleteAttributes")
check(ck.keep_direct(QgsVectorLayer("Point?field=a:int", "m", "memory"), [0]) is None, "7. keep_direct on a memory layer does nothing")

lyr = opened(gpkg("g7b", 50), "g7b")
delete_fields(lyr, ["ar", "num"])
c = ck.list_copies()[0]
ck.restore(c, lyr)
rep = ck.restore(c, lyr)
check(rep.names == ["ar_1", "num_1"] and lyr.fields().names().count("ar_1") == 1, f"7. a name that is taken gets _1 {rep.names}")
lyr = opened(shapefile("s7c"), "s7c")
delete_fields(lyr, ["fld"])
c = ck.list_copies()[0]
ck.restore(c, lyr)
rep = ck.restore(c, lyr)
check(rep.names == ["fld_1"] and max(len(n.encode()) for n in rep.names) <= 10, "7. ... and keeps the shapefile limit of 10 bytes")
r = ck.Report([])
f_list = QgsField("l", QMetaType.Type.QVariantList, "", 0, 0, "", QMetaType.Type.QString)
f_date = QgsField("d", QMetaType.Type.QDate)
f_bool = QgsField("b", QMetaType.Type.Bool)
check(json.loads(ck._pack(["ب", 1])) == ["ب", 1] and ck._unpack(ck._pack(["ب", 1]), f_list, ck._kind(f_list)) == ["ب", 1],
      "7. a list goes in as text and comes back as a list")
check(ck._pack(b"a\x00b") == b"a\x00b" and bytes(ck._unpack(b"a\x00b", QgsField("x", QMetaType.Type.QByteArray), "bytes")) == b"a\x00b",
      "7. binary values keep their bytes")
check(ck._pack(2 ** 64) == str(2 ** 64) and ck._pack(float("nan")) is None and ck._pack(True) == 1 and ck._pack(None) is None,
      "7. a huge number, NaN, a boolean and NULL are stored safely")
check(ck._unpack(1, f_bool, "bool") is True and ck._unpack("2020-03-04", f_date, "conv") == QDate(2020, 3, 4)
      and ck._unpack("zz", f_date, "conv", r) is None and r.unconverted == 1, "7. values come back in their type; one that does not fit is counted")

# ---- 9. old copies: how many, how big, how old --------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(gpkg("g9", 300), "g9")
ck.MAX_COPIES = 100
for i in range(25):
    ck.keep(lyr, [lyr.dataProvider().fields().indexOf("other")], confirmed=True)
names = copy_files()
old = f"{int((time.time() - 31 * 86400) * 1e9):020d}-old.sqlite"
os.replace(os.path.join(COPIES, names[0]), os.path.join(COPIES, old))
ck.MAX_COPIES = 20
ck.prune()
left = copy_files()
check(len(left) == 20 and old not in left and left[-1] == sorted(names)[-1], f"9. 25 copies, one 31 days old: {len(left)} left, the old one gone")
total = sum(os.path.getsize(os.path.join(COPIES, n)) for n in left)
ck.MAX_TOTAL = total // 2
ck.prune()
left = copy_files()
total2 = sum(os.path.getsize(os.path.join(COPIES, n)) for n in left)
check(0 < len(left) < 20 and total2 <= ck.MAX_TOTAL and left[-1] == sorted(names)[-1],
      f"9. over the size cap: {len(left)} left, {total2} bytes of {ck.MAX_TOTAL}, the newest kept")
ck.MAX_TOTAL = 500 * 1024 * 1024
clear_copies()
os.makedirs(COPIES)
part = os.path.join(COPIES, "x.part")
fresh = os.path.join(COPIES, "y.part")
for p in (part, fresh):
    open(p, "w").close()
os.utime(part, (time.time() - 7200, time.time() - 7200))
k = ck.keep(lyr, [lyr.dataProvider().fields().indexOf("other")], confirmed=False)
os.replace(k.path, os.path.join(COPIES, f"{int((time.time() - 7200) * 1e9):020d}-unconfirmed.sqlite"))
ck.prune()
check(not os.path.exists(part) and os.path.exists(fresh) and not copy_files(),
      "9. a .part and an unconfirmed copy older than an hour are removed, a fresh .part stays")

# ---- 10. a file that is not what it says ---------------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(gpkg("g10"), "g10")
other = opened(gpkg("g10b"), "g10b")
delete_fields(lyr, ["other"])
c = ck.list_copies()[0]
check(refused(lambda: ck.restore(c, other)) == "This copy belongs to another layer.", "10. a copy for another source is refused")
check("other" not in other.fields().names() or other.fields().names().count("other") == 1, "10. ... and nothing was added to it")
con = sqlite3.connect(c.path)
con.execute("CREATE TABLE extra (x)")
con.commit()
con.close()
check(not ck.list_copies() and refused(lambda: ck.restore(c, lyr)).startswith("The copy file is damaged"),
      "10. a third table: refused, and not listed")
clear_copies()
lyr = opened(gpkg("g10c"), "g10c")
delete_fields(lyr, ["other"])
c = ck.list_copies()[0]
con = sqlite3.connect(c.path)
con.execute("UPDATE meta SET v = '1000000000' WHERE k = 'rows'")
con.commit()
con.close()
check(not ck.list_copies() and "damaged" in refused(lambda: ck.restore(c, lyr)), "10. a copy that claims 10^9 rows: refused")
clear_copies()
lyr = opened(gpkg("g10d"), "g10d")
delete_fields(lyr, ["other"])
c = ck.list_copies()[0]
con = sqlite3.connect(c.path)
con.execute("DELETE FROM meta WHERE k = 'fields'")
con.commit()
con.close()
check(not ck.list_copies(), "10. a copy without its field list: refused")
with open(os.path.join(COPIES, "garbage.sqlite"), "wb") as f:
    f.write(b"not a database" * 100)
check(not ck.list_copies(), "10. a file that is not a database is skipped")

# ---- 11. a copy that fails must not stop the save ------------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(gpkg("g11"), "g11")
real = ck.keep


def boom(*_a, **_k):
    raise RuntimeError("probe")


ck.keep = boom
ok = delete_fields(lyr, ["other"])
ck.keep = real
check(ok and "other" not in lyr.fields().names() and guard.said[-1] == ("write", lyr.id()),
      f"11. keep raises: the save succeeds, the person is told {guard.said[-1][0]}")
clear_copies()
lyr = opened(gpkg("g11b"), "g11b")
real_load = ck._write


def full(*_a, **_k):
    raise OSError("disk full")


ck._write = full
ok = delete_fields(lyr, ["other"])
ck._write = real_load
check(ok and guard.said[-1][0] == "write" and not leftovers(), "11. the copy cannot be written: told, no file left, save done")

# ---- 12. project transactions --------------------------------------------------------------------------------------------------------------------
prj.removeAllMapLayers()
clear_copies()
lyr = opened(gpkg("g12"), "g12")
try:
    prj.setTransactionMode(Qgis.TransactionMode.AutomaticGroups)
    mode = "on"
except Exception as e:  # noqa: BLE001
    mode = f"not possible ({e})"
lyr.startEditing()
lyr.deleteAttribute(lyr.fields().indexOf("other"))
survived = lyr.commitChanges()
spin()
check(True, f"12. transaction mode {mode}: no crash (save {'done' if survived else 'refused'}, {len(copy_files())} copies)")
try:
    prj.setTransactionMode(Qgis.TransactionMode.Disabled)
except Exception:  # noqa: BLE001
    pass
prj.removeAllMapLayers()


# ---- 8. a table that is too large ------------------------------------------------------------------------------------------------------------------
def big(name, n):
    path = write(QgsVectorLayer("None?field=name:string(20)&field=grp:integer", "b", "memory"), os.path.join(ROOT, name + ".gpkg"),
                 "GPKG")
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=OFF")
    con.executemany("INSERT INTO t (name, grp) VALUES (?, ?)", ((f"عنصر رقم {i:08d}", i % 97) for i in range(n)))
    con.commit()
    con.close()
    return path


clear_copies()
lyr = opened(big("big", 200000), "big")
check(lyr.featureCount() == 200000, "8. a table of 200,000 rows")
ck.MAX_BYTES = 1024 * 1024
ok = delete_fields(lyr, ["name"])
ck.MAX_BYTES = 200 * 1024 * 1024
check(ok and "name" not in lyr.fields().names() and not leftovers() and guard.said[-1] == ("big", lyr.id()),
      f"8. over the size limit: no file left, message kind big, the save went through {guard.said[-1][0]}")
prj.removeAllMapLayers()
clear_copies()
lyr = opened(big("slowcopy", 100000), "slowcopy")
ck.MAX_SECONDS = 0.0
kept = ck.keep(lyr, [lyr.dataProvider().fields().indexOf("name")])
ck.MAX_SECONDS = 30
check(kept.failed == "big" and not kept.path and not leftovers(), "8. over the time limit: stopped, no file left")

# ---- 13. speed ---------------------------------------------------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(big("speed", 200000), "speed")
idx = lyr.dataProvider().fields().indexOf("name")
t0 = time.perf_counter()
kept = ck.keep(lyr, [idx], confirmed=True)
t_keep = time.perf_counter() - t0
check(kept.path and t_keep <= 2.5, f"13. 200,000 rows: keep {t_keep:.2f} s (limit 2.5 s), file {os.path.getsize(kept.path) / 1e6:.1f} MB")
delete_fields(lyr, ["name"])
c = ck.list_copies()[0]
t0 = time.perf_counter()
rep = ck.restore(c, lyr)
t_back = time.perf_counter() - t0
sample = [f["name"] for f, _ in zip(lyr.getFeatures(), range(3))]
check(rep.rows == 200000 and sample == [f"عنصر رقم {i:08d}" for i in range(3)], f"13. 200,000 rows restored in {t_back:.2f} s")
print(f"NUMBERS 200k: keep {t_keep:.2f} s, restore {t_back:.2f} s", flush=True)
prj.removeAllMapLayers()
if os.environ.get("BIRUNI_SLOW"):
    clear_copies()
    lyr = opened(big("slow", 500000), "slow")
    idx = lyr.dataProvider().fields().indexOf("name")
    t0 = time.perf_counter()
    kept = ck.keep(lyr, [idx], confirmed=True)
    t_keep = time.perf_counter() - t0
    size = os.path.getsize(kept.path) / 1e6 if kept.path else 0
    check(kept.path and t_keep <= 6 and size <= 30, f"13. 500,000 rows: keep {t_keep:.2f} s (limit 6 s), file {size:.1f} MB (limit 30 MB)")
    delete_fields(lyr, ["name"])
    t0 = time.perf_counter()
    ck.restore(ck.list_copies()[0], lyr)
    t_back = time.perf_counter() - t0
    check(t_back <= 15, f"13. 500,000 rows restored in {t_back:.2f} s (limit 15 s)")
    print(f"NUMBERS 500k: keep {t_keep:.2f} s, {size:.1f} MB, restore {t_back:.2f} s", flush=True)
    prj.removeAllMapLayers()

# ---- 14. the window ------------------------------------------------------------------------------------------------------------------------------------
clear_copies()
lyr = opened(gpkg("g14"), "g14")
delete_fields(lyr, ["ar", "num"])
plugin = lib.Plugin()
dlg = ColumnCopiesDialog(plugin, lyr)
check(len(dlg.rows) == 1 and "ar" in dlg.rows[0].text() and not dlg.empty.isVisibleTo(dlg), "14. the window lists the copy")
check(len(dlg.rows[0].findChildren(type(dlg.delete_all_btn))) == 3, "14. a row has Bring it back, Open as a table and Delete")
dlg._back(dlg.rows[0].key)
check("ar" in lyr.fields().names() and dlg.note.isVisibleTo(dlg) and "is back in" in dlg.note.text(), f"14. Bring it back from the window: {dlg.note.text()[:60]}")
before = len(prj.mapLayers())
buttons = [b for b in dlg.rows[0].findChildren(type(dlg.delete_all_btn)) if b.property("act") == "table"]
buttons[0].click()
check(len(prj.mapLayers()) == before + 1, "14. Open as a table adds the values as a layer")
dlg.keep_box.setChecked(False)
check(not ck.enabled(), "14. the check box switches the setting")
dlg.keep_box.setChecked(True)
ask.answers[:] = [False]
[b for b in dlg.rows[0].findChildren(type(dlg.delete_all_btn)) if b.property("act") == "delete"][0].click()
check(len(copy_files()) == 1, "14. Delete on one copy asks first, and No keeps it")
ask.answers[:] = [True]
dlg._delete_all()
check(not copy_files() and dlg.empty.isVisibleTo(dlg), "14. Delete all, after the question, empties the list")
other = lib.Plugin()
tt_dlg = __import__("biruni.table_tools_dialog", fromlist=["x"]).TableToolsDialog(other, lyr)
check(tt_dlg.copies_btn.text() == "Deleted fields…", "14. Table tools has the Deleted fields button")
dlg.release()

# ---- 15. the code and its words -------------------------------------------------------------------------------------------------------------------------
FILES = [os.path.join(PLUGIN, n) for n in ("column_keep.py", os.path.join("project_ui", "column_keep_ui.py"))]
check(not any(testing.closures_in(p) for p in FILES), "15. no lambda or nested function is given to a signal or timer")
long = [(os.path.basename(p), i + 1) for p in FILES + [__file__] for i, line in enumerate(open(p, encoding="utf-8")) if len(line.rstrip("\n")) > 120]
check(not [x for x in long if x[0] != os.path.basename(__file__)], f"15. no line over 120 characters {long[:2]}")


def literals(path):
    out = set()
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            fn = n.func
            if (fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")) == "tr":
                out.add(n.args[0].value)
    return out


texts = set()
for p in FILES + [os.path.join(PLUGIN, "table_tools_dialog.py")]:
    texts |= literals(p)
new = {}
for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
    with open(os.path.join(PLUGIN, "i18n", lang + ".json"), encoding="utf-8") as f:
        have = json.load(f)
    new[lang] = {t: have[t] for t in texts if t in have}
missing = sorted((lang, t) for lang in new for t in texts if t not in new[lang])
check(not missing, f"15. every text is translated in six languages {missing[:2]}")
ph = lambda s: sorted(re.findall(r"\{\w+\}", s))  # noqa: E731
check(all(ph(k) == ph(v) for lang in new for k, v in new[lang].items()), "15. placeholders are identical in every translation")
emoji = re.compile("[\u2600-\u27bf\U0001F300-\U0001FAFF\u2b50\u2b06\u2705]")
check(not [t for t in list(texts) + [v for lang in new.values() for v in lang.values()] if emoji.search(t) or "\u2014" in t],
      "15. no emoji and no long dash in the texts")
check(not [v for v in new["fa"].values() if re.search("[\u064a\u0643]", v)], "15. Persian uses ی and ک")
check(not [k for k in new if set(new[k]) != set(new["ar"])], "15. the six languages have the same keys")
check(not [v for v in new["ar"].values() if re.search(r"(?<![\u0621-\u064A])(مش|اللي|ده|دي|عشان|كمان|دلوقتي|فولدر)(?![\u0621-\u064A])", v)],
      "15. Arabic is formal")

shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(done())
