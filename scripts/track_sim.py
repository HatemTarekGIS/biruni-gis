"""Compares the battery-saving vehicle tracking with today's shift modes on the same drives, without a phone.

    python scripts/track_sim.py                      synthetic working days
    python scripts/track_sim.py <file.jsonl> ...     recorded tracks (tracks/<day>/<device>.jsonl)

It counts what can be counted (GPS-on time, messages, radio wake-ups, position error) and turns the first three into
energy with the table below. The table holds old published figures, not those of a current phone: the energy columns
only compare the modes with each other. The saving on a real phone is whatever the on-phone measurement says.
"""
import argparse
import importlib.util
import json
import math
import os
import random

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_spec = importlib.util.spec_from_file_location(
    "trackpolicy", os.path.join(ROOT, "app", "plugins", "biruni", "gps", "trackpolicy.py"))
tp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tp)

ENERGY = {
    "gps_mw": 143.1,      # GPS switched on: Carroll & Heiser, USENIX ATC 2010 (Openmoko phone)
    "radio_mw": 1060.0,   # LTE tail base power: Huang et al., MobiSys 2012
    "tail_s": 11.576,     # LTE tail length: same paper
    "send_s": 0.5,        # assumption: length of one small transfer
    "fix_on_s": 5.0,      # assumption: GPS-on time for one fix when fixes are far apart
}
TTFF_S = 5                # assumption: seconds from GPS on to the first fix
MODES = {"live": (5, 5.0), "1 min": (60, 0.0), "5 min": (300, 0.0), "15 min": (900, 0.0)}


# ---- the truth, one point a second: (x, y, speed, cog) in metres around a start point
def drive(rng, legs):
    """legs: ("park", s) | ("handle", s) | ("jam", s) | ("city", s) | ("road", s). Returns points and motion seconds."""
    x = y = v = 0.0
    cog = 90.0
    pts, motion = [], []

    def step(target, turn=0.0):
        nonlocal x, y, v, cog
        v += max(-2.5, min(1.5, target - v))
        cog = (cog + turn) % 360
        x += v * math.sin(math.radians(cog))
        y += v * math.cos(math.radians(cog))
        pts.append((x, y, v, cog))

    for kind, secs in legs:
        end = len(pts) + secs
        if kind in ("park", "handle"):
            while v > 0:
                step(0)
            n0 = len(pts)
            while len(pts) < end:
                step(0)
            if kind == "handle":       # the phone is picked up now and then while the vehicle stands
                motion += [rng.randrange(n0, end) for _ in range(max(1, secs // 900))]
            continue
        motion.append(len(pts) + rng.randint(5, 20))      # the sensor takes some seconds to fire
        while len(pts) < end:
            if kind == "jam":
                motion.append(len(pts) + rng.randint(5, 20))
                for _ in range(rng.randint(5, 25)):
                    step(rng.uniform(1, 5))
                for _ in range(rng.randint(5, 90)):
                    step(0)
            elif kind == "city":
                cruise = rng.uniform(8, 16)
                for _ in range(rng.randint(20, 70)):
                    step(cruise + rng.uniform(-1, 1))
                if rng.random() < 0.4:
                    for _ in range(rng.randint(10, 60)):
                        step(0)
                    motion.append(len(pts) + rng.randint(5, 20))
                if rng.random() < 0.6:
                    side = rng.choice((-1, 1))
                    for _ in range(6):
                        step(5, 15 * side)
            else:
                cruise, bend = rng.uniform(22, 33), rng.uniform(-0.25, 0.25) * (rng.random() < 0.5)
                for _ in range(rng.randint(60, 300)):
                    step(cruise + rng.uniform(-0.5, 0.5), bend)
        del pts[end:]
        x, y, v, cog = pts[-1]
    return pts, sorted(m for m in motion if m < len(pts))


H = 3600
DAYS = {
    "delivery (8 h, 3 h driving)": [("city", H // 2), ("handle", H // 2)] * 6 + [("park", 2 * H)],
    "engineer (8 h, 1.5 h driving)": [("city", 900), ("road", 1800), ("handle", 3 * H), ("park", 2 * H + 900),
                                      ("road", 1800), ("city", 900), ("park", H + 900)],
    "long haul (8 h, 7 h driving)": [("road", 4 * H), ("handle", H), ("road", 3 * H)],
    "jam (2 h)": [("city", 600), ("jam", 5400), ("city", 1200)],
}
LAT0, LON0 = 24.7, 46.7


def ll(x, y):
    return LAT0 + y / tp.M_DEG, LON0 + x / (tp.M_DEG * math.cos(math.radians(LAT0)))


class Noise:
    """GPS error that drifts slowly, as real errors do (about 4 m), and a small speed error."""

    def __init__(self, seed):
        self.r, self.x, self.y = random.Random(seed), 0.0, 0.0

    def at(self, p):
        self.x = 0.97 * self.x + self.r.gauss(0, 0.7)
        self.y = 0.97 * self.y + self.r.gauss(0, 0.7)
        lat, lon = ll(p[0] + self.x, p[1] + self.y)
        v = max(0.0, p[2] + self.r.gauss(0, 0.15))
        return lat, lon, 5.0, v, (p[3] + self.r.gauss(0, 3)) % 360 if v > 0.5 else None


def radio_seconds(sends, tail):
    """Seconds the radio is awake: overlapping tails count once."""
    total, end = 0.0, -1.0
    for s in sends:
        e = s + ENERGY["send_s"] + tail
        total += max(0.0, e - max(s, end))
        end = max(end, e)
    return total


def run_today(pts, mode, seed=1):
    """One of today's modes: a fix every so many seconds, each one sent at once."""
    every, min_d = MODES[mode]
    noise, sends, items, last = Noise(seed), [], [], None
    for s, p in enumerate(pts):
        f = noise.at(p)
        if s % every:
            continue
        if last and min_d and tp.dist_m(last[0], last[1], f[0], f[1]) < min_d:
            continue
        last = f
        items.append({"k": "p", "t": s * 1000, "lat": f[0], "lon": f[1], "speed": f[3], "cog": f[4], "st": "m", "at": s})
        sends.append(s)
    gps = len(pts) if every <= 10 else len(range(0, len(pts), every)) * ENERGY["fix_on_s"]
    return {"gps_s": gps, "sends": sends, "items": items, "horizon": 10000}


def run_policy(pts, motion, seed=1, watched=False, **kw):
    """The new rules, driven second by second."""
    noise, sends, items = Noise(seed), [], []
    pol, motion, gps_s, on_since, last_fix, n_fix = tp.TrackPolicy(0, **kw), set(motion), 0, None, None, 0
    pol.watched = watched
    missed = []
    for s, p in enumerate(pts):
        t, out = s * 1000, []
        f = noise.at(p)
        if s in motion and pol.sensor(t):
            out += pol.on_motion(t)
        gps = pol.gps_ms
        if gps is None:
            on_since = last_fix = None
        else:
            if gps > 10000:
                gps_s += ENERGY["fix_on_s"] * 1000 / gps
            else:
                gps_s += 1
            on_since = s if on_since is None else on_since
            if s - on_since >= TTFF_S and (last_fix is None or (s - last_fix) * 1000 >= gps):
                last_fix, n_fix = s, n_fix + 1
                out += pol.on_fix(t, *f)
                if pol.state == tp.MOVING:         # the stated bound, checked at every fix
                    la, lo = tp.predict(pol.last, t)
                    if tp.dist_m(la, lo, f[0], f[1]) > pol.last["pe"] + 0.1 and not pol.low:
                        missed.append(s)
        out += pol.tick(t)
        for batch in out:
            sends.append(s)
            items += [dict(i, at=s) for i in batch]
    for batch in pol.stop(len(pts) * 1000):
        sends.append(len(pts))
        items += [dict(i, at=len(pts)) for i in batch]
    return {"gps_s": gps_s, "sends": sends, "items": items, "horizon": tp.P["HORIZON_MS"], "fixes": n_fix,
            "broken": missed}


def errors(pts, res):
    """Metres between the truth and what the office shows: live (as it arrived) and in the finished record."""
    pos = sorted((i for i in res["items"] if i["k"] == "p"), key=lambda i: i["t"])
    live, record, arrived, cur, j = [], [], sorted(pos, key=lambda i: i["at"]), None, 0
    k = 0
    for s in range(0, len(pts), 5):
        t, true = s * 1000, ll(pts[s][0], pts[s][1])
        while j < len(arrived) and arrived[j]["at"] <= s:
            if cur is None or arrived[j]["t"] >= cur["t"]:
                cur = arrived[j]
            j += 1
        if cur:
            live.append(tp.dist_m(*tp.predict(cur, min(t, cur["t"] + res["horizon"])), *true))
        while k + 1 < len(pos) and pos[k + 1]["t"] <= t:
            k += 1
        if pos and pos[k]["t"] <= t:
            a, b = pos[k], pos[min(k + 1, len(pos) - 1)]
            w = (t - a["t"]) / (b["t"] - a["t"]) if b["t"] > a["t"] else 0
            record.append(tp.dist_m(a["lat"] + w * (b["lat"] - a["lat"]), a["lon"] + w * (b["lon"] - a["lon"]), *true))
    return live, record


def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))] if v else float("nan")


def row(name, pts, res):
    live, rec = errors(pts, res)
    wake = radio_seconds(res["sends"], ENERGY["tail_s"])
    gps_j, radio_j = res["gps_s"] * ENERGY["gps_mw"] / 1000, wake * ENERGY["radio_mw"] / 1000
    return {"mode": name, "gps_min": res["gps_s"] / 60, "items": len(res["items"]), "sends": len(res["sends"]),
            "radio_min": wake / 60, "gps_j": gps_j, "radio_j": radio_j, "live50": pct(live, .5), "live95": pct(live, .95),
            "rec50": pct(rec, .5), "rec95": pct(rec, .95), "recmax": max(rec or [0])}


def show(title, rows):
    print("\n" + title)
    print("  %-22s %8s %6s %6s %9s %8s %8s %7s %7s %7s %7s %8s" % (
        "mode", "GPS min", "items", "sends", "radio min", "GPS J", "radio J", "live50", "live95", "rec50", "rec95", "recmax"))
    for r in rows:
        print("  %-22s %8.0f %6d %6d %9.0f %8.0f %8.0f %7.0f %7.0f %7.0f %7.0f %8.0f" % tuple(r[k] for k in (
            "mode", "gps_min", "items", "sends", "radio_min", "gps_j", "radio_j", "live50", "live95", "rec50", "rec95",
            "recmax")))


def recorded(path):
    """A recorded track as one point a second (straight lines between its fixes)."""
    with open(path, encoding="utf-8") as f:
        recs = [r for r in map(json.loads, filter(str.strip, f)) if r.get("k") == "p"]
    recs.sort(key=lambda r: r["t"])
    pts = []
    for a, b in zip(recs, recs[1:]):
        xy = [((r["lon"] - recs[0]["lon"]) * tp.M_DEG * math.cos(math.radians(recs[0]["lat"])),
               (r["lat"] - recs[0]["lat"]) * tp.M_DEG) for r in (a, b)]
        n = max(1, round((b["t"] - a["t"]) / 1000))
        dx, dy = xy[1][0] - xy[0][0], xy[1][1] - xy[0][1]
        v, cog = math.hypot(dx, dy) / n, math.degrees(math.atan2(dx, dy)) % 360
        pts += [(xy[0][0] + dx * i / n, xy[0][1] + dy * i / n, v, cog) for i in range(n)]
    motion = [s for s in range(1, len(pts)) if pts[s][2] > 1 >= pts[s - 1][2]]
    return pts, motion


def compare(pts, motion):
    rows = [row("today: " + m, pts, run_today(pts, m)) for m in MODES]
    rows.append(row("new", pts, run_policy(pts, motion)))
    rows.append(row("new, office watching", pts, run_policy(pts, motion, watched=True)))
    rows.append(row("new, sensor misses 2/3", pts, run_policy(pts, motion[::3])))
    rows.append(row("new, no sensor", pts, run_policy(pts, motion, has_sensor=False)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tracks", nargs="*")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    print("Energy table (old published figures, for comparing modes only):", json.dumps(ENERGY))
    if a.tracks:
        for p in a.tracks:
            show(os.path.basename(p), compare(*recorded(p)))
    else:
        for name, legs in DAYS.items():
            show(name, compare(*drive(random.Random(a.seed), legs)))


if __name__ == "__main__":
    main()
