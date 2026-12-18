"""gps/batforecast.py: the battery forecast from the BatteryLog, said only when the log can say it; and the vectors shared with
the Android app (tests/vectors/batforecast.json).

Run:  engine\\bin\\python-qgis.bat tests\\test_batforecast.py          (--write renews the vectors)
A port matches the vectors exactly in the integers and the flags, and to 0.01 in the rates and percentages.
"""
import json
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VEC = os.path.join(ROOT, "tests", "vectors", "batforecast.json")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
import biruni  # noqa: E402
print("biruni from", os.path.dirname(biruni.__file__))
from biruni.gps import batforecast as bf  # noqa: E402

P = bf.P
bad = 0
H, M = 3600000, 60000
NOW0 = 1_766_000_000_000
OLD = "wall_ms,elapsed_ms,charge_uah,level_pct,charging,state,gps_s,fixes,flushes,wakeups,why"
NEW = OLD + ",mode,steps,sens_s,wl_s,gps_on,rej,screen"


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def line(wall, el, uah, lvl, chg, mode=None):
    base = "%d,%d,%d,%d,%d,w,10,3,1,2,tick" % (wall, el, uah, lvl, chg)
    return base if mode is None else base + ",%s,100,5,0,1,0,0" % mode


def session(start, hours, rate, level0, mode, boot_el=0, every=10 * M, chg=0):
    """Lines every `every` ms for `hours`, the level falling at `rate` percent an hour."""
    out, t = [], 0
    while t <= hours * H:
        lvl = int(round(level0 - rate * t / H))
        out.append(line(start + t, boot_el + t, lvl * 40000, lvl, chg, mode))
        t += every
    return out


def log(lines, header=NEW):
    return header + "\n" + "\n".join(lines) + "\n"


def history(rate, days=4, hours=2.0, mode="1", end=NOW0, level_today=70, last_hours=None, last_rate=None):
    """Sessions of earlier days (a boot each) and a last one that ends 5 minutes before `end`."""
    lines = []
    for d in range(days - 1, 0, -1):
        lines += session(end - d * 24 * H - 3 * H, hours, rate, 90, mode, boot_el=d * 1000)
    lh = hours if last_hours is None else last_hours
    lr = rate if last_rate is None else last_rate
    start = end - 5 * M - int(lh * H)
    lines += session(start, lh, lr, level_today + lr * lh, mode, boot_el=777)
    return lines


def cases():
    out = []

    def add(name, text, now, end, **kw):
        r = bf.forecast(text, now, end, **kw)
        out.append({"name": name, "log": text, "now": now, "end": end, "kw": kw, "out": r})
        return r

    end = NOW0 + 4 * H
    full = log(history(6.0, last_hours=0.5))
    add("enough history", full, NOW0, end)
    add("history, shift ends later than the battery", full, NOW0, NOW0 + 20 * H)
    add("history, no shift end", full, NOW0, None)
    add("thin: one hour", log(history(6.0, days=1, hours=1.0)), NOW0, end)
    add("thin: one day", log(history(6.0, days=1, hours=3.5)), NOW0, end)
    add("thin: 10 pairs", log(history(6.0, days=2, hours=0.9, last_hours=0.9)), NOW0, end)
    add("another mode", full, NOW0, end, mode="live")
    add("today's rate replaces the history", log(history(6.0, last_hours=1.5, last_rate=12.0)), NOW0, end)
    add("less than 45 minutes today", log(history(6.0, last_hours=0.6, last_rate=12.0)), NOW0, end)
    add("charging now", log(history(6.0)[:-1] + [line(NOW0 - 5 * M, 777 + 2 * H, 3_000_000, 70, 1, "1")]), NOW0, end)
    add("old log, 11 columns", log([l.rsplit(",", 7)[0] for l in history(6.0)], header=OLD), NOW0, end)
    add("the last line is old", full, NOW0 + 2 * H, end)
    add("no rate (level flat)", log(history(0.0)), NOW0, end)
    add("garbage lines", log(["junk", "1,2", "a,b,c,d,e", "", ",,,,,,"] + history(6.0) + ["9,9,9,9", "x" * 100000]), NOW0, end)
    add("empty", "", NOW0, end)
    add("only the header", NEW + "\n", NOW0, end)
    prev = {"t": NOW0 - 10 * M, "empty_ms": bf.forecast(full, NOW0, end)["empty_ms"], "enough": True}
    add("repeat: too soon", full, NOW0, end, prev=prev)
    add("repeat: moved 25 minutes", full, NOW0, end, prev=dict(prev, t=NOW0 - 40 * M, empty_ms=prev["empty_ms"] + 25 * M))
    add("repeat: moved 10 minutes", full, NOW0, end, prev=dict(prev, t=NOW0 - 40 * M, empty_ms=prev["empty_ms"] + 10 * M))
    add("repeat: crossed the shift end", full, NOW0, end, prev=dict(prev, t=NOW0 - 40 * M, enough=False))
    add("a level given", full, NOW0, end, level=40)
    return out


full = log(history(6.0, last_hours=0.5))
now = json.loads(json.dumps({"params": P, "cases": cases()}))
if "--write" in sys.argv:
    os.makedirs(os.path.dirname(VEC), exist_ok=True)
    with open(VEC, "w", encoding="utf-8", newline="\n") as f:
        json.dump(now, f, separators=(",", ":"))
    print("vectors written")
with open(VEC, encoding="utf-8") as f:
    check(json.load(f) == now, "the rules still match the vectors the Android app is tested with")
C = {c["name"]: c["out"] for c in now["cases"]}

r = C["enough history"]
check(r is not None and r["src"] == "history" and abs(r["rate"] - 6.0) < 0.3 and r["mode"] == "1", "with enough history it speaks, at the rate the log shows (%s)" % (r and r["rate"]))
check(r["pairs"] >= 12 and r["hours"] >= 3.0, "and the history is at least 12 pairs and 3 hours (%d pairs, %.1f h)" % (r["pairs"], r["hours"]))
check(abs((r["empty_ms"] - NOW0) / H - 70 / r["rate"]) < 0.01, "it runs out at level / rate hours from now")
check(r["end_ms"] == NOW0 + 4 * H and r["enough"] is True, "against a shift end it says whether the battery lasts")
check(C["history, shift ends later than the battery"]["enough"] is False and C["history, shift ends later than the battery"]["level_at_end"] == 0.0, "a shift longer than the battery: not enough, level at the end 0")
check(r["enough"] is True and abs(r["level_at_end"] - (70 - r["rate"] * 4)) < 0.1, "a shift shorter than the battery: enough, with the level left")
check(C["history, no shift end"]["enough"] is None and C["history, no shift end"]["level_at_end"] is None, "without a shift end it only says when it runs out")
for k in ("thin: one hour", "thin: one day", "thin: 10 pairs", "another mode", "charging now", "old log, 11 columns", "the last line is old",
          "no rate (level flat)", "empty", "only the header"):
    check(C[k] is None, "says nothing: " + k)
check(C["garbage lines"] is not None and C["garbage lines"]["rate"] == r["rate"], "garbage lines in the log are skipped, the rest is read")
t = C["today's rate replaces the history"]
check(t["src"] == "today" and abs(t["rate"] - 12.0) < 0.6, "after 45 minutes the present run's own rate replaces the history (%s)" % t["rate"])
check(C["less than 45 minutes today"]["src"] == "history", "before 45 minutes the history is used")
check(C["repeat: too soon"]["say"] is False and C["repeat: moved 10 minutes"]["say"] is False, "no repeat: too soon, or moved less than 20 minutes")
check(C["repeat: moved 25 minutes"]["say"] is True and C["repeat: crossed the shift end"]["say"] is True and r["say"] is True,
      "repeat: first time, moved 20 minutes or more, or the shift end crossed (at most every 30 minutes)")
check(C["a level given"]["empty_ms"] < r["empty_ms"], "a level given replaces the log's last level")

# pairs
rows = bf.parse_log(log(history(6.0)))
pp = bf.pairs(rows, "1")
check(all(P["PAIR_MIN_MS"] <= p["dt"] <= P["PAIR_MAX_MS"] for p in pp), "pairs are 4 to 30 minutes apart")
mix = [line(NOW0, 1000, 1, 90, 0, "1"), line(NOW0 + 10 * M, 1000 + 10 * M, 1, 89, 0, "5"), line(NOW0 + 20 * M, 1000 + 20 * M, 1, 88, 0, "5"),
       line(NOW0 + 30 * M, 1000 + 30 * M, 1, 87, 1, "5"), line(NOW0 + 40 * M, 50, 1, 86, 0, "5"), line(NOW0 + 50 * M, 50 + 10 * M, 1, 85, 0, "5"),
       line(NOW0 + 55 * M, 50 + 15 * M, 1, 86, 0, "5"), line(NOW0 + 90 * M, 50 + 50 * M, 1, 80, 0, "5")]
pm = bf.pairs(bf.parse_log(log(mix)), "5")
check([(p["i"], p["j"]) for p in pm] == [(1, 2), (4, 5)], "pairs break at a mode change, at charging, at a reboot; a rise or 35 minutes are no pair: %s" % [(p["i"], p["j"]) for p in pm])
dense = [line(NOW0 + k * M, k * M, 1, 100 - k // 5, 0, "1") for k in range(0, 40)]
pd = bf.pairs(bf.parse_log(log(dense)), "1")
check(len(pd) >= 7 and all(P["PAIR_MIN_MS"] <= p["dt"] <= P["PAIR_MAX_MS"] for p in pd), "lines a minute apart still make pairs, from the first line four minutes later (%d)" % len(pd))
check(bf.parse_log(None) == [] and bf.parse_log(5) == [] and bf.forecast(None, NOW0) is None and bf.forecast(full, "x") is None
      and bf.forecast(full, float("nan")) is None and bf.forecast(full, True) is None, "hostile input: nothing, no exception")
rng = random.Random(2)
ok = True
for _ in range(300):
    junk = "\n".join(",".join(rng.choice(["", "x", "-1", "1e999", "nan", "7", "100", "12345678901234567890"]) for _ in range(rng.randrange(1, 20))) for _ in range(rng.randrange(0, 30)))
    try:
        bf.forecast(junk, NOW0, NOW0 + H)
        bf.mah_per_hour(junk)
    except Exception:
        ok = False
check(ok, "300 random junk logs never raise")
mah = bf.mah_per_hour(log(history(6.0)))
check("1" in mah and mah["1"]["mah_h"] > 0, "mAh per hour per mode from the charge counter (for the evaluator)")

print("\n%d failed" % bad)
if bad:
    sys.stdout.flush()
    os._exit(1)
print("ALL PASS")
sys.stdout.flush()
os._exit(0)
