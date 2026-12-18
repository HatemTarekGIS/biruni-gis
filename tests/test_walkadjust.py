"""gps/walkadjust.py: the office-side adjustment of a walk run (Kalman filter with Rauch-Tung-Striebel smoothing), the
chaining of segments into runs, and the adjusted points and printed radius of a node.

Checked here: the eight reference cases of tests/vectors/ref_rts.json, the properties of the filter (per-point accuracy,
Huber weight, standing still, shift invariance, fixed lag), the structure helpers (chain_runs, run_inputs,
stretch_points, node_estimate), and the seeded simulation of the plan's Part 4 (the generator of the reference document
23_Adjustment_networks.txt in this project's convention: x east, headings counter-clockwise from east).

Run:  engine\\bin\\python-qgis.bat tests\\test_walkadjust.py
"""
import json
import math
import os
import sys
import time

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REF = os.path.join(ROOT, "tests", "vectors", "ref_rts.json")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "tests"))
import biruni  # noqa: E402
print("biruni from", os.path.dirname(biruni.__file__))
from biruni.gps import walkadjust as wa  # noqa: E402
from biruni.gps import walkfit as wf  # noqa: E402
import walk_testkit as kit  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def reference_case(c):
    """(headings in radians, lengths, anchors) of a case of ref_rts.json. The document's headings are clockwise from north."""
    if "steps_uniform" in c:
        u = c["steps_uniform"]
        hd, ln = [u["heading_deg"]] * u["count"], [u["length_m"]] * u["count"]
    else:
        hd, ln = c["steps"]["heading_deg"], c["steps"]["length_m"]
    th = [math.radians(90.0 - h) for h in hd]
    return th, ln, [(k["node"], k["x"], k["y"], k["sigma_m"]) for k in c["control"]]


def compare(res, expected):
    """(largest position difference, largest sigma_95 difference) over the expected nodes."""
    dp = max(math.hypot(res["x"][e["node"]] - e["x"], res["y"][e["node"]] - e["y"]) for e in expected)
    ds = max(abs(res["r95"][e["node"]] - e["sigma_95_m"]) for e in expected)
    return dp, ds


# The reference vectors (and the own frozen cases) were computed with a bias process noise of 0.02 degrees per step, so every
# call that is compared with them passes q_bias_deg=0.02 explicitly; the production default is wa.Q_BIAS_DEG.
Q_REF = 0.02


def plain(th, ln, anch, **kw):
    """The setting of the reference code: no start fit, no gate, no innovation factor, bias noise 0.02 degrees per step."""
    return wa.smooth_run(th, anch, lengths=ln, init=None, gate=False, adapt=False, q_bias_deg=Q_REF, **kw)


# ---- the eight reference cases
REFD = json.load(open(REF, encoding="utf-8"))
CASES = {c["name"]: c for c in REFD["cases"]}
check(len(CASES) == 8, "ref_rts.json: eight cases")
TOL = 0.0002
MEASURED = {}
for name, c in CASES.items():
    th, ln, anch = reference_case(c)
    if name == "rts_weak_point_between_good":
        # The printed values of this case do not down-weight the 1.0 m point (they are those of three equal sigmas), so the
        # reference is reproduced with all three sigmas at 0.05. The true per-point sigmas are the own frozen case below.
        anch = [(a[0], a[1], a[2], 0.05) for a in anch]
    dp, ds = compare(plain(th, ln, anch), c["expected"])
    MEASURED[name] = (dp, ds)
    check(dp <= TOL and ds <= TOL, "%s: position %.6f m and sigma_95 %.6f m from the reference (limit %.4f)" % (name, dp, ds, TOL))

th, ln, anch = reference_case(CASES["rts_zigzag_12_steps"])
g = wa.smooth_run(th, anch, lengths=ln, init=None, gate=True, adapt=False, q_bias_deg=Q_REF)
dg, _ = compare(g, CASES["rts_zigzag_12_steps"]["expected"])
check(dg > 1.0 and max(g["d2"]) > wf.P["GATE_CHI2"],
      "rts_zigzag_12_steps: with the gate on it differs from the printed values by %.3f m (above 1 m; d2 %s)" % (dg, [round(v, 1) for v in g["d2"]]))

# ---- an own frozen case: the weak-point case with its true per-point sigmas (0.05, 1.0, 0.05); x and y are relative to
# (500000, 3000000), 4 decimals, from this code
c = CASES["rts_weak_point_between_good"]
th, ln, anch = reference_case(c)
true_sig = plain(th, ln, anch)
FROZEN_X = [0.0147, -0.3481, -0.7108, -1.0736, -1.4363, -1.7991, -2.1399, -2.4807, -2.8215, -3.1622, -3.5030]
FROZEN_Y = [-0.0126, 0.6108, 1.2342, 1.8575, 2.4809, 3.1042, 3.7001, 4.2960, 4.8919, 5.4878, 6.0837]
FROZEN_R = [0.1222, 0.1373, 0.1480, 0.1551, 0.1593, 0.1607, 0.1595, 0.1554, 0.1483, 0.1375, 0.1222]
dx = max(abs(v - 500000.0 - f) for v, f in zip(true_sig["x"], FROZEN_X))
dy = max(abs(v - 3000000.0 - f) for v, f in zip(true_sig["y"], FROZEN_Y))
dr = max(abs(v - f) for v, f in zip(true_sig["r95"], FROZEN_R))
check(dx < 1.5e-4 and dy < 1.5e-4 and dr < 1.5e-4, "weak point with its true sigmas: frozen values reproduced (%.6f, %.6f, %.6f)" % (dx, dy, dr))
dpos, dsig = compare(true_sig, c["expected"])
check(dpos > 0.1 and dsig > 0.02, "weak point with its true sigmas differs from the printed values by %.3f m and %.4f m in sigma_95 "
      "(the printed ones ignore the per-point sigma)" % (dpos, dsig))

# ---- per-point accuracy: the 1 m fix in the middle is nearly ignored, a 0.05 m fix is not
ctl = anch
moved = {}
for sm in (1.0, 0.05):
    base = [(0, ctl[0][1], ctl[0][2], 0.05), (5, ctl[1][1], ctl[1][2], sm), (10, ctl[2][1], ctl[2][2], 0.05)]
    mv = [(0, ctl[0][1], ctl[0][2], 0.05), (5, ctl[1][1] + 1.0, ctl[1][2], sm), (10, ctl[2][1], ctl[2][2], 0.05)]
    moved[sm] = plain(th, ln, mv)["x"][5] - plain(th, ln, base)["x"][5]
check(abs(moved[1.0]) < 0.05 and abs(moved[0.05]) > 0.3,
      "per-point sigma: moving the middle fix 1 m moves its node %.3f m when its sigma is 1.0 and %.3f m when it is 0.05" % (moved[1.0], moved[0.05]))

# ---- standing still: with no steps the heading offset and scale are untouched, and fixes only add precision
r1 = plain([], None, [(0, 10.0, 20.0, 2.0)])
r2 = plain([], None, [(0, 10.0, 20.0, 2.0), (0, 10.0, 20.0, 2.0)])
cf = lambda n: math.sqrt(wf.P["CHI2_95"] / (1.0 / wa.P0_POS ** 2 + n / 4.0))      # the closed form of n fixes on a 100 m prior
check(r1["b"] == [0.0] and r1["s"] == [1.0] and r2["b"] == [0.0] and r2["s"] == [1.0],
      "standing still: no steps leave the heading offset and the scale exactly as they started")
check(r1["x"] == [10.0] and r1["y"] == [20.0] and r2["x"] == [10.0] and r2["y"] == [20.0],
      "standing still: the position is the fix, exactly")
check(abs(r1["r95"][0] - cf(1)) < 1e-9 and abs(r2["r95"][0] - cf(2)) < 1e-9,
      "standing still: the radius is the closed form of the fixes (%.4f, %.4f)" % (r1["r95"][0], r2["r95"][0]))
# the same in a run: a repeated fix at a node (a stand) leaves the other nodes' offset and scale as the first fix left them
th12 = [0.3] * 24
a_one = [(0, 0.0, 0.0, 2.0), (12, 8.0, 2.4, 2.0), (24, 16.0, 4.8, 2.0)]
a_dup = a_one + [(12, 8.0, 2.4, 2.0)]
ra, rb = plain(th12, None, a_one), plain(th12, None, a_dup)
check(rb["r95"][12] < ra["r95"][12] and math.hypot(rb["x"][12] - ra["x"][12], rb["y"][12] - ra["y"][12]) < 1.0,
      "standing still: a second fix at the same place and node tightens that node (%.4f -> %.4f m) and moves it %.3f m" % (
          ra["r95"][12], rb["r95"][12], math.hypot(rb["x"][12] - ra["x"][12], rb["y"][12] - ra["y"][12])))

# ---- the generator of the simulation (document 23, lines 676-731, in our convention)
SIM = {"steps": 520, "fix_every": (60, 90), "sigma_true": 5.0, "drift_deg_min": 1.0, "scale_err": 0.15, "heading_sd_deg": 1.0,
       "step_len": 0.7, "seed0": 1000, "displace_m": (40.0, 80.0)}


def build(h, lens):
    p = np.zeros(len(h) + 1, dtype=complex)
    p[1:] = np.cumsum(np.asarray(lens) * np.exp(1j * np.asarray(h)))
    return p


def make_walk(rng, drift_deg_min, n_steps=SIM["steps"]):
    """True heading and the measured heading (an offset, a drift in time and noise), true step lengths 0.65-0.80 m. The
    measured path is always taken with the nominal step 0.7 m, so the scale error is the difference of the two."""
    ht, base = [], rng.uniform(0, 2 * math.pi)
    while len(ht) < n_steps:
        leg = int(rng.integers(90, 150))
        ht += [base + rng.normal(0, math.radians(SIM["heading_sd_deg"]))] * leg
        base += math.radians(90.0) * (1 if rng.random() < 0.5 else -1)
    ht = np.array(ht[:n_steps])
    lt = rng.uniform(0.65, 0.80, n_steps)
    true = build(ht, lt)
    off = math.radians(rng.uniform(-10, 10))
    drift = math.radians(drift_deg_min) / 60.0
    dist = np.concatenate([[0.0], np.cumsum(lt)])[:n_steps]
    hm = ht + off + drift * (dist / 1.4) + rng.normal(0, math.radians(SIM["heading_sd_deg"]), n_steps)
    return true, hm


def trial(seed, drift=SIM["drift_deg_min"], declare=None, offset_all=False, init="fit", gate=True, adapt=True, displace=0.0,
          lag=6, sigma_true=SIM["sigma_true"]):
    rng = np.random.default_rng(seed)
    rng.uniform(-SIM["scale_err"], SIM["scale_err"])
    true, hm = make_walk(rng, drift)
    if offset_all:                       # an arbitrary azimuth of the phone's reference, from its own stream
        hm = hm + np.random.default_rng(seed + 5_000_000).uniform(-math.pi, math.pi)
    nodes = [0]
    while nodes[-1] < len(true) - 1:
        nodes.append(min(len(true) - 1, nodes[-1] + int(rng.integers(SIM["fix_every"][0], SIM["fix_every"][1] + 1))))
    sd = sigma_true if declare is None else declare
    q = np.array([true[n] + rng.normal(0, sigma_true, 2) @ np.array([1, 1j]) for n in nodes])
    if displace:
        for i in range(len(q)):
            if rng.random() < displace:
                q[i] += rng.uniform(*SIM["displace_m"]) * np.exp(1j * rng.uniform(0, 2 * math.pi))
    k = len(nodes) - 2                   # the last stretch, its midpoint
    a, b = nodes[k], nodes[k + 1]
    mid = (a + b) // 2
    err_line = abs(q[k] + (mid - a) / (b - a) * (q[k + 1] - q[k]) - true[mid])
    nom = wf.nominal_path(list(hm))
    win = wf.window_fit([(nom[nodes[i]], complex(q[i]), sd, nodes[i]) for i in range(k - 3, k + 1)])
    err_win = None if win is None else abs(win["z"] * nom[mid] + win["t"] - true[mid])
    res = wa.smooth_run(list(hm), [(nodes[i], q[i].real, q[i].imag, sd) for i in range(len(nodes))], init=init, gate=gate, adapt=adapt, lag=lag)
    e = complex(res["x"][mid], res["y"][mid]) - true[mid]
    el = res["ell"][mid]
    infl = wf.inflation(res["n_anchor"], res["understated"])
    return {"line": err_line, "win": err_win, "rts": abs(e), "inside": wa.ellipse_contains(el, -e.real, -e.imag),
            "inside_printed": None if infl is None else wa.ellipse_contains((el[0] * infl, el[1] * infl, el[2]), -e.real, -e.imag),
            "inside_161": wa.ellipse_contains((el[0] * 1.61, el[1] * 1.61, el[2]), -e.real, -e.imag),
            "k": res["k"], "under": res["understated"], "true": true, "hm": hm, "nodes": nodes, "q": q, "res": res}


def run_batch(label, n, **kw):
    """n seeded walks (seeds 1000, 1001, ...) and the mean of what the plan's tables report."""
    t0 = time.time()
    r = [trial(SIM["seed0"] + i, **kw) for i in range(n)]
    w = [x["win"] for x in r if x["win"] is not None]
    out = {"n": n, "line": float(np.mean([x["line"] for x in r])), "win": float(np.mean(w)), "n_win": len(w),
           "rts": float(np.mean([x["rts"] for x in r])), "cov": float(np.mean([x["inside"] for x in r])),
           "cov_printed": float(np.mean([x["inside_printed"] for x in r if x["inside_printed"] is not None])),
           "cov_161": float(np.mean([x["inside_161"] for x in r])), "k": float(np.mean([x["k"] for x in r])),
           "flagged": float(np.mean([x["under"] for x in r])), "secs": time.time() - t0, "trials": r}
    print("     sim %-30s n=%d line %.2f win %.2f (%d) rts %.2f cov %.2f printed %.2f x1.61 %.2f k %.2f flagged %.2f [%.1fs]" % (
        label, n, out["line"], out["win"], out["n_win"], out["rts"], out["cov"], out["cov_printed"], out["cov_161"], out["k"],
        out["flagged"], out["secs"]))
    return out


# ---- the seeded simulation (250 walks of 520 steps, a 5 m fix every 60-90 steps, drift 1 degree a minute)
T_SIM = time.time()
base = run_batch("drift 1 deg/min, fixes 5 m", 250)
check(base["win"] <= 6.0, "simulation: window-4 fit mean midpoint error %.2f m (line %.2f m), at most 6.0" % (base["win"], base["line"]))
check(base["rts"] <= 4.0 and base["rts"] <= 0.75 * base["win"],
      "simulation: smoother mean midpoint error %.2f m, at most 4.0 and at most 0.75 x window (%.2f)" % (base["rts"], 0.75 * base["win"]))
check(0.88 <= base["cov"] <= 0.97, "simulation: raw 95%% ellipse coverage %.3f within 0.88-0.97 (printed with the inflation table: %.3f)" % (base["cov"], base["cov_printed"]))

off_fit = run_batch("heading offset +-180, init fit", 250, offset_all=True)
check(abs(off_fit["rts"] - base["rts"]) <= 0.15,
      "simulation: an arbitrary heading offset with init='fit' gives %.2f m, within 0.15 m of %.2f m" % (off_fit["rts"], base["rts"]))
off_none = run_batch("heading offset +-180, init None", 250, offset_all=True, init=None)
check(off_none["rts"] > 10.0 and off_none["cov"] < 0.5,
      "simulation: the same offset without the start fit fails (%.2f m, coverage %.2f): the initialisation is needed" % (off_none["rts"], off_none["cov"]))

# accuracy declared half of the truth (2.5 m, true 5 m), 300 walks
under_off = run_batch("understated 2.5/5, no factor", 300, declare=2.5, adapt=False)
check(under_off["cov"] <= 0.60, "understated: coverage as declared %.2f, at most 0.60" % under_off["cov"])
under = run_batch("understated 2.5/5, with factor", 300, declare=2.5)
check(under["cov"] >= 0.80, "understated: coverage after the innovation factor %.2f, at least 0.80" % under["cov"])
check(under["cov_161"] >= 0.95, "understated: coverage with the printed x1.61 %.2f, at least 0.95 (with the inflation table %.2f)" % (under["cov_161"], under["cov_printed"]))
check(2.8 <= under["k"] <= 4.0, "understated: mean innovation factor %.2f within 2.8-4.0" % under["k"])
# Band lowered from 80% to 70% (coordinator decision 2026-12-18): the looser bias noise (Q_BIAS_DEG) explains drift better, so fewer
# walks with understated accuracy look understated. Measured 73%.
check(under["flagged"] >= 0.70, "understated: %.0f%% of the walks are flagged, at least 70%%" % (100 * under["flagged"]))
honest = run_batch("honest accuracy 5/5", 300)
check(honest["flagged"] <= 0.02, "honest accuracy: %.1f%% of the walks are flagged, at most 2%%" % (100 * honest["flagged"]))
print("     the declared 2.5 m case printed with the table: coverage %.2f; mean k %.2f" % (under["cov_printed"], under["k"]))

# Huber: 10% of the fixes displaced 40-80 m
hub_on = run_batch("10% displaced, gate on", 250, displace=0.1)
hub_off = run_batch("10% displaced, gate off", 250, displace=0.1, gate=False)
check(hub_on["rts"] < hub_off["rts"], "Huber: with 10%% of the fixes displaced 40-80 m the gate-on error %.2f m is below the gate-off error %.2f m" % (hub_on["rts"], hub_off["rts"]))
print("     simulation time %.1f s (limit of the runner 280 s)" % (time.time() - T_SIM))


# ---- Huber as a property: one fix 60 m away in a walk of nine fixes. The gate lowers its pull, and never rejects it
def one_displaced(seed, gate):
    """adapt is off here: the innovation factor would otherwise take the displaced fix as a reason to widen every fix, and the
    gate would have little left to do (the simulation above has both on, as production does)."""
    rng = np.random.default_rng(seed)
    rng.uniform(-0.15, 0.15)
    true, hm = make_walk(rng, 1.0)
    nodes = [0, 70, 140, 210, 280, 350, 420, 490, 519]
    q = np.array([true[n] + rng.normal(0, 5.0, 2) @ np.array([1, 1j]) for n in nodes])
    q[4] += 60.0
    res = wa.smooth_run(list(hm), [(nodes[i], q[i].real, q[i].imag, 5.0) for i in range(len(nodes))], gate=gate, adapt=False)
    err = [abs(complex(res["x"][n], res["y"][n]) - true[n]) for n in range(len(true))]
    return float(np.mean(err)), err[nodes[4]], res, true, q, nodes


better = pulled = 0
for sd in range(4000, 4040):
    m_on, e_on, r_on, tr, qq, nds = one_displaced(sd, True)
    m_off, e_off, r_off, _, _, _ = one_displaced(sd, False)
    better += m_on < m_off
    pulled += (abs(complex(r_on["x"][nds[4]], r_on["y"][nds[4]]) - complex(r_off["x"][nds[4]], r_off["y"][nds[4]])) > 0.5
               and r_on["d2"][4] > wf.P["GATE_CHI2"])
check(better >= 38, "Huber: in %d of 40 walks with one fix displaced 60 m the whole run is nearer the truth with the gate" % better)
check(pulled >= 38, "Huber: the displaced fix is flagged by its innovation (d2 above %.3f) and its node moves %d of 40 times" % (wf.P["GATE_CHI2"], pulled))
m_on, e_on, r_on, tr, qq, nds = one_displaced(4000, True)
fix_c = qq[4]
node_c = complex(r_on["x"][nds[4]], r_on["y"][nds[4]])
check(abs(node_c - tr[nds[4]]) < abs(fix_c - tr[nds[4]]) and r_on["n_anchor"] == 9,
      "Huber: nothing is rejected (nine anchors kept); its node ends %.1f m from the truth, the fix itself %.1f m" % (abs(node_c - tr[nds[4]]), abs(fix_c - tr[nds[4]])))

# ---- shift invariance: the same walk at 500000 / 3000000 and at a local origin
t1 = trial(SIM["seed0"] + 3)
hm_, nd_, q_ = list(t1["hm"]), t1["nodes"], t1["q"]
loc = wa.smooth_run(hm_, [(nd_[i], q_[i].real, q_[i].imag, 5.0) for i in range(len(nd_))])
big = wa.smooth_run(hm_, [(nd_[i], q_[i].real + 500000.0, q_[i].imag + 3000000.0, 5.0) for i in range(len(nd_))])
dx = max(abs(a - b - 500000.0) for a, b in zip(big["x"], loc["x"]))
dy = max(abs(a - b - 3000000.0) for a, b in zip(big["y"], loc["y"]))
dr = max(abs(a - b) for a, b in zip(big["r95"], loc["r95"]))
check(dx < 1e-6 and dy < 1e-6 and dr < 1e-6, "shift invariance: positions %.2e / %.2e m and radii %.2e m apart between the map origin and a local one" % (dx, dy, dr))

# ---- fixed lag
rng_l = np.random.default_rng(777)
rng_l.uniform(-0.15, 0.15)
true_l, hm_l = make_walk(rng_l, 1.0, n_steps=1800)
nodes_l = [0]
while len(nodes_l) < 21:
    nodes_l.append(nodes_l[-1] + int(rng_l.integers(60, 91)))
q_l = [true_l[n] + complex(*rng_l.normal(0, 3.0, 2)) for n in nodes_l]


def lag_run(m, lag=6):
    """The first m anchors of the long walk, headings up to the last of them."""
    return wa.smooth_run(list(hm_l[:nodes_l[m - 1]]), [(nodes_l[i], q_l[i].real, q_l[i].imag, 3.0) for i in range(m)], lag=lag)


def same(r1, r2, upto, tol=1e-9):
    return all(abs(r1["x"][n] - r2["x"][n]) <= tol and abs(r1["y"][n] - r2["y"][n]) <= tol and abs(r1["r95"][n] - r2["r95"][n]) <= tol
               for n in range(upto + 1))


ok_fixed = []
for m in (2, 5, 7, 10, 13):                    # up to 12 stretches: the same as the fixed-interval smoother
    ok_fixed.append(same(lag_run(m, 6), lag_run(m, 1000), nodes_l[m - 1]))
check(all(ok_fixed), "fixed lag: runs of 1 to 12 stretches equal the fixed-interval result (%s)" % ok_fixed)
a13, a20 = lag_run(13), lag_run(20)
check(same(a13, a20, nodes_l[6], 1e-12) and a13["final_upto"] == nodes_l[6] and a20["final_upto"] == nodes_l[12] and lag_run(7)["final_upto"] == -1,
      "fixed lag: block 0 (nodes 0..%d) does not change between 12 and 19 stretches; final_upto %d, %d and %d for 6 stretches" % (
          nodes_l[6], a13["final_upto"], a20["final_upto"], lag_run(7)["final_upto"]))
check(not same(lag_run(8), a13, nodes_l[6], 1e-9), "fixed lag: block 0 does change while fewer than 12 stretches exist (the property above is not empty)")
f20 = lag_run(20, 1000)
check(max(abs(a20["x"][n] - f20["x"][n]) for n in range(nodes_l[19] + 1)) < 5.0,
      "fixed lag: 19 stretches with lag 6 stay within 5 m of the fixed-interval result (%.3f m)" % max(abs(a20["x"][n] - f20["x"][n]) for n in range(nodes_l[19] + 1)))

# ---- the structure helpers: chain_runs, run_inputs, stretch_points, node_estimate
LAT0, LON0 = 24.7, 46.7
DEV, SH = "dev-aaaa-1111", "sh-1"
T0 = 1_700_000_000_000


def fx(x, y, acc=4.0):
    la, lo = wf.from_plane(LAT0, LON0, x, y)
    return (la, lo, acc)


def make_run(n_stretch, i0=10, steps=40, noise=0.0):
    """A walk east in stretches of `steps` steps; the fixes are exact (plus noise metres on the way if asked)."""
    L = steps * wf.P["STEP_DEF_M"]
    st = []
    for j in range(n_stretch):
        st.append((kit.straight_steps(steps, 0.0), fx(j * L, 0.0), fx((j + 1) * L, noise * (1 if j % 2 else -1))))
    out = kit.walk_run(DEV, SH, i0, st, T0)
    return out, [wf.join_chunks([c]) for c in out["chunks"]]


run3, segs3 = make_run(3)
check(all(s is not None for s in segs3) and len(wa.chain_runs(segs3)) == 1 and len(wa.chain_runs(segs3)[0]) == 3,
      "chain_runs: three consecutive segments, each opening on the previous closing fix, are one run")
check(len(wa.chain_runs(list(reversed(segs3)))) == 1 and [s["i"] for s in wa.chain_runs(list(reversed(segs3)))[0]] == [10, 11, 12],
      "chain_runs: the order of the input does not matter, the run is in time order")
check(len(wa.chain_runs([{"seg": s} for s in segs3])) == 1 and len(wa.chain_runs([{"seg": s} for s in segs3])[0]) == 3,
      "chain_runs: wrapped segments {'seg': ...} are chained the same way")
gap = [segs3[0], segs3[2]]
check(len(wa.chain_runs(gap)) == 2, "chain_runs: a missing segment number breaks the run")
wrapped = [dict(segs3[0]), dict(segs3[1], why="carry"), dict(segs3[2])]
check(len(wa.chain_runs(wrapped)) == 2 and len(wa.chain_runs([dict(segs3[0], why="pause"), segs3[1], segs3[2]])) == 2,
      "chain_runs: a segment that ends with a reason closes its run")
nob = [dict(segs3[0], b=None), segs3[1], segs3[2]]
check(len(wa.chain_runs(nob)) == 2 and len(wa.chain_runs(nob)[0]) == 1 and len(wa.chain_runs(nob)[1]) == 2,
      "chain_runs: a segment without a closing fix ends its run, the next two stay one run")
moved_open = [segs3[0], dict(segs3[1], a=[segs3[1]["a"][0] + 0.00005, segs3[1]["a"][1], segs3[1]["a"][2]]), segs3[2]]
check(len(wa.chain_runs(moved_open)) == 2 and len(wa.chain_runs(moved_open)[0]) == 1,
      "chain_runs: a segment that opens 5 m from the previous closing fix is not a continuation (%d runs)" % len(wa.chain_runs(moved_open)))
check(wa.chain_runs([]) == [] and wa.chain_runs(None) == [] and wa.chain_runs([{"i": 1}, "x", None]) == [],
      "chain_runs: nothing, or items without an opening fix, give no runs")
wrap_seg = {"i": 65535, "a": list(fx(0, 0)), "b": list(fx(28, 0)), "t": 1}
nxt = {"i": 0, "a": list(fx(28, 0)), "b": list(fx(56, 0)), "t": 2}
check(len(wa.chain_runs([wrap_seg, nxt])) == 1, "chain_runs: segment numbers wrap from 65535 to 0")

org, heads, anchors, seg_nodes = wa.run_inputs(wa.chain_runs(segs3)[0])
check(org == (segs3[0]["a"][0], segs3[0]["a"][1]) and len(heads) == 120 and len(anchors) == 4 and seg_nodes == [(0, 40), (40, 80), (80, 120)],
      "run_inputs: origin at the opening fix, 120 headings, four anchors at nodes %s, segments %s" % ([a[0] for a in anchors], seg_nodes))
check(all(abs(h) < 1e-3 for h in heads) and abs(anchors[0][1]) < 1e-9 and abs(anchors[1][1] - 28.0) < 0.05 and anchors[1][3] == 4.0,
      "run_inputs: headings in radians (east is 0), the plane in metres from the origin (28 m at the first stretch end), sigma from the accuracy")
noacc = [dict(segs3[0], a=segs3[0]["a"][:2], b=segs3[0]["b"][:2])]
oi = wa.run_inputs([noacc[0]])
check(oi is not None and oi[2][0][3] == wf.P["SIGMA_MAX_M"] and oi[2][1][3] == wf.P["SIGMA_MAX_M"],
      "run_inputs: a fix without an accuracy is given the largest sigma (%.0f m)" % wf.P["SIGMA_MAX_M"])
check(wa.run_inputs([dict(segs3[0], n=39)]) is None and wa.run_inputs([]) is None and wa.run_inputs([{"i": 1}]) is None and wa.run_inputs([None]) is None,
      "run_inputs: steps that cannot be decoded, or nothing, give None")
low = wa.run_inputs([dict(segs3[0], a=[segs3[0]["a"][0], segs3[0]["a"][1], 0.2])])
check(low[2][0][3] == wf.P["SIGMA_MIN_M"], "run_inputs: a very good accuracy is held to SIGMA_MIN_M (%.1f m)" % wf.P["SIGMA_MIN_M"])

res3 = wa.smooth_run(heads, anchors, origin=org)
pts = [wa.stretch_points(res3, seg_nodes, j) for j in range(3)]
check([len(p) for p in pts] == [41, 41, 41] and pts[0][-1] == pts[1][0] and pts[1][-1] == pts[2][0],
      "stretch_points: 41 points per stretch of 40 steps, a stretch ends where the next one begins")
d_end = wf.dist_m(pts[2][-1][0], pts[2][-1][1], segs3[2]["b"][0], segs3[2]["b"][1])
d_start = wf.dist_m(pts[0][0][0], pts[0][0][1], segs3[0]["a"][0], segs3[0]["a"][1])
check(d_end < 3.0 and d_start < 3.0, "stretch_points: the run starts and ends near its fixes (%.2f m, %.2f m)" % (d_start, d_end))
check(wa.stretch_points(res3, seg_nodes, 3) == [] and wa.stretch_points(res3, seg_nodes, -1) == [] and wa.stretch_points(res3, seg_nodes, True) == []
      and wa.stretch_points(wa.smooth_run(heads, anchors), seg_nodes, 0) == [] and wa.stretch_points(None, seg_nodes, 0) == [],
      "stretch_points: a stretch out of range, or a result without an origin, gives no points")

est = wa.node_estimate(res3, 60)
check(est is not None and set(est) == {"lat", "lon", "ell", "r", "infl", "rp", "ellp", "method"} and est["infl"] == wf.P["INFL_4"] and est["method"] == "rts",
      "node_estimate: the keys, and the factor of four anchors (%s)" % (est and est["infl"]))
check(abs(est["rp"] - wf.rnd(est["r"] * est["infl"] * 10.0) / 10.0) < 1e-12 and abs(est["ellp"][0] - est["r"] * est["infl"]) < 1e-9
      and est["ellp"][2] == est["ell"][2] and est["ellp"][1] <= est["ellp"][0],
      "node_estimate: the printed radius is the raw one x the factor, to 0.1 m (%.1f m from %.3f m)" % (est["rp"], est["r"]))
check(wa.node_estimate(res3, 121) is None and wa.node_estimate(res3, -1) is None and wa.node_estimate(res3, 1.5) is None
      and wa.node_estimate(wa.smooth_run(heads, anchors), 5) is None and wa.node_estimate(None, 5) is None,
      "node_estimate: a node outside the run, or a result without an origin, gives None")
two = wa.smooth_run(heads[:40], anchors[:2], origin=org)
e2 = wa.node_estimate(two, 20)
check(e2["infl"] is None and e2["rp"] is None and e2["ellp"] is None and e2["r"] > 0.0 and len(e2["ell"]) == 3,
      "node_estimate: with two anchors there is a position and a raw radius but nothing printed")
under_demo = wa.smooth_run(heads, anchors, origin=org)
under_demo["understated"] = True
check(wa.node_estimate(under_demo, 60)["infl"] == wf.P["INFL_UNDER"], "node_estimate: a run found understated is printed with at least INFL_UNDER")

# the whole path, wire items to a printed radius: a noisy walk of five stretches
runN, segsN = make_run(5, noise=3.0)
oN = wa.run_inputs(wa.chain_runs(segsN)[0])
resN = wa.smooth_run(oN[1], oN[2], origin=oN[0])
eN = wa.node_estimate(resN, 100)
check(resN is not None and resN["n_anchor"] == 6 and eN["infl"] == wf.P["INFL_6"] and eN["rp"] > 0.0,
      "end to end: five chained stretches of wire chunks give a run of six anchors and a printed radius of %.1f m" % eN["rp"])

# ---- the per-stretch guard: warned / fallback, the stale first fix, and the two-fix position of a fallback stretch
LINE = [(j * 40, 28.0 * j, 0.0, 4.0) for j in range(8)]               # a straight walk east, 40 steps a stretch, exact fixes
HEADS = [0.0] * 280


def with_anchor(i, dx, dy, base=LINE):
    return [(a[0], a[1] + dx, a[2] + dy, a[3]) if k == i else a for k, a in enumerate(base)]


clean = wa.smooth_run(HEADS, LINE, origin=(LAT0, LON0))
check(len(clean["fallback"]) == 7 and not any(clean["fallback"]) and not any(clean["warned"]) and not clean["stale_open"],
      "guard: an exact walk has seven stretches and none falls back or is warned")
disp = wa.smooth_run(HEADS, with_anchor(3, 0.0, 80.0), origin=(LAT0, LON0))
check(disp["fallback"][2] and not disp["warned"][2] and disp["d2"][3] > wf.P["GATE_CHI2"],
      "guard: a fix 80 m off that the steps can explain is no warning, its innovation is %.0f, and the stretch that ends on it falls back" % disp["d2"][3])
f2 = disp["fb"][2]
check(len(f2) == 41 and math.hypot(f2[0][0] - LINE[2][1], f2[0][1] - LINE[2][2]) < 1e-9 and math.hypot(f2[-1][0] - LINE[3][1], f2[-1][1] - 80.0 - LINE[3][2]) < 1e-9,
      "guard: the fallback stretch is the two-fix path: 41 points, both ends on their fixes")
far = wa.smooth_run(HEADS, with_anchor(3, 0.0, 300.0), origin=(LAT0, LON0))
check(far["warned"][2] and not far["fallback"][2] and far["d2"][3] > wf.P["GATE_CHI2"],
      "guard: a fix 300 m off is more than 40 steps allow: the stretch is warned and the smoother's result stays (no fallback)")
stale = wa.smooth_run(HEADS, with_anchor(0, 0.0, 400.0), origin=(LAT0, LON0))
err0 = max(math.hypot(stale["x"][n] - 28.0 * n / 40.0, stale["y"][n]) for n in range(0, 41))
nostale = wa.smooth_run(HEADS, with_anchor(0, 0.0, 400.0), origin=(LAT0, LON0), _stale_pass=True)
err_ns = max(math.hypot(nostale["x"][n] - 28.0 * n / 40.0, nostale["y"][n]) for n in range(0, 41))
check(stale["stale_open"] and stale["warned"][0] and not stale["warned"][1] and err0 < 15.0 and err_ns > 100.0,
      "guard: a first fix 400 m off is taken as stale: the first stretch hangs on the second fix by its steps (worst %.1f m, against %.0f m without it)" % (err0, err_ns))
check(not wa.smooth_run(HEADS, with_anchor(2, 0.0, 400.0), origin=(LAT0, LON0))["stale_open"] and
      not wa.smooth_run(HEADS[:40], with_anchor(0, 0.0, 400.0, LINE[:2]), origin=(LAT0, LON0))["stale_open"],
      "guard: only the first fix of a run with at least three anchors can be stale (two anchors cannot say which is wrong)")
# the unit rules of _guard
a2 = [(0, 0.0, 0.0, 4.0), (10, 7.0, 0.0, 4.0)]
ok_pts = [(0.7 * i, 0.0) for i in range(11)]
nan_pts = list(ok_pts)
nan_pts[4] = (float("nan"), 0.0)
long_pts = [(4.0 * i, 0.0) for i in range(11)]
short_pts = [(0.05 * i, 0.0) for i in range(11)]
px_ = lambda pts: [v[0] for v in pts]
py_ = lambda pts: [v[1] for v in pts]
g_ok = wa._guard([0.0] * 10, a2, [0.0, 1.0], px_(ok_pts), py_(ok_pts), None)
g_nan = wa._guard([0.0] * 10, a2, [0.0, 1.0], px_(nan_pts), py_(nan_pts), None)
g_long = wa._guard([0.0] * 10, a2, [0.0, 1.0], px_(long_pts), py_(long_pts), None)
g_short = wa._guard([0.0] * 10, a2, [0.0, 1.0], px_(short_pts), py_(short_pts), None)
g_d2 = wa._guard([0.0] * 10, a2, [0.0, 99.0], px_(ok_pts), py_(ok_pts), None)
g_far = wa._guard([0.0] * 10, [(0, 0.0, 0.0, 4.0), (10, 900.0, 0.0, 4.0)], [0.0, 99.0], px_(ok_pts), py_(ok_pts), None)
g_lost = wa._guard([0.0] * 10, [(0, 0.0, 0.0, 4.0), (10, 60.0, 0.0, 4.0)], [0.0, 1.0], px_(ok_pts), py_(ok_pts), [0])
g_lost2 = wa._guard([0.0] * 10, [(0, 0.0, 0.0, 4.0), (10, 60.0, 0.0, 4.0)], [0.0, 1.0], px_(ok_pts), py_(ok_pts), [20])
check(g_ok[0] == [False] and g_nan[0] == [True] and g_long[0] == [True] and g_short[0] == [True],
      "guard: a stretch falls back when it is not finite, or longer than 3 times or shorter than a third of steps x STEP_DEF_M")
check(g_d2[0] == [True] and g_d2[1] == [False] and g_far[0] == [False] and g_far[1] == [True],
      "guard: innovation above the gate gives a fallback only when the fix is possible for the steps; if not it is a warning")
check(g_lost[1] == [True] and g_lost2[1] == [False], "guard: lost steps count in the warning bound (stretch_lost)")
lines = wa.stretch_points(disp, [(40 * j, 40 * j + 40) for j in range(7)], 2)
lat3, lon3 = wf.from_plane(LAT0, LON0, 28.0 * 3, 80.0)
check(len(lines) == 41 and wf.dist_m(lines[-1][0], lines[-1][1], lat3, lon3) < 0.01,
      "stretch_points: a fallback stretch gives the two-fix points, its last point is the closing fix")
ok_n = wa.node_estimate(disp, 20)
fb_n = wa.node_estimate(disp, 100)
check(ok_n["method"] == "rts" and ok_n["r"] > 0 and fb_n["method"] == "2" and fb_n["r"] is None and fb_n["rp"] is None and fb_n["ellp"] is None
      and fb_n["ell"] is None and fb_n["infl"] is None,
      "node_estimate: a photo on a fallback stretch gets the two-fix position, no radius and method '2'")

print("\n%d failed" % bad)
if bad:
    sys.stdout.flush()
    os._exit(1)
print("ALL PASS")
sys.stdout.flush()
os._exit(0)
