r"""fleet/alerts.py: the rules file (atomic, hostile content), WKT areas, one alert per event with hysteresis, cool-down,
the daily cap, the accuracy filter, late and replayed items (logged, never pop up), and the append-only log.

Run:  engine\bin\python-qgis.bat tests\test_fleet_alerts.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))

from biruni.fleet import alerts as A  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


DEV = "dev-aaaa-1111"
T0 = 1_800_000_000_000
MIN = 60_000


def pos(t, lat=30.0, lon=31.0, st="m", vm=None, acc=5.0, **kw):
    d = {"id": DEV, "name": "Truck 4", "lat": lat, "lon": lon, "t": t, "st": st, "acc": acc, "speed": 10.0, "sh": "Shift123"}
    if vm is not None:
        d["vm"] = vm
    d.update(kw)
    return d


def beat(t):
    return {"id": DEV, "k": "beat", "t": t, "st": "p", "bat": 0.8, "sh": "Shift123"}


def rules(**kw):
    r = A.sanitize_rules(None)
    for k, v in kw.items():
        r[k].update(v)
    return r


work = tempfile.mkdtemp(prefix="biruni_alerts_")
try:
    # ---- the rules file
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    check(A.load_rules(folder) == A.DEFAULT_RULES, "no file: the default rules, everything off")
    saved = A.save_rules(folder, {"speed": {"on": True, "kmh": 80}, "stop": {"on": True, "min": 20}, "silent": {"on": True}})
    check(A.load_rules(folder) == saved and saved["speed"] == {"on": True, "kmh": 80}, "saved and read back")
    check(not any(n.endswith(".tmp") for n in os.listdir(os.path.join(folder, "fleet"))), "no temporary file is left behind")
    p = A.rules_path(folder)
    for hostile in (b"\xff\xfe\x00junk", b"[1,2,3]", b'{"speed": "fast"}', b'{"speed": {"on": true, "kmh": -5}}',
                    b'{"stop": {"on": 1, "min": "x"}, "area": {"on": true, "wkt": "DROP TABLE"}}', b"{" * 5000, b"", b'"x"',
                    json.dumps({"speed": {"on": True, "kmh": 1e99}, "area": {"on": True, "wkt": "x" * 3_000_000}}).encode()):
        with open(p, "wb") as f:
            f.write(hostile)
        r = A.load_rules(folder)
        check(r["speed"]["kmh"] in range(10, 251) and r["stop"]["min"] in range(1, 1441) and r["area"]["on"] is False
              and r["speed"]["on"] in (True, False), f"hostile rules file {hostile[:24]!r} -> safe rules")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"speed": {"on": "yes"}, "silent": {"on": 1}}, f)
    r = A.load_rules(folder)
    check(r["speed"]["on"] is False and r["silent"]["on"] is False, "only a real true turns a rule on")
    big = os.path.join(folder, "fleet")
    with open(p, "wb") as f:
        f.write(b" " * (A.RULES_MAX_BYTES + 10))
    check(A.load_rules(folder) == A.DEFAULT_RULES, "a rules file past 4 MB is not read")
    check(A.plain("Ab\u202eCd\x00\n\tE" + "x" * 80) == ("Ab Cd E" + "x" * 80)[:40], "plain(): control and direction characters become spaces, at most 40")
    check("\u202e" not in A.plain("a\u202eb") and "\n" not in A.plain("a\nb"), "plain(): direction override and newline gone")

    # ---- WKT
    SQ = "POLYGON((31.0 30.0, 31.01 30.0, 31.01 30.01, 31.0 30.01, 31.0 30.0))"
    area = A.Area.from_wkt(SQ)
    check(area is not None and area.inside(31.005, 30.005) and not area.inside(31.02, 30.005), "a square: inside and outside")
    check(abs(area.edge_m(31.005, 30.005) - 482.0) < 10, f"the middle is 482 m from the nearest edge, the east-west one ({area.edge_m(31.005, 30.005):.0f})")
    holed = A.Area.from_wkt("POLYGON((0 0, 10 0, 10 10, 0 10, 0 0),(4 4, 6 4, 6 6, 4 6, 4 4))")
    check(holed.inside(1, 1) and not holed.inside(5, 5), "a hole is outside")
    multi = A.Area.from_wkt("MULTIPOLYGON(((0 0, 1 0, 1 1, 0 1, 0 0)),((5 5, 6 5, 6 6, 5 6, 5 5)))")
    check(multi.inside(0.5, 0.5) and multi.inside(5.5, 5.5) and not multi.inside(3, 3), "a multipolygon")
    for bad in ("", "POINT(1 2)", "POLYGON((1 2, 3 4))", "POLYGON((1 2, 3 4, 5 6", "POLYGON((a b, c d, e f))", "POLYGON((200 0, 1 1, 2 2, 200 0))",
                "POLYGON((1 2, 3 4, 5 6, 1 2)) trailing", None, 5, "POLYGON(" * 50, "POLYGON((" + "1 1," * 150_000 + "1 1))", "<script>"):
        check(A.parse_wkt(bad) is None, f"not an area: {str(bad)[:30]!r}")
    check(A.parse_wkt("polygon z ((1 2 0, 3 4 0, 5 6 0, 1 2 0))") is not None, "a lower-case Z polygon is read")

    # ---- speed: one alert per event, hysteresis, cool-down
    log = A.AlertLog(folder)
    eng = A.AlertEngine(log, rules(speed={"on": True, "kmh": 80}))
    out = []
    for i, v in enumerate((10, 25, 25, 25, 15, 25)):          # m/s: 36, 90, 90, 90, 54, 90 km/h
        out += eng.feed(pos(T0 + i * 5000, vm=v))
    check(len(out) == 1 and out[0]["kind"] == "speed" and out[0]["val"] == 90.0, f"90 km/h three times in a row: one alert ({len(out)})")
    check(out[0]["pop"] is True and out[0]["name"] == "Truck 4", "it pops up and carries the name")
    # fell below 90% of the limit and rose again, but the cool-down (5 min) holds
    out = eng.feed(pos(T0 + 60_000, vm=10)) + eng.feed(pos(T0 + 65_000, vm=25))
    check(out == [] and eng.suppressed == 2, f"the cool-down holds the later ones ({eng.suppressed})")
    out = eng.feed(pos(T0 + 6 * MIN, vm=10)) + eng.feed(pos(T0 + 6 * MIN + 5000, vm=25))
    check(len(out) == 1, "after the cool-down it alarms again")
    check(eng.feed(pos(T0 + 20 * MIN, vm=25, acc=80)) == [] and eng.feed(pos(T0 + 21 * MIN, vm=999)) == [], "accuracy worse than 50 m, or a damaged speed: ignored")
    day = A.utc_day(T0)
    rows = log.read([day])
    check(len(rows) == 2 and rows[0]["t"] > rows[1]["t"] and all(not r["seen"] for r in rows), "the log has both, newest first")
    check(log.mark_seen(rows[0]["id"], day) and log.read([day])[0]["seen"] is True and not log.read([day])[1]["seen"], "Seen is kept in the log")
    with open(os.path.join(folder, "fleet", f"alerts-{day}.jsonl"), "rb") as f:
        raw = f.read()
    check(raw.count(b"\n") == 3, "append-only: two alerts and the seen mark are three lines")

    # ---- late and replayed items never pop up
    eng2 = A.AlertEngine(None, rules(speed={"on": True, "kmh": 80}))
    eng2.feed(pos(T0 + 30 * MIN, vm=5))
    out = eng2.feed(pos(T0 + 5 * MIN, vm=25))
    check(len(out) == 1 and out[0]["late"] is True and out[0]["pop"] is False and out[0]["t"] == T0 + 5 * MIN,
          "an item 25 minutes behind: logged with its own time, no pop-up")
    out = eng2.feed(pos(T0 + 29 * MIN, vm=25))
    check(len(out) == 1 and out[0]["pop"] is True, "an item only 1 minute behind is still on time")
    eng3 = A.AlertEngine(None, rules(speed={"on": True, "kmh": 80}))
    out = eng3.feed(pos(T0, vm=25), replay=True)
    check(len(out) == 1 and out[0]["pop"] is False, "a replayed item is logged, no pop-up")
    log3 = A.AlertLog(os.path.join(work, "again"))
    e1 = A.AlertEngine(log3, rules(speed={"on": True, "kmh": 80}))
    e1.feed(pos(T0, vm=25))
    e2 = A.AlertEngine(log3, rules(speed={"on": True, "kmh": 80}))
    check(e2.feed(pos(T0, vm=25), replay=True) == [] and len(log3.read([day])) == 1, "replaying the same item after a restart makes no second alert")

    # ---- the daily cap
    log4 = A.AlertLog(os.path.join(work, "cap"))
    e4 = A.AlertEngine(log4, rules(speed={"on": True, "kmh": 80}))
    n = 0
    start = (T0 // 86_400_000) * 86_400_000
    for i in range(280):
        t = start + i * 5 * MIN
        n += len(e4.feed(pos(t, vm=5))) + len(e4.feed(pos(t + 1000, vm=25)))
    check(n == A.MAX_PER_DAY and e4.dropped > 0, f"at most {A.MAX_PER_DAY} alerts a day for one vehicle ({n}, dropped {e4.dropped})")
    other = dict(pos(start + 1000, vm=25), id="dev-bbbb-2222")
    check(len(e4.feed(other)) == 1, "another vehicle is not held back by it")

    # ---- long stop
    e5 = A.AlertEngine(None, rules(stop={"on": True, "min": 20}))
    got = []
    got += e5.feed(pos(T0, st="m"))
    got += e5.feed(pos(T0 + MIN, st="s"))
    got += e5.feed(pos(T0 + 3 * MIN, st="p"))
    for i in range(1, 6):
        got += e5.feed(beat(T0 + 3 * MIN + i * 15 * MIN))
    check(len(got) == 1 and got[0]["kind"] == "stop" and 20 <= got[0]["val"] < 36, f"a stop longer than 20 minutes: one alert at the confirming beat ({[g['val'] for g in got]})")
    got = e5.feed(pos(T0 + 120 * MIN, st="m")) + e5.feed(pos(T0 + 121 * MIN, st="s")) + e5.feed(beat(T0 + 150 * MIN))
    check(got == [] or got[0]["kind"] == "stop", "a new stop is counted from its own start")
    e6 = A.AlertEngine(None, rules(stop={"on": True, "min": 20}))
    got = e6.feed(pos(T0, st="s")) + e6.feed(pos(T0 + 10 * MIN, st="m")) + e6.feed(pos(T0 + 25 * MIN, st="m"))
    check(got == [], "moving again resets the stop")
    e7 = A.AlertEngine(None, rules(stop={"on": True, "min": 10}))
    e7.feed(pos(T0, st="s"))
    e7.feed({"id": DEV, "k": "shev", "t": T0 + 5 * MIN, "ev": "end", "sh": "Shift123"})
    check(e7.feed(pos(T0 + 30 * MIN, st="s")) == [], "the end of the shift is not a stop")

    # ---- silent phones
    e8 = A.AlertEngine(None, rules(silent={"on": True}))
    e8.feed(pos(T0))
    now = T0 + 10 * MIN
    view = {"dev": DEV, "status": "silent", "heard_s": 8 * 60.0, "name": "Truck 4"}
    got = e8.tick([view], now)
    check(len(got) == 1 and got[0]["kind"] == "silent" and got[0]["pop"] is True and got[0]["t"] == now - 8 * MIN, "a silent phone: one alert, at the last time it was heard")
    check(e8.tick([view], now + 1000) == [], "and not again every second")
    e8.feed(pos(now + 20_000))
    check(e8.tick([dict(view, status="moving", heard_s=1.0)], now + 21_000) == [], "it came back: nothing to say")
    old = dict(view, heard_s=5 * 3600.0)
    e9 = A.AlertEngine(None, rules(silent={"on": True}))
    e9.feed(pos(T0))
    got = e9.tick([old], now)
    check(len(got) == 1 and got[0]["pop"] is False, "silent for hours when Biruni looked: logged, no pop-up")
    e10 = A.AlertEngine(None, rules(silent={"on": False}))
    e10.feed(pos(T0))
    check(e10.tick([view], now) == [], "the rule is off: no alert")

    # ---- the allowed area
    r_area = rules(area={"on": True, "name": "Site", "wkt": SQ})
    e11 = A.AlertEngine(None, r_area)
    e11.set_rules(r_area)
    seq = []
    seq += e11.feed(pos(T0, 30.005, 31.005))                       # inside: silent
    seq += e11.feed(pos(T0 + 5000, 30.005, 31.0099995, acc=5))     # inside but 5 m from the edge: no change
    seq += e11.feed(pos(T0 + 10_000, 30.005, 31.0100100, acc=5))   # 1 m outside, accuracy 5 m: could be inside
    check(seq == [], "an exit the accuracy can explain is no exit")
    out = e11.feed(pos(T0 + 15_000, 30.005, 31.0102, acc=5))       # ~20 m outside
    check(len(out) == 1 and out[0]["kind"] == "area_out", "a sure exit: one alert")
    check(e11.feed(pos(T0 + 20_000, 30.005, 31.0105, acc=5)) == [], "still outside: nothing more")
    check(e11.feed(pos(T0 + 3 * MIN, 30.005, 31.0099, acc=40)) == [], "back near the edge with poor accuracy: no return yet")
    out = e11.feed(pos(T0 + 4 * MIN, 30.005, 31.005, acc=5))
    check(len(out) == 1 and out[0]["kind"] == "area_in", "back well inside: one return alert")
    e12 = A.AlertEngine(None, r_area)
    e12.set_rules(r_area)
    out = e12.feed(pos(T0, 30.5, 31.5))
    check(len(out) == 1 and out[0]["kind"] == "area_out", "first seen outside: one alert")
    e13 = A.AlertEngine(None, rules(area={"on": True, "name": "x", "wkt": "garbage"}))
    check(e13.rules["area"]["on"] is False and e13.feed(pos(T0, 30.5, 31.5)) == [], "an area that cannot be read turns the rule off")

    # ---- hostile items
    e14 = A.AlertEngine(A.AlertLog(os.path.join(work, "hostile")), rules(speed={"on": True, "kmh": 50}, stop={"on": True, "min": 1},
                                                                       silent={"on": True}, area={"on": True, "name": "x", "wkt": SQ}))
    e14.set_rules(e14.rules)
    for junk in (None, 5, "x", [], {}, {"id": "../../etc/passwd", "lat": 1, "lon": 1, "t": 5}, {"id": DEV}, {"id": DEV, "t": "x", "lat": 1, "lon": 1},
                 {"id": DEV, "t": float("nan"), "lat": 1, "lon": 1}, {"id": DEV, "t": T0, "lat": float("inf"), "lon": 1},
                 {"id": DEV, "t": T0, "lat": 30, "lon": 31, "vm": "99", "st": [], "acc": {}, "name": 5}):
        e14.feed(junk)
    out = e14.feed(pos(T0 + 1, vm=25, name="<b>x</b>\u202e\n" + "N" * 100))
    check(out and "\u202e" not in out[0]["name"] and "\n" not in out[0]["name"] and len(out[0]["name"]) <= 40, "a hostile name is plain and short in the alert")
    names = os.listdir(os.path.join(work, "hostile", "fleet"))
    check(all(n.startswith("alerts-") and n.endswith(".jsonl") for n in names), f"only alerts-<day>.jsonl is written ({names})")

    # ---- a damaged log is read around
    flog = os.path.join(work, "damaged")
    os.makedirs(os.path.join(flog, "fleet"))
    with open(os.path.join(flog, "fleet", f"alerts-{day}.jsonl"), "wb") as f:
        f.write(b'not json\n{"k":"a","id":"speed-dev-aaaa-1111-5","t":5,"dev":"dev-aaaa-1111","kind":"speed","val":1}\n'
                b'{"k":"a","id":"x","t":"no","dev":"dev-aaaa-1111","kind":"speed"}\n{"k":"a","id":"y","t":9,"dev":"../x","kind":"speed"}\n'
                b'{"k":"a","id":"z","t":9,"dev":"dev-aaaa-1111","kind":"nuke"}\n{"k":"a","id":"w","t":10,"dev":"dev-aaaa-1111","kind":"stop","name":"\\u202ex"}\n'
                b'\xff\xfe\n{"k":"seen","id":"w"}\n{"k":"a","id":"torn","t":1,"dev":"dev-aa')
    lg = A.AlertLog(flog)
    rows = lg.read([day])
    check([r["id"] for r in rows] == ["w", "speed-dev-aaaa-1111-5"] and rows[0]["seen"] and "\u202e" not in rows[0]["name"], f"damaged lines are skipped ({[r['id'] for r in rows]})")
    check(lg.append({"id": "speed-new", "t": T0, "dev": DEV, "kind": "speed", "name": "n", "val": 1.0}) and len(lg.read([A.utc_day(T0)])) >= 1, "a torn last line does not swallow the next one")
    check(not lg.mark_seen("../x" * 80, day) and not lg.mark_seen("a", "../../x"), "seen: a long id or a bad day is refused")

    # ---- retention follows the tracks
    old_day = "2020-01-01"
    with open(os.path.join(flog, "fleet", f"alerts-{old_day}.jsonl"), "w") as f:
        f.write("{}\n")
    with open(os.path.join(flog, "fleet", "rules.json"), "w") as f:
        f.write("{}")
    n = lg.purge(30)
    names = sorted(os.listdir(os.path.join(flog, "fleet")))
    check(n == 1 and f"alerts-{old_day}.jsonl" not in names and "rules.json" in names, f"the old day's alerts go with the old tracks, the rules stay ({names})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
