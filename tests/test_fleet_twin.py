r"""fleet/twin.py: where to draw a vehicle (measured or predicted), seconds since it confirmed itself, its status (moving,
stopped, parked, silent, off shift), and the clock offset from a minimum filter over arrivals.

Run:  engine\bin\python-qgis.bat tests\test_fleet_twin.py
"""
import math
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))

from biruni.fleet import twin as tw  # noqa: E402
from biruni.gps import trackpolicy as tp  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


DEV = "dev-aaaa-1111"
T0 = 1_800_000_000_000
S = 1000


def pos(t, st="m", lat=30.0, lon=31.0, speed=10.0, cog=90.0, **kw):
    d = {"id": DEV, "name": "Truck 4", "lat": lat, "lon": lon, "speed": speed, "cog": cog, "t": t, "st": st, "pe": 30.0,
         "acc": 5.0, "sh": "Shift123", "src": "app"}
    d.update(kw)
    return d


def beat(t, **kw):
    d = {"id": DEV, "k": "beat", "t": t, "st": "p", "bat": 0.8, "chg": False, "sh": "Shift123", "src": "app"}
    d.update(kw)
    return d


def event(t, ev):
    return {"id": DEV, "k": "shev", "t": t, "ev": ev, "why": "user", "sh": "Shift123", "src": "app"}


def metres(a, b):
    return tp.dist_m(a[0], a[1], b[0], b[1])


# ---- measured and predicted
v = tw.VehicleTwin(DEV)
check(v.view(T0)["status"] is None and v.view(T0)["lat"] is None, "a vehicle that sent nothing has no status and no place")
check(v.feed(pos(T0), T0 + 300), "a position is taken")
r = v.view(T0 + 300 + 500)
check(r["source"] == "measured" and (r["lat"], r["lon"]) == (30.0, 31.0), f"a moment after the fix: measured, at the fix ({r['source']})")
r = v.view(T0 + 300 + 10 * S)
d = metres((30.0, 31.0), (r["lat"], r["lon"]))
check(r["source"] == "predicted" and abs(d - 100.0) < 1.0 and r["lon"] > 31.0 and abs(r["lat"] - 30.0) < 1e-9,
      f"10 s later it is drawn 100 m east, labelled predicted ({d:.1f} m)")
check(r["since_s"] is not None and abs(r["since_s"] - 10.0) < 0.01 and r["status"] == "moving",
      f"seconds since it confirmed ({r['since_s']})")
rh = v.view(T0 + 300 + tp.P["HORIZON_MS"])
rf = v.view(T0 + 300 + tp.P["HORIZON_MS"] + 600 * S)
check(not rh["frozen"] and rf["frozen"] and (rf["lat"], rf["lon"]) == (rh["lat"], rh["lon"]) and rf["source"] == "predicted",
      "past the horizon the marker freezes, still labelled predicted")
check(abs(metres((30.0, 31.0), (rh["lat"], rh["lon"])) - 1200.0) < 2.0, "the horizon stops the extrapolation at 120 s")
p_only = tp.predict(dict(pos(T0)), T0 + 10 * S)
check(abs(p_only[1] - v.view(T0 + 300 + 10 * S)["lon"]) < 1e-12, "the twin draws exactly what trackpolicy.predict gives")

# a stopped vehicle is never extrapolated
v = tw.VehicleTwin(DEV)
v.feed(pos(T0, st="s", speed=0.0), T0 + 200)
r = v.view(T0 + 200 + 60 * S)
check(r["source"] == "measured" and (r["lat"], r["lon"]) == (30.0, 31.0) and r["status"] == "stopped",
      "a stopped vehicle stays where it stopped, measured")
# no course: nothing to extrapolate along
v = tw.VehicleTwin(DEV)
v.feed(pos(T0, cog=None), T0 + 200)
r = v.view(T0 + 200 + 20 * S)
check(r["source"] == "measured" and (r["lat"], r["lon"]) == (30.0, 31.0), "moving without a course is not extrapolated")

# ---- the clock offset: a minimum filter over arrivals
v = tw.VehicleTwin(DEV)
OFFS = 3_600_000                      # the phone's clock is an hour behind the office
for i, delay in enumerate((3000, 800, 1500, 200, 900)):
    t = T0 + i * 20 * S
    v.feed(pos(t, lat=30.0 + i * 1e-4), t + OFFS + delay)
check(v.offset_ms == OFFS + 200, f"the offset is the smallest arrival delay over the clock difference ({v.offset_ms})")
last_t = T0 + 4 * 20 * S
r = v.view(last_t + OFFS + 900 + 10 * S)
check(abs(r["since_s"] - (10 + 0.7)) < 0.01, f"seconds since confirmed use the office clock ({r['since_s']})")
r2 = v.view(last_t + OFFS + 200 + 10 * S)
check(metres((30.0 + 4e-4, 31.0), (r2["lat"], r2["lon"])) > 99.0, "the prediction ages from the item's own clock, not the office's")
check(r2["confirmed_ms"] == last_t + OFFS + 200, "the confirmed moment is on the office clock")
# the window: an old best sample ages out
v = tw.VehicleTwin(DEV)
v.feed(pos(T0), T0 + 100)
v.feed(pos(T0 + 40 * 60 * S), T0 + 40 * 60 * S + 2500)
check(v.offset_ms == 2500, f"a sample older than the window no longer counts ({v.offset_ms})")
# items with and without a GNSS time (a back-dated start of a trip has none) stay on one clock
v = tw.VehicleTwin(DEV)
v.feed(pos(T0 + 5 * S, gt=T0 - 40), T0 + 5 * S + 300)
v.feed(pos(T0, gt=None, lat=29.0), T0 + 5 * S + 400)
check(v.offset_ms == 300 and v.view(T0 + 6 * S)["lat"] == 30.0, "an older item without a GNSS time does not move it back")

# ---- ordering and duplicates
v = tw.VehicleTwin(DEV)
check(v.feed(pos(T0 + 10 * S, lat=30.001), T0 + 10 * S + 100), "first")
check(not v.feed(pos(T0 + 10 * S, lat=30.5), T0 + 11 * S), "an identical item is not taken twice")
check(v.feed(pos(T0, lat=29.0), T0 + 12 * S), "an older fix arriving late is understood")
r = v.view(T0 + 12 * S)
check(abs(r["lat"] - 30.001) < 0.01, "but it never moves the vehicle back")

# ---- statuses
v = tw.VehicleTwin(DEV)
v.feed(pos(T0), T0 + 100)
check(v.view(T0 + 100 + 209 * S)["status"] == "moving" and v.view(T0 + 100 + 211 * S)["status"] == "silent",
      "moving: silent after 210 s with nothing heard")
w = tw.VehicleTwin(DEV)
w.feed(pos(T0, pe=60.0), T0 + 100)
check(w.view(T0 + 590 * S)["status"] == "moving" and w.view(T0 + 601 * S)["status"] == "silent",
      "with a low battery the phone looks less often: silent after 10 minutes")
v.feed(pos(T0 + 140 * S, lat=30.002), T0 + 141 * S)
check(v.view(T0 + 141 * S + 149 * S)["status"] == "moving", "anything heard resets the silence")
v = tw.VehicleTwin(DEV)
v.feed(pos(T0, st="s", speed=0.0), T0 + 100)
check(v.view(T0 + 250 * S)["status"] == "stopped" and v.view(T0 + 310 * S)["status"] == "silent",
      "stopped: silent after 5 minutes (it should have turned parked by then)")
v = tw.VehicleTwin(DEV)
v.feed(pos(T0, st="p", speed=0.0), T0 + 100)
check(v.view(T0 + 34 * 60 * S)["status"] == "parked" and v.view(T0 + 36 * 60 * S)["status"] == "silent",
      "parked: silent after 35 minutes without a beat")
v.feed(beat(T0 + 30 * 60 * S), T0 + 30 * 60 * S + 500)
check(v.view(T0 + 60 * 60 * S)["status"] == "parked" and v.view(T0 + 66 * 60 * S)["status"] == "silent",
      "a beat keeps a parked vehicle alive for another 35 minutes")
check(v.view(T0 + 30 * 60 * S + 500)["bat"] == 0.8, "the battery from the beat is shown")
# a beat alone: a parked vehicle with no position yet
v = tw.VehicleTwin(DEV)
v.feed(beat(T0), T0 + 300)
r = v.view(T0 + 10 * S)
check(r["status"] == "parked" and r["lat"] is None and r["since_s"] is not None, "a beat alone says parked, with no place")
# a beat after a moving position turns the state to parked; an old beat does not
v = tw.VehicleTwin(DEV)
v.feed(pos(T0), T0 + 100)
v.feed(beat(T0 - 5 * S), T0 + 200)
check(v.view(T0 + 10 * S)["status"] == "moving", "a beat older than the position does not change the state")
v.feed(beat(T0 + 20 * S), T0 + 21 * S)
check(v.view(T0 + 25 * S)["status"] == "parked", "a newer beat means parked")
# end and pause events
v = tw.VehicleTwin(DEV)
v.feed(pos(T0), T0 + 100)
v.feed(event(T0 + 30 * S, "end"), T0 + 31 * S)
check(v.view(T0 + 40 * S)["status"] == "off_shift" and v.view(T0 + 40 * S)["lat"] is not None,
      "after the shift ended: off shift, the last place is still known")
v.feed(pos(T0 + 20 * S, lat=30.001), T0 + 50 * S)
check(v.view(T0 + 51 * S)["status"] == "off_shift", "a late position from before the end does not undo it")
v.feed(event(T0 + 3600 * S, "start"), T0 + 3601 * S)
check(v.view(T0 + 3602 * S)["status"] != "off_shift", "a start brings it back")
v = tw.VehicleTwin(DEV)
v.feed(pos(T0), T0 + 100)
v.feed(event(T0 + 10 * S, "pause"), T0 + 11 * S)
check(v.view(T0 + 12 * S)["status"] == "off_shift", "a pause is off shift too")
v.feed(event(T0 + 100 * S, "resume"), T0 + 101 * S)
check(v.view(T0 + 102 * S)["status"] == "moving", "and a resume ends it")
# no state from an older app: judged by speed
v = tw.VehicleTwin(DEV)
d = pos(T0, speed=12.0)
del d["st"]
v.feed(d, T0 + 100)
check(v.view(T0 + 10 * S)["status"] == "moving" and v.view(T0 + 220 * S)["status"] == "silent",
      "a position without st is judged by its speed")

# ---- hostile input
v = tw.VehicleTwin(DEV)
for bad in (None, 5, "x", [], {}, pos(float("nan")), pos(T0, lat=float("nan")), pos(T0, lat=95), pos(True), pos(-4),
            {"lat": 30.0, "lon": 31.0}, {"k": "beat"}, {"k": "beat", "t": "x"}):
    check(v.feed(bad, T0 + 100) is False, f"refused: {str(bad)[:60]}")
check(v.feed(pos(T0), float("nan")) is False and v.feed(pos(T0), None) is False and v.feed(pos(T0), -1) is False,
      "a bad arrival time is refused")
v.feed(pos(T0, st="zzz", cog=400, speed=-3, pe=99999), T0 + 100)
r = v.view(T0 + 1000)
check(r["state"] == "" and r["cog"] is None and r["speed"] == 0.0 and r["pe"] is None,
      f"unknown state, out of range course, speed and bound are dropped ({r['state']!r}, {r['cog']}, {r['speed']}, {r['pe']})")
check(v.view(float("nan"))["status"] is None and v.view(None)["lat"] is None, "a bad clock gives an empty view")
check(all(math.isfinite(x) for x in (r["lat"], r["lon"])), "the drawn place is always a number")
big = tw.VehicleTwin(DEV)
for i in range(5000):
    big.feed(pos(T0 + i * S, lat=30 + i * 1e-6), T0 + i * S + 100)
check(len(big._seen) <= tw.SEEN_KEEP and len(big._samples) <= tw.OFFSET_SAMPLES, "memory per vehicle is bounded")

# ---- the fleet
f = tw.FleetTwin(max_vehicles=3)
check(f.feed(pos(T0, id="dev-bbbb-2222", name="b-van"), T0 + 100) and f.feed(pos(T0, id="dev-aaaa-1111", name="A-truck"), T0 + 100),
      "two vehicles")
check(not f.feed(pos(T0, id="../etc"), T0 + 100) and not f.feed({"lat": 1, "lon": 1, "t": 5}, T0) and not f.feed(None, T0),
      "a bad device id, no id and no item are refused")
f.feed(pos(T0, id="dev-cccc-3333"), T0 + 100)
check(not f.feed(pos(T0, id="dev-dddd-4444"), T0 + 100), "a flood of new device ids stops at the limit")
check(f.feed(pos(T0 + 5 * S, id="dev-aaaa-1111"), T0 + 5 * S + 100), "a known vehicle still gets its items at the limit")
snap = f.snapshot(T0 + 10 * S)
check([x["dev"] for x in snap] == ["dev-aaaa-1111", "dev-cccc-3333", "dev-bbbb-2222"][:0] or
      [x["dev"] for x in snap] == ["dev-aaaa-1111", "dev-bbbb-2222", "dev-cccc-3333"],
      f"the snapshot is sorted by name ({[x['name'] for x in snap]})")
check(f.view("dev-zzzz-9999", T0) is None and f.view("dev-aaaa-1111", T0 + 10 * S)["status"] == "moving", "view by device")

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
