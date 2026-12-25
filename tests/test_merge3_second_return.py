r"""The same copy brought back more than once (L13-17, G8): only what is new since the last return shows, a
decision stays decided, a feature born in the copy is found again, and a return that was not saved is offered again.

Run:  engine\bin\python-qgis.bat tests\test_merge3_second_return.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import (app, check, done, diwan_file, edit_copy, main_rows, run_return, section, square_wkt,  # noqa
                          work)
import test_merge3_qfield_road as q  # noqa: E402  (its helpers; its parts do not run on import)

from osgeo import ogr  # noqa: E402

from biruni.merge3.model import OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import diwan_road as road, qfield_road  # noqa: E402

FIELDS = (("owner", ogr.OFTString), ("n", ogr.OFTInteger))


def setv(n, value):
    def fn(lyr):
        for f in lyr:
            if f.GetField("n") == n:
                f.SetField("owner", value)
                lyr.SetFeature(f)
    return fn


def born(n, x):
    def fn(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(x, 2700000)))
        f.SetField("n", n)
        lyr.CreateFeature(f)
    return fn


def amounts(p, c):
    plan = road.plan_return(p, "t", c, work)
    patch = plan.patch()
    out = (len(patch.sets), len(patch.adds), len(patch.dels), plan.open())
    plan.close()
    return out


def diwan():
    for ext in (".gpkg", ".shp", ".geojson", ".xlsx"):
        rows = [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"o{i}", "n": i}) for i in range(5)]
        p = diwan_file("two" + ext[1:], ogr.wkbPolygon, rows, FIELDS)
        c = os.path.join(work, "two_copy_" + ext[1:] + ext)
        road.export(p, "t", c)
        if ext == ".xlsx":
            import openpyxl

            book = openpyxl.load_workbook(c)
            ws = book.active
            head = [x.value for x in ws[1]]
            ws.cell(3, head.index("owner") + 1, "day1")
            book.save(c)
        else:
            edit_copy(c, setv(1, "day1"))
            edit_copy(c, born(100, 500500))
        edit_copy(p, setv(2, "office"), "t")
        run_return(road, p, c)
        check(amounts(p, c) == (0, 0, 0, 0), f"{ext}: the same file again changes nothing ({amounts(p, c)})")
        check(len(main_rows(p)) == (5 if ext == ".xlsx" else 6), f"{ext}: nothing is added twice")
        edit_copy(p, setv(1, "office later"), "t")
        check(amounts(p, c) == (0, 0, 0, 0), f"{ext}: a later office edit is not undone ({amounts(p, c)})")


def decided():
    rows = [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"o{i}", "n": i}) for i in range(5)]
    p = diwan_file("decided", ogr.wkbPolygon, rows, FIELDS)
    c = os.path.join(work, "decided_copy.gpkg")
    road.export(p, "t", c)
    edit_copy(p, setv(1, "office"), "t")
    edit_copy(c, setv(1, "field"))
    plan = road.plan_return(p, "t", c, work)
    plan.answer(OURS, like=plan.groups()[0].like)
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(amounts(p, c) == (0, 0, 0, 0), f"keep ours stays decided ({amounts(p, c)})")
    edit_copy(c, setv(1, "field again"))
    plan = road.plan_return(p, "t", c, work)
    check(plan.open() == 1, f"a newer edit in the copy is a new question ({plan.open()})")
    plan.answer(THEIRS, like=plan.groups()[0].like)
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(main_rows(p)[1]["owner"] == "field again" and amounts(p, c) == (0, 0, 0, 0), "and is applied once")


def package():
    prj, lyr, out = q.project("again", "Point", q.PTS)
    q.field(out, "again", q.change(1, "name", "day1"))
    q.field(out, "again", q.add("POINT(500099 2700000)", name="born", n=50))
    # not saved: everything is offered again
    plans = qfield_road.plan_return(prj, out, work)
    qfield_road.apply_return(prj, plans, who="me")
    plans.close()
    lyr.rollBack()
    totals, opened = q.bring(prj, out)
    check((totals["added"], totals["modified"], opened) == (1, 1, 0), f"discarded: offered again ({totals})")
    totals, opened = q.bring(prj, out)
    check((totals["added"], totals["modified"], totals["deleted"], opened) == (0, 0, 0, 0),
          f"saved: nothing is left ({totals}, {opened})")
    check(len(q.rows(lyr)) == 7, "nothing is added twice")
    q.field(out, "again", q.change(50, "name", "born changed"))
    totals, opened = q.bring(prj, out)
    check((totals["added"], totals["modified"], opened) == (0, 1, 0) and q.rows(lyr)[50]["name"] == "born changed",
          f"a feature born in the field is found again ({totals})")


for part in (diwan, decided, package):
    section(part)
done()
