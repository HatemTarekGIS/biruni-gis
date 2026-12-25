r"""The GeoPackage writer (merge3.apply.apply_ogr) by itself: all or nothing, what it refuses, new columns, lists of
values, and the backups it keeps.

Run:  engine\bin\python-qgis.bat tests\test_merge3_apply.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import (app, check, done, diwan_file, edit_copy, main_rows, run_return, section, sha, square_wkt,  # noqa
                          work)

import glob  # noqa: E402
import stat  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402

from biruni import merge3  # noqa: E402
from biruni.diwan.store import Diwan  # noqa: E402
from biruni.merge3 import apply, model, record  # noqa: E402
from biruni.merge3.model import THEIRS, State  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

FIELDS = (("owner", ogr.OFTString), ("n", ogr.OFTInteger))


def file(name, fields=FIELDS, count=5):
    rows = [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"o{i}", "n": i}) for i in range(count)]
    return diwan_file(name, ogr.wkbPolygon, rows, fields)


def current(p):
    t = apply.OgrTable(p, "t")
    out = dict(t.rows())
    t.close()
    return out


def run(p):
    return record.Run("me", "test", "", "diwan", "t")


def backups(p):
    return glob.glob(p[:-5] + ".before-return-*.gpkg")


def changed(state, **values):
    return State(state.g, {**state.a, **values})


def all_or_nothing():
    p = file("atomic")
    with Diwan(p) as d:
        d.con.execute("CREATE TRIGGER stop BEFORE INSERT ON t WHEN NEW.n = 999 BEGIN SELECT RAISE(ABORT, 'no'); END")
        d.con.commit()
    now = current(p)
    patch = merge3.plan.Patch()
    patch.sets = [(f"k{fid}", fid, s, changed(s, owner="new"), ["owner"]) for fid, s in list(now.items())[:2]]
    patch.sets = [(None, fid, before, after, cols) for _k, fid, before, after, cols in patch.sets]
    patch.dels = [(None, 5, now[5])]
    patch.adds = [(("born", 1), State(now[1].g, {"owner": "x", "n": 999}))]
    rows, columns = main_rows(p), len(current(p)[1].a)
    before = sha(p)
    try:
        apply.apply_ogr(p, "t", patch, run(p))
        check(False, "a failure at the last row")
    except Exception as e:  # noqa: BLE001
        check(main_rows(p) == rows and len(current(p)[1].a) == columns,
              f"a failure at the last row: every row is as it was ({type(e).__name__})")
    print(f"   same sha256: {sha(p) == before}")
    patch.adds = [(("born", 1), State(now[1].g, {"owner": "x", "n": 9, "gone": 1}))]
    try:
        apply.apply_ogr(p, "t", patch, run(p))
        check(False, "a column that is not there")
    except apply.Stale:
        check(main_rows(p) == rows, "a column that is not there: nothing is written")


def refused():
    p = file("readonly")
    now = current(p)
    patch = merge3.plan.Patch()
    patch.sets = [(None, 1, now[1], changed(now[1], owner="new"), ["owner"])]
    before = sha(p)
    os.chmod(p, stat.S_IREAD)
    try:
        apply.apply_ogr(p, "t", patch, run(p))
        check(False, "a read-only file")
    except apply.Stale:
        check(sha(p) == before and not backups(p), "a read-only file is not written")
    finally:
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    edit_copy(p, lambda lyr: [f.SetField("owner", "moved on") or lyr.SetFeature(f) for f in lyr if f.GetFID() == 1],
              "t")
    try:
        apply.apply_ogr(p, "t", patch, run(p))
        check(False, "a stale row")
    except apply.Stale:
        check(main_rows(p)[0]["owner"] == "moved on" and not backups(p), "a row edited since: nothing, no backup")
    empty = apply.apply_ogr(p, "t", merge3.plan.Patch(), run(p))
    check(not backups(p) and empty.counts == {"add": 0, "change": 0, "delete": 0}, "an empty patch writes nothing")


def only_listed():
    p = file("listed")
    now = current(p)
    patch = merge3.plan.Patch()
    patch.sets = [(None, 1, now[1], State(now[2].g, {"owner": "new", "n": 77}), ["owner"])]
    apply.apply_ogr(p, "t", patch, run(p))
    after = current(p)[1]
    check(after.a == {"owner": "new", "n": 0} and after.g == now[2].g, f"only the listed column ({after.a})")


def new_column():
    p = file("column")
    c = os.path.join(work, "column_copy.gpkg")
    road.export(p, "t", c)

    def add(lyr):
        lyr.CreateField(ogr.FieldDefn("surveyed", ogr.OFTString))
        for f in lyr:
            if f.GetField("n") == 2:
                f.SetField("surveyed", "yes")
                lyr.SetFeature(f)

    edit_copy(c, add)
    plan = road.plan_return(p, "t", c, work)
    check([g.kind for g in plan.groups()] == ["NEW_COLUMN"] and "surveyed" not in main_rows(p)[2],
          "a new column is a question")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check("surveyed" not in main_rows(p)[2], "left open: not created")
    road.export(p, "t", c)
    edit_copy(c, add)
    plan = road.plan_return(p, "t", c, work)
    plan.answer(THEIRS, like=plan.groups()[0].like)
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(main_rows(p)[2].get("surveyed") == "yes" and main_rows(p)[1]["surveyed"] is None, "accepted: created")


def domain():
    p = file("domain", (("owner", ogr.OFTString), ("n", ogr.OFTInteger)))
    ds = gdal.OpenEx(p, gdal.OF_VECTOR | gdal.OF_UPDATE)
    ds.AddFieldDomain(ogr.CreateCodedFieldDomain("owners", "", ogr.OFTString, ogr.OFSTNone,
                                                 {f"o{i}": f"owner {i}" for i in range(5)}))
    lyr = ds.GetLayerByName("t")
    i = lyr.GetLayerDefn().GetFieldIndex("owner")
    alter = ogr.FieldDefn("owner", ogr.OFTString)
    alter.SetDomainName("owners")
    lyr.AlterFieldDefn(i, alter, ogr.ALTER_DOMAIN_FLAG)
    lyr = ds = None
    c = os.path.join(work, "domain_copy.shp")
    road.export(p, "t", c)
    edit_copy(c, lambda lyr: [f.SetField("owner", "nobody") or lyr.SetFeature(f) for f in lyr if f.GetField("n") == 1])
    plan = road.plan_return(p, "t", c, work)
    check(plan.open() == 1 and not plan.patch().sets, f"a code outside the list is a question ({plan.groups()})")
    plan.close()


def backup_kept():
    p = file("backups")
    keep = p[:-5] + ".before-return-mine.gpkg"
    open(keep, "w").write("not ours to delete")
    for i in range(5):
        now = current(p)
        patch = merge3.plan.Patch()
        patch.sets = [(None, 1, now[1], changed(now[1], owner=f"v{i}"), ["owner"])]
        applied = apply.apply_ogr(p, "t", patch, run(p))
        check(os.path.isfile(applied.backup), f"a backup before the write, and it stays (run {i})")
    found = [f for f in backups(p) if f != keep]
    check(len(found) == 3 and os.path.isfile(keep), f"the newest three, other files stay ({len(found)})")


for part in (all_or_nothing, refused, only_listed, new_column, domain, backup_kept):
    section(part)
done()
