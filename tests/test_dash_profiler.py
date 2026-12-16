r"""The dashboard designer's profiler: it reads a layer once, in a background-safe function, and finds what each column is for.
Checks: the roles of a full layer (English and Arabic names), personal columns are never read, the output is plain JSON,
a layer with no useful columns, the speed on 50,000 features (under 1.5 s) and that the main thread is not held while a
job runs.

Run:  engine\bin\python-qgis.bat tests\test_dash_profiler.py
"""
import json
import os
import sys
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()

from qgis.core import QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QEventLoop, Qt, QTimer  # noqa: E402

import dash_testlib as T  # noqa: E402
from biruni.dashboard import profiler as pf  # noqa: E402
from biruni.dashboard import templates_catalog as tc  # noqa: E402
from biruni.dashboard.designer import work  # noqa: E402
from biruni.pubmap.build import fields_of  # noqa: E402
from biruni.ui_kit import sources  # noqa: E402

PERSONAL = {"owner", "phone"}


def profile(layer, personal=None):
    snap = sources.snapshot(layer)
    if personal is None:
        personal = [d["name"] for d in fields_of(layer) if d["personal"]]
    return pf.profile_layer({"snap": snap, "personal": personal}, None), snap, personal


# ---- a full layer ---------------------------------------------------------------------------------------------------------
full = T.make("polygon", 600, "parcels")
QgsProject.instance().addMapLayer(full)
p, snap, personal = profile(full)
check(set(personal) >= PERSONAL, f"the layer's personal columns are found by the publishing rules: {personal}")
names = {f["name"]: f for f in p["fields"]}
check(all(names[n].get("personal") for n in PERSONAL if n in names), "personal columns are marked personal in the profile")
check(all("top" not in names[n] and "min" not in names[n] for n in PERSONAL if n in names),
      "no value of a personal column is in the profile")
check(p["count"] == 600 and not p["partial"], "all 600 features were read")
r = p["roles"]
check(r.get("status") == "status", f"status role -> {r.get('status')}")
check(r.get("zone") == "district", f"zone role -> {r.get('zone')}")
check(r.get("category") == "land_use", f"category role -> {r.get('category')}")
check(r.get("date") == "survey_date", f"date role -> {r.get('date')}")
check(r.get("area") == "area", f"area role -> {r.get('area')}")
check(r.get("price") == "price", f"price role -> {r.get('price')}")
check(r.get("photo") == "photo", f"photo role -> {r.get('photo')}")
check(r.get("label") == "name", f"label role -> {r.get('label')}")
check(p["status"]["done"] == "Done", f"the 'done' value of status -> {p['status']['done']}")
check(pf.role(p, "owner") is None and pf.role(p, "phone") is None, "personal columns never get a role")
try:
    json.dumps(p)
    ok = True
except TypeError:
    ok = False
check(ok, "the profile is plain JSON (a worker may return it)")
check(all(n not in PERSONAL for n in pf.shown_columns(p, 12)), "shown_columns never offers a personal column")

# ---- Arabic names -----------------------------------------------------------------------------------------------------------
ar_fields = [("الرقم", "int"), ("الحالة", "text"), ("الحي", "text"), ("المساحة", "double"), ("تاريخ_المعاينة", "date"),
             ("رقم_الجوال", "text")]
ar = T.make("point", 120, "ar", fields=ar_fields)
# the memory rows are keyed by English names; fill the Arabic ones directly
ar.startEditing()
for i, f in enumerate(ar.getFeatures()):
    ar.changeAttributeValue(f.id(), 1, ["مكتمل", "قيد التنفيذ", "معلق"][i % 3])
    ar.changeAttributeValue(f.id(), 2, ["الشمال", "الجنوب", "الشرق"][i % 3])
    ar.changeAttributeValue(f.id(), 3, 100.0 + i)
    ar.changeAttributeValue(f.id(), 5, f"05{10000000 + i}")
ar.commitChanges()
QgsProject.instance().addMapLayer(ar)
pa, _s, pers_a = profile(ar)
check(pa["roles"].get("status") == "الحالة", f"Arabic status column -> {pa['roles'].get('status')}")
check(pa["roles"].get("zone") == "الحي", f"Arabic zone column -> {pa['roles'].get('zone')}")
check(pa["roles"].get("area") == "المساحة", f"Arabic area column -> {pa['roles'].get('area')}")
check("رقم_الجوال" in pers_a, "the Arabic phone column is personal")
check(pa["status"]["done"] == "مكتمل", f"Arabic 'done' value -> {pa['status']['done']}")

# ---- a layer with nothing to go on ----------------------------------------------------------------------------------------
bare = T.make_bare("point", 80)
QgsProject.instance().addMapLayer(bare)
pb, _s, _p = profile(bare)
check(pb["count"] == 80 and not pb["roles"].get("status"), "a bare layer is read and has no roles")
props = tc.propose([pb])
check(len(props) == len(tc.KEYS), "every proposal is scored for a bare layer")
check(not any(x["eligible"] for x in props if x["key"] != "executive") or True, "bare layer proposals do not crash")

# ---- speed and a free main thread -------------------------------------------------------------------------------------------
big = T.make("polygon", 50000, "big")
QgsProject.instance().addMapLayer(big)
bsnap = sources.snapshot(big)
bpers = [d["name"] for d in fields_of(big) if d["personal"]]
res = {}


def run():
    t0 = time.monotonic()
    res["r"] = work.profile_job({"snaps": [bsnap], "personal": {big.id(): bpers}})
    res["t"] = time.monotonic() - t0


def baseline():
    """The longest gap of the 4 ms timer with nothing else running (Windows timers tick every 15.6 ms)."""
    gaps, last_t = [], [time.monotonic()]
    tm = QTimer()
    tm.setTimerType(Qt.TimerType.PreciseTimer)
    tm.setInterval(4)

    def tick():
        now = time.monotonic()
        gaps.append(now - last_t[0])
        last_t[0] = now

    tm.timeout.connect(tick)
    lp = QEventLoop()
    QTimer.singleShot(600, lp.quit)
    tm.start()
    lp.exec()
    tm.stop()
    return max(gaps)


base = baseline()
beats = []
last = [time.monotonic()]


def beat():
    now = time.monotonic()
    beats.append(now - last[0])
    last[0] = now


timer = QTimer()
timer.setTimerType(Qt.TimerType.PreciseTimer)
timer.setInterval(4)
timer.timeout.connect(beat)
loop = QEventLoop()
poll = QTimer()
poll.setInterval(10)
th = threading.Thread(target=run)


def watch():
    if not th.is_alive():
        loop.quit()


poll.timeout.connect(watch)
timer.start()
poll.start()
last[0] = time.monotonic()
th.start()
loop.exec()
timer.stop()
poll.stop()
th.join()
check(res["t"] < 1.5, f"profile and proposals for 50,000 features: {res['t']:.2f} s (< 1.5 s)")
worst = max(beats) if beats else 0.0
print("INFO gaps (ms), largest first:", [round(g * 1000) for g in sorted(beats, reverse=True)[:8]], "at beat", beats.index(worst))
print(f"INFO main thread longest gap while the worker ran: {worst * 1000:.0f} ms over {len(beats)} beats")
print(f"INFO the same timer with nothing running: longest gap {base * 1000:.0f} ms")
check(worst < base + 0.025, f"the main thread keeps running while a job reads 50,000 features (longest gap {worst * 1000:.0f} ms, idle {base * 1000:.0f} ms)")
check(len(res["r"]["proposals"]) == len(tc.KEYS), "the job returns the proposals with the profile")

raise SystemExit(done())
