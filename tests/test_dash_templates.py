r"""The eight ready dashboards of the designer: each one built over a full layer and over layers that lack the fields it likes.
Every result is a valid definition, the dashboard engine computes every card without an error, no personal column is used or
shows up in a number, and the numbers on a proposal card are the ones the dashboard then shows.

Run:  engine\bin\python-qgis.bat tests\test_dash_templates.py
"""
import json
import os
import re
import sys
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()

from qgis.core import QgsProject  # noqa: E402

import dash_testlib as T  # noqa: E402
from biruni.dashboard import model  # noqa: E402
from biruni.dashboard import profiler as pf  # noqa: E402
from biruni.dashboard import templates_catalog as tc  # noqa: E402
from biruni.dashboard.designer import work  # noqa: E402
from biruni.dashboard.designer.state import overlap  # noqa: E402
from biruni.pubmap.build import fields_of  # noqa: E402
from biruni.ui_kit import sources  # noqa: E402

PHONE = re.compile(r"05\d{8}")
PEOPLE = {p.split()[0] for p in T.PEOPLE}


def prof(layer):
    QgsProject.instance().addMapLayer(layer)
    pers = [d["name"] for d in fields_of(layer) if d["personal"]]
    return pf.profile_layer({"snap": sources.snapshot(layer), "personal": pers}, None), set(pers)


def compute(d, layers):
    snaps = [sources.snapshot(x) for x in layers]
    out = {}

    def go():
        out["r"] = work.compute_job({"definition": d, "snaps": snaps, "shim": work.ShimProject(snaps)})

    th = threading.Thread(target=go)
    th.start()
    th.join()
    return out["r"]


def walk(d, personal):
    """Every place a personal field could be named in a definition."""
    hits = []
    for w in d["widgets"]:
        if set(model.widget_fields(d, w)) & personal:
            hits.append(w["id"])
        o = w.get("options") or {}
        for L in o.get("layers") or []:
            for k in ("popup",):
                if set(L.get(k) or ()) & personal:
                    hits.append(w["id"] + ":" + k)
            if L.get("label") in personal or (L.get("style") or {}).get("field") in personal:
                hits.append(w["id"] + ":layer")
        if set(o.get("fields") or ()) & personal:
            hits.append(w["id"] + ":columns")
    return hits


cases = []
full_poly = T.make("polygon", 400, "parcels")
full_pt = T.make("point", 300, "inspections", seed=7)
full_line = T.make("line", 200, "pipes", seed=9)
sales = T.make_sales(240)
bare = T.make_bare("point", 90)
zones = T.make("polygon", 7, "districts", fields=[("id", "int"), ("name", "text")], seed=11)
profiles = {}
personal = {}
for lyr in (full_poly, full_pt, full_line, sales, bare, zones):
    p, pers = prof(lyr)
    profiles[lyr.id()] = p
    personal[lyr.id()] = pers
    print(f"INFO layer {lyr.name()}: roles {sorted(p['roles'])} personal {sorted(pers)}")

SETS = [("full polygons", full_poly, None), ("full points", full_pt, None), ("full lines", full_line, None),
        ("sales layer", sales, None), ("bare layer", bare, None), ("polygons with zones", full_poly, zones)]
for label, lyr, zl in SETS:
    ps = [profiles[lyr.id()]] + ([profiles[zl.id()]] if zl is not None else [])
    layers = [lyr] + ([zl] if zl is not None else [])
    pers = personal[lyr.id()]
    for key in tc.KEYS:
        d = tc.build(key, ps, lyr.id(), zl.id() if zl is not None else None)
        tag = f"{key} over {label}"
        problems = model.validate(d)
        check(not problems, f"{tag}: valid definition {problems[:2]}")
        check(not model.human(d), f"{tag}: nothing to explain to the user")
        check(len(d["widgets"]) >= 3, f"{tag}: {len(d['widgets'])} cards")
        ids = [w["id"] for w in d["widgets"]]
        check(len(ids) == len(set(ids)), f"{tag}: card ids are unique")
        boxes = [(w["x"], w["y"], w["w"], w["h"]) for w in d["widgets"]]
        check(not any(overlap(boxes[i], boxes[j]) for i in range(len(boxes)) for j in range(i + 1, len(boxes))),
              f"{tag}: no two cards overlap")
        check(all(x + w <= 12 for x, _y, w, _h in boxes), f"{tag}: every card is inside the 12 columns")
        check(not walk(d, pers), f"{tag}: no personal field is used {walk(d, pers)}")
        check(d.get("design", {}).get("template") == key, f"{tag}: the design remembers its template")
        if pers:
            check(any(set(v) & pers for v in d["private"].values()), f"{tag}: the personal fields are listed as private")
        r = compute(d, layers)
        check(not r["errors"], f"{tag}: every card is computed without an error {list(r['errors'].items())[:2]}")
        blob = json.dumps(r["widgets"], ensure_ascii=False, default=str)
        check(not PHONE.search(blob) and not any(n + " " in blob for n in PEOPLE if "owner" in pers),
              f"{tag}: no phone number or owner name in the numbers")

# ---- the proposals say what the dashboard then shows --------------------------------------------------------------------------
P = profiles[full_poly.id()]
props = tc.propose([P])
check([x["score"] for x in props] == sorted([x["score"] for x in props], reverse=True), "proposals come best first")
check(props[0]["key"] in ("progress", "parcels"), f"the best proposal for a parcels layer is {props[0]['key']}")
check(not [x for x in props if x["key"] == "executive" and x["eligible"] and x["score"] > props[0]["score"]],
      "the generic summary never outranks a fitting one")
prog = next(x for x in props if x["key"] == "progress")
d = tc.build("progress", [P], full_poly.id())
r = compute(d, [full_poly])
kpis = [w for w in d["widgets"] if w["type"] == "kpi"]
vals = [r["widgets"][w["id"]]["value"] for w in kpis]
check(prog["numbers"][0]["value"] == vals[0] == 400, f"the total on the card ({prog['numbers'][0]['value']}) is the KPI ({vals[0]})")
check(prog["numbers"][1]["value"] == vals[1], f"'done' on the card ({prog['numbers'][1]['value']}) is the KPI ({vals[1]})")
gauge = next(w for w in d["widgets"] if w["type"] == "gauge")
check(abs(r["widgets"][gauge["id"]]["value"] - prog["numbers"][2]["value"]) < 1.0, "the percent on the card is the gauge")
check(all(x["uses"] is not None and x["missing"] is not None for x in props), "every proposal lists what it uses and what it misses")
Pb = profiles[bare.id()]
pb = tc.propose([Pb])
check(len([x for x in pb if x["eligible"]]) <= 2, "a layer with no useful fields has at most two fitting proposals")
check(all("missing" in x and x["missing"] for x in pb if x["key"] != "executive"), "a bare layer's proposals list what is missing")

# ---- a second layer is used when it is chosen -----------------------------------------------------------------------------
two = tc.propose([P, profiles[full_pt.id()]])
check({x["layer"] for x in two} <= {full_poly.id(), full_pt.id()}, "proposals over two layers pick one of them as the main layer")
withz = tc.propose([P, profiles[zones.id()]], zones.id())
check(any(x["zones"] == zones.id() for x in withz if x["key"] in ("progress", "parcels")), "the chosen zones layer is used")
dz = tc.build("progress", [P, profiles[zones.id()]], full_poly.id(), zones.id())
check(any(w["type"] == "progress" for w in dz["widgets"]), "progress by zone appears when a zones layer is given")

# ---- blank ---------------------------------------------------------------------------------------------------------------------
b = tc.blank([P], "Mine")
check(b["widgets"] == [] and model.validate(b) == [] and b["design"]["template"] == "blank", "the blank dashboard is valid and empty")
b["sources"] = {"s1": {"layer": full_poly.id(), "filter": ""}}
tc.refresh_private(b, [P])
check(set(b["private"].get("s1", [])) >= {"owner", "phone"}, "refresh_private lists the personal columns of each source")

raise SystemExit(done())
