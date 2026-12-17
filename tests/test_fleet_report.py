r"""fleet/visits.py (the places a vehicle visited), FleetModel.alerts_of_day (the bug fix: any day's alerts from the log) and
fleet/report.py (the extended workbook: type, first and last movement, alerts per kind, places visited, the "Place
visits" sheet, a Place column in Stops and Alerts, the formula guard, right to left, an open file).

Run:  engine\bin\python-qgis.bat tests\test_fleet_report.py
"""
import datetime as dt
import json
import math
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))

import biruni  # noqa: E402
from biruni import i18n  # noqa: E402
from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import alerts as A  # noqa: E402
from biruni.fleet import model as M  # noqa: E402
from biruni.fleet import report as R  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402
from biruni.fleet import visits as V  # noqa: E402

STRINGS = ""                               # (the texts are in i18n/ar.json now)
FAILS = []
print("plugin from", os.path.dirname(biruni.__file__), flush=True)


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


LAT0, LON0 = 30.0444, 31.2357
K = 111320.0 * math.cos(math.radians(LAT0))
CENTRES = {"Depot": (LON0, LAT0), "=Site B": (LON0 + 3000.0 / K, LAT0)}


def inside(lon, lat):
    for name, (cx, cy) in CENTRES.items():
        if T.metres(lat, lon, cy, cx) <= 150.0:
            return name
    return ""


def p(t, east, st="m", **kw):
    r = {"k": "p", "t": int(t), "lat": LAT0, "lon": LON0 + east / K, "acc": 5.0, "sh": "S1", "src": "app"}
    if st:
        r["st"] = st
    r.update(kw)
    return r


def beat(t):
    return {"k": "b", "t": int(t), "st": "p", "bat": 0.8, "chg": False, "sh": "S1", "src": "app"}


B0 = int(dt.datetime(2026, 12, 1, 8, 0, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
MIN = 60_000

# ---- visits()
v = V.visits([p(B0 + i * 3000, 0.0 + i * 45.0 - 90) for i in range(5)], inside)
check(v == [], f"a drive through a place is not a visit ({v})")
recs = [p(B0 + i * 30_000, 10.0, "s") for i in range(21)]
v = V.visits(recs, inside)
check(len(v) == 1 and v[0]["place"] == "Depot" and v[0]["dur_s"] == 600 and v[0]["t0"] == B0 and v[0]["t1"] == B0 + 600_000 and not v[0]["open"] is False,
      f"ten minutes standing in the depot: one visit of 600 s, still open at the end of the data ({v})")
recs = ([p(B0 + i * 30_000, 10.0, "s") for i in range(11)] + [p(B0 + 6 * MIN + i * 10_000, 600.0 + i * 100.0) for i in range(24)]
        + [p(B0 + 12 * MIN + i * 30_000, 3000.0, "s") for i in range(11)] + [p(B0 + 24 * MIN + i * 10_000, 3000.0 - i * 100.0) for i in range(30)]
        + [p(B0 + 30 * MIN + i * 30_000, 5.0, "s") for i in range(11)])
v = V.visits(recs, inside)
check([x["place"] for x in v] == ["Depot", "=Site B", "Depot"], f"depot, site, depot again ({[x['place'] for x in v]})")
check(v[0]["dur_s"] == 300 and v[1]["dur_s"] == 430 and v[2]["dur_s"] >= 300, f"... each with its own time, a visit begins at the first position inside ({[x['dur_s'] for x in v]})")
check(v[1]["place"] == "=Site B" and abs(v[1]["lat"] - LAT0) < 1e-6, "the place name is kept (made plain) and the first position is given")
gone = [p(B0, 5.0, "s"), p(B0 + MIN, 5.0, "s"), p(B0 + 120 * MIN, 6.0, "s"), p(B0 + 121 * MIN, 6.0, "s")]
check(len(V.visits(gone, inside)) == 2, "inside before and after two hours of silence: two visits, nothing says it stayed")
parked = [p(B0, 5.0, "p"), beat(B0 + 15 * MIN), beat(B0 + 30 * MIN), p(B0 + 50 * MIN, 5.0, "p")]
v = V.visits(parked, inside)
check(len(v) == 1 and v[0]["dur_s"] == 3000, f"parked with beats in between: one visit ({v})")
tail = [p(B0, 5.0, "p"), beat(B0 + 15 * MIN), beat(B0 + 30 * MIN), p(B0 + 40 * MIN, 3000.0, "m"), p(B0 + 41 * MIN, 3300.0, "m")]
v = V.visits(tail, inside)
check(len(v) == 1 and v[0]["t1"] == B0 + 30 * MIN and v[0]["open"] is False, f"it lasts until the last beat of the parked chain ({v and v[0]['t1'] - B0})")
check(V.visits(recs, lambda lon, lat: 1 / 0) == [] and V.visits(recs, lambda lon, lat: 5) == [], "a broken place lookup gives no visits and no error")
check(V.visits(["x", None, {"k": "p"}], inside) == [] and V.visits(None, inside) == [], "damaged records give none")
CENTRES["\n@evil\u202e"] = (LON0 + 6000.0 / K, LAT0)
v = V.visits([p(B0, 6000.0, "s"), p(B0 + 2 * MIN, 6000.0, "s")], inside)
check(len(v) == 1 and "\n" not in v[0]["place"] and "\u202e" not in v[0]["place"], f"a place name is made plain ({v and v[0]['place']!r})")
del CENTRES["\n@evil\u202e"]
lo_t, hi_t = T.day_bounds("2026-12-01", dt.timezone.utc)
check(len(V.visits(recs, inside, "2026-12-01", dt.timezone.utc)) == 3 and V.visits(recs, inside, "2026-12-02", dt.timezone.utc) == [], "only the visits that start in the day")
check(len(V.visits([p(B0 + i * 120_000, 10.0, "s") for i in range(5000)] + [p(B0 + 4000 * 120_000 + 3 * 3600_000, 3000.0, "s")], inside)) <= V.MAX_VISITS, "visits are capped")

# ---- the log: the alerts of any local day (the old source held two UTC days and 500 items)
work = tempfile.mkdtemp(prefix="biruni_fleet_report_")
try:
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    day5 = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    lo5, hi5 = T.day_bounds(day5)
    base = lo5 + 8 * 3600_000
    D1, D2, D3 = "dev-qqqq-0001", "dev-qqqq-0002", "dev-qqqq-0003"
    NM = {D1: '=HYPERLINK("http://x","c")', D2: "Truck 4", D3: "ونش 7"}
    model = M.FleetModel(folder)
    model.names.update(NM)
    log = model.log

    def put(i, t, dev, kind, val=None, late=False):
        return log.append({"id": f"a-{i}", "t": int(t), "dev": dev, "name": NM[dev], "kind": kind, "val": val, "lat": LAT0, "lon": LON0, "late": late})

    put(1, base + 5 * MIN, D1, "speed", 95.0)
    put(2, base + 12 * MIN, D1, "speed", 101.0)
    put(3, base + 14 * MIN, D1, "stop", 31.0)
    put(4, base + 60 * MIN, D2, "silent", 22.0, late=True)
    put(5, lo5 - 30 * MIN, D3, "speed", 80.0)              # half an hour before the day began
    put(6, hi5 + 30 * MIN, D3, "speed", 80.0)              # half an hour after it ended
    log.mark_seen("a-4", A.utc_day(base + 60 * MIN))
    got = model.alerts_of_day(day5)
    check([a["id"] for a in got] == ["a-4", "a-3", "a-2", "a-1"], f"a day five days old: its four alerts, newest first ({[a['id'] for a in got]})")
    check(got[0]["seen"] is True and got[1]["seen"] is False and got[0]["late"] is True, "with the seen flag and the late flag")
    model.load_alerts()
    check(not [a for a in model.alert_list if a["id"].startswith("a-")], "(the panel's own list holds nothing of that day: it was the bug)")
    check(model.alerts_of_day("2020-01-01") == [] and len(model.alerts_of_day(dt.date.today().isoformat())) == 0, "another day: none")
    for i in range(700):
        put(100 + i, base + 3600_000 + i * 1000, D2, "speed", 70.0 + i % 20)
    many = model.alerts_of_day(day5)
    check(len(many) == 704, f"a big day: more than the 500 of the panel's list ({len(many)})")
    nolog = M.FleetModel("")
    nolog.alert_list = [dict(a, seen=False) for a in got]
    check(len(nolog.alerts_of_day(day5)) == 4, "without a log, from the list")
    shutil.rmtree(os.path.join(folder, "fleet"))
    model = M.FleetModel(folder)
    model.names.update(NM)
    log = model.log
    put(1, base + 5 * MIN, D1, "speed", 95.0)
    put(2, base + 12 * MIN, D1, "speed", 101.0)
    put(3, base + 14 * MIN, D1, "stop", 31.0)
    put(4, base + 60 * MIN, D2, "silent", 22.0, late=True)
    log.mark_seen("a-4", A.utc_day(base + 60 * MIN))

    # ---- the tracks of the day: D1 leaves the depot, stops at site B; D2 stays at the depot; D3 stands in the street
    store = TrackStore(folder)

    def add(dev, rec):
        store.add_pos(dict(rec, id=dev))

    add(D1, p(base, 5.0, "p"))
    for i in range(1, 40):
        add(D1, p(base + 3 * MIN + i * 10_000, 100.0 * i, "m", vm=10.0))
    for i in range(20):
        add(D1, p(base + 14 * MIN + i * 30_000, 3000.0, "s" if i < 19 else "p"))
    for i in range(11):
        add(D2, p(base + i * 30_000, 20.0, "s"))
    add(D3, p(base + MIN, 9000.0, "p"))
    add(D3, p(base + 90 * MIN, 9000.0, "p"))
    summary = model.day_summary(store, day5)
    check(set(summary) == {D1, D2, D3} and summary[D1]["totals"]["trips"] == 1, f"the day's trips are there ({summary[D1]['totals']})")
    vis = V.day_visits(store, sorted(summary), day5, inside)
    check([x["place"] for x in vis[D1]] == ["Depot", "=Site B"] and [x["place"] for x in vis[D2]] == ["Depot"] and D3 not in vis,
          f"the places visited ({ {k: [x['place'] for x in v] for k, v in vis.items()} })")
    day_alerts = model.alerts_of_day(day5)
    extra = [{"id": "x1", "t": base + 14 * MIN + 5000, "dev": D1, "name": NM[D1], "kind": "place_in", "val": None, "lat": LAT0, "lon": LON0,
              "late": False, "seen": False, "place": "=Site B"},
             {"id": "x2", "t": base + 80 * MIN, "dev": D3, "name": NM[D3], "kind": "off_hours", "val": None, "lat": None, "lon": None, "late": False, "seen": True},
             {"id": "x3", "t": base + 81 * MIN, "dev": D3, "name": NM[D3], "kind": "something_new", "val": None, "lat": None, "lon": None, "late": False, "seen": True}]
    types = {D1: "truck", D2: "pickup", D3: "<b>x</b>"}

    import openpyxl  # noqa: E402

    def sheet_rows(ws):
        return [[c.value for c in row] for row in ws.iter_rows(min_row=1)]

    def col(ws, head):
        hdr = [c.value for c in ws[1]]
        return hdr.index(head) + 1

    # English
    i18n.init("en")
    xl = os.path.join(work, "out", "en.xlsx")
    os.makedirs(os.path.dirname(xl))
    out = R.write_workbook(xl, day5, summary, day_alerts + extra, types=types, visits=vis)
    wb = openpyxl.load_workbook(xl)
    check(out == xl and wb.sheetnames == ["Summary", "Trips", "Stops", "Place visits", "Alerts", "Gaps"], f"six sheets with places ({wb.sheetnames})")
    s = wb["Summary"]
    hdr = [c.value for c in s[1]]
    check(hdr[:3] == ["Vehicle", "Device", "Type"] and "First movement" in hdr and "Last movement" in hdr and "Places visited" in hdr and hdr[-1] == "Distance incomplete",
          f"summary columns ({hdr})")
    kinds_in = [h for h in hdr if h in ("Speed limit exceeded", "Long stop", "Phone silent", "Arrived at a place", "Moving outside working hours", "something_new")]
    check(kinds_in == ["Speed limit exceeded", "Long stop", "Phone silent", "Arrived at a place", "Moving outside working hours", "something_new"],
          f"a column for each kind of alert that happened, in a fixed order, unknown ones last ({kinds_in})")
    rows = {r[1]: r for r in sheet_rows(s)[1:]}
    r1, r2, r3 = rows[D1], rows[D2], rows[D3]
    check(r1[hdr.index("Type")] == "Truck" and r2[hdr.index("Type")] == "Pickup" and r3[hdr.index("Type")] in (None, ""), f"types: {r1[2]}, {r2[2]}, {r3[2]!r}")
    t1 = summary[D1]["trips"][0]
    check(r1[hdr.index("First movement")] == R.clock(t1["t0"]) and r1[hdr.index("Last movement")] == R.clock(t1["t1"]), "first and last movement are the trips' first start and last end")
    check(r2[hdr.index("First movement")] in (None, "") and r2[hdr.index("Last movement")] in (None, ""), "a vehicle that never moved has none")
    check(r1[hdr.index("Alerts")] == 4 and r1[hdr.index("Speed limit exceeded")] == 2 and r1[hdr.index("Long stop")] == 1 and r1[hdr.index("Arrived at a place")] == 1
          and r1[hdr.index("Phone silent")] == 0, f"D1's alerts: 2 speed, 1 stop, 1 arrival ({r1})")
    check(r2[hdr.index("Alerts")] == 1 and r2[hdr.index("Phone silent")] == 1, "D2: one silent")
    check(r3[hdr.index("Alerts")] == 2 and r3[hdr.index("Moving outside working hours")] == 1 and r3[hdr.index("something_new")] == 1, "D3: the new kinds count too")
    check(r1[hdr.index("Places visited")] == 2 and r2[hdr.index("Places visited")] == 1 and r3[hdr.index("Places visited")] == 0, "places visited: 2, 1, 0")
    # stops, visits, alerts
    st = wb["Stops"]
    sh = [c.value for c in st[1]]
    check(sh[-1] == "Place", f"Stops has a Place column ({sh})")
    places_by_vehicle = {}
    for r in sheet_rows(st)[1:]:
        places_by_vehicle.setdefault(r[0], set()).add(r[-1])
    check("=Site B" in places_by_vehicle[NM[D1]] and "Depot" in places_by_vehicle["Truck 4"] and places_by_vehicle["ونش 7"] <= {"", None},
          f"stops know their place ({places_by_vehicle})")
    pv = wb["Place visits"]
    prow = sheet_rows(pv)
    check([c for c in prow[0]][:5] == ["Vehicle", "Place", "Arrived", "Left", "Duration"] and len(prow) == 1 + 3, f"Place visits: a row per visit ({len(prow) - 1})")
    check(any(r[3] == "Still there" for r in prow[1:]), "a visit still going when the data ends says so")
    al = wb["Alerts"]
    ah = [c.value for c in al[1]]
    check(ah[-1] == "Place", "Alerts has a Place column")
    arows = {r[1]: r for r in sheet_rows(al)[1:]}
    check(arows[R.clock(base + 14 * MIN + 5000)][-1] == "=Site B", "an alert that carries its place shows it")
    check(arows[R.clock(base + 14 * MIN)][-1] == "=Site B", "a long-stop alert inside a visit gets that visit's place")
    check(arows[R.clock(base + 60 * MIN)][-1] in (None, ""), "an alert outside every place has none")
    # the formula guard
    bad = [c for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.data_type == "f"]
    check(not bad, "no cell is a formula")
    inj = [c for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    check(len(inj) >= 4 and all(c.data_type == "s" and c.quotePrefix for c in inj), f"names and places that start with = are text with the quote prefix ({len(inj)} cells)")
    check(all(not ws.sheet_view.rightToLeft for ws in wb.worksheets), "English: left to right")
    check(not any(n.endswith(".part") for n in os.listdir(os.path.dirname(xl))), "no half-written file is left")

    # without places: no place columns, five sheets, types still there
    xl2 = os.path.join(work, "out", "noplaces.xlsx")
    R.write_workbook(xl2, day5, summary, day_alerts, types=types)
    wb2 = openpyxl.load_workbook(xl2)
    h2 = [c.value for c in wb2["Summary"][1]]
    check(wb2.sheetnames == ["Summary", "Trips", "Stops", "Alerts", "Gaps"] and "Places visited" not in h2 and "Type" in h2
          and [c.value for c in wb2["Stops"][1]][-1] == "Longitude", f"no visits: five sheets, no place columns ({wb2.sheetnames})")
    check([c.value for c in wb2["Alerts"][1]][-1] == "Longitude", "... in Alerts too")
    xl3 = os.path.join(work, "out", "old_call.xlsx")
    R.write_workbook(xl3, day5, summary, day_alerts)                # the old call, positional
    w3 = openpyxl.load_workbook(xl3)
    check(w3.sheetnames == ["Summary", "Trips", "Stops", "Alerts", "Gaps"] and w3["Summary"].cell(row=2, column=3).value in (None, ""), "the old call still works: an empty type")
    check(openpyxl.load_workbook(xl3)["Alerts"].max_row - 1 == 4, "alert counts for a day five days old (four)")
    try:
        R.write_workbook(xl3, day5, summary, day_alerts, [], types)         # types is keyword-only
        check(False, "types and visits are keyword-only")
    except TypeError:
        check(True, "types and visits are keyword-only")
    # hostile arguments
    xl4 = os.path.join(work, "out", "hostile.xlsx")
    R.write_workbook(xl4, day5, summary, day_alerts, types="car", visits={D1: ["x", None, {"t0": "a"}, {"t0": 1, "t1": 2, "place": 5}], "zzz": 5})
    check(openpyxl.load_workbook(xl4).sheetnames[3] == "Place visits", "junk in types and visits is ignored")

    # Arabic, right to left
    i18n.init("ar")
    if os.path.exists(STRINGS):
        with open(STRINGS, encoding="utf-8") as f:
            i18n._strings.update(json.load(f)["ar"])
    xl5 = os.path.join(work, "out", "ar.xlsx")
    R.write_workbook(xl5, day5, summary, day_alerts + extra, types=types, visits=vis)
    w5 = openpyxl.load_workbook(xl5)
    check(w5.sheetnames == ["الملخص", "الرحلات", "التوقفات", "زيارات الأماكن", "التنبيهات", "الفراغات"], f"Arabic sheet names ({w5.sheetnames})")
    check(all(ws.sheet_view.rightToLeft for ws in w5.worksheets), "every sheet right to left")
    h5 = [c.value for c in w5.worksheets[0][1]]
    check("أول حركة" in h5 and "آخر حركة" in h5 and "الأماكن المزارة" in h5 and "النوع" in h5, f"Arabic summary heads ({h5})")
    check(w5.worksheets[0].cell(row=2, column=3).value in ("شاحنة", "سيارة نقل خفيفة", None, ""), "the type in Arabic")
    hold = open(xl5, "rb")
    try:
        R.write_workbook(xl5, day5, summary, day_alerts, visits=vis)
        check(False, "a file held open raises PermissionError")
    except PermissionError:
        check(True, "a file held open raises PermissionError")
    finally:
        hold.close()
    check(openpyxl.load_workbook(xl5).sheetnames[0] == "الملخص" and not any(n.endswith(".part") for n in os.listdir(os.path.dirname(xl5))),
          "the old file is whole and no temporary file is left")

    # ---- a large day in time
    i18n.init("en")
    big = {f"dev-zzzz-{i:04d}": {"label": f"Vehicle {i}", "trips": [], "stops": [], "gaps": [], "totals": {
        "trips": 0, "dist_km": 0.0, "drive_s": 0, "top_kmh": None, "stops": 0, "stop_s": 0, "gaps": 0, "gap_s": 0, "partial": False}} for i in range(1500)}
    bvis = {d: [{"place": f"P{j}", "t0": base + j * 3600_000, "t1": base + j * 3600_000 + 600_000, "dur_s": 600, "lat": LAT0, "lon": LON0, "open": False}
                for j in range(3)] for d in big}
    balerts = [{"id": f"b{i}", "t": base + i * 1000, "dev": f"dev-zzzz-{i % 1500:04d}", "name": "n", "kind": "speed", "val": 90.0, "lat": LAT0, "lon": LON0,
                "late": False, "seen": False} for i in range(6000)]
    t_a = time.time()
    R.write_workbook(os.path.join(work, "out", "big.xlsx"), day5, big, balerts, visits=bvis, types={d: "car" for d in big})
    check(time.time() - t_a < 40, f"1,500 vehicles, 4,500 visits and 6,000 alerts written in {time.time() - t_a:.1f} s")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
