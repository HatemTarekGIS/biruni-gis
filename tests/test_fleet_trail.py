r"""Package A, the live trail: TrailBook (window, caps, breaks at gaps, fading buckets, a resent item changes nothing), the
volatile trails layer (diff updates, switch off, user delete), 1,000 vehicles in time, the rebuild after a restart, and the
panel's controls (on/off and minutes, kept in the settings).

Run:  engine\bin\python-qgis.bat tests\test_fleet_trail.py
"""
import math
import os
import shutil
import statistics
import tempfile
import time

from fleet_a_harness import DEVS, FakeFP, check, eight, finish, make_plugin, settle, vehicle_view

from qgis.core import QgsProject, QgsProperty, QgsSettings, QgsSymbolLayer  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402

from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import appearance as AP  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import model as M  # noqa: E402
from biruni.fleet import trail as TR  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402

T0 = 1_800_000_000_000
LAT0, LON0 = 30.0, 31.0
KM = 111320.0 * math.cos(math.radians(LAT0))


def pos(dev, t, east_m, north_m=0.0, **kw):
    d = {"id": dev, "t": T0 + t, "lat": LAT0 + north_m / 111320.0, "lon": LON0 + east_m / KM, "st": "m"}
    d.update(kw)
    return d


def line(book, dev, secs, step_s=10, step_m=100.0, start_s=0, start_m=0.0):
    """A straight drive east: a fix every step_s seconds."""
    for k in range(0, secs // step_s + 1):
        book.feed(pos(dev, (start_s + k * step_s) * 1000, start_m + k * step_m))


def count_pts(buckets):
    return sum(len(p) for polys in buckets.values() for p in polys)


work = tempfile.mkdtemp(prefix="biruni_fleet_trail_")
try:
    # ---- settings
    check(TR.clamp_minutes(1) == 5 and TR.clamp_minutes(9999) == 240 and TR.clamp_minutes("x") == 30 and TR.clamp_minutes(45) == 45,
          "the minutes are held between 5 and 240")
    check(TR.load_settings() == (True, 30), "default: trails on, 30 minutes")
    TR.save_settings(False, 500)
    check(TR.load_settings() == (False, 240), "saved and clamped")
    TR.save_settings(True, 30)

    # ---- the book
    b = TR.TrailBook(30)
    line(b, "veh-000001", 3600, 10)               # an hour, a fix every 10 s
    check(b.count() == TR.MAX_POINTS, f"at most {TR.MAX_POINTS} points per vehicle ({b.count()})")
    now = T0 + 3600_000
    bk = b.buckets("veh-000001", now)
    pts = count_pts(bk)
    check(set(bk) <= {0, 1, 2, 3} and 0 in bk and pts <= TR.MAX_POINTS + 4, f"buckets 0..3, newest first ({sorted(bk)}, {pts} points)")
    firsts = [pl[0] for polys in bk.values() for pl in polys]
    check(max(x for x, _y in firsts) <= LON0 + 3600 * 10 / KM and bk, "the newest points are the ones kept")
    # window: 120 points at 10 s = 20 minutes; with a 5 minutes window only the last 5
    b.set_window(5)
    w5 = b.buckets("veh-000001", now)
    n5 = count_pts(w5)
    check(18 <= n5 <= 40, f"a 5 minute window keeps about 30 points ({n5})")
    b.set_window(30)
    check(count_pts(b.buckets("veh-000001", now)) > n5, "a longer window shows more")
    check(b.buckets("nobody-0001", now) == {} and b.buckets("veh-000001", now + 3 * 3600_000) == {}, "no vehicle or nothing in the window: nothing")
    # a resent item and an older one change nothing; jitter adds nothing
    c0 = b.count()
    b.feed(pos("veh-000001", 3600_000, 360_000.0))
    b.feed(pos("veh-000001", 100_000, 10.0))
    b.feed(pos("veh-000001", 3600_000 + 5000, 360_000.0 + 1.0))
    check(b.count() == c0, "a resent or older item, or a 1 m jitter, adds no point")
    for bad in (None, 5, {}, {"id": "x"}, pos("veh-000001", 3700_000, 0, lat=95.0), pos("veh-000001", 3700_000, 0, lat="a"),
                pos("veh-000001", 3700_000, 0, lat=float("nan")), {"id": 5, "t": 1, "lat": 1, "lon": 1}, pos("veh-000001", -5, 1),
                pos("veh-000001", 3700_000, 0, k="beat"), pos("veh-000001", 3700_000, 0, g=3)):
        b.feed(bad)
    check(b.count() == c0, "hostile and non-position items add nothing")

    # no line crosses a gap
    g = TR.TrailBook(30)
    line(g, "veh-000002", 300, 10)                                      # 5 min of fixes
    g.feed(pos("veh-000002", 300_000 + 7 * 60_000, 9000.0))             # then 7 minutes of nothing (more than a hop may be)
    line(g, "veh-000002", 120, 10, start_s=300 + 7 * 60 + 10, start_m=9100.0)
    pl = [p for polys in g.buckets("veh-000002", T0 + 600_000 + 7 * 60_000).values() for p in polys]
    check(len(pl) >= 2 and all(max(x for x, _y in p) - min(x for x, _y in p) < 4000.0 / KM for p in pl),
          f"a silence longer than a hop breaks the line: no polyline spans the 6 km hole ({len(pl)} polylines)")
    gp = TR.TrailBook(30)
    line(gp, "veh-000003", 100, 10)
    gp.feed({"id": "veh-000003", "k": "gap", "t": T0 + 100_000, "dur": 60_000})
    line(gp, "veh-000003", 100, 10, start_s=110, start_m=1100.0)
    allp = [p for polys in gp.buckets("veh-000003", T0 + 220_000).values() for p in polys]
    check(len(allp) == 2, f"a gap marker breaks the line ({len(allp)})")
    ge = TR.TrailBook(30)
    line(ge, "veh-000004", 100, 10)
    ge.feed({"id": "veh-000004", "k": "shev", "ev": "pause", "t": T0 + 105_000})
    line(ge, "veh-000004", 100, 10, start_s=120, start_m=1200.0)
    check(len([p for polys in ge.buckets("veh-000004", T0 + 230_000).values() for p in polys]) == 2, "so does a pause of the shift")
    ge2 = TR.TrailBook(30)
    line(ge2, "veh-000004", 100, 10)
    ge2.feed({"id": "veh-000004", "k": "shev", "ev": "start", "t": T0 + 105_000})
    line(ge2, "veh-000004", 100, 10, start_s=110, start_m=1100.0)
    check(len([p for polys in ge2.buckets("veh-000004", T0 + 220_000).values() for p in polys]) == 1, "a start event does not")

    # the four buckets
    f = TR.TrailBook(20)                       # 20 minutes: a bucket is 5 minutes
    line(f, "veh-000005", 1200, 15, step_m=150.0)
    bk = f.buckets("veh-000005", T0 + 1200_000)
    check(sorted(bk) == [0, 1, 2, 3], f"a full window fills the four buckets ({sorted(bk)})")
    ends = {i: max(x for pl in bk[i] for x, _y in pl) for i in bk}
    check(ends[0] > ends[1] > ends[2] > ends[3], "bucket 0 is the newest, bucket 3 the oldest")
    joined = all(any(a[-1] == nb[0] for a in bk[i + 1] for nb in bk[i]) for i in range(3))
    check(joined, "neighbouring buckets share the point where they meet (no hole in the line)")
    check(TR.ALPHAS == (230, 170, 110, 60) and list(TR.ALPHAS) == sorted(TR.ALPHAS, reverse=True), "four alphas, falling with age")
    # total cap
    TR.MAX_TOTAL, keep = 600, TR.MAX_TOTAL
    capb = TR.TrailBook(30)
    for i in range(20):
        line(capb, f"veh-{i:06d}", 800, 10)
    check(capb.count() <= 600 and all(len(dq) >= 8 for dq in capb._d.values()) and len(capb._d) == 20, f"the total cap holds ({capb.count()})")
    TR.MAX_TOTAL = keep
    big = TR.TrailBook(30)
    t0 = time.perf_counter()
    for i in range(1000):
        line(big, f"veh-{i:06d}", 1200, 10, step_m=10.0 + i % 7)
    t_feed = time.perf_counter() - t0
    check(big.count() <= TR.MAX_TOTAL and big.count() == 120_000, f"1,000 vehicles x 120 points ({big.count()}, fed in {t_feed:.1f} s)")
    big.forget_before(T0 + 10 * 3600_000)
    check(big.count() == 0 and not big.devices(), "what is older than the window is forgotten")

    # ---- the layer
    tl = TR.TrailLayer()
    views = [vehicle_view(i, dev=f"veh-{i:06d}", color=("#D62728" if i % 2 else "#2CA02C")) for i in range(3)]
    book = TR.TrailBook(20)
    for v in views:
        line(book, v["dev"], 1200, 15, step_m=100.0)
    items = TR.trail_items(book, views, T0 + 1200_000)
    check(len(items) == 12 and {k[1] for k in items} == {0, 1, 2, 3}, f"four buckets per vehicle ({len(items)})")
    cols = {(k[0], k[1]): v[1] for k, v in items.items()}
    check([int(cols[("veh-000001", i)].split(",")[3]) for i in range(4)] == [230, 170, 110, 60] and cols[("veh-000001", 0)].startswith("214,39,40"),
          "the colour is the vehicle's, the alpha falls with age")
    check(tl.update(items) == 12, "twelve features made")
    lyr = tl.live()
    check(lyr is not None and lyr.name() == "مسارات المركبات" or lyr.name() == "Vehicle trails", "the layer is named")
    check(lyr.customProperty("biruni/volatile") is True and lyr.featureCount() == 12 and lyr.crs().authid() == "EPSG:4326", "volatile, 12 features, EPSG:4326")
    dd = lyr.renderer().symbol().symbolLayer(0).dataDefinedProperties().property(QgsSymbolLayer.Property.StrokeColor)
    check(dd.propertyType() == QgsProperty.Type.FieldBasedProperty and dd.field() == "color", "the colour is a plain field, not an expression")
    check(tl.update(items) == 0, "the same again changes nothing")
    items2 = TR.trail_items(book, views, T0 + 1200_000 + 60_000)
    n = tl.update(items2)
    check(0 < n <= 12 * 2, f"a minute later only what moved is touched ({n})")
    views[0]["color"] = "#9467BD"
    check(tl.update(TR.trail_items(book, views, T0 + 1200_000 + 60_000)) == 4, "a new colour changes the four features of that vehicle")
    items3 = {k: v for k, v in TR.trail_items(book, views, T0 + 1200_000 + 60_000).items() if k[0] != "veh-000002"}
    check(tl.update(items3) == 4 and lyr.featureCount() == 8, "a vehicle that is gone loses its features")
    prj = QgsProject.instance()
    check(prj.isDirty() is False, "the project stays clean")
    gone = []
    tl.gone.connect(lambda: gone.append(1))
    prj.removeMapLayer(lyr.id())
    check(gone == [1] and tl.live() is None, "the user deletes the layer: the panel is told")
    tl.update(items3)
    tl.remove()
    check(tl.live() is None and prj.isDirty() is False, "remove takes it away without making the project dirty")
    tl.disconnect_project()

    # 1,000 vehicles in time
    tl2 = TR.TrailLayer()
    bigviews = [vehicle_view(i, dev=f"veh-{i:06d}", color="#D62728") for i in range(1000)]
    bk2 = TR.TrailBook(30)
    for i in range(1000):
        line(bk2, f"veh-{i:06d}", 1200, 10, step_m=10.0 + i % 7)
    now = T0 + 1200_000
    t0 = time.perf_counter()
    it = TR.trail_items(bk2, bigviews, now)
    t_items = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    tl2.update(it)
    t_first = (time.perf_counter() - t0) * 1000
    ts = []
    for k in range(1, 4):
        t0 = time.perf_counter()
        tl2.update(TR.trail_items(bk2, bigviews, now + k * 5000))
        ts.append((time.perf_counter() - t0) * 1000)
    t0 = time.perf_counter()
    n_same = tl2.update(TR.trail_items(bk2, bigviews, now + 3 * 5000))
    t_same = (time.perf_counter() - t0) * 1000
    print(f"INFO 1000 trails: items {t_items:.0f} ms, first draw {t_first:.0f} ms, an update (5 s later) median {statistics.median(ts):.0f} ms, same {t_same:.0f} ms", flush=True)
    check(tl2.live().featureCount() >= 3000 and statistics.median(ts) < 800 and n_same == 0 and t_same < 800,
          f"1,000 vehicles: an update every 5 s costs {statistics.median(ts):.0f} ms, an unchanged one {t_same:.0f} ms")
    tl2.remove()
    tl2.disconnect_project()

    # ---- in the panel
    plugin = make_plugin()
    iface = plugin.iface
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    store = TrackStore(folder)
    now_real = time.time() * 1000
    pre = M.FleetModel(folder)
    eight(pre, now_real, store=store)
    fp = FakeFP(folder, {dv: nm for dv, nm in DEVS})
    TR.save_settings(True, 30)
    if os.path.exists(AP.store_path()):
        os.remove(AP.store_path())
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    iface.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.resize(520, 800)
    d.show()
    settle()
    d.attach(folder)
    settle()
    d.refresh()
    tlay = d.look.trails.live()
    check(tlay is not None and tlay.featureCount() > 8, f"after a restart the trails are back from the day's files ({tlay.featureCount() if tlay else None} features)")
    check(d.look.trail_box.isChecked() and d.look.trail_min.value() == 30 and d.look.trail_min.minimum() == 5 and d.look.trail_min.maximum() == 240,
          "the panel's box is ticked, 30 minutes, 5 to 240")
    check([n.layer().id() for n in QgsProject.instance().layerTreeRoot().findLayers()] == [d.layer.live().id(), tlay.id()], "the trails are under the vehicles")
    # the minutes
    def vertices():
        return sum(f.geometry().constGet().nCoordinates() for f in d.look.trails.live().getFeatures())

    n30 = vertices()
    d.look.trail_min.setValue(5)
    d.refresh()
    n5 = vertices()
    check(QgsSettings().value(TR.SETTING_MIN) in (5, "5") and n5 < n30, f"5 minutes: shorter trails, kept in the settings ({n30} -> {n5} vertices)")
    d.look.trail_min.setValue(30)
    # throttle: a second refresh a moment later does not redraw
    d.refresh(now_ms=time.time() * 1000 + 1000)
    calls = []
    orig = d.look.trails.update
    d.look.trails.update = lambda it: calls.append(1) or orig(it)
    d.refresh(now_ms=time.time() * 1000 + 2000)
    check(calls == [], "the layer is not redrawn on every refresh")
    d.refresh(now_ms=time.time() * 1000 + 12_000)
    check(calls == [1], "but is after five seconds")
    d.look.trails.update = orig
    # off
    d.look.trail_box.setChecked(False)
    check(d.look.trails.live() is None and QgsSettings().value(TR.SETTING_ON) in (False, "false") and d.layer.live() is not None, "switched off: the trails layer is gone, the vehicles stay")
    d.refresh()
    check(d.look.trails.live() is None, "and a refresh does not bring it back")
    d.look.trail_box.setChecked(True)
    check(d.look.trails.live() is not None, "switched on: it is back")
    # the vehicles layer off
    d.on_map.setChecked(False)
    check(d.look.trails.live() is None, "'Show on the map' off takes the trails away too")
    d.on_map.setChecked(True)
    d.refresh()
    check(d.look.trails.live() is not None, "...and on brings them back")
    # the user deletes the trails layer
    QgsProject.instance().removeMapLayer(d.look.trails.live().id())
    settle(0.1)
    check(d.look.trail_box.isChecked() is False and d.look.trail_on is False, "the user deletes the trails layer: trails are switched off")
    d.refresh()
    check(d.look.trails.live() is None, "and stay off")
    d.look.trail_box.setChecked(True)
    # a project change
    QgsProject.instance().clear()
    settle(0.2)
    d.refresh()
    check(d.look.trails.live() is not None and QgsProject.instance().isDirty() is False, "a project change: the layer is made again, the project is clean")
    # many vehicles: only those in the map (and the selected one)
    many = [vehicle_view(i, lon=31.0 + (i % 100) * 0.01, lat=30.0 + (i // 100) * 0.01) for i in range(2500)]
    iface.canvas.setDestinationCrs(d.layer.live().crs())
    from qgis.core import QgsRectangle  # noqa: E402

    iface.canvas.setExtent(QgsRectangle(31.0, 30.0, 31.3, 30.05))
    only = d.look._only(many)
    ex = iface.canvas.extent()
    inside = sum(1 for v in many if ex.xMinimum() <= v["lon"] <= ex.xMaximum() and ex.yMinimum() <= v["lat"] <= ex.yMaximum())
    check(only is not None and len(only) <= inside + 2 and len(only) >= inside - 2 and 0 < inside < 2500, f"above 2,000 vehicles only those in the map ({len(only)} of {len(many)})")
    check(d.look._only(many[:1500]) is None, "below it, all")
    d.shutdown()
    d.deleteLater()
    check(d.look.trails.live() is None, "shutdown removes the layer")
finally:
    shutil.rmtree(work, ignore_errors=True)
finish()
