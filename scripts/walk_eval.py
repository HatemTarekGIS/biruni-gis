"""Reads a walk recording and says what the walk traverse would have made of it.

    python scripts/walk_eval.py recording.txt [--truth truth.json] [--json] [--battery BatteryLog.csv]
                                [--fix-on-s 5] [--max-seconds 14400]

The recording is the file the phone's recorder writes (rows G, S, C, R, B, M: see scripts/walk_sim.py). The truth is the
recording's own GPS fixes, one a second (their own noise is inside every error printed here); with --truth a JSON file
from walk_sim.py gives the exact truth instead. The walk is replayed four ways: with only the fixes kept every 30, 60 and
120 seconds, and with the walk policy deciding when to take a fix (it is handed the recording's fix of the second it
asks in). For each, against the 1 Hz truth:
  forward   the points a person would have seen before the closing fix (from the last fix with the learned z), per step
  adjusted  the points after the closing fix has fitted the segment
  median / p68 / p95 / max of those errors, the track length error, the area error when the walk closes a loop, the share of
  time the GPS would be on, the table "error against steps since the last fix", and the radius constants it suggests
  (R_OPEN, R_CLOSED), which are what the policy's radius rule is meant to be set from.
With --battery the BatteryLog's mAh per hour per mode (from the charge counter) and percent per hour are added.
The output is text, or JSON with --json. Every figure printed is a measurement of the file it was given, of nothing else.
A malformed or huge file is read tolerantly: unreadable lines are counted and skipped, and the size, the row count and the
duration are capped.
"""
import argparse
import bisect
import importlib.util
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GPS = os.path.join(HERE, "..", "app", "plugins", "biruni", "gps")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.abspath(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wf = _load("walkfit", os.path.join(GPS, "walkfit.py"))
wp = _load("walkpolicy", os.path.join(GPS, "walkpolicy.py"))
bf = _load("batforecast", os.path.join(GPS, "batforecast.py"))

MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 2_000_000
BINS = [(0, 10), (10, 20), (20, 40), (40, 80), (80, 160), (160, 320), (320, 100000)]
P = wp.P


# ---- reading
def parse_inventory(text):
    """The second line of a recording: "kind|name|vendor|wake|fifoReserved|fifoMax|mA;kind|name|..." ("kind|none" for a
    sensor the phone does not have) as a list of dicts."""
    out = []
    for part in text.split(";")[:20]:
        f = [x.strip()[:60] for x in part.split("|")]
        if not f or not f[0]:
            continue
        keys = ("kind", "name", "vendor", "wake", "fifo_reserved", "fifo_max", "mA")
        out.append(dict(zip(keys, f[:7])))
    return out


def parse_recording(text, max_seconds=4 * 3600):
    """The rows of a recording: {"G": [(t_ms, wall, lat, lon, acc, speed)], "S": [t_ms], "C": [(t_ms, count)],
    "R": [(t_ms, (x, y, z, w))], "B": [(t_ms, uah, level)], "M": [t_ms], "bad": unreadable lines, "capped": bool,
    "comments": [..]}. Time is milliseconds from the first row."""
    rec = {"G": [], "S": [], "C": [], "R": [], "B": [], "M": [], "bad": 0, "capped": False, "comments": [], "sensors": []}
    if not isinstance(text, str):
        rec["bad"] += 1
        return rec
    if len(text) > MAX_BYTES:
        text, rec["capped"] = text[:MAX_BYTES], True
    raw, n = [], 0
    lines = text.split("\n")
    if lines and lines[-1] != "":
        lines.pop()                      # the last line has no end: the file was cut there
        rec["bad"] += 1
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line[0] == "#":
            if len(rec["comments"]) < 40:
                rec["comments"].append(line[:400])
            if line.startswith("#sensors ") and not rec["sensors"]:
                rec["sensors"] = parse_inventory(line[9:])
            continue
        n += 1
        if n > MAX_ROWS:
            rec["capped"] = True
            break
        c = line.split(",")
        if c[0] not in ("G", "S", "C", "R", "B", "M") or len(c) < 2:
            rec["bad"] += 1
            continue
        vals = []
        for v in c[1:]:
            if v.strip() == "":
                vals.append(None)           # a value the phone did not give
                continue
            try:
                x = float(v)
            except ValueError:
                x = None
                vals = None
                break
            if not math.isfinite(x):
                vals = None
                break
            vals.append(x)
        if vals is None or vals[0] is None:
            rec["bad"] += 1
            continue
        raw.append((c[0], vals))
    ns0 = None
    for kind, v in raw:
        if kind in ("G", "S", "R") and (ns0 is None or v[0] < ns0):
            ns0 = v[0]
    if ns0 is None:
        return rec
    last_ms = max_seconds * 1000
    num = lambda v, i: v[i] if len(v) > i and v[i] is not None else None
    for kind, v in raw:
        t = (v[0] - ns0) / 1e6
        if t < 0 or t > last_ms:
            rec["capped"] = rec["capped"] or t > last_ms
            continue
        lat, lon = num(v, 2), num(v, 3)
        if kind == "G":
            if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                rec["bad"] += 1
                continue
            acc = num(v, 4)
            sp = num(v, 5)
            # a fix with no accuracy is taken as exactly acceptable, not good (ACC_OK_M)
            rec["G"].append((t, num(v, 1), lat, lon, P["ACC_OK_M"] if acc is None or acc < 0 else acc,
                             sp if sp is not None and sp >= 0 else None))
        elif kind == "S":
            rec["S"].append(t)
        elif kind == "C" and num(v, 1) is not None and v[1] >= 0:
            rec["C"].append((t, int(v[1])))
        elif kind == "R" and all(num(v, i) is not None for i in (1, 2, 3, 4)):
            rec["R"].append((t, tuple(v[1:5])))
        elif kind == "B" and len(v) >= 3:
            rec["B"].append((t, num(v, 1), num(v, 2)))
        elif kind == "M":
            rec["M"].append(t)
        else:
            rec["bad"] += 1
    for k in ("G", "S", "C", "R", "B", "M"):
        rec[k].sort(key=lambda r: r[0] if isinstance(r, tuple) else r)
    return rec


def prepare(rec, truth_json=None):
    """What a replay needs: the steps with their heading bytes, the carry changes, the plane origin and the truth."""
    prep = {"rec": rec, "err": None}
    g = rec["G"]
    if len(g) < 2:
        prep["err"] = "fewer than two GPS fixes"
        return prep
    lat0, lon0 = g[0][2], g[0][3]
    prep["origin"] = (lat0, lon0)
    prep["dur_ms"] = int(max(g[-1][0], rec["S"][-1] if rec["S"] else 0))
    # carry changes and the heading reference of each stretch
    epochs, carries, watch = [], [], wp.CarryWatch()
    for t, q in rec["R"]:
        if not epochs:
            if wf.yaw_from_quat(q, q) is None:
                continue
            epochs.append((t, q))
            watch.feed(t, q)
        elif watch.feed(t, q):
            epochs.append((t, q))
            carries.append(t)
    prep["carries"] = carries
    rt = [t for t, _ in rec["R"]]
    et = [e[0] for e in epochs]
    steps, no_head = [], 0
    for ts in rec["S"]:
        k = bisect.bisect_right(rt, ts) - 1
        if k < 0 or not epochs:
            no_head += 1
            continue
        if k + 1 < len(rt) and abs(rt[k + 1] - ts) < abs(ts - rt[k]):
            k += 1
        if abs(rt[k] - ts) > 600:
            no_head += 1
            continue
        e = epochs[max(0, bisect.bisect_right(et, ts) - 1)]
        yaw = wf.yaw_from_quat(rec["R"][k][1], e[1])
        b = None if yaw is None else wf.heading_to_byte(yaw)
        if b is None:
            no_head += 1
        else:
            steps.append((int(ts), b))
    prep["steps"], prep["no_heading"] = steps, no_head
    prep["epoch_n"] = len(epochs)
    # the truth: (t_ms, x, y) in the plane about the first fix
    pts = []
    if truth_json:
        try:
            ts_, xs, ys = truth_json["t"], truth_json["x"], truth_json["y"]
            for t, x, y in zip(ts_, xs, ys):
                la, lo = wf.from_plane(truth_json["lat0"], truth_json["lon0"], x, y)
                px, py = wf.to_plane(lat0, lon0, la, lo)
                pts.append((t * 1000.0, px, py))
        except (KeyError, TypeError, ValueError):
            prep["err"] = "the truth file is not usable"
            return prep
    else:
        for r in g:
            px, py = wf.to_plane(lat0, lon0, r[2], r[3])
            pts.append((r[0], px, py))
    prep["truth"] = pts
    prep["truth_t"] = [p[0] for p in pts]
    return prep


def truth_at(prep, t):
    tt, pts = prep["truth_t"], prep["truth"]
    k = bisect.bisect_right(tt, t)
    if k == 0 or k >= len(tt):
        return (pts[0][1], pts[0][2]) if k == 0 and abs(tt[0] - t) < 1500 else (
            (pts[-1][1], pts[-1][2]) if k >= len(tt) and abs(tt[-1] - t) < 1500 else None)
    a, b = pts[k - 1], pts[k]
    if b[0] - a[0] > 6000:
        return None
    f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0.0
    return a[1] + f * (b[1] - a[1]), a[2] + f * (b[2] - a[2])


# ---- statistics
def pct(v, p):
    if not v:
        return None
    s = sorted(v)
    k = (len(s) - 1) * p
    lo = int(math.floor(k))
    hi = min(len(s) - 1, lo + 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def stats(v):
    if not v:
        return None
    return {"n": len(v), "median": round(pct(v, 0.5), 2), "p68": round(pct(v, 0.68), 2), "p95": round(pct(v, 0.95), 2),
            "max": round(max(v), 2)}


def seg_samples(prep, seg):
    """Per step of one segment: the error of the adjusted point and of the forward (open) point, against the truth."""
    chk = wf.check_segment(seg)
    fit = wf.fit_segment(seg)
    times = wf.step_times(seg)
    if chk is None or fit is None or times is None or not fit["pts"]:
        return [], 0.0, None
    o = prep["origin"]
    a = seg["a"]
    pts = [wf.to_plane(o[0], o[1], p[0], p[1]) for p in fit["pts"]]
    z = wf.z_from_wire(seg.get("z"))
    fwd = None
    if z is not None:
        fo = wf.fit_local(chk[0], None, z)
        base = wf.to_plane(o[0], o[1], a[0], a[1])
        fwd = [(base[0] + v.real, base[1] + v.imag) for v in fo["pts"]]
    closed = seg.get("b") is not None
    out, n = [], len(times)
    for k in range(1, n + 1):
        tr = truth_at(prep, times[k - 1])
        if tr is None:
            continue
        s = {"since": k, "to": n - k if closed else None, "adj": math.hypot(pts[k][0] - tr[0], pts[k][1] - tr[1]),
             "fwd": None if fwd is None else math.hypot(fwd[k][0] - tr[0], fwd[k][1] - tr[1])}
        out.append(s)
    length = sum(math.hypot(pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]) for k in range(1, len(pts)))
    return out, length, pts


def polyline_len(p):
    return sum(math.hypot(p[k][0] - p[k - 1][0], p[k][1] - p[k - 1][1]) for k in range(1, len(p)))


def area(p):
    if len(p) < 3:
        return 0.0
    return abs(sum(p[k][0] * p[(k + 1) % len(p)][1] - p[(k + 1) % len(p)][0] * p[k][1] for k in range(len(p)))) / 2.0


def summarize(prep, segs, fixes, gps_on_s, label):
    """Statistics of a replay from its joined segments (each a dict with a "b" when a fix closed it)."""
    samples, adj_len, path, spans = [], 0.0, [], []
    f_count = {0: 0, 1: 0, 2: 0}
    for seg in segs:
        s, ln, pts = seg_samples(prep, seg)
        samples += s
        if pts is None:
            continue
        f_count[wf.fit_segment(seg)["f"]] += 1
        if seg.get("b") is not None:
            adj_len += ln
            path += pts
            spans.append((seg["t"] - seg["d"], seg["t"]))
    fwd = [s["fwd"] for s in samples if s["fwd"] is not None]
    adj = [s["adj"] for s in samples if s["to"] is not None]
    closed_n = len(adj)
    out = {"label": label, "fixes": fixes, "segments": {"unfitted": f_count[0], "fitted": f_count[1], "learned": f_count[2]},
           "steps_closed": closed_n, "forward": stats(fwd), "adjusted": stats(adj), "gps_on_pct": None, "length": None,
           "loop": None, "table": [], "suggest": None}
    dur = prep["dur_ms"] / 1000.0
    out["gps_on_pct"] = round(100.0 * gps_on_s / dur, 1) if dur > 0 else None
    if spans:      # the truth length over the seconds the closed segments cover
        tl = 0.0
        for t0, t1 in spans:
            q = [truth_at(prep, t0 + 1000.0 * k) for k in range(int((t1 - t0) // 1000) + 1)]
            q = [v for v in q if v is not None]
            tl += polyline_len(q)
        if tl > 0:
            out["length"] = {"adjusted_m": round(adj_len, 1), "truth_m": round(tl, 1),
                             "error_pct": round(100.0 * (adj_len - tl) / tl, 1)}
        allq = []
        for t0, t1 in spans:
            allq += [truth_at(prep, t0 + 1000.0 * k) for k in range(int((t1 - t0) // 1000) + 1)]
        allq = [v for v in allq if v is not None]
        if len(allq) > 10 and tl > 0 and math.hypot(allq[0][0] - allq[-1][0], allq[0][1] - allq[-1][1]) <= 0.1 * tl:
            at, aa = area(allq), area(path)
            if at > 0:
                out["loop"] = {"truth_m2": round(at, 1), "adjusted_m2": round(aa, 1), "error_pct": round(100.0 * (aa - at) / at, 1)}
    for lo, hi in BINS:
        fo = [s["fwd"] for s in samples if s["fwd"] is not None and lo < s["since"] <= hi]
        ad = [s["adj"] for s in samples if s["to"] is not None and lo < min(s["since"], s["to"]) <= hi]
        if fo or ad:
            out["table"].append({"steps": "%d-%d" % (lo + 1, hi) if hi < 100000 else "%d+" % (lo + 1),
                                 "forward": stats(fo), "adjusted": stats(ad)})
    rf = [s["fwd"] / s["since"] for s in samples if s["fwd"] is not None and s["since"] >= 10]
    ra = [s["adj"] / min(s["since"], s["to"]) for s in samples if s["to"] is not None and min(s["since"], s["to"]) >= 10]
    if rf or ra:
        out["suggest"] = {"R_OPEN": None if not rf else round(pct(rf, 0.68), 3),
                          "R_CLOSED": None if not ra else round(pct(ra, 0.68), 3),
                          "note": "the 68th percentile of error per step on this walk only; the app uses %.2f and %.2f now" % (
                              P["R_OPEN"], P["R_CLOSED"])}
    return out


# ---- replays
def _segment_wire(a, b, steps, t0, t1, z):
    hb, sb, prev = [h for _, h in steps], [], t0
    for ts, _ in steps:
        sb.append(wf.dt_to_byte(ts - prev))
        prev = max(prev, ts)
    return {"a": [round(a[2], 7), round(a[3], 7), round(a[4], 1)], "b": None if b is None else [round(b[2], 7), round(b[3], 7), round(b[4], 1)],
            "n": len(hb), "h": wf.b64u_encode(bytes(hb)), "s": wf.b64u_encode(bytes(sb)), "z": z, "t": int(t1), "d": max(1, int(t1 - t0))}


def run_fixed(prep, interval_s, fix_on_s=5.0):
    """Only the fixes nearest to every interval_s seconds are kept; the segments between them are fitted as the policy
    would: the learner learns from every well closed fit, and a carry change breaks the segment."""
    g = [r for r in prep["rec"]["G"] if r[4] <= P["ACC_OK_M"]]
    keep, nxt = [], 0.0
    for r in g:
        if r[0] >= nxt:
            keep.append(r)
            nxt = r[0] + interval_s * 1000.0
    st, learner, segs = prep["steps"], wf.Learner(), []
    stt = [s[0] for s in st]
    carries = prep["carries"]
    for a, b in zip(keep, keep[1:]):
        lo, hi = bisect.bisect_right(stt, a[0]), bisect.bisect_right(stt, b[0])
        steps = st[lo:hi]
        cut = next((c for c in carries if a[0] < c <= b[0]), None)
        end, close = b[0], b
        if cut is not None:
            steps, end, close = [s for s in steps if s[0] <= cut], cut, None
        if not steps:
            if cut is not None:
                learner.reset_angle()
            continue
        seg = _segment_wire(a, close, steps, a[0], end, learner.wire())
        segs.append(seg)
        fit = wf.fit_segment(seg)
        if fit and fit["f"] == 1 and a[4] <= P["ACC_OK_M"] and b[4] <= P["ACC_OK_M"]:
            ang = math.radians(fit["z"][1])
            learner.update(complex(fit["z"][0] * math.cos(ang), fit["z"][0] * math.sin(ang)))
        if cut is not None:
            learner.reset_angle()
    return summarize(prep, segs, len(keep), len(keep) * fix_on_s, "fixes every %d s" % interval_s)


def run_policy(prep):
    """The recording through WalkPolicy: it asks for fixes, and is handed the recording's fix of that second."""
    rec = prep["rec"]
    g = rec["G"]
    gt = [r[0] for r in g]
    st, stt = prep["steps"], [s[0] for s in prep["steps"]]
    ct = [c[0] for c in rec["C"]]
    mt = sorted(rec["M"])
    carries = prep["carries"]
    pol = wp.WalkPolicy(0)
    items, gps_on_s, fixes, last_fix = [], 0, 0, None
    si = ci = mi = 0
    secs = int(prep["dur_ms"] // 1000) + 1
    for sec in range(secs):
        t0, t1 = sec * 1000, (sec + 1) * 1000
        if pol.gps_ms is not None:
            gps_on_s += 1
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
            fixes += 1
            for b in pol.on_fix(int(fix[0]), fix[2], fix[3], fix[4], fix[5]):
                items += b
        si = j
        for b in pol.on_steps(t1, batch, counter) if batch else pol.tick(t1):
            items += b
    for b in pol.stop(secs * 1000):
        items += b
    chunks = {}
    for it in items:
        if it.get("k") == "seg":
            chunks.setdefault(it["i"], []).append(it)
    segs = []
    for i, cs in chunks.items():
        seg = wf.join_chunks(sorted(cs, key=lambda c: c["c"]))
        if seg is not None:
            segs.append(seg)
    segs.sort(key=lambda s: s["t"])
    out = summarize(prep, segs, fixes, gps_on_s, "the policy decides")
    out["rejected"] = pol.rej
    out["items"] = len(items)
    out["policy_errors"] = pol.errors
    return out


def battery_report(text):
    rows = bf.parse_log(text)
    out = {"lines": len(rows), "mah_per_hour": bf.mah_per_hour(text), "percent_per_hour": {}}
    for mode in sorted(set(r["mode"] for r in rows)):
        pp = bf.pairs(rows, mode)
        dt = sum(p["dt"] for p in pp)
        if pp and dt > 0:
            out["percent_per_hour"][mode or "(old log)"] = {"pct_h": round(sum(p["drop"] for p in pp) / (dt / 3600000.0), 2),
                                                           "hours": round(dt / 3600000.0, 2), "pairs": len(pp)}
    return out


def evaluate(text, truth=None, fix_on_s=5.0, max_seconds=4 * 3600, battery=None):
    """The whole report as a dict (what --json prints)."""
    rec = parse_recording(text, max_seconds)
    prep = prepare(rec, truth)
    rep = {"file": {"fixes": len(rec["G"]), "steps": len(rec["S"]), "rotation_rows": len(rec["R"]), "bad_lines": rec["bad"],
                    "capped": rec["capped"], "comments": rec["comments"][:8], "sensors": rec["sensors"]}, "error": prep["err"], "modes": []}
    if prep["err"]:
        return rep
    rep["file"].update(duration_s=round(prep["dur_ms"] / 1000.0), steps_with_heading=len(prep["steps"]),
                       carry_changes=len(prep["carries"]), truth="the file's own GPS fixes" if truth is None else "a truth file")
    if not prep["steps"]:
        rep["error"] = "no step has a heading (rows S and R are needed)"
    else:
        for iv in (30, 60, 120):
            rep["modes"].append(run_fixed(prep, iv, fix_on_s))
        rep["modes"].append(run_policy(prep))
    if battery is not None:
        rep["battery"] = battery_report(battery)
    return rep


def fmt(s):
    return "n/a" if s is None else "median %.1f  p68 %.1f  p95 %.1f  max %.1f  (n=%d)" % (s["median"], s["p68"], s["p95"], s["max"], s["n"])


def text_report(rep):
    out = ["walk_eval: %d fixes, %d steps, %d rotation rows, %d unreadable lines%s" % (
        rep["file"]["fixes"], rep["file"]["steps"], rep["file"]["rotation_rows"], rep["file"]["bad_lines"],
        ", file capped" if rep["file"]["capped"] else "")]
    if rep["error"]:
        out.append("cannot evaluate: " + rep["error"])
    else:
        f = rep["file"]
        out.append("duration %d s, truth: %s, carry changes seen: %d" % (f["duration_s"], f["truth"], f["carry_changes"]))
    for sn in rep["file"].get("sensors", []):
        out.append("sensor: " + " | ".join(str(v) for v in sn.values()))
    for m in rep["modes"]:
        out += ["", "== " + m["label"], "fixes used: %d   GPS on: %s of the time%s" % (
            m["fixes"], "n/a" if m["gps_on_pct"] is None else "%.1f%%" % m["gps_on_pct"],
            " (assumed seconds per fix)" if m["label"].startswith("fixes") else ""),
            "segments: %(unfitted)d unfitted, %(fitted)d fitted, %(learned)d learned+Bowditch" % m["segments"],
            "forward   (m): " + fmt(m["forward"]), "adjusted  (m): " + fmt(m["adjusted"])]
        if m["length"]:
            out.append("track length: %(adjusted_m).1f m against %(truth_m).1f m  (%(error_pct)+.1f%%)" % m["length"])
        if m["loop"]:
            out.append("loop area: %(adjusted_m2).1f m2 against %(truth_m2).1f m2  (%(error_pct)+.1f%%)" % m["loop"])
        if "rejected" in m:
            out.append("fixes rejected as jumps: %d   items queued: %d" % (m["rejected"], m["items"]))
        if m["table"]:
            out.append("error against steps since the last fix (median / p95, m):")
            for r in m["table"]:
                a, b = r["forward"], r["adjusted"]
                out.append("  %-9s forward %-16s adjusted %s" % (
                    r["steps"], "n/a" if a is None else "%.1f / %.1f" % (a["median"], a["p95"]),
                    "n/a" if b is None else "%.1f / %.1f" % (b["median"], b["p95"])))
        if m["suggest"]:
            out.append("suggested R_OPEN %s, R_CLOSED %s  (%s)" % (m["suggest"]["R_OPEN"], m["suggest"]["R_CLOSED"], m["suggest"]["note"]))
    if "battery" in rep:
        b = rep["battery"]
        out += ["", "== battery log: %d readable lines" % b["lines"]]
        for k, v in b["mah_per_hour"].items():
            out.append("  mode %-10s %.1f mAh per hour over %.2f h (%d pairs)" % (k, v["mah_h"], v["hours"], v["pairs"]))
        for k, v in b["percent_per_hour"].items():
            out.append("  mode %-10s %.2f %% per hour over %.2f h (%d pairs)" % (k, v["pct_h"], v["hours"], v["pairs"]))
        if not b["mah_per_hour"] and not b["percent_per_hour"]:
            out.append("  no usable pairs of lines (4 to 30 minutes apart, same boot and mode, not charging)")
    return "\n".join(out)


def read_text(path, cap=MAX_BYTES + 1):
    with open(path, "rb") as f:
        return f.read(cap).decode("utf-8", errors="replace")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Evaluate a walk recording with the walk traverse rules.")
    ap.add_argument("recording")
    ap.add_argument("--truth", help="exact truth JSON from walk_sim.py (default: the recording's own GPS fixes)")
    ap.add_argument("--battery", help="a BatteryLog CSV: mAh per hour per mode")
    ap.add_argument("--fix-on-s", type=float, default=5.0, help="assumed GPS-on seconds per fix for the fixed intervals")
    ap.add_argument("--max-seconds", type=int, default=4 * 3600)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        text = read_text(a.recording)
        truth = json.loads(read_text(a.truth)) if a.truth else None
        bat = read_text(a.battery) if a.battery else None
    except (OSError, ValueError) as e:
        print("cannot read: %s" % e, file=sys.stderr)
        return 2
    rep = evaluate(text, truth, a.fix_on_s, a.max_seconds, bat)
    print(json.dumps(rep, indent=1) if a.json else text_report(rep))
    return 0 if not rep["error"] else 1


if __name__ == "__main__":
    sys.exit(main())
