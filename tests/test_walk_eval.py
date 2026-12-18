"""scripts/walk_sim.py and scripts/walk_eval.py: the simulator's truth is recovered by the fit, a walk with drift is better after
adjustment than before it, the recorder format of the phone is read as written, and a malformed or huge file does not break
the evaluator.

Run:  engine\\bin\\python-qgis.bat tests\\test_walk_eval.py
"""
import importlib.util
import io
import json
import math
import os
import random
import sys
import tempfile
import time
from contextlib import redirect_stdout

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sim = load("walk_sim", "scripts/walk_sim.py")
ev = load("walk_eval", "scripts/walk_eval.py")
wf = ev.wf
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


# ---- the fit recovers a constant step length and a constant heading offset exactly
r = sim.simulate(3, "const", "walk")
steps, off = r["truth"]["steps"], math.radians(r["truth"]["offset_deg"])
worst, fitted = 0.0, 0
for i in range(0, len(steps) - 60, 45):
    seg = steps[i:i + 41]
    a, b = complex(seg[0]["x"], seg[0]["y"]), complex(seg[-1]["x"], seg[-1]["y"])
    heads = [s["h"] + off for s in seg[1:]]            # what the phone measures: the true heading plus the offset
    res = wf.fit_local(heads, b - a)
    if res["f"] != 1:
        continue
    fitted += 1
    worst = max(worst, max(abs(a + p - complex(s["x"], s["y"])) for p, s in zip(res["pts"], seg)))
check(fitted >= 15 and worst < 1e-6, "const preset: %d segments of 40 steps are recovered exactly (worst %.1e m)" % (fitted, worst))
z = wf.fit_local([s["h"] + off for s in steps[1:41]], complex(steps[40]["x"] - steps[0]["x"], steps[40]["y"] - steps[0]["y"]))["z"]
check(abs(abs(z) - 0.62) < 1e-9, "and the fitted step length is the simulated one (%.6f m)" % abs(z))

# ---- through the whole chain: sim -> recorder text -> eval
text = "\n".join(sim.simulate(5, "const", "walk")["rows"]) + "\n"
rep = ev.evaluate(text, sim.simulate(5, "const", "walk")["truth"])
check(rep["error"] is None and len(rep["modes"]) == 4, "a clean recording gives four replays: 30 s, 60 s, 120 s, the policy")
m = rep["modes"]
check(all(x["adjusted"] is not None and x["adjusted"]["p95"] < 3.0 for x in m), "clean walk, exact truth: the adjusted path is within a few metres in every replay (quantised headings, 1.4 degrees)")
check(all(x["segments"]["unfitted"] == 0 for x in m), "no segment of a clean walk is left unfitted")

# ---- drift: smaller error after adjustment than before it
better = 0
rows = []
for seed in (1, 2, 3):
    rec = sim.simulate(seed, "drift", "walk")
    rep = ev.evaluate("\n".join(rec["rows"]) + "\n", rec["truth"])
    for x in rep["modes"]:
        if x["forward"] and x["adjusted"]:
            rows.append((x["label"], x["forward"]["median"], x["adjusted"]["median"]))
            better += x["adjusted"]["median"] < x["forward"]["median"]
check(len(rows) >= 9 and better == len(rows), "drift walks: the adjusted median error is below the forward one in all %d replays" % len(rows))
rec = sim.simulate(1, "drift", "walk")
rep = ev.evaluate("\n".join(rec["rows"]) + "\n", rec["truth"])
tab = rep["modes"][1]["table"]
check(tab and all(k in tab[0] for k in ("steps", "forward", "adjusted")) and "suggest" not in rep["modes"][1],
      "the table of error against steps since the last fix is there, and no R_OPEN / R_CLOSED is suggested any more (the run is adjusted as a whole)")
pol = rep["modes"][3]
check(pol["policy_errors"] == 0 and pol["gps_on_pct"] is not None and pol["gps_on_pct"] < 100.0, "the policy replay: no internal error, GPS on %.1f%% of the time" % pol["gps_on_pct"])
check(rep["modes"][0]["length"] is not None and abs(rep["modes"][0]["length"]["error_pct"]) < 10.0, "the track length error is reported")
loop = sim.simulate(2, "drift", "loop")
rl = ev.evaluate("\n".join(loop["rows"]) + "\n", loop["truth"])
check(any(x["loop"] for x in rl["modes"]), "a walk that closes a loop reports the area error")

# ---- the old block of the report is unchanged: the frozen old fit and policy (scripts/walk_oldfit.py, walk_oldpolicy.py) give the
# numbers the evaluator printed before the walk traverse was rebuilt (measured on the unchanged code, three simulated recordings)
GOLDEN = {
    (2, "drift", "loop"): [
        ("fixes every 30 s", 4.35, 9.35, 3.29, 6.13, 29, 17.3, 28),
        ("fixes every 60 s", 5.68, 11.4, 4.06, 6.32, 15, 8.9, 14),
        ("fixes every 120 s", 12.16, 26.94, 3.46, 6.3, 8, 4.8, 7),
        ("the policy decides", 5.0, 7.7, 3.49, 5.72, 19, 2.3, 18),
    ],
    (1, "drift", "walk"): [
        ("fixes every 30 s", 3.79, 8.14, 2.8, 5.9, 31, 17.2, 30),
        ("fixes every 60 s", 3.72, 9.16, 2.92, 6.67, 16, 8.9, 15),
        ("fixes every 120 s", 8.93, 13.77, 4.09, 8.89, 8, 4.4, 7),
        ("the policy decides", 4.83, 9.65, 3.04, 7.25, 24, 2.7, 22),
    ],
    (4, "rough", "mixed"): [
        ("fixes every 30 s", 7.12, 28.31, 4.6, 14.93, 38, 15.1, 26),
        ("fixes every 60 s", 9.12, 34.18, 5.63, 19.74, 20, 7.9, 13),
        ("fixes every 120 s", 16.27, 34.42, 6.72, 64.45, 11, 4.4, 6),
        ("the policy decides", 8.37, 25.05, 3.82, 13.78, 82, 14.3, 20),
    ],
}
for (sd, pre, legs), want in GOLDEN.items():
    rr0 = sim.simulate(sd, pre, legs)
    rp0 = ev.evaluate("\n".join(rr0["rows"]) + "\n", rr0["truth"])
    got = [(x["label"], x["forward"]["median"], x["forward"]["p95"], x["adjusted"]["median"], x["adjusted"]["p95"], x["fixes"], x["gps_on_pct"],
            x["segments"]["fitted"]) for x in rp0["modes"]]
    check(got == want, "old block unchanged on the %s/%s recording (seed %d): %d replays, forward and adjusted medians and p95, fixes, GPS share, fitted segments" % (
        pre, legs, sd, len(got)))
    check("compare_error" not in rp0, "the new comparison runs on the %s/%s recording without an error" % (pre, legs))

# ---- the new comparison: every method at every cadence
METHODS = ("line", "old_forward", "old_adjusted", "win", "rts", "drawn")
rec = sim.simulate(1, "drift", "walk")
rep = ev.evaluate("\n".join(rec["rows"]) + "\n", rec["truth"])
cmp_ = rep["compare"]
check(sorted(cmp_) == ["120", "30", "60", "policy"] and all(all(mm in cmp_[c] for mm in METHODS) for c in cmp_),
      "the comparison has line, old_forward, old_adjusted, win, rts and drawn at 30 s, 60 s, 120 s and the policy")
check(all(cmp_[c][mm] is not None and cmp_[c][mm]["median"] is not None for c in cmp_ for mm in ("line", "old_adjusted", "rts", "drawn")),
      "line, old_adjusted, rts and drawn have an error summary in every cadence")
check(all(cmp_[c]["rts"]["with_ellipse"] > 0.9 and cmp_[c]["rts"]["inside_raw"] is not None and cmp_[c]["rts"]["mean_radius_printed"] > 0.0 for c in cmp_),
      "rts carries its ellipse: share with an ellipse, share of truth inside the raw one and the printed one, mean printed radius")
txt = ev.text_report(rep)
check("old_adjusted" in txt and "rts - old_adjusted" in txt and "diagnostics:" in txt, "the text report prints the old block, the new methods and their differences")
check(json.loads(json.dumps(rep)) == rep, "the comparison is JSON")
# the plan's acceptance line: on the drift preset the rts median is not above the old_adjusted median at 30 s, 60 s and the policy,
# and not more than 15% above it at 120 s (three seeds each)
worse, rows_r = 0, []
for seed in (1, 2, 3):
    rc = sim.simulate(seed, "drift", "walk")
    rpc = ev.evaluate("\n".join(rc["rows"]) + "\n", rc["truth"])
    for cad in ("30", "60", "120", "policy"):
        a_, b_ = rpc["compare"][cad]["rts"]["median"], rpc["compare"][cad]["old_adjusted"]["median"]
        rows_r.append((seed, cad, a_, b_))
        worse += a_ > (1.15 * b_ if cad == "120" else b_)
print("     rts / old_adjusted median (seed, cadence): " + "; ".join("%d %s %.2f / %.2f" % r_ for r_ in rows_r))
check(worse == 0, "drift preset: the rts median is not above the old_adjusted median at 30 s, 60 s and the policy, and within 15%% of it at 120 s, in all %d replays (%d are above)" % (len(rows_r), worse))

# ---- what the office would draw (`drawn`), at the policy cadence, on every preset: per replay the median is at most 1.15 times
# and the p95 at most 1.5 times those of old_adjusted (the old rules), and the stretches are counted as line / smoothed / fallback
over, rows_d = [], []
for pre, legs in (("const", "walk"), ("clean", "loop"), ("drift", "walk"), ("drift", "mixed"), ("rough", "mixed")):
    for seed in (1, 2, 3):
        rd = sim.simulate(seed, pre, legs)
        rpd = ev.evaluate("\n".join(rd["rows"]) + "\n", rd["truth"])
        c_ = rpd["compare"]["policy"]
        d_, o_ = c_["drawn"], c_["old_adjusted"]
        sh_ = rpd["diagnostics"]["policy"]["drawn_stretches"]
        rows_d.append("%s/%s %d: %.2f [%.2f] vs %.2f [%.2f], fallback %d of %d" % (pre, legs, seed, d_["median"], d_["p95"], o_["median"], o_["p95"],
                                                                                sh_["fallback"], sum(sh_.values())))
        if not (d_["median"] <= 1.15 * o_["median"] and d_["p95"] <= 1.5 * o_["p95"]) or "compare_error" in rpd:
            over.append("%s/%s seed %d" % (pre, legs, seed))
print("     drawn median [p95] vs old_adjusted, policy cadence: " + "; ".join(rows_d))
check(not over, "drawn at the policy cadence: median within 1.15 x and p95 within 1.5 x of old_adjusted in all 15 replays (over: %s)" % (over or "none"))
check(set(rpd["diagnostics"]["policy"]["drawn_stretches"]) == {"line", "smoothed", "fallback"}, "the diagnostics count the drawn stretches as line, smoothed and fallback")
# at a fixed cadence a closing fix the steps cannot explain ends the run (the nearest thing to a ride there)
rr_ = sim.simulate(1, "rough", "mixed")
prep_ = ev.prepare(ev.parse_recording("\n".join(rr_["rows"]) + "\n"), rr_["truth"])
fixed_ = ev._new_cadence(prep_, 120, 5.0)["segs"]
rides_ = [x for x in fixed_ if x.get("why") == "ride"]
check(len(rides_) >= 1 and len(ev.wa.chain_runs(fixed_)) >= 2, "a 120 s replay of the rough walk closes the stretch of the ride with a reason (%d), so no run goes across it" % len(rides_))

# ---- the rough walk: jumps, poor sky, a ride, standing: the policy copes
rough = sim.simulate(4, "rough", "mixed")
rr = ev.evaluate("\n".join(rough["rows"]) + "\n", rough["truth"])
check(rr["error"] is None and rr["modes"][3]["policy_errors"] == 0, "the rough walk (jumps, poor sky, a ride, standing) is replayed without error")
check(rr["modes"][3]["rejected"] >= 0 and rr["modes"][3]["items"] > 0, "and it queues items (%d, %d fixes rejected)" % (rr["modes"][3]["items"], rr["modes"][3]["rejected"]))
txt = ev.text_report(rr)
check("sensor: step_detector" in txt and "accelerometer | none" in txt, "the report prints the sensor inventory")
check(json.loads(json.dumps(rr)) == rr, "the report is JSON")

# ---- the phone's recorder format, exactly as WalkRecorder.kt writes it
SAMPLE = "\n".join([
    "#biruni-walkrec 1",
    "#sensors step_detector|Step Detector|AOSP|0|0|300|0.1;step_counter|Step Counter|AOSP|0|0|0|0.1;game_rotation_vector|Game RV|AOSP|0|0|200|0.5;significant_motion|SigMo|AOSP|1|0|0|0.1;accelerometer|none",
    "G,1000000000,1766000000500,24.7000000,46.7000000,4.3,1.20,0.50,35.0,610.5,1766000000000",
    "R,1000000000,0.50000,0.50000,0.50000,0.50000",
    "S,1100000000",
    "C,1100000000,4001",
    "G,2000000000,1766000001500,24.7000100,46.7000100,,,,,,",
    "M,2500000000",
    "B,3000000000,-1,87",
    "B,3500000000,2950000,-1",
    "R,3000000000,0.50010,0.49990,0.50000,0.50000",
    "S,3100000000",
    "G,3000000000,1766000002500,24.7000200,46.7000200,5.0,1.30,0.50,36.0,611.0,",
    "S,2900000000",           # out of order
    "G,4000000000,xx,24.7,46.7,5.0",
    "S,abc",
    "R,4000000000,0.5,0.5,0.5",
    "Z,1,2,3",
    "S,4100000000,extra,fields",
    "G,5000000000,1766000004500,24.70003",   # cut at the end of the file, without a newline
])
rec = ev.parse_recording(SAMPLE)
check(len(rec["G"]) == 3 and len(rec["S"]) == 3 and len(rec["C"]) == 1 and len(rec["R"]) == 2 and len(rec["M"]) == 1 and len(rec["B"]) == 2,
      "the phone's own format is read: %d G, %d S, %d C, %d R, %d M, %d B" % (len(rec["G"]), len(rec["S"]), len(rec["C"]), len(rec["R"]), len(rec["M"]), len(rec["B"])))
check(rec["bad"] >= 5 and [g[0] for g in rec["G"]] == [0.0, 1000.0, 2000.0], "unreadable and cut lines are counted and skipped; time starts at the first row")
check(rec["G"][1][4] == ev.P["ACC_OK_M"] and rec["G"][1][5] is None and rec["G"][0][4] == 4.3 and rec["G"][0][5] == 1.2,
      "empty fields are 'not given': no accuracy counts as ACC_OK_M exactly, no speed is None")
check(rec["S"] == sorted(rec["S"]), "out of order rows are put in order")
check([s["kind"] for s in rec["sensors"]] == ["step_detector", "step_counter", "game_rotation_vector", "significant_motion", "accelerometer"]
      and rec["sensors"][4]["name"] == "none" and rec["sensors"][0]["fifo_max"] == "300", "the sensor inventory line is parsed")
out = io.StringIO()
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "rec.txt")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(sim.simulate(2, "drift", "walk")["rows"]) + "\n")
    with redirect_stdout(out):
        code = ev.main([path])
    check(code == 0 and "== the policy decides" in out.getvalue() and "sensor: step_detector" in out.getvalue(), "the command line prints the text report")
    out = io.StringIO()
    with redirect_stdout(out):
        code = ev.main([path, "--json"])
    check(code == 0 and json.loads(out.getvalue())["modes"][3]["label"] == "the policy decides", "and --json prints JSON")
    out = io.StringIO()
    with redirect_stdout(out):
        code = ev.main([os.path.join(tmp, "nothing.txt")])
    check(code == 2, "a file that is not there is an error message, not a traceback")
    with open(os.path.join(tmp, "bat.csv"), "w", encoding="utf-8") as f:
        f.write("\n".join(["wall_ms,elapsed_ms,charge_uah,level_pct,charging,state,gps_s,fixes,flushes,wakeups,why,mode,steps,sens_s,wl_s,gps_on,rej,screen"] +
                          ["%d,%d,%d,%d,0,w,1,1,1,1,tick,%s,0,0,0,0,0,0" % (1766000000000 + k * 600000, k * 600000, 3000000 - k * 25000, 90 - k // 4, "1" if k < 20 else "walk") for k in range(40)]))
    out = io.StringIO()
    with redirect_stdout(out):
        code = ev.main([path, "--battery", os.path.join(tmp, "bat.csv")])
    check("mAh per hour" in out.getvalue() and "mode walk" in out.getvalue() and "mode 1 " in out.getvalue(), "--battery adds the mAh per hour of each mode")

# ---- a malformed or huge file
rng = random.Random(8)
for name, junk in [("empty", ""), ("binary", "".join(chr(rng.randrange(0, 300)) for _ in range(5000))), ("only comments", "#a\n#b\n"),
                   ("no steps", "G,1000000000,1,24.7,46.7,5\nG,2000000000,2,24.7,46.7,5\n"), ("none", None), ("one fix", "G,1,1,24.7,46.7,5\n"),
                   ("nan and huge", "G,nan,1,24.7,46.7,5\nS,1e999\nR,1,2,3,4,5\nG,99999999999999999999999,1,24.7,46.7,5\nS,-5\n")]:
    try:
        rep = ev.evaluate(junk)
        ok = isinstance(rep, dict) and json.dumps(rep) is not None and ev.text_report(rep) is not None
    except Exception as e:
        ok = False
        print("   ", name, repr(e))
    check(ok, "evaluate copes with: " + name)
big = "\n".join(sim.simulate(1, "drift", "walk")["rows"][:3000]) + "\n" + "\n".join("S,%d" % (10 ** 9 + k) for k in range(300000)) + "\n"
t0 = time.time()
rep = ev.evaluate(big, max_seconds=600)
check(isinstance(rep, dict) and time.time() - t0 < 50, "a file with 300,000 rows is handled in %.1f s" % (time.time() - t0))
rows = ev.parse_recording("S,1000000000\n" * 2_100_000)
check(rows["capped"] and len(rows["S"]) <= ev.MAX_ROWS, "more than %d rows are capped" % ev.MAX_ROWS)
huge = "S,1000000000\n" * (ev.MAX_BYTES // 13 + 50000)
check(ev.parse_recording(huge)["capped"], "a file over 16 MB is cut at 16 MB")
check(ev.parse_recording("G,1000000000,1,24.7,46.7,5\nG,1000000000,1,24.7,46.7,5\nS,1000000000\nS,99999999999999\n", max_seconds=10)["capped"], "rows past max_seconds are dropped")

print("\n%d failed" % bad)
if bad:
    sys.stdout.flush()
    os._exit(1)
print("ALL PASS")
sys.stdout.flush()
os._exit(0)
