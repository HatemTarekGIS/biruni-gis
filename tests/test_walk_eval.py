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
    res = wf.fit_local(heads, b - a, None)
    if res["f"] != 1:
        continue
    fitted += 1
    worst = max(worst, max(abs(a + p - complex(s["x"], s["y"])) for p, s in zip(res["pts"], seg)))
check(fitted >= 15 and worst < 1e-6, "const preset: %d segments of 40 steps are recovered exactly (worst %.1e m)" % (fitted, worst))
z = wf.fit_local([s["h"] + off for s in steps[1:41]], complex(steps[40]["x"] - steps[0]["x"], steps[40]["y"] - steps[0]["y"]), None)["z"]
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
check(tab and all(k in tab[0] for k in ("steps", "forward", "adjusted")) and rep["modes"][1]["suggest"] is not None, "the table of error against steps since the last fix and the suggested R_OPEN / R_CLOSED are there")
pol = rep["modes"][3]
check(pol["policy_errors"] == 0 and pol["gps_on_pct"] is not None and pol["gps_on_pct"] < 100.0, "the policy replay: no internal error, GPS on %.1f%% of the time" % pol["gps_on_pct"])
check(rep["modes"][0]["length"] is not None and abs(rep["modes"][0]["length"]["error_pct"]) < 10.0, "the track length error is reported")
loop = sim.simulate(2, "drift", "loop")
rl = ev.evaluate("\n".join(loop["rows"]) + "\n", loop["truth"])
check(any(x["loop"] for x in rl["modes"]), "a walk that closes a loop reports the area error")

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
