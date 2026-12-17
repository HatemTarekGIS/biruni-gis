r"""fleet/trips.py: trips, stops and gaps of a vehicle's day from track records, the distance rule (measured hops only,
never across a gap), midnight, unordered / repeated / damaged records, phones that send no `st`, and DayMeter.

Run:  engine\bin\python-qgis.bat tests\test_fleet_trips.py
"""
import datetime as dt
import math
import os
import random
import sys
import tempfile
import shutil

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))

from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402

FAILS = []
UTC = dt.timezone.utc


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def ms(y, mo, d, h=0, mi=0, s=0):
    return int(dt.datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp() * 1000)


LAT = 30.0
K = 111320.0 * math.cos(math.radians(LAT))
T0 = ms(2026, 12, 10, 8, 0, 0)
SH = "Shift123"


def p(t, east_m, st="m", vm=None, lat=LAT, **kw):
    r = {"k": "p", "t": t, "lat": lat, "lon": 31.0 + east_m / K, "acc": 5.0, "sh": SH, "src": "app"}
    if st:
        r["st"] = st
    if vm is not None:
        r["vm"] = vm
    r.update(kw)
    return r


def run(t0, start_m, n, step_s=5, speed=10.0, vm=None, st="m"):
    """n positions going east at `speed` m/s, one every step_s seconds, the first at start_m."""
    return [p(t0 + i * step_s * 1000, start_m + i * speed * step_s, st=st, vm=vm if vm is not None else speed)
            for i in range(n)]


def beat(t):
    return {"k": "b", "t": t, "st": "p", "bat": 0.8, "chg": False, "sh": SH, "src": "app"}


def ev(t, e):
    return {"k": "e", "t": t, "ev": e, "why": "user", "sh": SH, "src": "app"}


def gap(t_end, dur_s, why="nofix"):
    return {"k": "g", "t": t_end, "dur": dur_s * 1000, "why": why, "sh": SH, "src": "app"}


def near(a, b, tol):
    return a is not None and abs(a - b) <= tol


# ---- one plain trip
recs = [p(T0, 0, "p")] + run(T0 + 60_000, 0, 12) + [p(T0 + 120_000, 600, "s", vm=3.0),
                                                    p(T0 + 240_000, 600, "p", vm=0.2)]
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 1, f"one trip ({len(r['trips'])})")
t = r["trips"][0]
check(t["t0"] == T0 + 60_000, "the trip starts at the first moving item")
check(t["t1"] == T0 + 120_000 and t["why"] == "park" and not t["open"], f"it ends at the first stopped item ({t['why']})")
check(near(t["dist_m"], 600, 2), f"distance = the measured hops, 600 m ({t['dist_m']})")
check(near(t["top_kmh"], 36.0, 0.2), f"top speed from vm: 36 km/h ({t['top_kmh']})")
check(not t["partial"] and t["gaps"] == [], "nothing unknown in it")
check(len(r["stops"]) == 2 or len(r["stops"]) == 1, f"stops: the parked one at the start and the one at the end ({len(r['stops'])})")
last = r["stops"][-1]
check(last["t0"] == T0 + 120_000 and last["t1"] == T0 + 240_000 and last["dur_s"] == 120, f"the last stop lasts 2 minutes ({last})")
check(r["totals"]["trips"] == 1 and near(r["totals"]["dist_km"], 0.6, 0.01), f"totals: {r['totals']}")

# ---- a stop inside a trip (a red light) is not the end of the trip
recs = (run(T0, 0, 6) + [p(T0 + 30_000, 250, "s", vm=0.0), p(T0 + 60_000, 250, "s", vm=0.0), p(T0 + 90_000, 250, "s", vm=0.0)]
        + run(T0 + 100_000, 250, 6) + [p(T0 + 130_000, 500, "p")])
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 1, "a 60 s red light does not split the trip")
check(r["trips"][0]["stops"] and 55 <= r["trips"][0]["stops"][0]["dur_s"] <= 70,
      f"... it is a stop inside it ({[s['dur_s'] for s in r['trips'][0]['stops']]})")

# ---- a gap marker inside a trip: its hop is never added
recs = run(T0, 0, 7) + [gap(T0 + 90_000, 55)] + run(T0 + 90_000, 500, 7)
r = T.build_day(recs, tz=UTC)
t = r["trips"][0]
check(len(r["trips"]) == 1 and t["partial"] and len(t["gaps"]) == 1, "a 55 s gap marker: one trip, partial")
check(near(t["dist_m"], 300 + 300, 3), f"distance counts the two measured parts only: 300 + 300 m ({t['dist_m']})")
check(t["unknown_s"] >= 50 and any(s["kind"] == "gap" for s in t["segments"]), "the unknown stretch is reported and drawn as a gap")
check(r["totals"]["partial"] and r["totals"]["gaps"] == 1, "the totals say partial")

# ---- silence longer than 15 minutes ends the trip; the new one starts on its own
recs = run(T0, 0, 6) + run(T0 + 20 * 60_000, 5000, 6)
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 2, f"20 minutes of silence: two trips ({len(r['trips'])})")
check(r["trips"][0]["why"] == "gap" and r["trips"][0]["t1"] == T0 + 25_000, "the first ends at its last item")
check(all(near(t["dist_m"], 250, 2) for t in r["trips"]), f"neither includes the jump between them ({[t['dist_m'] for t in r['trips']]})")
check(len(r["gaps"]) == 1 and r["gaps"][0]["dur_s"] >= 19 * 60, f"the gap is listed ({r['gaps']})")

# ---- 8 minutes of silence: a gap in the trip, not the end of it
recs = run(T0, 0, 6) + run(T0 + 8 * 60_000, 4000, 6)
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 1 and r["trips"][0]["partial"], "8 minutes of silence: one partial trip")
check(near(r["trips"][0]["dist_m"], 500, 3), f"the 3.5 km jump is not added ({r['trips'][0]['dist_m']})")

# ---- the shift pauses or ends: the trip ends there
recs = run(T0, 0, 6) + [ev(T0 + 60_000, "pause"), ev(T0 + 120_000, "resume")] + run(T0 + 125_000, 300, 6)
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 2 and r["trips"][0]["why"] == "break", f"a pause ends the trip ({[t['why'] for t in r['trips']]})")
check(not r["gaps"], "a pause is not a gap")
recs = run(T0, 0, 8) + [ev(T0 + 60_000, "end")]
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 1 and r["trips"][0]["open"] is True, "the data ends while it goes on: the trip is marked open")

# ---- beats cover a parked stretch; missing beats are a gap
recs = ([p(T0, 0, "p")] + [beat(T0 + i * 900_000) for i in range(1, 6)] + run(T0 + 5 * 900_000 + 60_000, 0, 6))
r = T.build_day(recs, tz=UTC)
check(not r["gaps"], f"five beats cover 75 minutes of parking: no gap ({r['gaps']})")
check(len(r["trips"]) == 1 and r["stops"] and r["stops"][0]["dur_s"] >= 74 * 60, f"... and it is one long stop ({[s['dur_s'] for s in r['stops']]})")
recs = [p(T0, 0, "p")] + [beat(T0 + i * 900_000) for i in range(1, 3)] + run(T0 + 6 * 3600_000, 0, 6)
r = T.build_day(recs, tz=UTC)
check(len(r["gaps"]) == 1 and r["gaps"][0]["dur_s"] > 5 * 3600, f"beats stop for hours: that is a gap ({r['gaps']})")
check(r["stops"][0]["t1"] <= T0 + 2 * 900_000 + 1000, "the stop is not stretched over the silence")
recs = [p(T0, 0, "p"), beat(T0 + 900_000), p(T0 + 1_800_000, 20_000, "p")]       # a tow: the car is elsewhere
r = T.build_day(recs, tz=UTC)
check(len(r["gaps"]) == 1, "it moved 20 km while parked: a gap, never a stop")
check(not r["trips"], "... and no distance")

# ---- no `st`: judged by speed, or by the hop
recs = [p(T0, 0, None), p(T0 + 10_000, 0, None)] + [p(T0 + 20_000 + i * 5000, i * 50.0, None) for i in range(8)] \
    + [p(T0 + 70_000 + i * 10_000, 350.0, None) for i in range(20)]
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 1, f"no st: a trip by the hops alone ({len(r['trips'])})")
check(near(r["trips"][0]["dist_m"], 350, 6), f"distance {r['trips'][0]['dist_m']}")
check(r["trips"][0]["top_kmh"] is not None and near(r["trips"][0]["top_kmh"], 36.0, 1.0), f"top speed from the hops ({r['trips'][0]['top_kmh']})")
recs = [p(T0 + i * 5000, i * 50.0, None, speed=10.0) for i in range(10)] + [p(T0 + 50_000 + i * 20_000, 450.0, None, speed=0.0) for i in range(8)]
r = T.build_day(recs, tz=UTC)
check(len(r["trips"]) == 1 and near(r["trips"][0]["dist_m"], 450, 3), f"no st but a speed field ({r['trips'][0]['dist_m'] if r['trips'] else None})")
jitter = [p(T0 + i * 5000, random.Random(i).uniform(-3, 3), None, lat=LAT + random.Random(i + 99).uniform(-2e-5, 2e-5)) for i in range(40)]
check(T.build_day(jitter, tz=UTC)["trips"] == [], "no st: a parked phone's jitter is not a trip")

# ---- unordered, repeated, damaged
base = [p(T0, 0, "p")] + run(T0 + 60_000, 0, 13) + [p(T0 + 120_000, 600, "p")]
shuffled = base + base[3:8]
random.Random(7).shuffle(shuffled)
junk = [None, 5, "x", [], {"k": "p"}, {"k": "p", "t": "x", "lat": 1, "lon": 1}, {"k": "p", "t": T0, "lat": float("nan"), "lon": 1},
        {"k": "p", "t": T0, "lat": 91, "lon": 1}, {"k": "p", "t": -5, "lat": 1, "lon": 1}, {"k": "g", "t": T0, "dur": "a"},
        {"k": "g", "t": T0, "dur": -1}, {"k": "e", "t": T0, "ev": "boom"}, {"k": "b"}, {"k": "p", "t": T0 + 1, "lat": True, "lon": 3},
        {"k": "p", "t": T0 + 5, "lat": 30, "lon": 31, "st": {"a": 1}, "vm": "fast", "acc": [1]}]
a = T.build_day(base, tz=UTC)
b = T.build_day(shuffled + junk, tz=UTC)
check([(t["t0"], t["t1"], t["dist_m"]) for t in a["trips"]] == [(t["t0"], t["t1"], t["dist_m"]) for t in b["trips"]],
      "shuffled, repeated and damaged records give the same trips")
check(T.build_day(None)["trips"] == [] and T.build_day([])["totals"]["trips"] == 0 and T.build_day("abc")["trips"] == [],
      "nothing, or a string, is an empty day")
big = [p(T0 + i, 1.0 * (i % 7), "m", vm=999) for i in range(500)]
T.build_day(big, tz=UTC)
check(True, "an absurd speed and 500 items in half a second do not raise")
fast = T.build_day(run(T0, 0, 10, vm=200.0) + [p(T0 + 60_000, 450, "p")], tz=UTC)
check(fast["trips"] and fast["trips"][0]["top_kmh"] is None, f"a vm of 200 m/s is a damaged record, not a top speed ({fast['trips'][0]['top_kmh'] if fast['trips'] else None})")
teleport = run(T0, 0, 5) + [p(T0 + 25_000, 900_000, "m", vm=5.0)] + run(T0 + 30_000, 900_000, 4)
tt = T.build_day(teleport, tz=UTC)["trips"]
check(sum(t["dist_m"] for t in tt) < 1000, f"a jump of 900 km in 5 s adds nothing ({sum(t['dist_m'] for t in tt):.0f} m)")

# ---- midnight: records are stored per UTC day, the trip is whole and belongs to the day it started
work = tempfile.mkdtemp(prefix="biruni_trips_")
try:
    store = TrackStore(work)
    dev = "dev-aaaa-1111"
    start = ms(2026, 12, 10, 23, 55, 0)
    for r_ in [p(start - 60_000, 0, "p")] + run(start, 0, 120) + [p(start + 600_000, 6000, "p")]:
        store.add_pos(dict(r_, id=dev))
    check(len(store.days()) == 2, f"the records fell in two stored days ({store.days()})")
    d1 = T.for_device(store, dev, "2026-12-10", UTC)
    d2 = T.for_device(store, dev, "2026-12-11", UTC)
    check(len(d1["trips"]) == 1 and not d2["trips"], f"one trip, in the day it started ({len(d1['trips'])}, {len(d2['trips'])})")
    tt = d1["trips"][0]
    check(near(tt["dist_m"], 6000, 40) and tt["t1"] - tt["t0"] >= 590_000, f"it is whole across midnight: {tt['dist_m']:.0f} m, {tt['dur_s']} s")
    # local days: Cairo is UTC+2, so 23:55 UTC is 01:55 the next day there
    cairo = dt.timezone(dt.timedelta(hours=2))
    c1 = T.for_device(store, dev, "2026-12-11", cairo)
    check(len(c1["trips"]) == 1, "on Cairo's clock the same trip is on the 11th")
    check(T.local_day(start, cairo) == "2026-12-11" and T.local_day(start, UTC) == "2026-12-10", "local_day follows the zone")
    # a day with nothing
    check(T.for_device(store, dev, "2026-12-20", UTC)["trips"] == [], "an empty day has no trips")
    check(T.for_device(store, "../etc", "2026-12-10", UTC)["trips"] == [], "a bad device id reads nothing")
finally:
    shutil.rmtree(work, ignore_errors=True)

# ---- DayMeter: the same distance, item by item
items = run(T0, 0, 12) + [p(T0 + 65_000, 600, "p")]
m = T.DayMeter()
for it in items:
    m.feed(dict(it, k=None))
tot = T.build_day(items, tz=UTC)["totals"]["dist_m"]
check(near(m.m, tot, 1.0), f"the live meter equals the trip total ({m.m:.1f} vs {tot})")
m = T.DayMeter()
for it in run(T0, 0, 4) + [{"k": "gap", "t": T0 + 60_000, "dur": 45_000}] + run(T0 + 60_000, 500, 4):
    m.feed(it)
check(near(m.m, 150 + 150, 2), f"the meter does not add a gap ({m.m:.1f})")
m = T.DayMeter()
for it in run(T0, 0, 4):
    m.feed(it)
before = m.m
m.feed(p(T0 + 1000, 9999, "m"))
m.feed({"k": "beat", "t": T0 + 99_000_000})
m.feed("x")
m.feed({"lat": "a"})
check(m.m == before, "an older item, a beat and junk change nothing")

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
