r"""The ticket of a copy that is out: what it holds, how it is found, listed, closed, reopened, pruned and
forgotten, and that the previous way of bringing back still works with the new sidecar.

Run:  engine\bin\python-qgis.bat tests\test_merge3_ticket.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import (app, check, done, diwan_file, edit_copy, main_rows, run_return, section, square_wkt,  # noqa
                          work)

import glob  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402

from osgeo import ogr  # noqa: E402

from biruni.diwan.store import Diwan, SIDE  # noqa: E402
from biruni.merge3 import record, ticket  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

FIELDS = (("owner", ogr.OFTString), ("n", ogr.OFTInteger), ("private", ogr.OFTString))


def made(name, ext=".gpkg", **kw):
    rows = [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"مالك {i}", "n": i, "private": f"SECRETVALUE{i}"})
            for i in range(5)]
    p = diwan_file(name, ogr.wkbPolygon, rows, FIELDS)
    c = os.path.join(work, name + "_copy" + ext)
    road.export(p, "t", c, **kw)
    with open(c + SIDE, encoding="utf-8") as fh:
        side = json.load(fh)
    return p, c, side


def what_it_holds():
    p, c, side = made("holds", leave_out=["private"], to="Ali", by="me")
    t = ticket.find(p, side["ticket"])
    n, info = t.table("t")
    check(info["sent"] == ["owner", "n"] and info["count"] == 5, f"the sent columns ({info['sent']})")
    entries = t.entries(n)
    check(len(entries) == 5 and all(e.digest and e.main_hash for e in entries.values()), "one entry per row")
    image = t.image(n, next(iter(entries)))
    check(set(image.a) == {"owner", "n"} and image.g, "the image holds the sent columns and the shape")
    t.shut()
    with open(os.path.join(ticket.box_for(p), side["ticket"] + ".ticket"), "rb") as fh:
        check(b"SECRETVALUE" not in fh.read(), "a column left out is nowhere in the ticket")
    listed = ticket.list_out(p)
    check([(i.id, i.to, i.count, i.road) for i in listed] == [(side["ticket"], "Ali", 5, "diwan")],
          f"listed as out ({listed})")
    check(not glob.glob(os.path.join(ticket.box_for(p), "*.part")), "no half-written ticket is left")


def bad_ids():
    p, c, side = made("ids")
    good = side["ticket"]
    for bad in (None, 5, "", "..\\..\\x", "../" + good, good[:-1], good + "0", "G" * 32, good.upper()):
        check(ticket.find(p, bad) is None, f"no ticket for {bad!r}")
    other, _c, _s = made("ids_other")
    check(ticket.find(os.path.join(work, "nowhere", "x.gpkg"), good) is None, "none in another folder")
    check(ticket.find(other, good) is not None and road.plan_return(p, "t", c, work).mode == "ticket", "found")
    broken = os.path.join(ticket.box_for(p), good + ".ticket")
    open(broken, "wb").write(b"not a database")
    check(ticket.find(p, good) is None and ticket.list_out(p) is not None, "a damaged ticket is as none")
    plan = road.plan_return(p, "t", c, work)
    check(plan.mode != "ticket" and not plan.patch().sets and not plan.patch().dels,
          f"and the copy still comes back ({plan.mode})")
    plan.close()


def states():
    p, c, side = made("states")
    edit_copy(c, lambda lyr: [f.SetField("owner", "new") or lyr.SetFeature(f) for f in lyr if f.GetField("n") == 1])
    applied = run_return(road, p, c)
    mine = lambda: [i for i in ticket.list_out(p) if i.id == side["ticket"]]  # noqa: E731
    check(not mine(), "after the return it is not out")
    report = ticket.prune(p)
    check(side["ticket"] not in report.removed, "back today: kept")
    plan = record.undo_plan(p, applied.run_id, work)
    road.apply_return(p, "t", plan, "me")
    plan.close()
    check(len(mine()) == 1, "after the undo it is out again")
    later = time.time() + 500 * 86400
    report = ticket.prune(p, later)
    check(side["ticket"] in [i.id for i in report.old] and side["ticket"] not in report.removed,
          "out for a long time: reported, never removed")
    run_return(road, p, c)
    report = ticket.prune(p, time.time() + 31 * 86400)
    check(side["ticket"] in report.removed, "back for over 30 days: removed")
    check(main_rows(p)[1]["owner"] == "new", "the data is not touched by pruning")
    p, c, side = made("forget")
    ticket.forget(p, side["ticket"])
    ticket.forget(p, "../../x")
    check(ticket.find(p, side["ticket"]) is None and os.path.isfile(c) and os.path.isfile(p), "forgotten")


def previous_way():
    for ext in (".gpkg", ".shp"):
        p, c, _side = made("old" + ext[1:], ext)
        edit_copy(c, lambda lyr: [f.SetField("owner", "x") or lyr.SetFeature(f) for f in lyr if f.GetField("n") == 2])
        with Diwan(p) as d:
            counts = d.bring_back("t", c, who="me")
        check(counts["change"] == 1 and counts["add"] == 0 and counts["delete"] == 0 and main_rows(p)[2]["owner"] == "x",
              f"{ext}: Diwan.bring_back reads the new sidecar ({counts})")


for part in (what_it_holds, bad_ids, states, previous_way):
    section(part)
done()
