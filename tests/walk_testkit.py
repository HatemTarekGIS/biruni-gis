"""Shared helpers of the walk traverse tests (package C): a synthetic walk run through the pure policy
(gps/walkpolicy.py) and turned into the items the office receives, and small builders of wire items.

Not a test by itself. The simulator (scripts/walk_sim.py) and the evaluator's reader (scripts/walk_eval.py) are loaded by
file path, as the evaluator does.
"""
import bisect
import importlib.util
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))

from biruni.gps import walkfit as wf  # noqa: E402
from biruni.gps import walkpolicy as wp  # noqa: E402


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


walk_sim = _load("walk_sim", os.path.join("scripts", "walk_sim.py"))
walk_eval = _load("walk_eval", os.path.join("scripts", "walk_eval.py"))

WALL0 = walk_sim.WALL0          # the wall clock of the simulated phone's time 0 (ms)


def run_policy_items(preset="drift", legs="mixed", seed=3, truth=True):
    """The simulated recording through WalkPolicy, the way walk_eval.run_policy drives it. Returns
    {"items": [policy items], "prep", "sim", "pol"}; item times are the policy's own clock (ms from the recording's start)."""
    sim = walk_sim.simulate(seed, preset, legs)
    rec = walk_eval.parse_recording("\n".join(sim["rows"]) + "\n")
    prep = walk_eval.prepare(rec, sim["truth"] if truth else None)
    g = rec["G"]
    gt = [r[0] for r in g]
    st, stt = prep["steps"], [s[0] for s in prep["steps"]]
    ct = [c[0] for c in rec["C"]]
    mt = sorted(rec["M"])
    carries = prep["carries"]
    pol = wp.WalkPolicy(0)
    items, last_fix = [], None
    si = mi = 0
    secs = int(prep["dur_ms"] // 1000) + 1
    for sec in range(secs):
        t0, t1 = sec * 1000, (sec + 1) * 1000
        k = bisect.bisect_left(gt, t0)
        fix = g[k] if k < len(g) and g[k][0] < t1 else None
        j = bisect.bisect_right(stt, t1 - 1)
        batch = st[si:j]
        c = bisect.bisect_right(ct, t1) - 1
        counter = rec["C"][c][1] if c >= 0 else None
        for cc in [x for x in carries if t0 <= x < t1]:
            for b in pol.on_steps(cc, [s for s in batch if s[0] <= cc], counter):
                items += b
            batch = [s for s in batch if s[0] > cc]
            for b in pol.on_carry(cc):
                items += b
        while mi < len(mt) and mt[mi] < t1:
            if mt[mi] >= t0:
                for b in pol.on_motion(int(mt[mi])):
                    items += b
            mi += 1
        if fix is not None and pol.gps_ms is not None and (last_fix is None or fix[0] - last_fix >= pol.gps_ms - 500):
            last_fix = fix[0]
            early = [s for s in batch if s[0] <= fix[0]]
            for b in pol.on_steps(int(fix[0]), early, counter):
                items += b
            batch = batch[len(early):]
            for b in pol.on_fix(int(fix[0]), fix[2], fix[3], fix[4], fix[5]):
                items += b
        si = j
        for b in pol.on_steps(t1, batch, counter) if batch else pol.tick(t1):
            items += b
    for b in pol.stop(secs * 1000):
        items += b
    return {"items": items, "prep": prep, "sim": sim, "pol": pol}


def to_wire(item, dev, sh, wall0=WALL0, src="app", name="Test"):
    """A policy item as the wire item the office's clean_track takes (what the app's Items would write)."""
    base = {"id": dev, "sh": sh, "src": src, "name": name}
    k = item.get("k")
    if k == "p":
        out = dict(base, lat=item["lat"], lon=item["lon"], acc=item["acc"], t=wall0 + item["t"])
        if item.get("sp") is not None:
            out["speed"] = item["sp"]
        return out
    if k == "seg":
        out = dict(base, g=4, t=wall0 + item["t"])
        for key in ("d", "i", "c", "e", "n", "h", "s", "f", "lost", "a", "b", "z", "why"):
            if item.get(key) is not None:
                out[key] = item[key]
        return out
    if k == "beat":
        return dict(base, g=5, t=wall0 + item["t"], sc=item["sc"], bat=item["bat"], chg=bool(item["chg"]))
    return None


def chunk(dev, sh, i, c, e, steps, t, a=None, b=None, z=None, f=1, why=None, lost=0, d=None):
    """A hand-made g:4 item. steps = [(heading_byte, dt_byte), ...]."""
    h, s = wf.encode_steps([x[0] for x in steps], [x[1] for x in steps])
    out = {"g": 4, "id": dev, "sh": sh, "src": "app", "t": t, "d": d if d is not None else 1000 * len(steps), "i": i, "c": c,
           "e": e, "n": len(steps), "h": h, "s": s, "f": f, "lost": lost}
    if a is not None:
        out["a"] = a
    if b is not None:
        out["b"] = b
    if z is not None:
        out["z"] = z
    if why is not None:
        out["why"] = why
    return out


def walk_run(dev, sh, i0, stretches, t0, step_ms=550, acc=5.0):
    """A chained run as the office receives it: one single-chunk segment per stretch, segment numbers i0, i0 + 1, ... and
    each segment opening on the fix that closed the one before it (the same lat/lon). stretches = [(steps, a_fix, b_fix)],
    steps as in chunk(), a fix (lat, lon) or (lat, lon, acc); only the first a_fix is used, the later ones are taken from the
    previous b_fix so a test cannot break the chain by accident (use chunk() to build a broken one). t0 is the wall clock (ms)
    of the first fix. Returns {"chunks": [wire items g:4], "positions": [wire items of the fixes, the first one and one per
    stretch end], "ends": [wall clock ms of each stretch end]}."""
    chunks, positions, ends = [], [], []
    t = int(t0)
    a_fix = None

    def fix3(f):
        return [f[0], f[1], f[2] if len(f) > 2 else acc]

    for j, (steps, a, b) in enumerate(stretches):
        a_fix = fix3(a) if j == 0 else a_fix
        b_fix = fix3(b)
        if j == 0:
            positions.append({"id": dev, "sh": sh, "src": "app", "name": "Test", "lat": a_fix[0], "lon": a_fix[1], "acc": a_fix[2], "t": t})
        t += step_ms * len(steps)
        chunks.append(chunk(dev, sh, (i0 + j) % 65536, 0, 1, steps, t, a=a_fix, b=b_fix, d=step_ms * len(steps)))
        positions.append({"id": dev, "sh": sh, "src": "app", "name": "Test", "lat": b_fix[0], "lon": b_fix[1], "acc": b_fix[2], "t": t})
        ends.append(t)
        a_fix = b_fix
    return {"chunks": chunks, "positions": positions, "ends": ends}


def straight_steps(n, heading_deg=90.0, step_ms=550):
    """n steps in one direction: heading_deg counter-clockwise from east (the plane of walkfit)."""
    hb = wf.heading_to_byte(math.radians(heading_deg))
    return [(hb, wf.dt_to_byte(step_ms)) for _ in range(n)]


def truth_dist(prep, lat, lon):
    """Metres from (lat, lon) to the simulator's exact path (1 Hz points, densified)."""
    tt = prep["truth"]
    o = prep["origin"]
    x, y = wf.to_plane(o[0], o[1], lat, lon)
    best = 1e18
    for (t0, x0, y0), (t1, x1, y1) in zip(tt, tt[1:]):
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        f = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
        d = math.hypot(x - (x0 + f * dx), y - (y0 + f * dy))
        if d < best:
            best = d
    return best
