"""gps/walkfit.py: the step codec, the heading from the rotation vector, the fit onto two fixes, the learner, the radius, and
the vectors shared with the Android app (tests/vectors/walkfit.json).

Run:  engine\\bin\\python-qgis.bat tests\\test_walkfit.py          (--write renews the vectors)

A port must match the vectors to: 1e-3 m for points and lengths in metres, 1e-4 rad (1e-2 degrees) for angles, 1.5e-7 degrees
for latitude and longitude; bytes, strings, flags and counts exactly.
"""
import json
import math
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VEC = os.path.join(ROOT, "tests", "vectors", "walkfit.json")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
import biruni  # noqa: E402
print("biruni from", os.path.dirname(biruni.__file__))
from biruni.gps import walkfit as wf  # noqa: E402

P = wf.P
bad = 0
LAT0, LON0 = 24.7, 46.7


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def rd(v, d=4):
    if isinstance(v, complex):
        return [rd(v.real, d), rd(v.imag, d)]
    if isinstance(v, float):
        r = round(v, d)
        return 0.0 if r == 0 else r
    if isinstance(v, dict):
        return {k: rd(x, d) for k, x in v.items()}
    return [rd(x, d) for x in v] if isinstance(v, (list, tuple)) else v


def cpx(r, deg):
    return complex(r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg)))


def walk(heads, z):
    """The exact points of a walker whose unit-step path is turned and scaled by z, and their heading bytes."""
    p = wf.unit_path([wf.byte_to_heading(h) for h in heads])
    return [z * v for v in p]


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def qz(deg):
    a = math.radians(deg) / 2
    return (0.0, 0.0, math.sin(a), math.cos(a))


QX90 = (math.sin(math.pi / 4), 0.0, 0.0, math.cos(math.pi / 4))
S = [0] * 4


def seg_of(heads, a, b, z=None, t=100000):
    n = len(heads)
    return {"a": a, "b": b, "n": n, "h": wf.b64u_encode(bytes(heads)), "s": wf.b64u_encode(bytes([25] * n)), "z": z, "t": t,
            "d": 25 * 20 * n}


def lat_lon(c):
    return list(wf.from_plane(LAT0, LON0, c.real, c.imag))


# ---- the vector cases
def vectors():
    rng = random.Random(9)
    codec = {"b64": [], "reject": [], "heading": [], "dt": [], "steps": []}
    for data in [b"", b"\x00", b"\xff", b"\x01\x02", b"\x01\x02\x03", bytes(range(0, 256, 7)), b"\xfb\xff\xbe"]:
        codec["b64"].append({"bytes": list(data), "text": wf.b64u_encode(data)})
    for text in ["A", "AB=", "AB==", "A B", "AAA+", "AAA/", "ab\u00e9d", "AAAA\n", "AAAAA", "Zg", "Zh", "Zm9", "_-_-"]:
        d = wf.b64u_decode(text)
        codec["reject"].append({"text": text, "bytes": None if d is None else list(d)})
    for rad in [0.0, 0.01, math.pi / 2, math.pi, -math.pi / 2, 2 * math.pi, 7.0, -0.005, 1e9, float("nan")]:
        codec["heading"].append({"rad": None if rad != rad else rd(rad, 9), "byte": wf.heading_to_byte(rad)})
    for ms in [0, 9, 10, 11, 20, 30, 5099, 5100, 5110, 99999, -5, 1234.5]:
        codec["dt"].append({"ms": ms, "byte": wf.dt_to_byte(ms)})
    for h, s, n in [([1, 2, 3], [4, 5, 6], 3), ([0] * 600, [255] * 600, 600), ([1, 2, 3], [4, 5, 6], 2), ([1, 2], [3, 4, 5], 3),
                    ([1], [2], 0), ([1], [2], 601), ([1], [2], 1)]:
        enc = wf.encode_steps(h, s) if 1 <= len(h) <= 600 and len(h) == len(s) else None
        dec = None if enc is None else wf.decode_steps(enc[0], enc[1], n)
        codec["steps"].append({"h": h if len(h) < 10 else None, "n": n, "h_text": None if enc is None else enc[0][:12],
                               "decoded_ok": dec is not None})
    codec["steps"].append({"h_text": "AAAA", "s_text": "AAAA", "n": 3, "decoded_ok": wf.decode_steps("AAAA", "AAAA", 3) is not None})
    codec["steps"].append({"h_text": "AAAA", "s_text": "AAA", "n": 3, "decoded_ok": wf.decode_steps("AAAA", "AAA", 3) is not None})
    yaw = []
    ident = (0.0, 0.0, 0.0, 1.0)
    for name, q, q0 in [("identity", ident, ident), ("30 degrees", qz(30), ident), ("minus 90", qz(-90), ident),
                        ("pocket, 30 degrees", qmul(qz(30), QX90), QX90), ("pocket, 200 degrees", qmul(qz(200), QX90), QX90),
                        ("pocket, no turn", QX90, QX90), ("negated quaternion", tuple(-v for v in qz(30)), ident),
                        ("unnormalised", tuple(3 * v for v in qz(45)), ident),
                        ("half turn of swing", (1.0, 0.0, 0.0, 0.0), ident), ("zero", (0.0, 0.0, 0.0, 0.0), ident),
                        ("nan", (float("nan"), 0.0, 0.0, 1.0), ident), ("short", (0.0, 0.0, 1.0), ident)]:
        y = wf.yaw_from_quat(q, q0)
        yaw.append({"name": name, "q": [None if v != v else rd(v, 9) for v in q], "q0": list(rd(q0, 9)), "yaw": None if y is None else rd(y, 6)})
    fit = []
    straight = [10] * 30
    turn = [10] * 15 + [40] * 15
    loop = [int(256 * k / 40) for k in range(40)]
    for name, heads, z, b_over, learned in [
            ("straight", straight, cpx(0.7, 20), None, None), ("turn", turn, cpx(0.62, 200), None, None),
            ("drift", [10 + k // 3 for k in range(30)], cpx(0.7, 20), complex(14.0, 11.0), None),
            ("too few steps", [10] * 7, cpx(0.7, 20), None, None),
            ("too few steps, learned", [10] * 7, cpx(0.7, 20), None, cpx(0.65, 20)),
            ("loop", loop, cpx(0.7, 20), complex(0.5, 0.5), None), ("loop, learned", loop, cpx(0.7, 20), complex(0.5, 0.5), cpx(0.7, 20)),
            ("step too long", straight, cpx(1.5, 20), None, None), ("step too short", straight, cpx(0.2, 20), None, cpx(0.7, 40)),
            ("open, learned", straight, None, "open", cpx(0.7, 20)), ("open, not learned", straight, None, "open", None),
            ("empty", [], None, complex(3, 4), None)]:
        if b_over == "open":
            b = None
        elif b_over is not None:
            b = b_over
        else:
            b = walk(heads, z)[-1]
        r = wf.fit_local([wf.byte_to_heading(h) for h in heads], b, learned)
        fit.append({"name": name, "h": heads, "b": None if b is None else rd(b), "learned": None if learned is None else rd(learned),
                    "f": r["f"], "state": r["state"], "z": None if r["z"] is None else [rd(abs(r["z"])), rd(math.degrees(math.atan2(r["z"].imag, r["z"].real)) % 360)],
                    "pts": rd(r["pts"])})
    fit_ll = []
    for name, heads, z in [("straight", straight, cpx(0.7, 20)), ("turn", turn, cpx(0.62, 200))]:
        pts = walk(heads, z)
        a, b = [rd(v, 9) for v in lat_lon(pts[0])] + [5.0], [rd(v, 9) for v in lat_lon(pts[-1])] + [6.0]
        seg = seg_of(heads, a, b)
        r = wf.fit_segment(seg)
        fit_ll.append({"name": name, "seg": seg, "f": r["f"], "state": r["state"], "z": rd(r["z"]), "pts": rd(r["pts"], 8)})
    seg = seg_of(straight, [LAT0, LON0, 5.0], None, z=[0.7, 20.0])
    r = wf.fit_segment(seg)
    fit_ll.append({"name": "open", "seg": seg, "f": r["f"], "state": r["state"], "z": rd(r["z"]), "pts": rd(r["pts"], 8)})
    learn = []
    for name, ops in [("five fits", [("u", 0.7, 20)] * 5), ("noisy", [("u", 0.6, 10), ("u", 0.8, 30), ("u", 0.7, 20), ("u", 0.72, 25), ("u", 0.68, 15), ("u", 0.7, 350)]),
                      ("angle reset", [("u", 0.7, 20)] * 5 + [("r",), ("u", 0.75, 100)]), ("wrap", [("u", 0.7, 350), ("u", 0.7, 10)] + [("u", 0.7, 0)] * 4)]:
        le, steps = wf.Learner(), []
        for op in ops:
            if op[0] == "u":
                le.update(cpx(op[1], op[2]))
            else:
                le.reset_angle()
            steps.append({"learned": le.learned, "segs": le.segs, "len": None if le.length is None else rd(le.length),
                          "ang_deg": None if le.ang is None else rd(math.degrees(le.ang)), "wire": le.wire()})
        learn.append({"name": name, "ops": [list(o) for o in ops], "steps": steps})
    radius = []
    for a in [(0, None, True, 0.0), (10, None, True, 0.0), (100, None, True, 5.0), (10, 90, True, 0.0), (100, 100, True, 4.0), (50, 20, True, 0.0),
              (10, None, False, 0.0), (-1, None, True, 0.0), (10, -3, True, 0.0)]:
        r = wf.radius(*a)
        radius.append({"since": a[0], "to": a[1], "learned": a[2], "acc": a[3], "r": None if r is None else rd(r)})
    at = []
    heads = turn
    z = cpx(0.7, 20)
    pts = walk(heads, z)
    a, b = lat_lon(pts[0]) + [5.0], lat_lon(pts[-1]) + [5.0]
    seg = seg_of(heads, [rd(a[0], 9), rd(a[1], 9), 5.0], [rd(b[0], 9), rd(b[1], 9), 5.0], z=[0.7, 20.0], t=100000)
    for n in [0, 1, 15, 30, 99]:
        pt = wf.point_at(seg, n)
        at.append({"n": n, "pt": None if pt is None else rd(pt, 8)})
    for t_ms in [80000, 85499, 85500, 92500, 200000]:
        pt = wf.point_at_time(seg, t_ms)
        at.append({"t": t_ms, "pt": None if pt is None else rd(pt, 8)})
    seg2 = dict(seg, b=None, z=None)
    at.append({"name": "open without z", "n": 5, "pt": wf.point_at(seg2, 5)})
    seg3 = dict(seg, z=None)
    at.append({"name": "closed without z", "n": 5, "pt": rd(wf.point_at(seg3, 5), 8)})
    at.append({"name": "seg", "seg": seg})
    return {"codec": codec, "yaw": yaw, "fit": fit, "fit_latlon": fit_ll, "learn": learn, "radius": radius, "at": at}


now = json.loads(json.dumps({"params": P, "tolerance": {"m": 1e-3, "rad": 1e-4, "deg": 1e-2, "latlon_deg": 1.5e-7},
                             "cases": vectors()}))
if "--write" in sys.argv:
    os.makedirs(os.path.dirname(VEC), exist_ok=True)
    with open(VEC, "w", encoding="utf-8", newline="\n") as f:
        json.dump(now, f, separators=(",", ":"))
    print("vectors written")
with open(VEC, encoding="utf-8") as f:
    check(json.load(f) == now, "the rules still match the vectors the Android app is tested with")
C = now["cases"]

# ---- codec
for case in C["codec"]["b64"]:
    check(wf.b64u_decode(case["text"]) == bytes(case["bytes"]), "base64url round trip of %d bytes" % len(case["bytes"]))
check(all(c["bytes"] is None for c in C["codec"]["reject"] if c["text"] not in ("Zg", "Zm9", "_-_-")), "bad base64url texts are rejected")
check(wf.b64u_decode("Zg") == b"f" and wf.b64u_decode("Zh") is None, "leftover bits that are not zero are rejected (one text, one byte string)")
rng = random.Random(1)
ok = True
for _ in range(300):
    data = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 40)))
    ok &= wf.b64u_decode(wf.b64u_encode(data)) == data
check(ok, "300 random byte strings survive the codec")
import base64  # noqa: E402
check(all(wf.b64u_encode(bytes(range(k))) == base64.urlsafe_b64encode(bytes(range(k))).decode().rstrip("=") for k in range(0, 50)),
      "and it equals the standard library's urlsafe base64 without padding")
check(wf.heading_to_byte(math.pi / 2) == 64 and wf.heading_to_byte(2 * math.pi) == 0 and wf.heading_to_byte(-math.pi / 2) == 192, "heading bytes: 64 = 90 degrees")
check(wf.heading_to_byte(float("nan")) is None and wf.heading_to_byte("x") is None and wf.heading_to_byte(True) is None, "a heading that is not a number has no byte")
check(wf.dt_to_byte(5100) == 255 and wf.dt_to_byte(99999) == 255 and wf.dt_to_byte(10) == 1 and wf.dt_to_byte(-5) == 0, "step interval bytes, 255 saturated, half up")
check(wf.encode_steps([], []) is None and wf.encode_steps([1] * 601, [1] * 601) is None and wf.encode_steps([1, 2], [1]) is None
      and wf.encode_steps([256], [0]) is None and wf.encode_steps([True], [0]) is None, "encode refuses 0 or 601 steps, unequal lists, bad bytes")
h, s = wf.encode_steps(list(range(200)), [7] * 200)
check(wf.decode_steps(h, s, 200) == (list(range(200)), [7] * 200), "decode_steps gives back what encode_steps took")
check(wf.decode_steps(h, s, 199) is None and wf.decode_steps(h, s, 0) is None and wf.decode_steps(h, s, 601) is None
      and wf.decode_steps(h, s[:-4], 200) is None and wf.decode_steps(h + "=", s, 200) is None and wf.decode_steps(None, s, 200) is None
      and wf.decode_steps(h, s, "200") is None and wf.decode_steps(h, s, True) is None, "decode_steps rejects a wrong n, a wrong length, bad text, n outside 1..600")

# ---- yaw
Y = {c["name"]: c["yaw"] for c in C["yaw"]}
check(abs(Y["30 degrees"] - math.radians(30)) < 1e-6 and abs(Y["minus 90"] - math.radians(270)) < 1e-6, "yaw: the twist is the turn about the vertical")
check(abs(Y["pocket, 30 degrees"] - math.radians(30)) < 1e-6 and abs(Y["pocket, 200 degrees"] - math.radians(200)) < 1e-6, "yaw: the pocket case (phone upright) gives the body's turn")
check(Y["pocket, no turn"] == 0.0 and Y["negated quaternion"] == Y["30 degrees"] and abs(Y["unnormalised"] - math.radians(45)) < 1e-6,
      "yaw: no turn is 0, q and -q are the same rotation, the length of q does not matter")
check(Y["half turn of swing"] is None and Y["zero"] is None and Y["nan"] is None and Y["short"] is None, "yaw: input that cannot be read gives None")
# the pocket case with leg swing: tilt about the device's own axes changes the swing, not the twist much
ok = True
for k in range(200):
    body = rng.uniform(0, 360)
    swing = qmul((math.sin(math.radians(rng.uniform(-8, 8)) / 2), 0.0, 0.0, 1.0), (0.0, math.sin(math.radians(rng.uniform(-8, 8)) / 2), 0.0, 1.0))
    q = qmul(qz(body), qmul(swing, QX90))
    y = wf.yaw_from_quat(q, QX90)
    ok &= abs((math.degrees(y) - body + 180) % 360 - 180) < 12.0
check(ok, "yaw in a pocket with 8 degrees of leg swing stays within 12 degrees of the body's turn (200 trials)")

# ---- the fit
F = {c["name"]: c for c in C["fit"]}
for name in ("straight", "turn"):
    c = F[name]
    check(c["f"] == 1 and c["state"] == "closed", "fit: %s is fitted" % name)
heads = [wf.byte_to_heading(v) for v in range(0, 256, 5)]
check(F["straight"]["z"] == [0.7, 20.0] and F["turn"]["z"] == [0.62, 200.0], "fit: the fitted z is the step length and the offset that made the walk")
# exact recovery of a constant scale and a constant offset
rng = random.Random(3)
worst = 0.0
for _ in range(200):
    hs = [rng.randrange(256) for _ in range(rng.randrange(8, 120))]
    z = cpx(rng.uniform(0.35, 1.15), rng.uniform(0, 360))
    pts = walk(hs, z)
    if abs(pts[-1]) / len(hs) * 1.0 < 0.25 * abs(z):
        continue
    r = wf.fit_local([wf.byte_to_heading(v) for v in hs], pts[-1], None)
    worst = max(worst, max(abs(a - b) for a, b in zip(r["pts"], pts)) if r["f"] == 1 else 0.0)
check(worst < 1e-9, "fit: a constant step length and heading offset are recovered exactly (worst %.1e m in 200 random walks)" % worst)
check(F["drift"]["f"] == 1 and F["drift"]["pts"][-1] == [14.0, 11.0] and F["drift"]["pts"][0] == [0.0, 0.0], "fit: a drifting walk is pinned to both fixes")
check(F["too few steps"]["f"] == 0 and F["too few steps"]["state"] == "unfitted" and F["too few steps"]["z"] is None, "degenerate: 7 steps, nothing learned: unfitted (f = 0)")
check(F["too few steps, learned"]["f"] == 2 and F["too few steps, learned"]["pts"][-1] == F["too few steps"]["pts"][-1],
      "degenerate: 7 steps with a learned z: learned + Bowditch (f = 2), still ending on the closing fix")
check(F["loop"]["f"] == 0 and F["loop, learned"]["f"] == 2, "degenerate: a loop (chord / path below 0.25) is not fitted")
check(F["step too long"]["f"] == 0 and F["step too short"]["f"] == 2, "degenerate: |z| outside 0.30..1.20 is not fitted")
check(F["open, learned"]["f"] == 2 and F["open, learned"]["state"] == "open" and len(F["open, learned"]["pts"]) == 31, "open: with a learned z the points run from A (f = 2)")
check(F["open, not learned"]["f"] == 0 and F["open, not learned"]["pts"] == [], "open: without a learned z there are no points")
check(F["empty"]["f"] == 0 and F["empty"]["pts"] == [[0.0, 0.0]], "no steps: only the start")
# Bowditch: the misclosure is spread in proportion to the steps
r = wf.fit_local([0.0] * 5, complex(10.0, 0.0), complex(0.5, 0.0))
check(r["f"] == 2 and all(abs(p - complex(0.5 * i + (10 - 2.5) * i / 5, 0)) < 1e-12 for i, p in enumerate(r["pts"])), "Bowditch spreads the misclosure linearly along the steps")
for c in C["fit_latlon"]:
    seg = c["seg"]
    r = wf.fit_segment(seg)
    check(r is not None and r["f"] == c["f"] and abs(r["pts"][-1][0] - (seg["b"][0] if seg["b"] else r["pts"][-1][0])) < 1e-9, "fit_segment %s: ends on the closing fix" % c["name"])
bad_segs = [None, {}, {"a": [1, 2], "n": 3}, dict(seg_of([1, 2, 3], [91, 0, 1], None)), dict(seg_of([1, 2, 3], [0, 0, 1], [0, 1e999, 1])),
            dict(seg_of([1, 2, 3], [0, 0, 1], None), h="AAA"), dict(seg_of([1, 2, 3], [0, 0, 1], None), n=0), dict(seg_of([1, 2, 3], [0, 0, 1], None), n="3")]
check(all(wf.fit_segment(s_) is None and wf.point_at(s_, 1) is None for s_ in bad_segs), "hostile segments give None, never an exception")
check(wf.fit_segment(seg_of([1, 2, 3], [0, 0, 1], None, z=[9.0, 1.0]))["f"] == 0, "a z outside the step range in a segment is ignored")

# ---- chunks
def chunk(i, c, e, heads_, a=None, b=None, z=None, f=0, why=None, t=1000, d=1000):
    return {"i": i, "c": c, "e": e, "n": len(heads_), "h": wf.b64u_encode(bytes(heads_)), "s": wf.b64u_encode(bytes([10] * len(heads_))),
            "a": a, "b": b, "z": z, "f": f, "why": why, "t": t, "d": d, "lost": 0}


a0, b0 = [LAT0, LON0, 5.0], [LAT0 + 0.0001, LON0, 5.0]
good = [chunk(3, 0, 0, [1] * 600, a=a0, d=300000), chunk(3, 1, 0, [2] * 600, d=300000), chunk(3, 2, 1, [3] * 10, b=b0, d=5000, f=1, t=700000)]
j = wf.join_chunks(good)
check(j is not None and j["n"] == 1210 and j["done"] and j["b"] == b0 and j["a"] == a0 and j["d"] == 605000, "join_chunks: three chunks make one segment of 1210 steps")
check(wf.join_chunks(good[:2]) is None and wf.join_chunks(good[:2], partial=True)["done"] is False and wf.join_chunks(good[:2], partial=True)["b"] is None,
      "join_chunks: unfinished chunks are an open segment only when asked")
for name, cs in [("out of order", [good[0], good[2], good[1]]), ("a gap", [good[0], good[2]]), ("a second a", [good[0], dict(good[1], a=a0), good[2]]),
                 ("b too early", [dict(good[0], b=b0), good[1], good[2]]), ("e too early", [dict(good[0], e=1), good[1], good[2]]),
                 ("another segment", [good[0], dict(good[1], i=4), good[2]]), ("no a", [dict(good[0], a=None), good[1], good[2]]),
                 ("bad steps", [good[0], dict(good[1], h="AA"), good[2]]), ("empty", []), ("not a list", "x"), ("a number", [5])]:
    check(wf.join_chunks(cs) is None, "join_chunks refuses: " + name)
check(wf.join_chunks([dict(good[0], c=True)]) is None, "join_chunks refuses a boolean chunk number")
big = [chunk(0, k, 0, [1] * 600, a=a0 if k == 0 else None) for k in range(64)] + [chunk(0, 64, 1, [1], b=b0)]
check(wf.join_chunks(big) is None, "join_chunks refuses more than 64 chunks")

# ---- the learner
L = {c["name"]: c["steps"] for c in C["learn"]}
st = L["five fits"]
check([s_["learned"] for s_ in st] == [False] * 4 + [True] and st[-1]["wire"] == [0.7, 20.0], "learner: learned after LEARN_MIN_SEGS (5) fitted segments")
le = wf.Learner()
for _ in range(3):
    le.update(cpx(0.7, 20))
le.update(cpx(0.5, 20))
check(abs(le.length - (0.7 + 0.1 * (0.5 - 0.7))) < 1e-12, "learner: the length is a running average with LEARN_ALPHA")
check(L["angle reset"][5]["ang_deg"] is None and L["angle reset"][5]["wire"] is None and L["angle reset"][5]["len"] == 0.7 and L["angle reset"][5]["learned"],
      "learner: a carry change forgets the angle, never the length (and then there is no z to send)")
check(L["angle reset"][6]["ang_deg"] == 100.0 and L["angle reset"][6]["wire"] is not None, "learner: the next fitted segment brings the angle back")
check(abs(L["wrap"][1]["ang_deg"] - 0.0) < 1e-3 or abs(L["wrap"][1]["ang_deg"] - 360.0) < 1e-3, "learner: angles blend across the 0 / 360 line (350 and 10 give 0)")
check(wf.z_to_wire(0.7, math.radians(359.99)) == [0.7, 0.0] and wf.z_from_wire([0.7, 90]) is not None and wf.z_from_wire([5, 1]) is None
      and wf.z_from_wire(None) is None and wf.z_from_wire([0.7]) is None and wf.z_from_wire([0.7, float("nan")]) is None, "z on the wire: rounded, and read back only when usable")

# ---- the radius
R = C["radius"]
check(R[0]["r"] == 0.0 and R[1]["r"] == 3.5 and abs(R[2]["r"] - math.hypot(5, 35)) < 1e-3, "radius, open: R_OPEN metres per step (and the fix's own accuracy)")
check(R[3]["r"] == 1.0 and R[5]["r"] == 2.0 and abs(R[4]["r"] - math.hypot(4, 10)) < 1e-3, "radius, closed: R_CLOSED metres per step from the nearer fix")
check(R[6]["r"] is None and R[7]["r"] is None and R[8]["r"] is None, "radius: None when not calibrated or when the input is nonsense")
check(wf.radius(float("nan"), None, True) is None and wf.radius(5, None, True, -1) is None and wf.radius("5", None, True) is None, "radius: hostile input gives None")

# ---- point_at
A = C["at"]
check(A[0]["pt"]["state"] == "closed" and A[0]["pt"]["r"] == 5.0 and A[0]["pt"]["since"] == 0, "point_at 0: the opening fix, with its own accuracy")
check(abs(A[3]["pt"]["lat"] - A[12]["seg"]["b"][0]) < 1e-7 and abs(A[3]["pt"]["lon"] - A[12]["seg"]["b"][1]) < 1e-7, "point_at: the last step is the closing fix")
check(A[3]["pt"]["since"] == 30 and A[3]["pt"]["to"] == 0 and A[4]["pt"]["n"] == 30, "point_at: n past the end is held at the last step")
check(A[1]["pt"]["to"] == 29 and A[1]["pt"]["r"] is not None, "point_at: steps to the closing fix and a radius")
check([A[k]["pt"]["n"] for k in range(5, 10)] == [0, 0, 1, 15, 30], "point_at_time: the steps taken by then (a step every 500 ms from the segment start)")
check(A[10]["pt"] is None and A[11]["pt"]["r"] is None and A[11]["pt"]["state"] == "closed", "point_at: no z, no radius; open without z, no point")
check(wf.point_at_time(None, 5) is None and wf.point_at_time(A[12]["seg"], "x") is None, "point_at_time: hostile input gives None")

print("\n%d failed" % bad)
if bad:
    sys.stdout.flush()
    os._exit(1)
print("ALL PASS")
sys.stdout.flush()
os._exit(0)
