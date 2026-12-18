"""gps/walkfit.py: the step codec, the heading from the rotation vector, the fit onto two fixes, the weighted similarity fit
of a window of anchors with its 95% ellipse, the live estimate, turning, the warning bound, and the vectors shared with the
Android app (tests/vectors/walkfit.json). The six reference cases for the similarity fit are in tests/vectors/ref_stepfit.json.

Run:  engine\\bin\\python-qgis.bat tests\\test_walkfit.py          (--write renews the vectors)

A port must match the vectors to: 1e-3 m for points and lengths in metres, 1e-4 rad (1e-2 degrees) for angles, 1.5e-7 degrees
for latitude and longitude, 1e-6 relative for the unit-less fit sums (W, S, s0 and the weights); bytes, strings, flags and
counts exactly.
"""
import json
import math
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VEC = os.path.join(ROOT, "tests", "vectors", "walkfit.json")
REF = os.path.join(ROOT, "tests", "vectors", "ref_stepfit.json")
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


def sg(v, digits=9):
    """A number to significant digits (the unit-less fit sums have no natural number of decimals)."""
    if isinstance(v, complex):
        return [sg(v.real, digits), sg(v.imag, digits)]
    if isinstance(v, float):
        return float("%.*g" % (digits, v))
    if isinstance(v, (list, tuple)):
        return [sg(x, digits) for x in v]
    return v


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


def seg_of(heads, a, b, z=None, t=100000):
    n = len(heads)
    return {"a": a, "b": b, "n": n, "h": wf.b64u_encode(bytes(heads)), "s": wf.b64u_encode(bytes([25] * n)), "z": z, "t": t,
            "d": 25 * 20 * n}


def lat_lon(c):
    return list(wf.from_plane(LAT0, LON0, c.real, c.imag))


def rads(h_bytes):
    return [wf.byte_to_heading(h) for h in h_bytes]


# ---- anchors of a made-up run: a walker whose path is turned and scaled by z, seen through fixes with noise
def make_run(seed, n_steps, nodes, z, noise, sigma, turn_every=40):
    rng = random.Random(seed)
    heads, h = [], rng.randrange(256)
    for k in range(n_steps):
        if k and k % turn_every == 0:
            h = (h + rng.choice((-1, 1)) * rng.randrange(20, 70)) % 256
        heads.append(h)
    path = wf.nominal_path(rads(heads))
    anchors = []
    for nd in nodes:
        q = z * path[nd] + complex(rng.gauss(0, noise), rng.gauss(0, noise))
        anchors.append([nd, q.real, q.imag, sigma])
    return heads, anchors


def fit_of(heads, anchors, upto=None, w=None):
    path = wf.nominal_path(rads(heads))
    a = anchors if upto is None else anchors[:upto]
    return wf.window_fit([(path[x[0]], complex(x[1], x[2]), x[3], x[0]) for x in a]), path


def fit_json(f):
    if f is None:
        return None
    return {"z": sg(f["z"]), "t": sg(f["t"]), "n": f["n"], "dof": f["dof"], "s0": None if f["s0"] is None else sg(f["s0"]),
            "W": sg(f["W"]), "S": sg(f["S"]), "pbar": sg(f["pbar"]), "w": sg(f["w"])}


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
    for name, heads, z, b_over in [
            ("straight", straight, cpx(0.7, 20), None), ("turn", turn, cpx(0.62, 200), None),
            ("drift", [10 + k // 3 for k in range(30)], cpx(0.7, 20), complex(14.0, 11.0)),
            ("too few steps", [10] * 7, cpx(0.7, 20), None), ("loop", loop, cpx(0.7, 20), complex(0.5, 0.5)),
            ("step too long", straight, cpx(1.5, 20), None), ("step too short", straight, cpx(0.2, 20), None),
            ("open", straight, None, "open"), ("empty", [], None, complex(3, 4))]:
        if b_over == "open":
            b = None
        elif b_over is not None:
            b = b_over
        else:
            b = walk(heads, z)[-1]
        r = wf.fit_local([wf.byte_to_heading(h) for h in heads], b)
        fit.append({"name": name, "h": heads, "b": None if b is None else rd(b),
                    "f": r["f"], "state": r["state"], "z": None if r["z"] is None else [rd(abs(r["z"])), rd(math.degrees(math.atan2(r["z"].imag, r["z"].real)) % 360)],
                    "pts": rd(r["pts"])})
    fit_ll = []
    for name, heads, z in [("straight", straight, cpx(0.7, 20)), ("turn", turn, cpx(0.62, 200))]:
        pts = walk(heads, z)
        a, b = [rd(v, 9) for v in lat_lon(pts[0])] + [5.0], [rd(v, 9) for v in lat_lon(pts[-1])] + [6.0]
        seg = seg_of(heads, a, b)
        r = wf.fit_segment(seg)
        fit_ll.append({"name": name, "seg": seg, "f": r["f"], "state": r["state"], "z": rd(r["z"]), "pts": rd(r["pts"], 8)})
    seg = seg_of(straight, [LAT0, LON0, 5.0], None, z=[0.7, 20.0])          # a z from an older phone is ignored
    r = wf.fit_segment(seg)
    fit_ll.append({"name": "open", "seg": seg, "f": r["f"], "state": r["state"], "z": rd(r["z"]), "pts": rd(r["pts"], 8)})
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
    at.append({"name": "open", "n": 5, "pt": wf.point_at(seg2, 5)})
    seg3 = dict(seg, z=None)
    at.append({"name": "closed without z", "n": 5, "pt": rd(wf.point_at(seg3, 5), 8)})
    at.append({"name": "seg", "seg": seg})

    # ---- the weighted similarity fit
    sim = {"nominal": [], "sigma": [], "fit": [], "pathcov": [], "ellipse": []}
    for h, step in [([0, 64, 128, 192, 10], None), ([10, 10, 40], 0.5), ([], None)]:
        sim["nominal"].append({"h": h, "step": step, "pts": rd(wf.nominal_path(rads(h), step), 6)})
    for acc in [0.0, 0.4, 1.0, 3.2, 100.0, 250.0, float("nan"), -5.0]:
        sim["sigma"].append({"acc": None if acc != acc else acc, "sigma": wf.anchor_sigma(acc)})
    heads, anchors = make_run(3, 260, [0, 60, 130, 190, 255], cpx(0.95, 30), 3.0, 3.0)
    path = wf.nominal_path(rads(heads))
    p_all = [path[a[0]] for a in anchors]
    q_all = [complex(a[1], a[2]) for a in anchors]
    for name, idx, w in [("two exact", [0, 4], None), ("three", [0, 2, 4], None), ("five", [0, 1, 2, 3, 4], None),
                         ("weights given", [0, 1, 2, 3], [1.0, 0.25, 0.5, 2.0]), ("one point", [2], None),
                         ("same p", [2, 2, 2], None), ("zero weight", [0, 1, 2], [1.0, 0.0, 1.0])]:
        p, q = [p_all[i] for i in idx], [q_all[i] for i in idx]
        if name == "two exact":
            q = [0j + complex(1.0, 2.0), complex(1.0, 2.0) + cpx(0.8, 70) * (p[1] - p[0])]
        sig = [anchors[i][3] for i in idx]
        f = wf.similarity_fit(p, q, sig, w)
        sim["fit"].append({"name": name, "p": rd(p, 6), "q": rd(q, 6), "sigma": sig, "w": w, "fit": fit_json(f)})
    for i0, i1 in [(0, 60), (60, 0), (100, 130), (5, 5), (-10, 20), (250, 400)]:
        sim["pathcov"].append({"h": heads, "i0": i0, "i1": i1, "pc": sg(list(wf.path_cov(rads(heads), i0, i1)))})
    f4, path = fit_of(heads, anchors, 4)
    for node in [0, 30, 60, 100, 190]:
        near = min([a[0] for a in anchors[:4]], key=lambda a: (abs(a - node), a))
        pc = wf.path_cov(rads(heads), near, node)
        e = wf.ellipse95(f4, path[node], pc)
        sim["ellipse"].append({"node": node, "near": near, "ell": None if e is None else sg(list(e))})
    f2, _ = fit_of(heads, anchors, 2)
    sim["ellipse"].append({"node": 30, "near": 0, "ell": None, "two_anchors": True,
                           "check": wf.ellipse95(f2, path[30], wf.path_cov(rads(heads), 0, 30)) is None})

    # ---- the window fit
    window = []
    h6, a6 = make_run(5, 360, [0, 55, 118, 170, 232, 290, 351], cpx(0.9, -40), 2.5, 2.5)
    outlier = [list(a) for a in a6]
    outlier[3][1] += 45.0
    outlier[3][2] -= 40.0
    for name, h, an, upto in [("four", h6, a6, 4), ("six", h6, a6, 6), ("seven uses the last six", h6, a6, 7), ("six, one displaced", h6, outlier, 6),
                              ("two", h6, a6, 2), ("two, few steps", h6, [[0, 0.0, 0.0, 3.0], [5, 3.0, 1.0, 3.0]], None),
                              ("scale too long", h6, [[a[0], a[1] * 2.6, a[2] * 2.6, a[3]] for a in a6], 5),
                              ("one", h6, a6, 1), ("same node", h6, [[40, 0.0, 0.0, 3.0]] * 3, None)]:
        use = an if upto is None else an[:upto]
        f, _ = fit_of(h, use)
        window.append({"name": name, "h": h, "anchors": use, "fit": fit_json(f)})

    # ---- the live estimate
    live = []
    for name, an_upto, k, now in [("k0", 4, 0, 200), ("k1 no fit", 1, 1, 70), ("k2", 2, 2, 90), ("k3", 3, 3, 160), ("k4", 4, 4, 200),
                                  ("k5", 5, 5, 250), ("k6", 6, 6, 300), ("k6 later", 7, 6, 355), ("fit missing", 2, 3, 20)]:
        use = a6[:an_upto]
        f, path6 = fit_of(h6, use) if name != "fit missing" else (None, wf.nominal_path(rads(h6)))
        last = use[-1]
        last_c = complex(last[1], last[2])
        pc = wf.path_cov(rads(h6), last[0], now)
        est = wf.live_estimate(f, k, path6[now], pc, last_c)
        live.append({"name": name, "h": h6, "anchors": use, "k": k, "now": now,
                     "est": None if est is None else {"x": sg(est["x"]), "y": sg(est["y"]), "r": est["r"],
                                                      "el": None if est["el"] is None else sg(est["el"]), "k": est["k"]}})
    infl = []
    for n_ in [-1, 0, 1, 2, 3, 4, 5, 6, 7, 20]:
        infl.append({"n": n_, "under": False, "f": wf.inflation(n_), "f_under": wf.inflation(n_, True)})

    # ---- turning
    turning = []
    base = [10] * 30
    for name, h in [("straight", base), ("gentle arc", [10 + k // 3 for k in range(60)]), ("right angle", [10] * 24 + [74] * 24),
                    ("u turn", [10] * 30 + [138] * 30), ("zigzag", [10 + (20 if k % 2 else -20) for k in range(48)]),
                    ("one block", [10] * 6 + [100] * 5), ("eleven steps", [10] * 11), ("across zero", [250 + k // 4 for k in range(60)]),
                    ("full circle", [int(256 * k / 48) % 256 for k in range(48)]), ("empty", [])]:
        turning.append({"name": name, "h": h, "deg": rd(wf.turning_deg(rads(h)), 5)})
    bound = []
    for a in [(0.0, 0, 0, 0.0, 0.0), (12.0, 0, 0, 1.0, 1.0), (12.1, 0, 0, 1.0, 1.0), (10.0, 0, 0, 0.0, 0.0), (10.1, 0, 0, 0.0, 0.0),
              (44.0, 10, 0, 5.0, 5.0), (44.1, 10, 0, 5.0, 5.0), (56.0, 10, 5, 5.0, 5.0), (56.1, 10, 5, 5.0, 5.0), (1e9, 1000, 0, 100.0, 100.0),
              (float("nan"), 1, 0, 1.0, 1.0), (5.0, 1, 0, float("inf"), 1.0)]:
        bound.append({"dist": None if a[0] != a[0] else a[0], "steps": a[1], "lost": a[2], "acc_a": a[3] if a[3] != math.inf else None,
                      "acc_b": a[4], "exceeded": wf.bound_exceeded(*a)})
    return {"codec": codec, "yaw": yaw, "fit": fit, "fit_latlon": fit_ll, "at": at, "sim": sim, "window": window, "live": live,
            "inflation": infl, "turn": turning, "bound": bound}


now = json.loads(json.dumps({"params": P, "tolerance": {"m": 1e-3, "rad": 1e-4, "deg": 1e-2, "latlon_deg": 1.5e-7, "rel": 1e-6},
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

# ---- the constants
check(all(k not in P for k in ("LEARN_ALPHA", "LEARN_ALPHA_ANG", "LEARN_MIN_SEGS", "R_OPEN", "R_CLOSED")), "the learner and radius constants are gone")
check(P["WIN_MAX"] == 6 and P["WIN_CAL"] == 4 and P["GATE_CHI2"] == 13.816 and P["CHI2_95"] == 5.991 and P["TURN_LINE_DEG"] == 10
      and P["SIGMA_MIN_M"] == 1.0 and P["SIGMA_MAX_M"] == 100.0 and P["PATH_SIGMA_STEP"] == 0.05 and P["PATH_SIGMA_HEAD_DEG"] == 2.0,
      "the window-fit constants are the planned ones")
check(not hasattr(wf, "Learner") and not hasattr(wf, "radius") and not hasattr(wf, "z_to_wire"), "Learner, radius and z_to_wire are removed")

# ---- the two-fix fit
F = {c["name"]: c for c in C["fit"]}
for name in ("straight", "turn"):
    c = F[name]
    check(c["f"] == 1 and c["state"] == "closed", "fit: %s is fitted" % name)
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
    r = wf.fit_local([wf.byte_to_heading(v) for v in hs], pts[-1])
    worst = max(worst, max(abs(a - b) for a, b in zip(r["pts"], pts)) if r["f"] == 1 else 0.0)
check(worst < 1e-9, "fit: a constant step length and heading offset are recovered exactly (worst %.1e m in 200 random walks)" % worst)
check(F["drift"]["f"] == 1 and F["drift"]["pts"][-1] == [14.0, 11.0] and F["drift"]["pts"][0] == [0.0, 0.0], "fit: a drifting walk is pinned to both fixes")
check(F["too few steps"]["f"] == 0 and F["too few steps"]["state"] == "unfitted" and F["too few steps"]["z"] is None, "degenerate: 7 steps: unfitted (f = 0)")
check(F["loop"]["f"] == 0, "degenerate: a loop (chord / path below 0.25) is not fitted")
check(F["step too long"]["f"] == 0 and F["step too short"]["f"] == 0, "degenerate: |z| outside 0.30..1.20 is not fitted")
check(F["open"]["f"] == 0 and F["open"]["state"] == "none" and F["open"]["pts"] == [], "open: no closing fix, no points: nothing is invented, and no learned z draws it")
check(F["empty"]["f"] == 0 and F["empty"]["pts"] == [[0.0, 0.0]], "no steps: only the start")
check(wf.fit_local([0.0] * 5, complex(10.0, 0.0))["f"] == 0, "a short segment is the straight line to the closing fix, f = 0 (no Bowditch any more)")
for c in C["fit_latlon"]:
    seg = c["seg"]
    r = wf.fit_segment(seg)
    if seg["b"] is None:
        continue
    check(r is not None and r["f"] == c["f"] and abs(r["pts"][-1][0] - seg["b"][0]) < 1e-9, "fit_segment %s: ends on the closing fix" % c["name"])
check(C["fit_latlon"][2]["f"] == 0 and C["fit_latlon"][2]["pts"] == [] and C["fit_latlon"][2]["state"] == "none", "a z from an older phone on an open segment draws nothing")
bad_segs = [None, {}, {"a": [1, 2], "n": 3}, dict(seg_of([1, 2, 3], [91, 0, 1], None)), dict(seg_of([1, 2, 3], [0, 0, 1], [0, 1e999, 1])),
            dict(seg_of([1, 2, 3], [0, 0, 1], None), h="AAA"), dict(seg_of([1, 2, 3], [0, 0, 1], None), n=0), dict(seg_of([1, 2, 3], [0, 0, 1], None), n="3")]
check(all(wf.fit_segment(s_) is None and wf.point_at(s_, 1) is None for s_ in bad_segs), "hostile segments give None, never an exception")
check(wf.fit_segment(seg_of([1, 2, 3], [0, 0, 1], None, z=[9.0, 1.0]))["f"] == 0, "a z in a segment is ignored")
check(wf.z_from_wire([0.7, 90]) is not None and wf.z_from_wire([5, 1]) is None and wf.z_from_wire(None) is None and wf.z_from_wire([0.7]) is None
      and wf.z_from_wire([0.7, float("nan")]) is None, "the office still reads a z from an older phone, and only when it is usable")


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

# ---- point_at
A = C["at"]
check(A[0]["pt"]["state"] == "closed" and A[0]["pt"]["r"] is None and A[0]["pt"]["since"] == 0, "point_at 0: the opening fix (no radius: the two-fix fit has no covariance)")
check(abs(A[3]["pt"]["lat"] - A[12]["seg"]["b"][0]) < 1e-7 and abs(A[3]["pt"]["lon"] - A[12]["seg"]["b"][1]) < 1e-7, "point_at: the last step is the closing fix")
check(A[3]["pt"]["since"] == 30 and A[3]["pt"]["to"] == 0 and A[4]["pt"]["n"] == 30, "point_at: n past the end is held at the last step")
check(A[1]["pt"]["to"] == 29 and all(a_["pt"]["r"] is None for a_ in A[:5]), "point_at: steps to the closing fix, and never a radius")
check([A[k]["pt"]["n"] for k in range(5, 10)] == [0, 0, 1, 15, 30], "point_at_time: the steps taken by then (a step every 500 ms from the segment start)")
check(A[10]["pt"] is None and A[11]["pt"]["r"] is None and A[11]["pt"]["state"] == "closed", "point_at: open without a closing fix, no point")
check(wf.point_at_time(None, 5) is None and wf.point_at_time(A[12]["seg"], "x") is None, "point_at_time: hostile input gives None")

# ---- the similarity fit against the six reference cases (headings clockwise from north there: theta = 90 - h)
with open(REF, encoding="utf-8") as f_:
    ref = json.load(f_)
O_E, O_N = 500000.0, 3000000.0


def ref_fit(c):
    th = [math.radians(90.0 - h) for h in c["steps"]["heading_deg"]]
    assert all(abs(v - 0.7) < 1e-12 for v in c["steps"]["length_m"])
    path = wf.nominal_path(th, 0.7)
    ctl = c["control"]
    fit = wf.similarity_fit([path[k["node"]] for k in ctl], [complex(k["x"] - O_E, k["y"] - O_N) for k in ctl], [k["sigma_m"] for k in ctl])
    return th, path, fit


worst = {"mu": 0.0, "alpha": 0.0, "t": 0.0, "s0": 0.0, "sa": 0.0, "axis": 0.0, "bearing": 0.0}
for c in ref["cases"]:
    th, path, fit = ref_fit(c)
    e = c["expected"]
    z = fit["z"]
    worst["mu"] = max(worst["mu"], abs(abs(z) - e["mu"]))
    worst["alpha"] = max(worst["alpha"], abs((math.degrees(math.atan2(z.imag, z.real)) - e["alpha_deg"] + 180) % 360 - 180))
    worst["t"] = max(worst["t"], abs(fit["t"].real + O_E - e["tx"]), abs(fit["t"].imag + O_N - e["ty"]))
    if e["sigma0"] is None:
        check(fit["dof"] == e["dof"] == 0 and fit["s0"] is None, "%s: no degrees of freedom, so no s0 and no ellipse" % c["name"])
    else:
        sa = math.degrees(fit["s0"] / (abs(z) * math.sqrt(fit["S"])))
        worst["s0"] = max(worst["s0"], abs(fit["s0"] - e["sigma0"]))
        worst["sa"] = max(worst["sa"], abs(sa - e["sigma_alpha_deg"]))
        check(fit["dof"] == e["dof"], "%s: degrees of freedom %d" % (c["name"], fit["dof"]))
    nodes = [k["node"] for k in c["control"]]
    for ex in c["ellipse95_m"]:
        n = ex["node"]
        near = min(nodes, key=lambda a: (abs(a - n), a))
        got = wf.ellipse95(fit, path[n], wf.path_cov(th, near, n, 0.7))
        if ex["major"] is None:
            check(got is None, "%s node %d: no ellipse" % (c["name"], n))
            continue
        worst["axis"] = max(worst["axis"], abs(got[0] - ex["major"]), abs(got[1] - ex["minor"]))
        if ex["major"] - ex["minor"] >= 0.0015:
            worst["bearing"] = max(worst["bearing"], abs((got[2] - ex["bearing_deg"] + 90) % 180 - 90))
check(worst["mu"] < 1e-6, "reference cases: scale mu to %.1e (limit 1e-6)" % worst["mu"])
check(worst["alpha"] < 1e-4, "reference cases: rotation alpha to %.1e degrees (limit 1e-4)" % worst["alpha"])
check(worst["t"] < 0.002, "reference cases: translation to %.1e m (limit 0.002)" % worst["t"])
check(worst["s0"] < 1e-5 and worst["sa"] < 1e-5, "reference cases: sigma0 to %.1e and sigma_alpha to %.1e degrees (limit 1e-5)" % (worst["s0"], worst["sa"]))
check(worst["axis"] < 0.001, "reference cases: every ellipse axis to %.1e m (limit 0.001)" % worst["axis"])
check(worst["bearing"] < 0.05, "reference cases: every ellipse bearing to %.2e degrees (limit 0.05)" % worst["bearing"])
named = {c["name"]: c for c in ref["cases"]}
_, pth, ft = ref_fit(named["collinear_clustered"])
check(max(wf.ellipse95(ft, pth[6], wf.path_cov([math.radians(90)] * 6, 2, 6, 0.7))[:1]) > 0.37 - 0.001, "the clustered, collinear case: the far end grows to 0.37 m")

# ---- similarity: basic properties
SM = C["sim"]
check(wf.anchor_sigma(0.0) == 1.0 and wf.anchor_sigma(250.0) == 100.0 and wf.anchor_sigma(3.2) == 3.2 and wf.anchor_sigma(float("nan")) == 100.0
      and wf.anchor_sigma(None) == 100.0 and wf.anchor_sigma(True) == 100.0, "anchor_sigma: held to 1..100 m, the largest when it is not a number")
check(wf.nominal_path([]) == [0j] and abs(wf.nominal_path([0.0, math.pi / 2])[2] - complex(0.7, 0.7)) < 1e-12 and abs(wf.nominal_path([0.0], 0.5)[1] - 0.5) < 1e-12,
      "nominal_path: p_0 = 0, steps of STEP_DEF_M unless told")
fx = {c["name"]: c["fit"] for c in SM["fit"]}
check(fx["one point"] is None and fx["same p"] is None and fx["zero weight"] is None, "similarity_fit: one point, no spread of p or a zero weight gives None")
check(fx["two exact"]["dof"] == 0 and fx["two exact"]["s0"] is None and abs(fx["two exact"]["z"][0] - 0.8 * math.cos(math.radians(70))) < 1e-4,
      "similarity_fit: two points fit exactly, dof 0, no s0")
check(fx["five"]["dof"] == 6 and fx["three"]["dof"] == 2 and fx["weights given"]["w"] == sg([1.0, 0.25, 0.5, 2.0]), "similarity_fit: dof = 2n - 4; given weights are used as they are")
# exact data: s0 is zero; a shift of all q changes t and not z; a shift of all p changes t and not z
rng = random.Random(21)
p_ = [complex(rng.uniform(-30, 30), rng.uniform(-30, 30)) for _ in range(6)]
z_ = cpx(0.83, 117)
t_ = complex(12.5, -7.25)
q_ = [z_ * v + t_ for v in p_]
f_ = wf.similarity_fit(p_, q_, [2.0] * 6)
check(abs(f_["z"] - z_) < 1e-12 and abs(f_["t"] - t_) < 1e-10 and f_["s0"] < 1e-9, "similarity_fit: exact data gives back z and t, s0 = 0")
f2_ = wf.similarity_fit([v + 5e5 for v in p_], [v + complex(5e5, 3e6) for v in q_], [2.0] * 6)
check(abs(f2_["z"] - z_) < 1e-9, "similarity_fit: a large offset of the coordinates does not change z (to 1e-9)")
check(wf.similarity_fit(p_, q_, [2.0] * 5) is None and wf.similarity_fit(p_, q_[:5], [2.0] * 6) is None, "similarity_fit: unequal lists give None")
check(wf.ellipse95(None, 0j, (0, 0, 0)) is None and wf.ellipse95(f_, 0j, None) is None and wf.ellipse95(f_, 0j, (float("nan"), 0, 0)) is None,
      "ellipse95: no fit, no covariance or a nan gives None")
e0 = wf.ellipse95(f_, f_["pbar"], (0.0, 0.0, 0.0))
check(e0[0] == e0[1] and e0[2] == 0.0, "ellipse95: with no path noise at the mean of p the ellipse is a circle, bearing 0")
pc_ = wf.path_cov([0.0] * 10, 0, 10)
check(pc_[0] > pc_[2] > 0 and abs(pc_[1]) < 1e-12, "path_cov: steps in a line (east) vary more along it than across it")
check(wf.path_cov([0.0] * 10, 10, 0) == pc_ and wf.path_cov([0.0] * 10, 3, 3) == (0.0, 0.0, 0.0) and wf.path_cov([0.0] * 10, -5, 10) == pc_,
      "path_cov: either order, none when the nodes are the same, held to the path")

# ---- the window fit
W = {c["name"]: c for c in C["window"]}
check(W["two"]["fit"] is not None and W["two"]["fit"]["dof"] == 0 and W["one"]["fit"] is None and W["two, few steps"]["fit"] is None
      and W["scale too long"]["fit"] is None and W["same node"]["fit"] is None,
      "window_fit: two anchors fit; one anchor, fewer than FIT_MIN_STEPS steps, a step length out of range or no spread give None")
check(W["seven uses the last six"]["fit"]["n"] == 6 and W["six"]["fit"]["n"] == 6 and W["four"]["fit"]["n"] == 4, "window_fit: at most the last WIN_MAX anchors")
h6 = W["six"]["h"]
a6 = W["six"]["anchors"]
p6 = wf.nominal_path(rads(h6))
# five anchors of 5 m accuracy on one walk, the third one 60 m away
h5, a5 = make_run(1, 300, [0, 55, 118, 170, 232], cpx(0.9, -40), 1.0, 5.0)
p5 = wf.nominal_path(rads(h5))
out5 = [list(a) for a in a5]
out5[2][1] += 60.0
fc, _ = fit_of(h5, a5)
fo, _ = fit_of(h5, out5)
plain = wf.similarity_fit([p5[a[0]] for a in out5], [complex(a[1], a[2]) for a in out5], [a[3] for a in out5])
w0 = [1.0 / (a[3] ** 2) for a in out5]
cut = [i for i, (x, y) in enumerate(zip(fo["w"], w0)) if x < y * (1 - 1e-12)]
check(cut == [2] and fo["w"][2] < 0.5 * w0[2], "window Huber: only the displaced anchor loses weight (weights cut: %s, kept %.3f of it)" % (cut, fo["w"][2] / w0[2]))
# across 150 seeds (noise 1 m on declared 5 m) the displaced anchor is always cut, and it is the only one cut in most
n_all = n_only = n_ran = n_half = 0
for sd in range(1, 151):
    hh, aa = make_run(sd, 300, [0, 55, 118, 170, 232], cpx(0.9, -40), 1.0, 5.0)
    oo = [list(a) for a in aa]
    oo[2][1] += 60.0
    ff, _ = fit_of(hh, oo)
    if ff is None:
        continue
    n_ran += 1
    cc = [i for i, (x, y) in enumerate(zip(ff["w"], [1.0 / (a[3] ** 2) for a in oo])) if x < y * (1 - 1e-12)]
    n_all += 2 in cc
    n_only += cc == [2]
    pp = wf.nominal_path(rads(hh))
    fcl, _ = fit_of(hh, aa)
    pl = wf.similarity_fit([pp[a[0]] for a in oo], [complex(a[1], a[2]) for a in oo], [a[3] for a in oo])
    pr = lambda f: f["z"] * pp[300] + f["t"]
    n_half += abs(pr(ff) - pr(fcl)) <= 0.5 * abs(pr(pl) - pr(fcl))
check(n_ran >= 140 and n_all == n_ran and n_only >= 0.7 * n_ran and n_half >= 0.8 * n_ran,
      "window Huber: over 150 seeds the displaced anchor is always cut (%d of %d), alone in most (%d), prediction half-way back or better (%d)" % (n_all, n_ran, n_only, n_half))
pred = lambda f: f["z"] * p5[300] + f["t"]
d_h, d_p = abs(pred(fo) - pred(fc)), abs(pred(plain) - pred(fc))
check(d_h <= 0.5 * d_p, "window Huber: the prediction at the far end moves at least half-way back to the clean one (%.2f m against %.2f m without it)" % (d_h, d_p))
three = [list(a) for a in a5[:3]]
three[2][1] += 12.0
f3, _ = fit_of(h5, three)
check(f3["w"] == [1.0 / (a[3] ** 2) for a in three], "window Huber: with fewer than four anchors there is no re-weighting")

# ---- the live estimate
L = {c["name"]: c for c in C["live"]}
check(L["k0"]["est"] is None, "live_estimate: k = 0 is nothing")
check(L["k1 no fit"]["est"]["r"] is None and L["k1 no fit"]["est"]["k"] == 1 and abs(L["k1 no fit"]["est"]["x"] - L["k1 no fit"]["anchors"][0][1]) < 1e-9,
      "live_estimate: k = 1 is the anchor itself, no radius")
check(L["k2"]["est"]["r"] is None and L["k2"]["est"]["el"] is None and L["k2"]["est"]["k"] == 2, "live_estimate: k = 2 is a position, no radius, no ellipse")
check(L["fit missing"]["est"]["k"] == 1 and L["fit missing"]["est"]["r"] is None, "live_estimate: no valid fit falls back to the last anchor, reported as k = 1")
for name, f_in in (("k3", 1.60), ("k4", 1.5225), ("k5", 1.3103), ("k6", 1.30), ("k6 later", 1.30)):
    c = L[name]
    f, path6 = fit_of(c["h"], c["anchors"])
    last = c["anchors"][-1]
    raw = wf.ellipse95(f, path6[c["now"]], wf.path_cov(rads(c["h"]), last[0], c["now"]))
    est = c["est"]
    check(est["el"] is not None and abs(est["el"][0] - raw[0] * f_in) < 1e-6 and abs(est["el"][1] - raw[1] * f_in) < 1e-6 and est["r"] == wf.rnd(raw[0] * f_in * 10.0) / 10.0,
          "live_estimate %s: the ellipse is the fit's 95%% ellipse times %.4g, r is its major semi-axis to 0.1 m" % (name, f_in))
f4, p4 = fit_of(L["k4"]["h"], L["k4"]["anchors"])
est4 = wf.live_estimate(f4, 4, p4[200], wf.path_cov(rads(L["k4"]["h"]), L["k4"]["anchors"][-1][0], 200), complex(0, 0))
pos = f4["z"] * p4[200] + f4["t"]
check(abs(est4["x"] - pos.real) < 1e-9 and abs(est4["y"] - pos.imag) < 1e-9, "live_estimate: the position is z * p + t")
check(wf.live_estimate(None, 1, 0j, (0, 0, 0), None) is None and wf.live_estimate(None, True, 0j, (0, 0, 0), 1j) is None and wf.live_estimate(None, "3", 0j, (0, 0, 0), 1j) is None,
      "live_estimate: no anchor position, a boolean or a text k give None")
# the printed radius grows with the path noise since the last anchor
rs = []
for now in (200, 260, 320):
    rs.append(wf.live_estimate(f4, 4, p4[now], wf.path_cov(rads(L["k4"]["h"]), L["k4"]["anchors"][-1][0], now), 0j)["r"])
check(rs[0] <= rs[1] <= rs[2], "live_estimate: the radius grows with the steps since the last anchor (%s)" % rs)

# ---- inflation
IF = {c["n"]: c for c in C["inflation"]}
check([IF[n]["f"] for n in (-1, 0, 1, 2)] == [None] * 4, "inflation: nothing printed below 3 anchors")
check([IF[n]["f"] for n in (3, 4, 5, 6, 7, 20)] == [1.60, 1.5225, 1.3103, 1.30, 1.30, 1.30], "inflation: 1.60, 1.5225, 1.3103, then 1.30 from six anchors")
check([IF[n]["f_under"] for n in (3, 4, 5, 6, 20)] == [1.61] * 5 and [IF[n]["f_under"] for n in (0, 2)] == [None, None],
      "inflation: when the accuracy is understated at least 1.61 (and 3 anchors, which print 1.60, print 1.61)")
check(wf.inflation(True) is None and wf.inflation(float("nan")) is None and wf.inflation("5") is None, "inflation: hostile input gives None")

# ---- turning
TN = {c["name"]: c["deg"] for c in C["turn"]}
check(TN["straight"] == 0.0 and TN["eleven steps"] == 0.0 and TN["one block"] == 0.0 and TN["empty"] == 0.0, "turning: a straight stretch, fewer than two blocks, or no steps is 0")
check(TN["gentle arc"] < wf.P["TURN_LINE_DEG"] or TN["gentle arc"] > 0, "turning: a gentle arc turns a little (%.1f degrees)" % TN["gentle arc"])
check(abs(TN["right angle"] - 90.0) < 0.5 and abs(TN["u turn"] - 180.0) < 0.5, "turning: a right angle is 90 degrees, a u-turn 180")
check(TN["zigzag"] < 1.0, "turning: the step-to-step swing of a pocketed phone does not count (block means)")
check(abs(TN["full circle"] - 360.0 * 7 / 8) < 25.0 and TN["full circle"] > 300.0, "turning: a full circle is unwrapped, not cut at 180 (%.0f degrees)" % TN["full circle"])
check(abs(TN["across zero"] - wf.turning_deg(rads([(250 + k // 4) % 256 for k in range(60)]))) < 1e-4 and TN["across zero"] > 0, "turning: headings that cross the 0 / 256 line are unwrapped")

# ---- the bound
for c in C["bound"]:
    got = wf.bound_exceeded(float("nan") if c["dist"] is None else c["dist"], c["steps"], c["lost"], math.inf if c["acc_a"] is None else c["acc_a"], c["acc_b"])
    check(got == c["exceeded"], "bound %s m, %d steps, %d lost: exceeded = %s" % (c["dist"], c["steps"], c["lost"], c["exceeded"]))
BD = {(c["dist"], c["steps"], c["lost"], c["acc_a"], c["acc_b"]): c["exceeded"] for c in C["bound"]}
check(BD[(12.0, 0, 0, 1.0, 1.0)] is False and BD[(12.1, 0, 0, 1.0, 1.0)] is True and BD[(10.0, 0, 0, 0.0, 0.0)] is False and BD[(10.1, 0, 0, 0.0, 0.0)] is True,
      "bound: JUMP_SLACK_M and both accuracies are allowed on top of the steps; strictly greater warns")
check(BD[(44.0, 10, 0, 5.0, 5.0)] is False and BD[(44.1, 10, 0, 5.0, 5.0)] is True and BD[(56.0, 10, 5, 5.0, 5.0)] is False and BD[(56.1, 10, 5, 5.0, 5.0)] is True,
      "bound: steps and lost steps count at JUMP_K * STEP_MAX_M each")

print("\n%d failed" % bad)
if bad:
    sys.stdout.flush()
    os._exit(1)
print("ALL PASS")
sys.stdout.flush()
os._exit(0)
