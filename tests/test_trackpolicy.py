"""gps/trackpolicy.py: GPS off while parked, the stated bound, batches, and the vectors shared with the Android app.

Run:  engine\\bin\\python-qgis.bat tests\\test_trackpolicy.py          (--write renews the vectors)
"""
import importlib.util
import json
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
spec = importlib.util.spec_from_file_location("track_sim", os.path.join(ROOT, "scripts", "track_sim.py"))
sim = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sim)
tp = sim.tp
VEC = os.path.join(ROOT, "tests", "vectors", "trackpolicy.json")
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def replay(events, **kw):
    """Feeds [kind, t, ...] events; after each one notes state, GPS interval, sensor and what was sent."""
    pol, out = tp.TrackPolicy(0, **kw), []
    for e in events:
        kind, t, rest = e[0], e[1], e[2:]
        if kind == "watch":
            pol.watched = rest[0]
            sent = []
        else:
            sent = {"fix": pol.on_fix, "motion": pol.on_motion, "battery": pol.on_battery, "tick": pol.tick,
                    "stop": pol.stop}[kind](t, *rest)
        out.append([pol.state, pol.gps_ms, pol.sensor(t), pol.next_alarm(t), sent])
    return pol, out


def rounded(v):
    if isinstance(v, float):
        return round(v, 7)
    if isinstance(v, dict):
        return {k: rounded(x) for k, x in v.items()}
    return [rounded(x) for x in v] if isinstance(v, (list, tuple)) else v


def fix(t, x, y=0.0, v=0.0, cog=None, acc=5.0):
    lat, lon = sim.ll(x, y)
    return ["fix", t, round(lat, 7), round(lon, 7), acc, v, cog]


def parked(t0=0):
    return [fix(t0 + s * 1000, 0) for s in range(5, 135, 5)]


def vectors():
    s, wake = 1000, 200 * 1000
    trip = parked() + [["motion", wake]] + [fix(wake + k * s, 4 * k, v=8.0, cog=90.0) for k in range(5, 18)]
    trip += [fix(wake + k * s, 8 * k - 68, v=8.0, cog=90.0) for k in range(20, 90, 5)]
    trip += [fix(wake + k * s, 8 * 85 - 68, 8 * (k - 85), v=8.0, cog=0.0) for k in range(90, 160, 5)]
    trip += [fix(wake + k * s, 612, 592, v=0.1) for k in range(160, 320, 5)] + [["stop", wake + 330 * s]]
    false = parked()
    for n in range(3):
        false += [["motion", wake + n * 60 * s]] + [["tick", wake + n * 60 * s + k * s] for k in (20, 46)]
    false += [["motion", wake + 170 * s], ["tick", wake + 290 * s], ["motion", wake + 291 * s]]
    tow = parked() + [["tick", 1100 * s], ["tick", 3740 * s], fix(3745 * s, 900)]
    power = [["battery", 0, 0.25, False]] + [fix(k * s, 10 * k, v=10.0, cog=90.0) for k in range(5, 200, 5)]
    power += [["battery", 200 * s, 0.10, False], ["battery", 205 * s, 0.10, True], ["watch", 206 * s, True]]
    power += [fix(k * s, 10 * k, v=10.0, cog=90.0 if k < 220 else 180.0) for k in range(207, 240, 2)]
    nofix = [["tick", 121 * s], fix(130 * s, 0, acc=400.0), fix(135 * s, 0)]
    garage = [fix(k * s, 10 * k, v=10.0, cog=90.0) for k in range(5, 100, 5)]
    garage += [["tick", k * s] for k in range(120, 420, 60)] + [["tick", 2300 * s], ["tick", 2350 * s], ["motion", 3000 * s]]
    garage += [fix((3005 + k) * s, 1000 + 6 * k, v=6.0, cog=90.0) for k in range(0, 15)]
    tunnel = [fix(k * s, 20 * k, v=20.0, cog=90.0) for k in list(range(5, 60, 5)) + list(range(190, 220, 5))]
    tunnel += [["stop", 221 * s]]
    blind = [["tick", k * s] for k in (60, 121, 182, 230, 400, 425, 470)] + [["tick", 780 * s], fix(785 * s, 0)]
    cases = [("garage", garage, {}), ("tunnel", tunnel, {}), ("blind without a sensor", blind, {"has_sensor": False}),
             ("trip", trip, {}), ("false alarms", false, {}), ("tow", tow, {}), ("power and watching", power, {}),
             ("no fix", nofix, {}), ("no sensor", parked() + [["tick", 190 * s], fix(195 * s, 0)], {"has_sensor": False})]
    return [{"name": n, "has_sensor": kw.get("has_sensor", True), "events": ev, "out": rounded(replay(ev, **kw)[1])}
            for n, ev, kw in cases]


now = json.loads(json.dumps({"params": tp.P, "cases": vectors()}))
if "--write" in sys.argv:
    os.makedirs(os.path.dirname(VEC), exist_ok=True)
    with open(VEC, "w", encoding="utf-8", newline="\n") as f:
        json.dump(now, f, separators=(",", ":"))
    print("vectors written")
with open(VEC, encoding="utf-8") as f:
    check(json.load(f) == now, "the rules still match the vectors the Android app is tested with")
by = {c["name"]: c for c in now["cases"]}


def sent(case):
    return [i for o in by[case]["out"] for batch in o[4] for i in batch]


park = next(o for o in by["trip"]["out"] if o[0] == "p")
check(park[1] is None and park[2], "parked: the GPS is off and the motion sensor armed")
t = sent("trip")
check(any(i["t"] == 200000 and i["st"] == "m" for i in t), "the trip begins when the sensor fired")
check([i["t"] for i in t] == sorted(i["t"] for i in t), "a trip is sent in the order of time")
check(by["trip"]["out"][-1][0] == "p", "the trip ends parked")
f = by["false alarms"]["out"]
check(not any(i["st"] == "m" for i in sent("false alarms") if i["k"] == "p"), "handling a parked phone starts no trip")
check(f[-3][0] == "p" and f[-1][0] == "v", "three false alarms rest the sensor for two minutes, then it works again")
check(by["tow"]["out"][-1][0] == "m", "a vehicle moved without a jolt is found at the next check")
check(sent("no fix")[0]["k"] == "g", "no fix for two minutes is a gap, not silence")
check(any(o[0] == "p" and o[1] is None for o in by["garage"]["out"][19:26]), "a garage without sky: the GPS goes off")
check(by["garage"]["out"][-1][0] == "m" and [i["k"] for i in sent("garage")].count("g") == 1, "and the trip out of it is found")
check([i["dur"] for i in sent("tunnel") if i["k"] == "g"] == [135000], "a tunnel is a gap of its real length")
check(all(a >= b for a, b in zip([i["t"] for i in sent("tunnel")][1:], [i["t"] for i in sent("tunnel")])), "in order")

for name, legs in sim.DAYS.items():
    broken = fixes = wrong = 0
    for seed in range(4):
        pts, motion = sim.drive(random.Random(seed), legs)
        r = sim.run_policy(pts, motion, seed)
        broken, fixes = broken + len(r["broken"]), fixes + r["fixes"]
        pos = [i["t"] for i in r["items"] if i["k"] == "p"]     # a beat may carry a later time than a late find
        wrong += pos != sorted(pos)
    check(not broken and not wrong, "%s: within the stated bound at all %d fixes, in order" % (name, fixes))

pts, motion = sim.drive(random.Random(7), [("park", 8 * 3600)])
r = sim.run_policy(pts, [], 7)
check(r["gps_s"] < 600 and len(r["sends"]) <= 36, "8 hours parked: GPS on for %d s, %d messages" % (r["gps_s"], len(r["sends"])))
check(all(b - a <= 901 for a, b in zip(r["sends"], r["sends"][1:])), "a parked phone is never silent for longer than its beat")
print("\n%d failed" % bad)
sys.exit(bool(bad))
