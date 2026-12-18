"""gps/walkpolicy.py: fix timing, standing, the warning bound and rides, carry changes, chunking, lost steps, the run of
anchors and its live fit; and the vectors shared with the Android app (tests/vectors/walkpolicy.json).

Run:  engine\\bin\\python-qgis.bat tests\\test_walkpolicy.py          (--write renews the vectors)
"""
import importlib.util
import json
import math
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GPS = os.path.join(ROOT, "app", "plugins", "biruni", "gps")
VEC = os.path.join(ROOT, "tests", "vectors", "walkpolicy.json")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
import biruni  # noqa: E402
print("biruni from", os.path.dirname(biruni.__file__))
from biruni.gps import walkadjust as wa, walkfit as wf, walkpolicy as wp  # noqa: E402

P = wp.P
bad = 0
LAT0, LON0 = 24.7, 46.7


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def ll(x, y):
    return wf.from_plane(LAT0, LON0, x, y)


def rounded(v):
    if isinstance(v, float):
        return round(v, 7)
    if isinstance(v, dict):
        return {k: rounded(x) for k, x in v.items()}
    return [rounded(x) for x in v] if isinstance(v, (list, tuple)) else v


def replay(events, **kw):
    """Feeds events; after each one notes state, GPS interval, sensor, due, what was sent, what was rejected (ride
    candidates only), how many fixes were warned about and how many anchors the run has."""
    pol, out = wp.WalkPolicy(0, **kw), []
    for e in events:
        kind, t, rest = e[0], e[1], e[2:]
        if kind == "watch":
            pol.watched = rest[0]
            sent = []
        else:
            sent = {"fix": pol.on_fix, "steps": pol.on_steps, "carry": pol.on_carry, "motion": pol.on_motion,
                    "battery": pol.on_battery, "tick": pol.tick, "stop": pol.stop}[kind](t, *rest)
        out.append([pol.state, pol.gps_ms, pol.sensor, pol.due, sent, pol.rejected, pol.warned, pol.run["n"]])
    return pol, out


# ---- scenario makers: a walker whose measured steps are exact (heading bytes are the truth, offset 20 degrees, 0.7 m)
Z = 0.7 * complex(math.cos(math.radians(20)), math.sin(math.radians(20)))


class Walker:
    """Walks at 1.8 steps a second; every 5 s it emits the steps of that stretch and then a fix (the policy takes it only
    if it asked for one)."""

    def __init__(self, t0=0, x=0.0, y=0.0, hb=10):
        self.t, self.pos, self.hb, self.n, self.next_step = t0, complex(x, y), hb, 0, t0
        self.ev, self.noisy = [], {}

    def fix_ev(self, noise=None, acc=5.0, speed=1.2, t=None):
        x, y = self.pos.real, self.pos.imag
        noise = noise or self.noisy.get(self.t)
        if noise:
            x, y = x + noise[0], y + noise[1]
        la, lo = ll(x, y)
        return ["fix", self.t if t is None else t, round(la, 7), round(lo, 7), acc, speed]

    def walk(self, secs, hb=None, fixes=True, acc=5.0, noise=None, step_fn=None):
        """secs of walking, then a fix event each 5 s."""
        if hb is not None:
            self.hb = hb
        end = self.t + secs * 1000
        while self.t < end:
            t1 = min(end, self.t + 5000)
            steps = []
            while self.next_step < t1:
                self.next_step += 1000 / 1.8
                ts = int(self.next_step)
                self.pos += Z * complex(math.cos(wf.byte_to_heading(self.hb)), math.sin(wf.byte_to_heading(self.hb)))
                self.n += 1
                steps.append([ts, self.hb])
            self.t = t1
            self.ev.append(["steps", self.t, steps, self.n])
            if fixes:
                self.ev.append(self.fix_ev(noise=noise, acc=acc))
        return self

    def stand(self, secs, fixes=True, acc=5.0):
        end = self.t + secs * 1000
        while self.t < end:
            self.t = min(end, self.t + 5000)
            self.next_step = self.t
            self.ev.append(["steps", self.t, [], self.n])
            if fixes:
                self.ev.append(self.fix_ev(acc=acc, speed=0.0))
        return self


def sent(out):
    return [i for o in out for b in o[4] for i in b]


def kinds(items, k):
    return [i for i in items if i["k"] == k]


# ---- the scenarios of the vectors
def scenarios():
    s = {}
    w = Walker().walk(120).walk(60, hb=40).walk(120, hb=10)
    w.ev.append(["stop", w.t + 1000])
    s["walk"] = (w.ev, {})
    w = Walker().walk(100)
    w.stand(130)                                       # standing: GPS off, a beat comes at 300 s
    w.ev.append(["tick", w.t + 100000])
    w.stand(400, fixes=False)
    w.ev.append(["motion", w.t + 1000])                # a handled phone: one look, still here
    w.t += 1000
    w.stand(30)
    w.ev.append(["tick", w.t + 900000])                # the check fix
    w.t += 900000
    w.stand(20)
    w.walk(40)                                         # and on again
    w.ev.append(["stop", w.t + 1000])
    s["standing"] = (w.ev, {})
    w = Walker()
    w.noisy = {65000: (150.0, 20.0)}                   # a fix far beyond what the steps allow: accepted, and warned about
    w.walk(110)
    w.ev.append(["stop", w.t + 1000])
    s["jump"] = (w.ev, {})
    w = Walker().walk(60).stand(100)
    w.ev.append(["stop", w.t + 1000])
    ride = []
    t = w.t
    for k in range(1, 8):                              # a vehicle: no steps, fast fixes
        t += 1000
        la, lo = ll(w.pos.real + 9.0 * k, w.pos.imag)
        ride.append(["fix", t, round(la, 7), round(lo, 7), 5.0, 9.0])
    w.ev = w.ev[:-1] + [["motion", w.t + 500]] + ride
    w.t = t
    for k in range(8, 30):
        t += 20000
        la, lo = ll(w.pos.real + 9.0 * k * 20, w.pos.imag)
        w.ev.append(["fix", t, round(la, 7), round(lo, 7), 5.0, 9.0])
    w.pos = complex(w.pos.real + 9.0 * 29 * 20, w.pos.imag)
    w.t = t
    w.ev.append(["tick", t + 60000])
    w.t += 60000
    w.stand(10)
    w.walk(30)
    w.ev.append(["stop", w.t + 1000])
    s["ride"] = (w.ev, {})
    w = Walker().walk(200).walk(1, fixes=False)
    w.ev.append(["carry", w.t])
    w.walk(100, hb=100)
    w.ev.append(["stop", w.t + 1000])
    s["carry"] = (w.ev, {})
    w = Walker()
    w.walk(60)
    w.ev.append(["steps", w.t + 3000, [[w.t + 1500, 10]] * 3, w.n + 40])   # the counter saw many more than the detector
    w.t += 3000
    w.walk(30)
    w.ev.append(["stop", w.t + 1000])
    s["lost steps"] = (w.ev, {})
    w = Walker().walk(30)
    w.walk(400, fixes=False)                           # no sky for 400 s: poor fixes only, retries 60, 120, 240 s
    for k in range(0, 60):
        w.ev.append(["fix", w.t + k * 5000, 24.7, 46.7, 90.0, 1.0])
    w.t += 400000
    w.ev.append(["tick", w.t + 100000])
    w.ev.append(["stop", w.t + 200000])
    s["poor sky and cap"] = (w.ev, {})
    w = Walker().walk(40).stand(60)
    w.ev.append(["tick", w.t + 70000])
    w.ev.append(["stop", w.t + 75000])
    s["no sensor"] = (w.ev, {"has_sensor": False})
    w = Walker().walk(30)
    w.ev += [["battery", w.t + 1000, 0.25, False], ["watch", w.t + 1500, True]]
    w.t += 2000
    w.walk(30)
    w.stand(70)
    w.ev.append(["tick", w.t + 400000])
    s["battery and watching"] = (w.ev, {})
    return s


def vectors():
    cases = []
    for name, (ev, kw) in scenarios().items():
        cases.append({"name": name, "has_sensor": kw.get("has_sensor", True), "events": ev,
                      "out": rounded(replay(ev, **kw)[1])})
    return cases


now = json.loads(json.dumps({"params": P, "tolerance": {"latlon_deg": 1.5e-7, "acc": 0.1, "ms": 0},
                             "cases": vectors()}))
if "--write" in sys.argv:
    os.makedirs(os.path.dirname(VEC), exist_ok=True)
    with open(VEC, "w", encoding="utf-8", newline="\n") as f:
        json.dump(now, f, separators=(",", ":"))
    print("vectors written")
with open(VEC, encoding="utf-8") as f:
    check(json.load(f) == now, "the rules still match the vectors the Android app is tested with")
by = {c["name"]: c for c in now["cases"]}
SC = scenarios()
A = {n: replay(SC[n][0], **SC[n][1]) for n in by}


def out_of(name):
    return by[name]["out"]


for name in by:
    check(A[name][0].errors == 0, "%s: no internal error" % name)

# ---- walking
o = out_of("walk")
items = sent(o)
fixes = kinds(items, "p")
segs = kinds(items, "seg")
check(fixes and segs and all(s["e"] == 1 for s in segs), "walking: fixes and closed segments are queued")
gaps = [b["t"] - a["t"] for a, b in zip(fixes, fixes[1:])]
check(all(g >= P["FIX_MIN_GAP_MS"] for g in gaps), "no two fixes closer than the minimum gap (%d s)" % (min(gaps) // 1000))
check(all(g <= P["FIX_MAX_GAP_MS"] + 5000 for g in gaps), "no fix gap beyond the maximum gap")
closed = [s for s in segs if "b" in s]
check(closed and all(s["f"] == 1 for s in closed), "every closed segment of a clean walk is fitted")
check(all("z" not in s for s in segs), "no segment carries a z: nothing is learned from earlier stretches")
check(segs[0]["c"] == 0 and "a" in segs[0] and "b" in segs[0], "a segment carries its own opening and closing fix")
check(all(a["b"][:2] == b["a"][:2] for a, b in zip(segs, segs[1:]) if "b" in a), "the closing fix is the next opening fix")
pol = A["walk"][0]
check(pol.warned == 0 and pol.rej == 0 and pol.run["n"] == 0, "a clean walk: no warning, no rejection, and the stop empties the run")
check(o[-1][4] != [] and A["walk"][0].queue == [], "the stop flushes everything that waits")
# the run: it grows by one anchor per accepted fix and the office chains the same segments
runs_n = [r[7] for r in o]
check(max(runs_n) >= P["WIN_CAL"] and runs_n[0] <= 1, "the run of the walk grows with every accepted fix (up to %d anchors)" % max(runs_n))


def joined_segments(items_):
    """The segments the office joins from the chunks of the items."""
    by_i = {}
    for c in kinds(items_, "seg"):
        by_i.setdefault(c["i"], []).append(c)
    return [wf.join_chunks(sorted(cs, key=lambda c: c["c"]), partial=True) for cs in by_i.values()]


joined = joined_segments(items)
check(all(j is not None for j in joined) and len(wa.chain_runs(joined)) == 1 and len(wa.chain_runs(joined)[0]) == len(joined),
      "the office chains every segment of an unbroken walk into one run (%d segments)" % len(joined))

# ---- standing
o = out_of("standing")
stand = [r for r in o if r[0] == "h"]
check(bool(stand), "standing is reached after the steps stop")
first_h = next(i for i, r in enumerate(o) if r[0] == "h")
check(o[first_h][1] == P["GPS_FAST_MS"], "a closing fix is asked at the stand")
check(any(i["k"] == "seg" and i.get("why") == "pause" and "b" in i for i in sent(o)), "and it closes the last segment, marked as a pause")
quiet = [r for r in o[first_h + 12:first_h + 20] if r[0] == "h"]
check(bool(quiet) and all(r[1] is None for r in quiet) and all(r[2] for r in quiet), "standing: the GPS is off and the motion sensor armed")
beats = kinds(sent(o), "beat")
check(len(beats) >= 1 and all(b["sc"] >= 0 for b in beats), "a still beat is sent while standing (%d)" % len(beats))
check(all(b["t"] - a["t"] >= P["STILL_BEAT_MS"] for a, b in zip(beats, beats[1:])), "beats are at least STILL_BEAT_MS apart")
mo = next(i for i, e in enumerate(by["standing"]["events"]) if e[0] == "motion")
check(o[mo][1] == P["GPS_FAST_MS"], "motion turns the GPS on")
check(o[mo + 1][0] == "h" or o[mo + 2][0] == "h", "a handled phone is not walking")
final = o[-1]
check(any(r[0] == "w" for r in o[mo:]), "steps after the stand are walking again")
ck = next(i for i, e in enumerate(by["standing"]["events"]) if e[0] == "tick" and e[1] > 900000)
check(o[ck][1] == P["GPS_FAST_MS"], "a check turns the GPS on after STILL_CHECK_MS")
check(not any(i["k"] == "seg" and i.get("why") == "pause" and "b" not in i for i in sent(o)), "a check or a handled phone makes no segment")

# ---- the jump rule and the ride
o = out_of("jump")
rej = [r for row in o for r in row[5]]
far = [i for i in kinds(sent(o), "p") if abs(wf.to_plane(LAT0, LON0, i["lat"], i["lon"])[0]) > 100]
check(rej == [] and o[-1][6] == 1 and A["jump"][0].warned == 1, "a fix far beyond the steps is accepted, rejected never, and counted once in warned")
check(len(far) == 1 and len(kinds(sent(o), "p")) >= 3, "it reaches the queue like any other fix, and the walk goes on from it")
check(A["jump"][0].rej == 0, "rejected counts ride candidates only")
o = out_of("ride")
ride_i = next(i for i, r in enumerate(o) if r[0] == "r")
ev = by["ride"]["events"]
check(ev[ride_i][0] == "fix", "a ride starts on a fix")
first_jump = next(i for i, e in enumerate(ev) if e[0] == "fix" and i > 0 and ev[i - 1][0] == "motion")
check(ride_i == first_jump + 1, "accepted on the SECOND agreeing fix, not the first (fix %d, state r at %d)" % (first_jump, ride_i))
check(all(r[0] != "r" for r in o[:ride_i]), "the first fast fix alone changes nothing")
rs = [i for i in sent(o) if i["k"] == "p" and i["st"] == "r"]
check(len(rs) >= 8, "ride fixes are queued (%d)" % len(rs))
check(o[ride_i + 3][1] == P["RIDE_GPS_MS"], "in a ride the GPS asks at the ride interval")
check(any(r[0] == "h" for r in o[ride_i:]) and o[-1][0] in ("w", "h"), "the ride ends in standing, and walking goes on after it")
check(any(i["k"] == "seg" and i.get("why") == "pause" for i in sent(o)), "the walk before the ride was closed by the stand")

# ---- carry change, lost steps, poor sky
o = out_of("carry")
cs = [i for i in sent(o) if i["k"] == "seg" and i.get("why") == "carry"]
check(len(cs) == 1 and "b" not in cs[0], "a carry change breaks the segment, without a closing fix")
ci = next(i for i, e in enumerate(by["carry"]["events"]) if e[0] == "carry")
check(o[ci][1] == P["GPS_FAST_MS"], "and asks for a fix at once")
runs_c = [r[7] for r in o]
k_ci = runs_c[ci - 1] if ci else 0
check(k_ci >= 3 and runs_c[ci] <= 1, "a carry change empties the run (%d anchors before, %d after)" % (k_ci, runs_c[ci]))
joined_c = joined_segments(sent(o))
check(len(wa.chain_runs(joined_c)) == 2, "and the office starts a second run at the same place (%d runs)" % len(wa.chain_runs(joined_c)))
o = out_of("lost steps")
ls = [i for i in sent(o) if i["k"] == "seg" and i.get("why") == "lost"]
check(len(ls) == 1 and ls[0]["lost"] >= 30, "steps missed by the detector (counter cross-check) end the segment: lost %s" % (ls and ls[0]["lost"]))
o = out_of("poor sky and cap")
items = sent(o)
check(len([i for i in items if i["k"] == "p"]) <= 3, "poor fixes (90 m) are never taken as positions")
chunks = [i for i in items if i["k"] == "seg"]
check(any(c["e"] == 0 and c["why"] == "cap" and c["n"] == P["SEG_MAX_STEPS"] for c in chunks), "a long open stretch is chunked at SEG_MAX_STEPS")
asks = [e[1] for e, r in zip(by["poor sky and cap"]["events"], o) if r[1] == P["GPS_FAST_MS"]]
check(len(asks) > 0, "poor sky: the GPS is asked again later, not all the time")
o = out_of("no sensor")
ck = [e for e, r in zip(by["no sensor"]["events"], o) if r[0] == "h" and r[1] is not None]
check(bool(ck), "without a motion sensor a standing phone looks by itself within %d s" % (P["CHECK_NOSENSOR_MS"] // 1000))
o = out_of("battery and watching")
check(any(r[4] for r in o), "battery and watching run")

# ---- the run ends where the heading reference can change or a segment closes with a reason
o = out_of("standing")
hi_ = next(k for k, r in enumerate(o) if r[0] == "h")
check(o[hi_][7] >= 1 and all(r[7] == 0 for r in o[hi_ + 8:hi_ + 12]), "standing: the pause closes the segment and the run ends with it")
o = out_of("ride")
ride_i = next(k for k, r in enumerate(o) if r[0] == "r")
check(o[ride_i][7] == 0 and all(r[7] == 0 for r in o[ride_i:ride_i + 10]), "a ride ends the run, and it stays empty while riding")
o = out_of("lost steps")
drop = next((k for k in range(1, len(o)) if o[k][7] == 0 and o[k - 1][7] >= 2), None)
check(drop is not None and o[drop + 2][7] == 1, "lost steps close the segment with a reason: the run is empty, then starts again from the next fix")
check(all(row[7] == 0 for row in out_of("walk")[-1:]), "the stop empties the run")
pc = wp.WalkPolicy(0)
pc.on_fix(0, *ll(0, 0), 5.0, 1.0)
capped = None
for k in range(21):                                # 42,000 steps without a fix to answer: more than 64 chunks of 600
    pc.on_steps(1000 + k * 2000, [[1000 + k * 2000 + j, 10] for j in range(2000)], None)
    if pc.seg is None:
        capped = k
        break
check(capped is not None and pc.run["n"] == 0, "a segment that reaches the chunk cap closes with why=cap and the run ends")
# the live fit of a walker whose steps are exact: the fit finds his step length and offset, and the estimate his place
w = Walker().walk(200)
pol2 = wp.WalkPolicy(0)
for e in w.ev:
    {"fix": pol2.on_fix, "steps": pol2.on_steps}[e[0]](e[1], *e[2:])
fit = pol2.live_fit()
check(fit is not None and abs(abs(fit["z"]) * P["STEP_DEF_M"] - 0.7) < 0.01 and abs(math.degrees(math.atan2(fit["z"].imag, fit["z"].real)) - 20.0) < 0.5,
      "live_fit: the window fit gives the walker's step length (0.7 m) and offset (20 degrees)")
est = pol2.live()
x_true, y_true = wf.to_plane(pol2.run["org"][0], pol2.run["org"][1], *ll(w.pos.real, w.pos.imag))
check(est is not None and est["k"] == min(pol2.run["n"], P["WIN_MAX"]) and math.hypot(est["x"] - x_true, est["y"] - y_true) < 1.5,
      "live: the estimate is where the walker is (k = %d anchors)" % est["k"])
check(wp.WalkPolicy(0).live() is None and wp.WalkPolicy(0).live_fit() is None, "no run, no estimate")
pol3 = wp.WalkPolicy(0)
pol3.on_fix(0, *ll(0, 0), 5.0, 1.0)
l1 = pol3.live()
check(l1 is not None and l1["k"] == 1 and l1["r"] is None and abs(l1["lat"] - ll(0, 0)[0]) < 1e-6, "one anchor: the anchor itself, no radius")
# the budget uses the small step-scale error once the run has WIN_CAL anchors
pol4 = wp.WalkPolicy(0)
pol4.on_fix(0, *ll(0, 0), 5.0, 1.0)
pol4.since_n = 100
b_new = pol4._budget()
pol4.run["n"] = P["WIN_CAL"]
check(pol4._budget() < b_new, "the budget is smaller once the run has %d anchors" % P["WIN_CAL"])

# ---- the budget, directly
pol = wp.WalkPolicy(0)
pol.on_fix(0, *ll(0, 0), 5.0, 1.0)
pol.since_n = 100
b0 = pol._budget()
pol.since_n = 200
check(abs(pol._budget() - 2 * b0) < 1e-9, "the budget grows with the distance walked")
pol.seg["turn"] = 360.0
check(pol._budget() > 2 * b0, "and with the turn")
pol.seg["turn"] = 3600.0
check(pol._budget() <= 200 * P["STEP_DEF_M"] * math.sqrt(P["BUDGET_S_NEW"] ** 2 + math.sin(math.radians(P["BUDGET_THETA_MAX_DEG"])) ** 2) + 1e-9,
      "the angle stops at its maximum")

# ---- hostile input never raises
rng = random.Random(5)
junk = [None, "x", float("nan"), float("inf"), -1, 10 ** 30, [], {}, [[1, 2, 3]], True, "1", [[1, 999]], [["a", 1]], 1e300]
pol = wp.WalkPolicy(0)
for k in range(3000):
    f = rng.choice(["on_fix", "on_steps", "on_carry", "on_motion", "on_battery", "tick", "stop"])
    args = [rng.choice(junk + [k * 1000, k]) for _ in range(rng.randint(0, 5))]
    try:
        getattr(pol, f)(*args)
    except TypeError:
        pass                                              # a wrong number of arguments is a caller's error
pol2 = wp.WalkPolicy(0)
res = [pol2.on_fix(1000, 24.7, 46.7, float("nan")), pol2.on_fix(float("nan"), 1, 1), pol2.on_steps(1000, "abc"),
       pol2.on_steps(2000, [[1, 2], [3, 300], [None, 1]], -5), pol2.on_battery(3000, "x", 1)]
check(all(r == [] or isinstance(r, list) for r in res) and pol2.errors == 0, "hostile input is dropped quietly, no internal error")
check(wp.CarryWatch().feed(0, [1, 2]) is False and wp.CarryWatch().feed("x", [0, 0, 0, 1]) is False, "the carry watch ignores junk")

# ---- the carry watch
cw = wp.CarryWatch()
hold = (0.0, 0.0, 0.0, 1.0)
tilt = (math.sin(math.radians(30)), 0.0, 0.0, math.cos(math.radians(30)))        # 60 degrees of tilt
res = [cw.feed(k * 500, hold) for k in range(4)] + [cw.feed(2000 + k * 500, tilt) for k in range(8)]
check(res.count(True) == 1 and res[:4] == [False] * 4, "a lasting change of the phone's tilt is one carry change")
cw = wp.CarryWatch()
cw.feed(0, hold)
check(not any(cw.feed(500 + k * 500, tilt if k % 2 else hold) for k in range(10)), "a short swing is not a carry change")

print("\n%d failed" % bad)
if bad:
    sys.stdout.flush()
    os._exit(1)
print("ALL PASS")
sys.stdout.flush()
os._exit(0)
