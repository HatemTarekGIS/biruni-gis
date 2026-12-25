r"""The Diwan road of merge3 with real files and no window: L22-4, a real conflict, the same change twice, shapes
joined, personal columns, deletions, a division, unreadable values, a moved point without height, old copies, the
second return, undo, freshness and cancel.

Run:  engine\bin\python-qgis.bat tests\test_merge3_diwan_road.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import (app, check, done, diwan_file, edit_copy, main_rows, run_return, section, sha, square_wkt,  # noqa
                          work, Feedback)

import glob  # noqa: E402
import json  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402

from biruni import merge3  # noqa: E402
from biruni.diwan.store import Diwan, UID_FIELD  # noqa: E402
from biruni.merge3 import apply, model, record, ticket  # noqa: E402
from biruni.merge3.model import OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

FIELDS = (("owner", ogr.OFTString), ("n", ogr.OFTInteger), ("secret", ogr.OFTString))


def file(name, count=8, **kw):
    rows = [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"o{i}", "n": i, "secret": f"s{i}"})
            for i in range(count)]
    return diwan_file(name, ogr.wkbPolygon, rows, FIELDS, **kw)


def export(p, ext, **kw):
    out = os.path.join(work, os.path.basename(p)[:-5] + "_copy" + ext)
    road.export(p, "t", out, **kw)
    return out


def set_value(n, col, value):
    def fn(lyr):
        for f in lyr:
            if f.GetField("n") == n:
                f.SetField(col, value) if value is not None else f.SetFieldNull(col)
                lyr.SetFeature(f)
    return fn


def set_shape(n, wkt):
    def fn(lyr):
        for f in lyr:
            if f.GetField("n") == n:
                f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
                lyr.SetFeature(f)
    return fn


def office(p, *fns):
    for fn in fns:
        edit_copy(p, fn, "t")
    with Diwan(p) as d:
        d.reconcile("t", "office", "biruni")


def l22_4():
    for ext in (".shp", ".geojson", ".gpkg", ".kml", ".csv", ".fgb", ".xlsx"):
        p = file("l22" + ext[1:])
        c = export(p, ext)
        plan = road.plan_return(p, "t", c, work)
        check(plan.open() == 0 and not plan.patch().sets and not plan.patch().adds and not plan.patch().dels,
              f"{ext}: an untouched copy changes nothing and asks nothing ({plan.counts})")
        plan.close()
        office(p, set_value(1, "owner", "office"))
        if ext == ".xlsx":
            import openpyxl

            book = openpyxl.load_workbook(c)
            ws = book.active
            head = [x.value for x in ws[1]]
            for row in ws.iter_rows(min_row=2):
                if row[head.index("n")].value == 2:
                    row[head.index("owner")].value = "copy"
            book.save(c)
        elif ext == ".csv":                  # GDAL cannot rewrite a CSV row: another program edits the text
            text = open(c, encoding="utf-8").read().replace(",o2,", ",copy,")
            open(c, "w", encoding="utf-8").write(text)
        else:
            edit_copy(c, set_value(2, "owner", "copy"))
        plan = road.plan_return(p, "t", c, work)
        before = sha(p)
        check(plan.open() == 0, f"{ext}: no question ({plan.counts})")
        check(sha(p) == before, f"{ext}: planning wrote nothing")
        road.apply_return(p, "t", plan, "me")
        plan.close()
        rows = main_rows(p)
        check(rows[1]["owner"] == "office" and rows[2]["owner"] == "copy" and rows[2]["secret"] == "s2",
              f"{ext}: both changes are there ({rows[1]['owner']}, {rows[2]['owner']})")


def conflict():
    p = file("conflict")
    c = export(p, ".shp")
    office(p, set_value(3, "owner", "here"))
    edit_copy(c, set_value(3, "owner", "there"))
    plan = road.plan_return(p, "t", c, work)
    rows = plan.rows(plan.groups()[0].like)
    check(plan.open() == 1 and rows[0].base == "o3" and rows[0].ours == "here" and rows[0].theirs == "there",
          f"one question holds base, ours and theirs ({rows[0].base}, {rows[0].ours}, {rows[0].theirs})")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(main_rows(p)[3]["owner"] == "here", "left open: the main file's value stays")
    check(len(record.questions(p)) == 1, "the open question is in the record")
    again = road.plan_return(p, "t", c, work)
    check(again.open() == 1 and not again.patch().sets, "left open: the second return asks it again")
    again.close()
    p = file("conflict2")
    c = export(p, ".geojson")
    office(p, set_value(3, "owner", "here"))
    edit_copy(c, set_value(3, "owner", "there"))
    plan = road.plan_return(p, "t", c, work)
    plan.answer(THEIRS, like=plan.groups()[0].like)
    applied = road.apply_return(p, "t", plan, "me")
    plan.close()
    check(main_rows(p)[3]["owner"] == "there", "take the copy's writes it")
    check(applied.backup and os.path.exists(applied.backup), "the file as it was is kept")
    check(record.runs(p)[0].by == "me" and record.runs(p)[0].counts["change"] == 1, "the record says who")


def same_and_joined():
    p = file("joined")
    c = export(p, ".shp")
    north = "POLYGON((500000 2700000,500010 2700000,500010 2700012,500000 2700010,500000 2700000))"
    south = "POLYGON((500000 2699998,500010 2700000,500010 2700010,500000 2700010,500000 2700000))"
    office(p, set_shape(0, north.replace("500000 2700000,500010", "500000 2700000,500010", 1)),
           set_value(1, "owner", "both"))
    edit_copy(c, set_shape(0, "POLYGON((500000 2700000,500010 2699997,500010 2700010,500000 2700010,500000 2700000))"))
    edit_copy(c, set_value(1, "owner", "both"))
    plan = road.plan_return(p, "t", c, work)
    check(plan.open() == 0 and plan.counts["joined"] >= 1 and plan.counts["both_same"] >= 1,
          f"north here and south there are joined, the same change is one ({plan.counts})")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    g = ogr.CreateGeometryFromWkt(main_rows(p, wkt=True)[0])
    pts = {(round(g.GetGeometryRef(0).GetX(i), 3), round(g.GetGeometryRef(0).GetY(i), 3))
           for i in range(g.GetGeometryRef(0).GetPointCount())}
    check((500010.0, 2700012.0) in pts and (500010.0, 2699997.0) in pts, f"both moves are in the shape ({pts})")


def personal():
    p = file("personal")
    c = export(p, ".shp", leave_out=["secret"])
    with Diwan(p) as d:
        d.export("t", os.path.join(work, "unused.shp"), leave_out=["secret"])
    t = ticket.find(p, json.load(open(c + ".diwan.json", encoding="utf-8"))["ticket"])
    n, info = t.table("t")
    check("secret" not in info["sent"] and all("secret" not in t.image(n, u).a for u in t.entries(n)),
          "a column left out is nowhere in the ticket")
    t.shut()
    office(p, set_value(2, "secret", "kept"))
    edit_copy(c, set_value(2, "owner", "x"))

    def add(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500500, 2700000)))
        f.SetField("n", 99)
        lyr.CreateFeature(f)

    edit_copy(c, add)
    plan = road.plan_return(p, "t", c, work)
    road.apply_return(p, "t", plan, "me")
    plan.close()
    rows = main_rows(p)
    check(rows[2]["secret"] == "kept" and rows[2]["owner"] == "x" and rows[99]["secret"] is None,
          f"the personal column is untouched; a new feature has it empty ({rows[2]['secret']}, {rows[99]['secret']})")


def deletes():
    p = file("deletes", 20)
    c = export(p, ".gpkg")
    office(p, set_value(5, "owner", "changed here"))

    def drop(lyr):
        for f in list(lyr):
            if f.GetField("n") in (4, 5):
                lyr.DeleteFeature(f.GetFID())

    edit_copy(c, drop)
    plan = road.plan_return(p, "t", c, work)
    kinds = sorted(g.kind for g in plan.groups())
    check(kinds == ["GONE_THERE", "NOT_IN_COPY"] and plan.open() == 1,
          f"gone and unchanged: one ticked group; gone and changed here: a question ({kinds})")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    rows = main_rows(p)
    check(4 not in rows and 5 in rows, "the unchanged one is deleted, the changed one stays")
    again = road.plan_return(p, "t", c, work)
    check(not again.patch().dels and again.open() == 1,
          "the second return deletes nothing and asks again about the one still waiting")
    again.close()
    p = file("partial", 10)
    c = export(p, ".gpkg")

    def most(lyr):
        for f in list(lyr):
            if f.GetField("n") > 3:
                lyr.DeleteFeature(f.GetFID())

    edit_copy(c, most)
    plan = road.plan_return(p, "t", c, work)
    check(not plan.patch().dels, "more than a fifth missing: nothing is deleted by default")
    plan.close()


def split_and_join():
    p = file("split")
    c = export(p, ".gpkg")

    def split(lyr):
        for f in list(lyr):
            if f.GetField("n") == 2:
                f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500040, 2700000, 5, 10)))
                lyr.SetFeature(f)
                g = f.Clone()
                g.SetFID(-1)
                g.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500045, 2700000, 5, 10)))
                lyr.CreateFeature(g)

    edit_copy(c, split)
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    check(len(patch.sets) == 1 and len(patch.adds) == 1 and not patch.dels and plan.open() == 0,
          f"divided in two: one keeps the identity, one is new ({len(patch.sets)}, {len(patch.adds)})")
    plan.close()
    office(p, set_shape(2, square_wkt(500040, 2700000, 10, 11)))
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    check(plan.open() >= 1 and not patch.adds and not patch.sets,
          f"also changed here: one question, the parts wait for it ({plan.open()}, {len(patch.adds)})")
    plan.close()
    p = file("join")
    office(p, set_shape(1, square_wkt(500010, 2700000)))
    c = export(p, ".gpkg")

    def join(lyr):
        for f in list(lyr):
            if f.GetField("n") == 0:
                f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500000, 2700000, 20, 10)))
                lyr.SetFeature(f)
            elif f.GetField("n") == 1:
                lyr.DeleteFeature(f.GetFID())

    edit_copy(c, join)
    plan = road.plan_return(p, "t", c, work)
    q = plan.rows(plan.groups()[0].like)[0]
    check(q.tie.startswith("join:") and len(plan.patch().sets) == 1 and len(plan.patch().dels) == 1,
          f"two joined are tied ({q.tie})")
    plan.answer(OURS, [q.qid])
    check(not plan.patch().sets and not plan.patch().dels, "keeping one keeps both as they were")
    plan.close()


def unreadable():
    p = file("unreadable")
    c = export(p, ".geojson")
    data = json.load(open(c, encoding="utf-8"))
    for f in data["features"]:
        f["properties"]["n"] = str(f["properties"]["n"])
    data["features"][1]["properties"]["n"] = "seven"
    json.dump(data, open(c, "w", encoding="utf-8"))
    plan = road.plan_return(p, "t", c, work)
    check([g.kind for g in plan.groups()] == ["UNREADABLE"], f"text in a number column is a question ({plan.counts})")
    plan.close()
    p = diwan_file("height", ogr.wkbLineString25D,
                   [("LINESTRING Z (500000 2700000 50,500010 2700000 51)", {"owner": "a"})], FIELDS[:1])
    c = export(p, ".geojson")
    data = json.load(open(c, encoding="utf-8"))
    data["features"][0]["geometry"]["coordinates"] = [[500000, 2700000], [500020, 2700000]]
    json.dump(data, open(c, "w", encoding="utf-8"))
    plan = road.plan_return(p, "t", c, work)
    check([g.kind for g in plan.groups()] == ["HEIGHTS"] and not plan.patch().sets,
          f"a moved point without height is a question ({[g.kind for g in plan.groups()]})")
    plan.close()


def lost_ids():
    p = file("lost")
    c = export(p, ".gpkg")

    def lose(lyr):
        for f in list(lyr):
            f.SetFieldNull(UID_FIELD)
            if f.GetField("n") == 2:
                f.SetField("owner", "renamed")
            if f.GetField("n") == 3:
                f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500061, 2700000)))
            lyr.SetFeature(f)

    edit_copy(c, lose)
    plan = road.plan_return(p, "t", c, work)
    kinds = [g.kind for g in plan.groups()]
    check(kinds == ["FOUND_BY_LOOK"] and plan.open() == 2 and not plan.patch().adds and not plan.patch().dels,
          f"without ids: recognised by shape or values, one group of questions ({kinds}, {plan.counts})")
    plan.close()
    p = diwan_file("twins", ogr.wkbPolygon, [(square_wkt(500000, 2700000), {"owner": "a"}),
                                            (square_wkt(500000, 2700000), {"owner": "b"})], FIELDS[:1])
    c = export(p, ".gpkg")

    def twins(lyr):
        fs = list(lyr)
        for f in fs:
            f.SetFieldNull(UID_FIELD)
            f.SetField("owner", "c")
            lyr.SetFeature(f)

    edit_copy(c, twins)
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    check(not patch.sets and not patch.adds and not patch.dels and
          "UNSURE" in [g.kind for g in plan.groups()], f"ambiguous: questions, never a guess ({plan.groups()})")
    plan.close()


def second_return():
    p = file("twice")
    c = export(p, ".shp")

    def first(lyr):
        set_value(1, "owner", "day1")(lyr)
        lyr.ResetReading()
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500500, 2700000)))
        f.SetField("n", 100)
        lyr.CreateFeature(f)

    edit_copy(c, first)
    run_return(road, p, c)
    edit_copy(c, set_value(1, "owner", "day2"))
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    check(plan.open() == 0 and len(patch.sets) == 1 and not patch.adds and not patch.dels,
          f"only what is new since the last return ({len(patch.sets)}, {len(patch.adds)}, {plan.open()})")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    edit_copy(c, set_value(100, "owner", "born again"))
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    check(len(patch.adds) == 0 and (len(patch.sets) == 1 or plan.open() == 1),
          f"a feature born in the field and changed is found again ({len(patch.sets)}, {len(patch.adds)}, "
          f"{plan.open()}, {[g.kind for g in plan.groups()]})")
    plan.close()


def undo():
    p = file("undo")
    c = export(p, ".gpkg")

    def all_of_it(lyr):
        set_value(1, "owner", "copy1")(lyr)
        lyr.ResetReading()
        set_value(2, "owner", "copy2")(lyr)
        lyr.ResetReading()
        for f in list(lyr):
            if f.GetField("n") == 3:
                lyr.DeleteFeature(f.GetFID())
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(500500, 2700000)))
        f.SetField("n", 77)
        lyr.CreateFeature(f)

    edit_copy(c, all_of_it)
    before = main_rows(p)
    with Diwan(p) as d:
        uid3 = d.uid_of("t", 4)
    applied = run_return(road, p, c)
    plan = record.undo_plan(p, applied.run_id, work)
    check(plan.open() == 0, f"nothing touched since: no question ({[g.kind for g in plan.groups()]})")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(main_rows(p) == before, "undo restores every row")
    with Diwan(p) as d:
        check(uid3 in set(d.ids("t").values()), "a deleted feature comes back under its own identity")
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    check(len(patch.sets) == 2 and len(patch.adds) == 1 and len(patch.dels) == 1,
          f"and the copy can be brought back again ({len(patch.sets)}, {len(patch.adds)}, {len(patch.dels)})")
    applied = road.apply_return(p, "t", plan, "me")
    plan.close()
    office(p, set_value(1, "owner", "later"))
    plan = record.undo_plan(p, applied.run_id, work)
    check(plan.open() == 1, f"changed since: a question ({plan.open()})")
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(main_rows(p)[1]["owner"] == "later" and main_rows(p)[2]["owner"] == "o2", "the later edit stays")


def old_copies():
    p = file("old")
    out = os.path.join(work, "old_copy.shp")
    with Diwan(p) as d:
        d.export("t", out)
    edit_copy(out, set_value(1, "owner", "copy"))
    plan = road.plan_return(p, "t", out, work)
    check(plan.mode == "feature" and plan.open() == 0 and len(plan.patch().sets) == 1,
          f"an older copy of an unchanged table merges fully ({plan.mode}, {plan.counts})")
    plan.close()
    office(p, set_value(2, "owner", "office"))
    plan = road.plan_return(p, "t", out, work)
    likes = [g.like for g in plan.groups()]
    patch = plan.patch()
    check(plan.mode == "two-sided" and not patch.sets and not patch.dels and len(likes) == 2
          and any(k.endswith("changed-here") for k in likes) and any(k.endswith("unchanged-here") for k in likes),
          f"the table changed since: every difference is a question, grouped by hint ({likes})")
    plan.close()


def writing():
    p = file("writing")
    c = export(p, ".gpkg")
    edit_copy(c, set_value(1, "owner", "copy"))
    plan = road.plan_return(p, "t", c, work)
    office(p, set_value(1, "owner", "meanwhile"))
    before = sha(p)
    try:
        road.apply_return(p, "t", plan, "me")
        check(False, "a row changed since the plan stops the write")
    except apply.Stale:
        check(main_rows(p)[1]["owner"] == "meanwhile", "a row changed since the plan stops the write")
    plan.close()
    p = file("cancel", 1200)
    c = export(p, ".gpkg")

    def every(lyr):
        lyr.StartTransaction()
        for f in lyr:
            f.SetField("owner", "z")
            lyr.SetFeature(f)
        lyr.CommitTransaction()

    edit_copy(c, every)
    plan = road.plan_return(p, "t", c, work)
    before = sha(p)
    try:
        road.apply_return(p, "t", plan, "me", Feedback(cancel_after=3))
        check(False, "cancel while writing")
    except merge3.Cancelled:
        check(all(r["owner"].startswith("o") for r in main_rows(p).values()), "cancel while writing: rolled back")
    for _ in range(5):
        applied = road.apply_return(p, "t", plan, "me")
        plan.close()
        office(p, set_value(1, "owner", f"o-again{_}"))
        edit_copy(c, set_value(1, "owner", f"new{_}"))
        plan = road.plan_return(p, "t", c, work)
        plan.answer(THEIRS, like=plan.groups()[0].like) if plan.groups() else None
    plan.close()
    kept = glob.glob(os.path.join(work, "cancel.before-return-*.gpkg"))
    check(len(kept) == 3, f"the newest three files are kept ({len(kept)})")
    check(applied.run_id != "", "a run id")


for part in (l22_4, conflict, same_and_joined, personal, deletes, split_and_join, unreadable, lost_ids,
             second_return, undo, old_copies, writing):
    section(part)
done()
