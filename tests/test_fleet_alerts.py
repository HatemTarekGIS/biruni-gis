r"""fleet/alerts.py: the rules file (atomic, hostile content), WKT areas, one alert per event with hysteresis, cool-down,
the daily cap, the accuracy filter, late and replayed items (logged, never pop up), and the append-only log.

Run:  engine\bin\python-qgis.bat tests\test_fleet_alerts.py
"""
import datetime as dt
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

print("plugin from", A.__file__)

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
    check(A.load_rules(folder) == saved and saved["speed"]["on"] and saved["speed"]["kmh"] == 80 and saved["speed"]["by_type"] == {}, "saved and read back")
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
    # ---- package B: the rules file keeps old files whole and ignores what is hostile in the new keys
    pold = A.rules_path(folder)
    with open(pold, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "speed": {"on": True, "kmh": 70}, "stop": {"on": True, "min": 12}, "silent": {"on": False},
                   "area": {"on": False, "name": "", "wkt": ""}}, f)
    old = A.load_rules(folder)
    check(old["speed"]["on"] and old["speed"]["kmh"] == 70 and old["stop"]["on"] and old["stop"]["min"] == 12, "an old rules.json keeps its values")
    check(old["hours"] == A.DEFAULT_RULES["hours"] and old["places"] == A.DEFAULT_RULES["places"] and old["speed"]["by_type"] == {}
          and old["stop"]["skip_places"] is False, "...and the new keys take their defaults")
    check(old["hours"]["days"] == [0, 1, 2, 3, 6] and old["hours"]["from"] == 480 and old["hours"]["to"] == 1020 and old["hours"]["on"] is False,
          "the default week is Sunday to Thursday, 08:00 to 17:00, off")
    check(A.load_rules(folder) == A.save_rules(folder, old) == A.load_rules(folder), "an old file saved again reads back the same")
    for hostile in ({"hours": {"on": 1, "days": "all", "from": "x", "to": None}}, {"hours": {"on": True, "days": [9, -1, "x", True, 1.5, None]}},
                    {"hours": {"on": True, "from": 600, "to": 600}}, {"hours": {"on": True, "from": 1e99, "to": -4}}, {"hours": []},
                    {"speed": {"on": True, "by_type": {"truck": 1e9, "spaceship": 50, "car": "x", "bus": True, "pickup": -3}}},
                    {"speed": {"by_type": [1, 2]}}, {"stop": {"skip_places": "yes"}}, {"places": {"on": "true", "dwell_s": -1}},
                    {"places": {"on": True, "dwell_s": 1e12}}, {"places": 5}):
        r = A.sanitize_rules(hostile)
        h = r["hours"]
        check(h["days"] and all(isinstance(d, int) and 0 <= d <= 6 for d in h["days"]) and 0 <= h["from"] < 1440 and 0 <= h["to"] < 1440
              and h["from"] != h["to"] and r["speed"]["by_type"] == {} and r["stop"]["skip_places"] is False
              and 0 <= r["places"]["dwell_s"] <= 900 and (r["places"]["on"] is False or hostile.get("places", {}).get("on") is True)
              and (h["on"] is False or hostile["hours"].get("on") is True), f"hostile new keys -> safe rules {str(hostile)[:50]}")
    r = A.sanitize_rules({"hours": {"on": True, "days": [4, 4, 0, 99], "from": 540.4, "to": 600}, "speed": {"by_type": {"truck": 60.4, "car": 5, "bus": 300}}})
    check(r["hours"]["days"] == [0, 4] and r["hours"]["from"] == 540 and r["speed"]["by_type"] == {"truck": 60}, "days are unique and sorted; a type limit outside 10..250 is dropped")

    # ---- speed limits per vehicle type
    TRUCK, VAN = "dev-truck-001", "dev-pickup-02"
    e20 = A.AlertEngine(None, rules(speed={"on": True, "kmh": 90, "by_type": {"truck": 60}}))
    e20.set_types({TRUCK: "truck", VAN: {"type": "pickup", "color": "#112233"}, "bad-bad-bad-1": "spaceship", "../x": "truck"})
    check(set(e20.types) == {TRUCK, VAN}, "set_types takes {dev: type} or {dev: {type, color}} and drops unknown types and bad ids")
    out = e20.feed(dict(pos(T0, vm=20), id=TRUCK))          # 72 km/h
    check(len(out) == 1 and out[0]["kind"] == "speed", "a truck at 72 km/h is over its own limit of 60")
    check(e20.feed(dict(pos(T0, vm=20), id=VAN)) == [], "a pickup has no limit of its own: the general 90 applies")
    check(e20.feed(dict(pos(T0, vm=20), id="dev-nothing-1")) == [], "a vehicle whose type is not set follows the general limit")
    out = e20.feed(dict(pos(T0 + MIN, vm=26), id=VAN))      # 93.6 km/h
    check(len(out) == 1, "...and is warned above it")
    e20.set_types({})
    check(e20.feed(dict(pos(T0 + 10 * MIN, vm=20), id=TRUCK)) == [], "the truck's type was taken away: the general limit again")
    e21 = A.AlertEngine(None, rules(speed={"on": True, "kmh": 60, "by_type": {"bus": 100}}))
    e21.set_types({TRUCK: "bus"})
    check(e21.feed(dict(pos(T0, vm=20), id=TRUCK)) == [] and len(e21.feed(dict(pos(T0 + MIN, vm=30), id=TRUCK))) == 1,
          "a type's limit can also be higher than the general one")
    e22 = A.AlertEngine(None, rules(speed={"on": False, "kmh": 60, "by_type": {"truck": 30}}))
    e22.set_types({TRUCK: "truck"})
    check(e22.feed(dict(pos(T0, vm=20), id=TRUCK)) == [], "the speed rule being off silences the per-type limits too")

    # ---- working hours
    UTC = dt.timezone.utc

    def at(y, mo, d, h, mi=0, s=0):
        return int(dt.datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp() * 1000)

    def drive(eng, t0, n=5, step_s=10, lon0=31.0, **kw):
        out = []
        for i in range(n):
            out += eng.feed(pos(t0 + i * step_s * 1000, lon=lon0 + i * 0.0004, st="m", **kw))
        return out

    check(dt.datetime(2027, 1, 15, tzinfo=UTC).weekday() == 4, "(2027-01-15 is a Friday)")
    eh = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    out = drive(eh, at(2027, 1, 15, 10))
    check(len(out) == 1 and out[0]["kind"] == "off_hours" and out[0]["pop"] is True and "lat" in out[0], f"driving on a Friday: one off-hours alert for five moving fixes ({len(out)})")
    check(out[0]["t"] == at(2027, 1, 15, 10, 0, 10), "...raised at the second moving fix")
    eh = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    out = drive(eh, at(2027, 1, 14, 22))
    check(len(out) == 1, "Thursday at 22:00 is after the working hours")
    eh = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    check(len(drive(eh, at(2027, 1, 14, 7, 30))) == 1, "Thursday 07:30 is before the working hours")
    check(drive(A.AlertEngine(None, rules(hours={"on": True}), tz=UTC), at(2027, 1, 14, 10)) == [], "Thursday 10:00 is working time: nothing")
    check(drive(A.AlertEngine(None, rules(hours={"on": True}), tz=UTC), at(2027, 1, 17, 10)) == [], "Sunday 10:00 is working time (the week is Sunday to Thursday)")
    check(drive(A.AlertEngine(None, rules(hours={"on": True}), tz=UTC), at(2027, 1, 14, 17, 0)) != [], "17:00 sharp is already outside (the end is not included)")
    check(drive(A.AlertEngine(None, rules(hours={"on": False}), tz=UTC), at(2027, 1, 15, 10)) == [], "the rule is off: nothing")
    tz2 = dt.timezone(dt.timedelta(hours=2))
    check(drive(A.AlertEngine(None, rules(hours={"on": True}), tz=UTC), at(2027, 1, 14, 6, 30)) != []
          and drive(A.AlertEngine(None, rules(hours={"on": True}), tz=tz2), at(2027, 1, 14, 6, 30)) == [],
          "the clock is the local one: 06:30 UTC is 08:30 two hours east, inside the hours")
    # one alert per movement episode, a new one only after a stop and the cool-down
    eh = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    t = at(2027, 1, 15, 20)
    out = drive(eh, t, n=6)
    out += eh.feed(pos(t + 70_000, lon=31.003, st="s")) + eh.feed(pos(t + 80_000, lon=31.003, st="s"))
    out += drive(eh, t + 5 * MIN, n=4, lon0=31.01)
    check(len(out) == 1 and eh.suppressed >= 1, f"moving again 5 minutes later is the same night's cool-down ({len(out)}, suppressed {eh.suppressed})")
    out = eh.feed(pos(t + 10 * MIN, lon=31.02, st="s")) + drive(eh, t + 40 * MIN, n=4, lon0=31.03)
    check(len(out) == 1 and out[0]["t"] > t + 40 * MIN, "after a stop and 30 minutes there is a new alert")
    # jitter: a stopped phone that flickers to "moving" for one fix, or moves a few metres
    eh = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    t = at(2027, 1, 15, 23)
    got = []
    for i in range(30):
        st = "m" if i % 3 == 1 else "s"
        got += eh.feed(pos(t + i * 15_000, lon=31.0 + (i % 2) * 0.00002, st=st))
    check(got == [], "one moving fix between stopped ones, a few metres of wander: no alert")
    got = []
    for i in range(6):
        got += eh.feed(pos(t + (40 + i) * 15_000, lon=31.0 + (i % 2) * 0.00005, st="m"))
    check(got == [], "several moving fixes that stay within 25 metres of where they began: no alert")
    got = eh.feed(pos(t + 60 * 15_000, lon=31.0006, st="m"))
    check(len(got) == 1, "then a real displacement counts")
    # late, replayed, hostile
    eh = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    out = drive(eh, at(2027, 1, 15, 21), n=3)
    check(len(out) == 1, "(an episode)")
    er = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    out = []
    for i in range(3):
        out += er.feed(pos(at(2027, 1, 15, 21) + i * 10_000, lon=31.0 + i * 0.0004, st="m"), replay=True)
    check(len(out) == 1 and out[0]["pop"] is False, "a replayed item raises the alert without a pop-up")
    el = A.AlertEngine(None, rules(hours={"on": True}), tz=UTC)
    el.feed(pos(at(2027, 1, 15, 21, 40), st="s"))
    out = el.feed(pos(at(2027, 1, 15, 21, 0), lon=31.0, st="m")) + el.feed(pos(at(2027, 1, 15, 21, 1), lon=31.01, st="m"))
    check(out == [], "an item far behind the newest one never starts an episode")
    # a shift through midnight
    en = A.AlertEngine(None, rules(hours={"on": True, "days": [0, 1, 2, 3, 6], "from": 22 * 60, "to": 6 * 60}), tz=UTC)
    check(drive(en, at(2027, 1, 14, 23)) == [] and drive(A.AlertEngine(None, rules(hours={"on": True, "days": [0, 1, 2, 3, 6], "from": 22 * 60, "to": 6 * 60}), tz=UTC),
                                                         at(2027, 1, 15, 3)) == [], "a night shift 22:00-06:00: Thursday 23:00 and Friday 03:00 (Thursday's shift) are inside")
    check(len(drive(A.AlertEngine(None, rules(hours={"on": True, "days": [0, 1, 2, 3, 6], "from": 22 * 60, "to": 6 * 60}), tz=UTC), at(2027, 1, 15, 23))) == 1
          and len(drive(A.AlertEngine(None, rules(hours={"on": True, "days": [0, 1, 2, 3, 6], "from": 22 * 60, "to": 6 * 60}), tz=UTC), at(2027, 1, 14, 12))) == 1,
          "...Friday 23:00 (no Friday shift) and Thursday noon are outside")
    # set_rules: turning the rule on in the middle of a drive starts a fresh episode
    eh = A.AlertEngine(None, rules(hours={"on": False}), tz=UTC)
    drive(eh, at(2027, 1, 15, 21), n=4)
    eh.set_rules(rules(hours={"on": True}))
    check(len(drive(eh, at(2027, 1, 15, 21, 5), n=3)) == 1, "the rule switched on while driving: it speaks at the next two moving fixes")
    # the log carries the kind
    lgh = A.AlertLog(os.path.join(work, "hours"))
    eh = A.AlertEngine(lgh, rules(hours={"on": True}), tz=UTC)
    drive(eh, at(2027, 1, 15, 21), n=3)
    rows = lgh.read([A.utc_day(at(2027, 1, 15, 21))])
    check(len(rows) == 1 and rows[0]["kind"] == "off_hours" and rows[0]["place"] == "", "AlertLog.read accepts off_hours")

    # ---- the stop rule can skip named places
    from biruni.fleet import places as PL

    yard = PL.circle_wkt(31.0, 30.0, 150)
    idx = PL.PlaceIndex([{"id": "p1", "name": "Main yard", "r": 150, "wkt": yard}])
    check(idx.inside(31.0, 30.0) == "Main yard" and idx.inside(31.01, 30.0) == "", "(a yard of 150 m)")

    def long_stop(eng, lon):
        got = eng.feed(pos(T0, lon=lon, st="m")) + eng.feed(pos(T0 + MIN, lon=lon, st="s"))
        for i in range(1, 6):
            got += eng.feed(beat(T0 + MIN + i * 10 * MIN))
        return [g for g in got if g["kind"] == "stop"]

    e30 = A.AlertEngine(None, rules(stop={"on": True, "min": 20, "skip_places": True}))
    e30.set_places(idx)
    check(long_stop(e30, 31.0) == [], "a long stop inside a named place is not reported when the rule says so")
    e31 = A.AlertEngine(None, rules(stop={"on": True, "min": 20, "skip_places": True}))
    e31.set_places(idx)
    check(len(long_stop(e31, 31.01)) == 1, "...the same stop outside the places is")
    e32 = A.AlertEngine(None, rules(stop={"on": True, "min": 20, "skip_places": False}))
    e32.set_places(idx)
    check(len(long_stop(e32, 31.0)) == 1, "...and inside the place it is reported when the rule does not skip places")
    e33 = A.AlertEngine(None, rules(stop={"on": True, "min": 20, "skip_places": True}))
    check(len(long_stop(e33, 31.0)) == 1, "no places at all: nothing is skipped")
    check(len([g for g in e30.feed(beat(T0 + 90 * MIN)) if g["kind"] == "stop"]) == 0, "a skipped stop is not raised later at the next beat either")

    # ---- the log round-trips the place and the new kinds
    lgp = A.AlertLog(os.path.join(work, "placelog"))
    check(lgp.append({"id": "place_in-dev-aaaa-1111-5-p1", "t": T0, "dev": DEV, "kind": "place_in", "name": "n", "val": None, "place": "Yard\u202e\n" + "z" * 100})
          and lgp.append({"id": "place_out-dev-aaaa-1111-6-p1", "t": T0 + 1, "dev": DEV, "kind": "place_out", "name": "n", "val": None, "place": "Yard"})
          and lgp.append({"id": "off_hours-dev-aaaa-1111-7", "t": T0 + 2, "dev": DEV, "kind": "off_hours", "name": "n", "val": None}), "the three new kinds are written")
    rows = lgp.read([day])
    check([r["kind"] for r in rows] == ["off_hours", "place_out", "place_in"] and rows[2]["place"].startswith("Yard") and "\u202e" not in rows[2]["place"]
          and len(rows[2]["place"]) <= 60 and rows[1]["place"] == "Yard" and rows[0]["place"] == "", "they are read back with a plain, short place name")
    check(lgp.place_count(DEV, day) == 2 and lgp.count(DEV, day) == 3, "the log counts place alerts apart from all alerts")
    lgp2 = A.AlertLog(os.path.join(work, "placelog"))
    check(lgp2.place_count(DEV, day) == 2, "...also after a restart")

    # ---- the allowed-area rule works as before beside the new ones
    r_all = rules(area={"on": True, "name": "Site", "wkt": SQ}, places={"on": True}, hours={"on": True}, speed={"on": True, "kmh": 80})
    ea = A.AlertEngine(None, r_all, tz=UTC)
    ea.set_rules(r_all)
    ea.set_places(idx)
    seq = ea.feed(pos(at(2027, 1, 14, 10), 30.005, 31.005)) + ea.feed(pos(at(2027, 1, 14, 10, 0, 15), 30.005, 31.0102, acc=5))
    check([a["kind"] for a in seq] == ["area_out"], f"the allowed area still says one thing at a time ({[a['kind'] for a in seq]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
