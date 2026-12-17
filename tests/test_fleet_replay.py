r"""fleet/replay.py and the Replay tab (fleet/replay_panel.py): where a vehicle was at any moment of a day (interpolation,
holding across gaps, beats, pauses, silence), caps and decimation, loading from the track files (midnight, a filter, cancel),
1,000 vehicles in time; then the tab in the real panel: load in the background, the live layer showing the replay,
live updates not overwriting it, play / pause / speeds with a driven clock, the slider, Back to live, a stale and a
failing load, and the Excel of a day five days old. Pictures of the tab mid-play (Arabic, light and dark) when a folder is given.

Run:  engine\bin\python-qgis.bat tests\test_fleet_replay.py [folder for pictures]
"""
import datetime as dt
import json
import math
import os
import shutil
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(1, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QDate, Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

import biruni  # noqa: E402
from biruni import background, i18n  # noqa: E402

STRINGS = ""                               # (the texts are in i18n/ar.json now)
i18n.init("ar")
if os.path.exists(STRINGS):
    with open(STRINGS, encoding="utf-8") as f:
        i18n._strings.update(json.load(f)["ar"])
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import alerts as A  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import replay as RP  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402
from biruni.fleet.vehicle_types import default_color  # noqa: E402
from biruni.theme import ThemeManager  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
FAILS = []
UTC = dt.timezone.utc
print("plugin from", os.path.dirname(biruni.__file__), flush=True)


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def settle(s=0.3):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def ms(y, mo, d, h=0, mi=0, s=0):
    return int(dt.datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp() * 1000)


LAT = 30.0
K = 111320.0 * math.cos(math.radians(LAT))
T0 = ms(2026, 12, 10, 8)
DAY = "2026-12-10"
DEV = "dev-aaaa-0001"


def east_of(v):
    return (v["lon"] - 31.0) * K


def p(t, east, st="m", sh="S1", **kw):
    r = {"k": "p", "t": t, "lat": LAT, "lon": 31.0 + east / K, "acc": 5.0, "sh": sh, "src": "app"}
    if st:
        r["st"] = st
    r.update(kw)
    return r


def beat(t):
    return {"k": "b", "t": t, "st": "p", "bat": 0.8, "chg": False, "sh": "S1", "src": "app"}


def ev(t, e):
    return {"k": "e", "t": t, "ev": e, "why": "user", "sh": "S1", "src": "app"}


def gap(t_end, dur_s):
    return {"k": "g", "t": t_end, "dur": dur_s * 1000, "why": "nofix", "sh": "S1", "src": "app"}


def make(by_dev, **kw):
    return RP.ReplayDay.from_records(DAY, by_dev, tz=UTC, **kw)


def one(rd, t, dev=DEV):
    v = rd.view_of(dev, t)
    return v


# ---- a plain run, a stop and a parked stretch
recs = [p(T0 + i * 5000, i * 50.0) for i in range(12)] + [p(T0 + 60_000, 600.0, "s"), p(T0 + 120_000, 600.0, "p")]
rd = make({DEV: recs}, names={DEV: "Truck 4"})
check(rd.at(T0 - 1) == [] and rd.view_of(DEV, T0 - 1) is None, "before the first record the vehicle is not there")
v = one(rd, T0 + 2500)
check(abs(east_of(v) - 25.0) < 0.6 and v["status"] == "moving" and v["source"] == "measured", f"halfway through a hop it is interpolated ({east_of(v):.1f} m, {v['status']})")
check(abs(v["cog"] - 90.0) < 1.0 and abs(v["kmh"] - 36.0) < 1.0, f"the course (east) and the speed come from the hop ({v['cog']:.1f}, {v['kmh']})")
check(abs(east_of(one(rd, T0 + 5000)) - 50.0) < 0.05, "at a fix the vehicle is exactly there")
v = one(rd, T0 + 90_000)
check(v["status"] == "stopped" and abs(v["cog"] - 90.0) < 1.0 and abs(east_of(v) - 600) < 0.5, f"standing: stopped, keeps its course ({v['status']}, {v['cog']:.0f})")
v = one(rd, T0 + 10 * 60_000)
check(v["status"] == "parked" and abs(v["cog"] - 90.0) < 1.0, f"after the last fix: parked for a while, same course ({v['status']})")
check(one(rd, T0 + 60 * 60_000)["status"] == "silent", "a parked vehicle nobody heard of for an hour is silent")
check(v["label"] == "Truck 4" and v["dev"] == DEV and one(rd, T0)["since_s"] == 0, "label, dev, seconds since the record")
check(rd.span() == (T0, T0 + 120_000), f"the span is the first and last record of the day ({rd.span()})")

# ---- holding across a gap
recs = [p(T0 + i * 5000, i * 50.0) for i in range(13)] + [p(T0 + 60_000 + 20 * 60_000, 5000.0)]
rd = make({DEV: recs})
last_east = 600.0
v = one(rd, T0 + 60_000 + 2 * 60_000)
check(abs(east_of(v) - last_east) < 0.5 and v["status"] == "moving", "two minutes after the last fix of a run: held there")
v = one(rd, T0 + 60_000 + 10 * 60_000)
check(abs(east_of(v) - last_east) < 0.5 and v["status"] == "silent", f"ten minutes: still held there, but silent ({v['status']}, {east_of(v):.0f})")
check(abs(east_of(one(rd, T0 + 60_000 + 20 * 60_000)) - 5000.0) < 0.5, "the next fix: it is there")
recs = [p(T0, 0.0), p(T0 + 60_000, 600.0), gap(T0 + 55_000, 50)]
rd = make({DEV: recs})
v = one(rd, T0 + 30_000)
check(abs(east_of(v)) < 0.5 and v["status"] == "silent", f"the phone said it recorded nothing: no invented way through ({east_of(v):.0f} m, {v['status']})")
recs = [p(T0, 0.0), p(T0 + 5000, 20_000.0)]
rd = make({DEV: recs})
check(abs(east_of(one(rd, T0 + 2500))) < 0.5, "an impossible speed is never interpolated")

# ---- beats keep a parked vehicle parked
recs = [p(T0, 0.0, "p"), beat(T0 + 15 * 60_000), beat(T0 + 30 * 60_000), p(T0 + 50 * 60_000, 3.0, "p")]
rd = make({DEV: recs})
check(one(rd, T0 + 20 * 60_000)["status"] == "parked" and one(rd, T0 + 45 * 60_000)["status"] == "parked", "beats every 15 minutes: parked all along")
rd = make({DEV: [p(T0, 0.0, "p"), p(T0 + 50 * 60_000, 3.0, "p")]})
check(one(rd, T0 + 45 * 60_000)["status"] == "silent", "without beats the same hour is silent")

# ---- a pause, then work again
recs = [p(T0, 0.0), p(T0 + 30_000, 300.0), ev(T0 + 40_000, "pause"), ev(T0 + 60_000, "resume"), p(T0 + 70_000, 700.0)]
rd = make({DEV: recs})
check(one(rd, T0 + 45_000)["status"] == "off_shift", "after a pause: off shift")
check(abs(east_of(one(rd, T0 + 35_000)) - 300.0) < 0.5, "the way across a pause is not drawn")
check(one(rd, T0 + 65_000)["status"] != "off_shift", "after the resume it is back on shift")

# ---- decimation
recs = [p(T0 + i * 1000, i * 10.0) for i in range(101)]
rd = make({DEV: recs})
check(rd.n_points <= 12, f"one fix a second is decimated to about one in ten ({rd.n_points})")
check(abs(east_of(one(rd, T0 + 37_500)) - 375.0) < 1.0, f"the line is still right between kept points ({east_of(one(rd, T0 + 37_500)):.1f})")
recs = [p(T0, 0.0)] + [p(T0 + i * 1000, i * 10.0) for i in range(1, 6)] + [p(T0 + 3500, 35.0, "s")] + [p(T0 + 6000, 60.0)]
tr_ = RP.make_track(recs, min_step_ms=10_000)
check(2 in tr_.st and len(tr_.t) <= 5, f"a change of state is kept ({list(tr_.st)})")
check(tr_.t[-1] == T0 + 6000, "and so is the last record")

# ---- caps
many = {f"dev-bbbb-{i:04d}": [p(T0 + j * 10_000, j * 50.0) for j in range(20)] for i in range(5)}
rd = make(many, max_vehicles=3)
check(len(rd.tracks) == 3 and rd.skipped == 2 and rd.truncated, f"at most 3 vehicles, the rest counted ({len(rd.tracks)}, {rd.skipped})")
rd = make(many, max_points=50)
check(rd.n_points <= 50 and rd.truncated and len(rd.tracks) == 2, f"the point cap holds ({rd.n_points} points, {len(rd.tracks)} vehicles)")
check(RP.MAX_VEHICLES == 5000 and RP.MAX_POINTS == 2_000_000 and RP.MIN_STEP_MS >= 10_000, "the caps are 5,000 vehicles and 2 million points, steps of 10 s")

# ---- hostile records
junk = [None, 5, "x", {"k": "p"}, {"k": "p", "t": "9", "lat": 1, "lon": 1}, {"k": "p", "t": T0, "lat": float("nan"), "lon": 1},
        {"k": "p", "t": T0, "lat": 99, "lon": 1}, {"k": "p", "t": -5, "lat": 1, "lon": 1}, {"k": "g", "t": T0, "dur": "x"},
        {"k": "e", "t": T0, "ev": "boom"}, {"k": "b"}, {"k": "p", "t": T0, "lat": True, "lon": False}]
rd = make({DEV: junk, "dev-bad-name": 5, 7: [p(T0, 0.0)]})
check(rd.empty and rd.at(T0) == [] and rd.span() == (rd.lo, rd.hi - 1), "junk gives an empty day, no error")
rd = make({DEV: junk + [p(T0, 0.0), p(T0 + 1000, 5.0)]})
check(len(rd.at(T0 + 500)) == 1, "junk between good records is skipped")

# ---- types, colours, names
rd = make({DEV: [p(T0, 0.0)], "dev-aaaa-0002": [p(T0, 5.0)]}, names={DEV: "=HYPERLINK(1)\n\u202e x"})
rd.set_types({DEV: "truck", "dev-aaaa-0002": "<script>"})
rd.set_colors({DEV: "#112233", "dev-aaaa-0002": "red"})
va, vb = one(rd, T0), one(rd, T0, "dev-aaaa-0002")
check(va["vtype"] == "truck" and vb["vtype"] == "" and va["color"] == "#112233" and vb["color"] == default_color("dev-aaaa-0002"),
      "type and colour: known ones pass, others fall back")
check("\n" not in va["label"] and "\u202e" not in va["label"], f"a name from a phone is made plain ({va['label']!r})")

# ---- loading from the track files, around midnight
work = tempfile.mkdtemp(prefix="biruni_fleet_replay_")
try:
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    store = TrackStore(folder)
    mid = ms(2026, 12, 11)
    for i in range(30):                                  # a run over midnight: 23:55 to 00:05, one fix every 20 s
        store.add_pos(dict(p(mid - 300_000 + i * 20_000, i * 200.0), id="dev-aaaa-0001"))
    for dev in ("dev-aaaa-0002", "dev-aaaa-0003"):
        store.add_pos(dict(p(T0 + 3_600_000, 10.0, "p"), id=dev))
        store.add_pos(dict(p(T0 + 3_700_000, 11.0, "p"), id=dev))
    rd = RP.load_day(store, DAY, tz=UTC, names={"dev-aaaa-0002": "Second"})
    check(rd.devs() == ["dev-aaaa-0001", "dev-aaaa-0002", "dev-aaaa-0003"] and rd.label("dev-aaaa-0002") == "Second", "three vehicles loaded, with names")
    v = rd.view_of("dev-aaaa-0001", mid)
    check(v is not None and v["status"] == "moving" and abs(east_of(v) - 3000.0) < 40.0, f"a run over midnight is whole ({east_of(v):.0f} m at 00:00)")
    check(rd.span()[0] == T0 + 3_600_000 or rd.span()[0] < mid, f"the span starts at the first record of the day ({rd.span()[0] - T0})")
    only = RP.load_day(store, DAY, tz=UTC, devs=["dev-aaaa-0003"])
    check(only.devs() == ["dev-aaaa-0003"], "a filter loads one vehicle")
    check(RP.load_day(store, DAY, tz=UTC, cancel=lambda: True).empty, "cancelled: nothing is loaded")
    big = RP.load_day(store, DAY, tz=UTC, max_vehicles=2)
    check(len(big.tracks) == 2 and big.skipped == 1, "a cap on a loaded day counts what it left out")
    check(RP.load_day(store, "2026-12-20", tz=UTC).empty, "a day without files is empty")

    # ---- 1,000 vehicles
    t_a = time.time()
    bulk = {f"dev-cccc-{i:04d}": [p(T0 + j * 15_000, j * 100.0 + i) for j in range(100)] for i in range(1000)}
    rd = make(bulk)
    t_b = time.time()
    views = rd.at(T0 + 600_000)
    t_c = time.time()
    check(len(views) == 1000 and t_b - t_a < 25, f"1,000 vehicles x 100 points built in {t_b - t_a:.1f} s")
    check(t_c - t_b < 0.5, f"at(t) for 1,000 vehicles takes {t_c - t_b:.3f} s")

    # ---- the tab in the panel
    class Bar:
        def __init__(self):
            self.said = []

        def pushWarning(self, title, text):  # noqa: N802
            self.said.append(("warn", text))

        def pushSuccess(self, title, text):  # noqa: N802
            self.said.append(("ok", text))

        def __getattr__(self, _n):
            return lambda *a, **k: None

    class Iface:
        def __init__(self):
            self.mw = QMainWindow()
            self.canvas = QgsMapCanvas(self.mw)
            self.mw.setCentralWidget(self.canvas)
            self.bar = Bar()

        def mainWindow(self):  # noqa: N802
            return self.mw

        def mapCanvas(self):  # noqa: N802
            return self.canvas

        def messageBar(self):  # noqa: N802
            return self.bar

    class FakePresence:
        def __init__(self, names):
            self.names = names

        def rows(self):
            return [{"dev": k, "name": v} for k, v in self.names.items()]

    class FakeFP:
        def __init__(self, folder):
            self.server = types.SimpleNamespace(watching=False, store=types.SimpleNamespace(folder=folder))
            self.folder = folder
            self.names = {}

        def _active_folder(self):
            return self.folder

        def _cert_folder(self):
            return self.folder

        def _get_presence(self):
            return FakePresence(self.names)

    iface = Iface()
    mw = iface.mw
    plugin = types.SimpleNamespace(iface=iface, mw=mw, theme=ThemeManager(mw), toolbox=None, tracking=None, start=None,
                                   shell=None, docks=[], activity=Bar())
    plugin.theme.set_mode("light")
    mw.resize(1400, 900)
    mw.show()
    from qgis.core import QgsCoordinateReferenceSystem, QgsRectangle  # noqa: E402

    iface.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    iface.canvas.setExtent(QgsRectangle(3_460_000, 3_540_000, 3_500_000, 3_570_000))

    LON0, LAT0 = 31.2357, 30.0444
    KM = 111320.0 * math.cos(math.radians(LAT0))
    rfolder = os.path.join(work, "run")
    os.makedirs(rfolder)
    rstore = TrackStore(rfolder)
    day5 = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    lo5, _hi5 = T.day_bounds(day5)
    base = lo5 + 8 * 3600_000
    V1, V2, V3 = "dev-rrrr-0001", "dev-rrrr-0002", "dev-rrrr-0003"
    NAMES = {V1: "شاحنة 12 - محمد", V2: "Truck 4", V3: "ونش 7"}

    def rp(t, east, north=0.0, st="m", **kw):
        r = {"id": "", "t": int(t), "lat": LAT0 + north / 111320.0, "lon": LON0 + east / KM, "acc": 5.0, "sh": "Shift123", "src": "app", "st": st}
        r.update(kw)
        return r

    for i in range(61):                                  # V1: ten minutes east at 10 m/s, the last fix parked
        rstore.add_pos(dict(rp(base + i * 10_000, i * 100.0, st="m" if i < 60 else "p"), id=V1))
    for i in range(30):                                  # V2: starts five minutes later, going north
        rstore.add_pos(dict(rp(base + 300_000 + i * 10_000, 2000.0, north=i * 80.0), id=V2))
    rstore.add_pos(dict(rp(base, -1500.0, north=900.0, st="p"), id=V3))
    rstore.add_pos(dict(rp(base + 700_000, -1500.0, north=900.0, st="p"), id=V3))

    fp = FakeFP(rfolder)
    fp.names = NAMES
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    plugin.theme.on_change(d.refresh_theme)
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.resize(520, 800)
    d.show()
    settle()
    d.attach(rfolder)
    settle()
    part = d.replay
    check(d.tabs.count() == 4 and d.tabs.tabText(3) == i18n.tr("Replay"), f"a fourth tab: {d.tabs.tabText(3)}")
    check(part.banner.isHidden() and not part.on and not part.slider.isEnabled(), "nothing is loaded: the banner is hidden, the controls are off")

    # live vehicles on the layer first
    now = time.time() * 1000
    LIVE = {"live-aaaa-0001": (LON0 + 400 / KM, LAT0), "live-aaaa-0002": (LON0 - 700 / KM, LAT0 + 600 / 111320.0)}
    for dev, (lon, lat) in LIVE.items():
        d.model.feed({"id": dev, "name": dev, "lat": lat, "lon": lon, "t": int(now - 5000), "st": "s", "speed": 0.0, "cog": 10.0, "pe": 20.0,
                      "acc": 5.0, "sh": "S", "src": "app", "bat": 0.8}, arrival_ms=now - 4000)
    d.refresh()

    def layer_devs():
        lyr = d.layer.live()
        return {f["dev"]: f.geometry().asPoint() for f in lyr.getFeatures()} if lyr is not None else {}

    check(set(layer_devs()) == set(LIVE), f"the live vehicles are on the layer ({sorted(layer_devs())})")

    def wait_load(secs=15):
        end = time.time() + secs
        settle(0.05)
        while time.time() < end and (background.busy() or not part.load_btn.isEnabled()):
            settle(0.05)

    y, mo, da = (int(x) for x in day5.split("-"))
    part.date.setDate(QDate(y, mo, da))
    check(part.date.text() == day5, f"the date edit reads year-month-day, left to right, in Arabic too ({part.date.text()})")
    d.tabs.setCurrentIndex(3)
    part.load()
    check(not part.load_btn.isEnabled() and part.status.text() == i18n.tr("Loading the day…"), "loading: the button waits and says so")
    wait_load()
    check(part.rd is not None and part.on and not part.banner.isHidden(), "loaded: the replay is on and the banner shows")
    check(sorted(part.rd.devs()) == [V1, V2, V3] and part.day == day5, f"the day's vehicles ({part.rd.devs()})")
    lo_t, hi_t = part.rd.span()
    check(lo_t == base and hi_t == base + 700_000, f"the span runs from the first to the last record ({lo_t - base}, {hi_t - base})")
    check(part.slider.minimum() == 0 and part.slider.maximum() == 700 and part.slider.value() == 0, f"slider range {part.slider.maximum()} s")
    check(part.slider.layoutDirection() == Qt.LayoutDirection.LeftToRight and part.date.layoutDirection() == Qt.LayoutDirection.LeftToRight,
          "the slider and the date are left to right even in Arabic")
    check(set(layer_devs()) == {V1, V3}, f"the layer shows the replay at the start: two vehicles, V2 not yet there ({sorted(layer_devs())})")
    names_on_layer = {f["dev"]: f["name"] for f in d.layer.live().getFeatures()}
    check(names_on_layer.get(V1) == NAMES[V1], f"the replayed vehicles carry their names ({names_on_layer})")
    check(part.clock.text().replace("⁦", "").replace("⁩", "") == dt.datetime.fromtimestamp(base / 1000).strftime("%H:%M:%S"), "the clock shows the moment")
    check(day5 in part.banner_lbl.text(), f"the banner names the day ({part.banner_lbl.text()})")

    part.seek(base + 120_000)
    g = layer_devs()
    check(set(g) == {V1, V3} and abs((g[V1].x() - (LON0 + 1200 / KM)) * KM) < 1.0, f"two minutes in: V1 is 1,200 m east ({(g[V1].x() - LON0) * KM:.0f})")
    check(part.slider.value() == 120, "the slider follows")
    # the live refresh must not overwrite the replay
    d.model.feed({"id": "live-aaaa-0001", "name": "x", "lat": LAT0, "lon": LON0 + 450 / KM, "t": int(time.time() * 1000), "st": "s", "speed": 0.0,
                  "cog": 10.0, "pe": 20.0, "acc": 5.0, "sh": "S", "src": "app", "bat": 0.8})
    d.refresh()
    check(set(layer_devs()) == {V1, V3}, "a live update arrives: the layer still shows the replay")
    check(d.rows.rowCount() == 2, "the table stays live")
    # playing with a driven clock
    check(part.speed == 60 and part.speed_btns[60].isChecked(), "the default speed is 60x")
    part.play()
    check(part.playing and part.play_btn.text() == i18n.tr("Pause"), "playing: the button offers Pause")
    t_before = part.t
    part.tick(1000)
    check(part.t - t_before == 60_000 and part.slider.value() == 180, f"1 s at 60x moves the day by a minute ({part.t - t_before} ms)")
    part.set_speed(300)
    part.tick(1000)
    check(part.t == base + 120_000 + 60_000 + 300_000 and part.slider.value() == 480, "1 s at 300x: five minutes")
    part.set_speed(10)
    part.tick(2000)
    check(part.slider.value() == 500, "10x: 2 s are 20 s")
    part.set_speed(1)
    part.tick(5000)
    check(part.slider.value() == 505 and part.speed_btns[1].isChecked() and not part.speed_btns[10].isChecked(), "1x: real time, one button is checked")
    part.pause()
    t_before = part.t
    part.tick(1000)
    check(not part.playing and part.t == t_before and part.play_btn.text() == i18n.tr("Play"), "paused: the clock does not move")
    # the slider
    part.slider.setValue(30)
    check(part.t == base + 30_000, "dragging the slider shows that moment")
    g = layer_devs()
    check(abs((g[V1].x() - (LON0 + 300 / KM)) * KM) < 1.0, "... and the layer follows it")
    part.set_speed(300)
    part.play()
    part.tick(10 ** 7)
    check(part.t == hi_t and not part.playing and part.slider.value() == part.slider.maximum(), "at the end of the day it pauses there")
    part.play()
    check(part.playing and part.t == lo_t, "play at the end starts again from the beginning")
    d.hide()
    part.tick(1000)
    check(not part.playing, "a hidden panel pauses the replay")
    d.show()
    settle(0.1)
    part.seek(base + 90_000)
    # back to live
    part.live_btn.click()
    settle(0.1)
    g = layer_devs()
    check(not part.on and part.banner.isHidden() and set(g) == set(LIVE), f"Back to live: banner gone, the live vehicles are on the layer ({sorted(g)})")
    check(abs((g["live-aaaa-0001"].x() - (LON0 + 450 / KM)) * KM) < 1.0, "... at their live positions")
    check(part.rd is not None, "the loaded day stays for another look")
    part.slider.setValue(100)
    check(part.on and not part.banner.isHidden() and set(layer_devs()) == {V1, V3}, "moving the slider again goes back into the replay")
    part.back_to_live()
    check(set(layer_devs()) == set(LIVE), "and out again")

    # a day without records keeps what is there; a failing load says why; a stale load is dropped
    part.date.setDate(QDate(2020, 1, 1))
    part.load()
    wait_load()
    check(part.status.text() == i18n.tr("No records on this day.") and part.day == day5 and part.load_btn.isEnabled(), "an empty day: said so, the old day stays")
    real = RP.load_day

    def boom(*a, **k):
        raise OSError("disk gone")

    RP.load_day = boom
    part.load()
    wait_load()
    RP.load_day = real
    check("disk gone" in part.status.text() and part.load_btn.isEnabled(), f"a failing load: the reason is shown ({part.status.text()})")
    part.date.setDate(QDate(2020, 1, 1))
    part.load()
    part.date.setDate(QDate(y, mo, da))
    part.load()
    wait_load()
    check(part.day == day5 and part.rd is not None and not part.rd.empty, "two loads in a row: the last one wins")
    part.dev.setCurrentIndex(0)
    check(part.dev.count() >= 3 and part.dev.itemData(0) == "", "the vehicle list: all, then the live vehicles")
    part.load(dev=V2)
    wait_load()
    check(part.rd.devs() == [V2], "one vehicle chosen: only it is loaded")
    part.back_to_live()

    # the Excel of a day five days old has that day's alerts
    d.model.log.append({"id": "old-1", "t": base + 5000, "dev": V1, "name": "شاحنة 12 - محمد", "kind": "speed", "val": 95.0, "lat": LAT0, "lon": LON0, "late": False})
    d.model.log.append({"id": "old-2", "t": base + 9000, "dev": V2, "name": "Truck 4", "kind": "stop", "val": 31.0, "lat": LAT0, "lon": LON0, "late": False})
    d.model.load_alerts()
    check(not [a for a in d.model.alert_list if a["id"].startswith("old-")], "(the panel's list holds only the last two days, as before)")
    d.date.setDate(QDate(y, mo, da))
    xl = os.path.join(work, "out", "day5.xlsx")
    os.makedirs(os.path.dirname(xl))
    check(d.export_excel(xl) == xl, "the workbook of the old day is written")
    import openpyxl  # noqa: E402

    wb = openpyxl.load_workbook(xl)
    al = wb[i18n.tr("Alerts")]
    check(al.max_row == 3, f"the old day's two alerts are in it ({al.max_row - 1})")

    # ---- the pictures
    if shots:
        os.makedirs(shots, exist_ok=True)
        part.set_speed(60)
        part.date.setDate(QDate(y, mo, da))
        part.load()
        wait_load()
        part.seek(base + 130_000)
        part.play()
        part.tick(1000)
        part.tick(1000)
        d.setFloating(True)
        d.resize(520, 800)
        d.show()
        d.tabs.setCurrentIndex(3)
        settle(0.5)
        d.widget().grab().save(os.path.join(shots, "replay_ar_light.png"))
        canvas = iface.mapCanvas()
        canvas.setLayers([d.layer.live()])
        canvas.setDestinationCrs(d.layer.live().crs())
        canvas.setExtent(d.layer.live().extent().buffered(0.01))
        canvas.refresh()
        for _ in range(60):
            settle(0.1)
            if not canvas.isDrawing():
                break
        canvas.grab().save(os.path.join(shots, "replay_map_ar_light.png"))
        plugin.theme.set_mode("dark")
        settle(0.4)
        d.tabs.setCurrentIndex(3)
        settle(0.3)
        d.widget().grab().save(os.path.join(shots, "replay_ar_dark.png"))
        d.tabs.setCurrentIndex(0)
        settle(0.3)
        d.widget().grab().save(os.path.join(shots, "replay_banner_over_vehicles_ar_dark.png"))
        plugin.theme.set_mode("light")
        part.pause()
        i18n.init("en")
        app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        d.retext()
        d.tabs.setCurrentIndex(3)
        settle(0.4)
        d.widget().grab().save(os.path.join(shots, "replay_en_light.png"))
    d.shutdown()
    d.deleteLater()
    settle(0.1)
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
