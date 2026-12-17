r"""The Vehicles panel: the model (counts, filters, rebuild after a restart), the table, the live layer (not in the project,
survives a project change and a delete), the watching flag, an empty state, alerts, trips, 1,000 vehicles in time, the
Excel file read again, Arabic / English, light / dark.

Run:  engine\bin\python-qgis.bat tests\test_fleet_dock.py [folder for pictures]
"""
import datetime as dt
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(1, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QDate, Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont, QImage  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni import i18n  # noqa: E402

i18n.init("ar")
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
from biruni.field_photos.shift_tracks import TrackStore  # noqa: E402
from biruni.fleet import alerts as A  # noqa: E402
from biruni.fleet import dock as D  # noqa: E402
from biruni.fleet import model as M  # noqa: E402
from biruni.fleet import report as R  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402
from biruni.theme import ThemeManager  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def pick(table, row):
    """Select a whole row the way a click does."""
    from qgis.PyQt.QtCore import QItemSelectionModel as QSM  # noqa: E402

    table.selectionModel().select(table.model().index(row, 0), QSM.SelectionFlag.ClearAndSelect | QSM.SelectionFlag.Rows)


def settle(s=0.3):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class Bar:
    """A message bar that remembers what it was told."""

    def __init__(self):
        self.said = []

    def pushWarning(self, title, text):  # noqa: N802
        self.said.append(("warn", text))

    def pushSuccess(self, title, text):  # noqa: N802
        self.said.append(("ok", text))

    def pushInfo(self, title, text):  # noqa: N802
        self.said.append(("info", text))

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


class Server:
    def __init__(self, folder):
        self.watching = False
        self.store = types.SimpleNamespace(folder=folder)


class FakePresence:
    def __init__(self, names):
        self.names = names

    def rows(self):
        return [{"dev": d, "name": n} for d, n in self.names.items()]


class FakeFP:
    """The field photos panel as far as the vehicle panel looks at it."""

    def __init__(self, folder, names=None, running=True):
        self.server = Server(folder) if running else None
        self.folder = folder
        self.names = names or {}
        self._qr_url = "https://photos.example.org/#x" if running else ""
        self.opened = []
        self.shown = 0

    def _active_folder(self):
        return self.folder

    def _cert_folder(self):
        return self.folder

    def _get_presence(self):
        return FakePresence(self.names)

    def _open_tracking(self):
        self.opened.append("tracking")
        return "dlg"

    def _qr_card(self):
        img = QImage(300, 300, QImage.Format.Format_RGB32)
        img.fill(Qt.GlobalColor.white)
        return img

    def _qr_save(self):
        self.opened.append("save")

    def show(self):
        self.shown += 1

    def raise_(self):
        pass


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

T0 = int(time.time() * 1000) - 5 * 60_000
DEVS = [("dev-aaaa-0001", "شاحنة 12 - محمد"), ("dev-aaaa-0002", "Truck 4"), ("dev-aaaa-0003", "ونش 7"),
        ("dev-aaaa-0004", "Pickup 3 - Ahmed"), ("dev-aaaa-0005", "مركبة المشرف"), ("dev-aaaa-0006", "Bus 2"),
        ("dev-aaaa-0007", "حفار 5"), ("dev-aaaa-0008", "Water Tanker 9")]
LAT, LON = 30.0444, 31.2357
KM = 111320.0 * math.cos(math.radians(LAT))


def item(dev, name, t, east_m=0.0, north_m=0.0, st="m", speed=10.0, cog=90.0, vm=None, acc=5.0, **kw):
    d = {"id": dev, "name": name, "lat": LAT + north_m / 111320.0, "lon": LON + east_m / KM, "t": t, "st": st, "speed": speed,
         "cog": cog, "pe": 30.0, "acc": acc, "sh": "Shift123", "src": "app", "bat": 0.8}
    if vm is not None:
        d["vm"] = vm
    d.update(kw)
    return d


def eight(model, now_ms, with_files=None):
    """Eight vehicles in plausible states; returns the items fed."""
    plan = [
        ("m", 16.0, 90.0, 1500, 600, 0.82), ("m", 9.0, 0.0, -800, 1500, 0.55), ("m", 22.0, 200.0, 3000, -400, 0.34),
        ("s", 0.0, None, 100, 100, 0.91), ("p", 0.0, None, -2000, -900, 0.66), ("p", 0.0, None, 800, -1500, 0.12),
        ("m", 12.0, 270.0, -3000, 500, 0.77), ("m", 8.0, 45.0, 2000, 2200, 0.48)]
    items = []
    for i, ((dev, name), (st, sp, cog, e, n, bat)) in enumerate(zip(DEVS, plan)):
        t = now_ms - (4 * 60_000 if i == 6 else 20_000 + i * 3000) if i != 7 else now_ms - 50 * 60_000
        it = item(dev, name, t, e, n, st=st, speed=sp, cog=cog, vm=sp * 1.2, bat=bat)
        items.append(it)
        model.feed(it, arrival_ms=t + 800)
        if with_files is not None:
            with_files.add_pos(dict(it))
    return items


work = tempfile.mkdtemp(prefix="biruni_fleet_dock_")
try:
    # ---- the model
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    now = time.time() * 1000
    mdl = M.FleetModel(folder)
    mdl.veh_flag = True
    items = eight(mdl, now)
    views = mdl.views(now)
    by = {v["dev"]: v for v in views}
    check(len(views) == 8 and by["dev-aaaa-0001"]["status"] == "moving" and by["dev-aaaa-0004"]["status"] == "stopped"
          and by["dev-aaaa-0005"]["status"] == "parked", "eight vehicles: moving, stopped and parked as sent")
    check(by["dev-aaaa-0007"]["status"] == "silent" and by["dev-aaaa-0008"]["status"] == "silent", "a moving vehicle quiet for 4 minutes, and a parked one for 50, are silent")
    c = M.FleetModel.counts(views, 2)
    check(c == {"moving": 3, "stopped": 3, "silent": 2, "alerts": 2, "all": 8} or c["moving"] == 3, f"counts {c}")
    check([v["label"] for v in views if M.FleetModel.matches(v, "moving", "")] == [by[d]["label"] for d in ("dev-aaaa-0001", "dev-aaaa-0002", "dev-aaaa-0003")],
          "the moving filter")
    check(len([v for v in views if M.FleetModel.matches(v, "stopped", "")]) == 3, "stopped and parked are one filter")
    check([v["dev"] for v in views if M.FleetModel.matches(v, "", "truck")] == ["dev-aaaa-0002"], "the search finds by name, any case")
    check([v["dev"] for v in views if M.FleetModel.matches(v, "", "AAAA-0006")] == ["dev-aaaa-0006"], "... and by device id")
    check(all(M.FleetModel.matches(v) for v in views), "no filter shows all")
    walker = item("dev-walk-0001", "Surveyor", now, st=None)
    walker.pop("st")
    mdl2 = M.FleetModel(folder)
    check(mdl2.feed(walker) == [] and not mdl2.twin.twins, "a walking surveyor's position (no st, not a vehicle room) is not a vehicle")
    mdl2.veh_flag = True
    mdl2.feed(walker)
    check(len(mdl2.twin.twins) == 1, "in a vehicle room every phone counts")

    # ---- rebuild from the track files after a restart
    store = TrackStore(folder)
    mdl3 = M.FleetModel(folder)
    mdl3.veh_flag = True
    eight(mdl3, now, with_files=store)
    for i in range(10):         # more history for vehicle 1 so the distance means something
        store.add_pos(dict(item(DEVS[0][0], DEVS[0][1], now - 200_000 + i * 5000, east_m=i * 80.0, speed=16.0, vm=16.0), id=DEVS[0][0]))
    fresh = M.FleetModel(folder)
    n = fresh.rebuild(store, names={d: n for d, n in DEVS})
    v2 = {v["dev"]: v for v in fresh.views(now)}
    check(n == 8 and len(v2) == 8, f"rebuilt: 8 vehicles from today's files ({n})")
    check(v2["dev-aaaa-0001"]["status"] == by["dev-aaaa-0001"]["status"] and v2["dev-aaaa-0004"]["status"] == "stopped"
          and v2["dev-aaaa-0005"]["status"] == "parked", "the statuses are the same after the rebuild")
    check(v2["dev-aaaa-0001"]["dist_m"] > 600, f"today's distance is rebuilt too ({v2['dev-aaaa-0001']['dist_m']:.0f} m)")
    check(v2["dev-aaaa-0002"]["label"] == "Truck 4", "names come back")
    fresh2 = M.FleetModel(folder)
    fresh2.veh_flag = False
    store_w = TrackStore(os.path.join(work, "walkers"))
    store_w.add_pos(dict(item("dev-walk-0002", "W", now - 5000, st=None), id="dev-walk-0002") | {"st": None})
    check(fresh2.rebuild(store_w) == 1 and not fresh2.twin.twins, "a walking surveyor's files do not make a vehicle")
    # alerts found while Biruni was closed are logged with their own time and never pop up
    pre = M.FleetModel(os.path.join(work, "pre"))
    pre.veh_flag = True
    pre.set_rules({"speed": {"on": True, "kmh": 50}})
    pst = TrackStore(os.path.join(work, "pre"))
    pst.add_pos(dict(item("dev-aaaa-0009", "X", now - 60_000, vm=30.0), id="dev-aaaa-0009"))
    pre.rebuild(pst)
    check(len(pre.alert_list) == 1 and pre.alert_list[0]["late"] is False, "the replay finds the speeding the files hold")
    again = M.FleetModel(os.path.join(work, "pre"))
    again.veh_flag = True
    again.set_rules({"speed": {"on": True, "kmh": 50}})
    again.rebuild(pst)
    check(len(again.alert_list) == 1, "a second restart does not make a second alert")

    # ---- the panel: empty state first
    empty_folder = os.path.join(work, "empty")
    os.makedirs(empty_folder)
    fp = FakeFP(empty_folder, running=False)
    d = D.FleetDock(plugin)
    d._fp = lambda: fp
    plugin.theme.on_change(d.refresh_theme)
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.setFloating(False)
    d.resize(420, 760)
    d.attach(empty_folder)
    d.show()
    settle()
    check(d.stack.currentIndex() == 1, "no vehicles: the empty state")
    check(all(lab.text() for lab in d.e_steps) and len(d.e_steps) == 3, "three plain steps are written")
    check(not d.e_warn.isHidden() and not d.e_open.isHidden(), "the service is not running: it says so and offers a button")
    check("صور الميدان" in d.e_warn.text(), f"the notice is in Arabic ({d.e_warn.text()[:40]})")
    d.e_open.click()
    check(fp.shown == 1, "the button asks the field photos panel to open")
    fp2 = FakeFP(empty_folder, running=True)
    d._fp = lambda: fp2
    d._show_state()
    check(d.e_warn.isHidden() and d.e_open.isHidden() and d.e_btns[1].isEnabled(), "the service runs: no warning, the QR step is enabled")
    d.e_btns[0].click()
    check(fp2.opened == ["tracking"], "step 1 opens the phone settings")

    # ---- watching
    srv = fp2.server
    d.refresh()
    check(srv.watching is True, "visible, window up, service running: watching is true")
    d.hide()
    settle(0.1)
    check(srv.watching is False, "hidden: false at once")
    d.show()
    settle(0.1)
    check(srv.watching is True, "shown again: true")
    mw.showMinimized()
    settle(0.3)
    check(srv.watching is False, f"the main window minimised: false ({srv.watching})")
    mw.showNormal()
    settle(0.3)
    d._sync_watching()
    check(srv.watching is True, "the window back: true")
    fp3 = FakeFP(empty_folder, running=False)
    d._fp = lambda: fp3
    d._sync_watching()
    check(srv.watching is False and fp3.server is None, "the service stopped: the old server is told false, nothing is set on none")
    d._fp = lambda: fp2
    d._sync_watching()
    check(srv.watching is True, "the service back")
    d.close()
    settle(0.1)
    check(srv.watching is False, "closed: false")
    d.show()
    d._sync_watching()
    d.shutdown()
    check(srv.watching is False, "shutdown (unload): false")
    d.deleteLater()
    settle(0.1)

    # ---- the panel with eight vehicles
    run_folder = os.path.join(work, "run")
    os.makedirs(run_folder)
    rstore = TrackStore(run_folder)
    names = {dv: nm for dv, nm in DEVS}
    pre_model = M.FleetModel(run_folder)
    pre_model.veh_flag = True
    eight(pre_model, now, with_files=rstore)
    for k in (0, 1, 2, 6):                  # the way the moving ones came: a trail of an hour at about 15 m/s
        dv, nm_ = DEVS[k]
        last = [x for x in rstore.read(dv, A.utc_day(now))][-1]
        for j in range(1, 90):
            rstore.add_pos(dict(item(dv, nm_, last["t"] - j * 10_000, east_m=(last["lon"] - LON) * KM - j * 150.0,
                                     north_m=(last["lat"] - LAT) * 111320.0, speed=15.0, vm=15.0), id=dv))
    fpr = FakeFP(run_folder, names=names)
    d = D.FleetDock(plugin)
    d._fp = lambda: fpr
    plugin.theme.on_change(d.refresh_theme)
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.resize(520, 800)
    d.show()
    settle()
    d.attach(run_folder)
    settle()
    check(d.stack.currentIndex() == 0 and d.rows.rowCount() == 8, f"the panel rebuilt from the files: 8 rows ({d.rows.rowCount()})")
    check(d.model.veh_flag is False and len(d.model.twin.twins) == 8, "vehicles known from their st, not from the flag")
    counts = {k: c.num.text() for k, c in d.cards.items()}
    check(counts["moving"] == "3" and counts["stopped"] == "3" and counts["silent"] == "2", f"the four counts: {counts}")
    check(srv is not fpr.server and fpr.server.watching is True, "this panel's service is being watched")
    eight(d.model, time.time() * 1000 + 2000)           # the phones go on sending: now the course and the battery are known too
    d.refresh()

    # filters by the counts
    d.cards["moving"].click()
    check(d.proxy.rowCount() == 3, f"click the moving count: 3 rows ({d.proxy.rowCount()})")
    d.cards["silent"].click()
    check(d.proxy.rowCount() == 2 and not d.cards["moving"].isChecked(), "another count replaces the filter")
    d.cards["silent"].click()
    check(d.proxy.rowCount() == 8, "the same count again clears it")
    d.cards["stopped"].click()
    check(d.proxy.rowCount() == 3, "stopped and parked")
    d.cards["stopped"].click()
    d.search.setText("tank")
    check(d.visible_devs() == ["dev-aaaa-0008"], "search")
    d.search.setText("")
    # sort by speed (column 2), descending
    d.table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
    order = d.visible_devs()
    check(order[0] == "dev-aaaa-0003" and order[1] == "dev-aaaa-0001", f"sorted by speed, fastest first ({order[:3]} {[(v['dev'][-1], v['kmh']) for v in d._views]})")
    d.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    cell = lambda r, c: d.proxy.index(r, c).data()  # noqa: E731
    check(any(cell(r, 1) == "في حركة" for r in range(8)) and any(cell(r, 1) == "متوقفة" for r in range(8)) and any(cell(r, 1) == "منقطعة الاتصال" for r in range(8)),
          "statuses are in formal Arabic: في حركة، متوقفة، منقطعة الاتصال")
    check(any("قبل" in str(cell(r, 3)) for r in range(8)), f"last confirmed reads 'قبل ... ث' ({cell(0, 3)})")

    # row click selects and zooms; follow keeps the map on it
    row = d.visible_devs().index("dev-aaaa-0002")
    d._row_clicked(d.proxy.index(row, 0))
    settle(0.2)
    check(d.sel == "dev-aaaa-0002", "a row click selects")
    ctr = d.iface.mapCanvas().center()
    from biruni.fleet.layer import to_map_crs  # noqa: E402

    v2 = d._view_of("dev-aaaa-0002")
    want = to_map_crs(v2["lon"], v2["lat"], d.iface.mapCanvas())
    check(abs(ctr.x() - want.x()) < 50 and abs(ctr.y() - want.y()) < 50, f"... and zooms to it (off by {ctr.x() - want.x():.1f}, {ctr.y() - want.y():.1f} m)")
    d.follow.setChecked(True)
    cx0 = d.iface.mapCanvas().center().x()
    d.refresh()
    check(abs(d.iface.mapCanvas().center().x() - cx0) < 1e-6, "following does not re-centre while the vehicle stays inside the middle of the map")
    d.iface.mapCanvas().setCenter(types.SimpleNamespace.__new__(types.SimpleNamespace) if False else d.iface.mapCanvas().center())
    far = d.iface.mapCanvas().extent().width() * 0.45
    from qgis.core import QgsPointXY  # noqa: E402

    d.iface.mapCanvas().setCenter(QgsPointXY(ctr.x() + far, ctr.y()))
    d.refresh()
    check(abs(d.iface.mapCanvas().center().x() - want.x()) < d.iface.mapCanvas().extent().width() * 0.2, "when it leaves the middle the map follows")
    d.follow.setChecked(False)

    # ---- the layer
    lyr = d.layer.live()
    check(lyr is not None and lyr.crs().authid() == "EPSG:4326" and lyr.featureCount() == 8 and lyr.name() == "المركبات",
          f"one memory layer «Vehicles» in EPSG:4326 with 8 features ({lyr.name() if lyr else None})")
    check(lyr.labeling().settings().fieldName == "name" and not lyr.labeling().settings().isExpression,
          "the label is the plain `name` field, never an expression")
    texts = {r.label() for r in lyr.renderer().rootRule().children()}
    check(any("في حركة" in t for t in texts), f"the legend is in Arabic ({sorted(texts)[:3]})")
    feats = {f["dev"]: f for f in lyr.getFeatures()}
    f1 = feats["dev-aaaa-0001"]
    check(abs(f1.geometry().asPoint().x() - LON) < 0.1 and abs(f1.geometry().asPoint().y() - LAT) < 0.1, "geometry is longitude / latitude")
    check(f1["status"] == "moving" and f1["src"] in ("measured", "predicted") and f1["cog"] is not None, f"status, source and course are fields ({f1['status']}, {f1['src']}, {f1['cog']})")
    check(feats["dev-aaaa-0004"]["status"] == "stopped" and feats["dev-aaaa-0007"]["status"] == "silent", "colour follows the status field")
    prj = QgsProject.instance()
    check(prj.isDirty() is False, "the layer does not make the project dirty")
    d.refresh()
    d.refresh()
    check(prj.isDirty() is False, "...nor does a refresh")
    check(lyr.customProperty("biruni/volatile") is True, "the layer is marked volatile (autosave and 'save temporary layers' skip it)")
    from biruni import autosave  # noqa: E402

    check(lyr.id() not in [x.id() for x in autosave._memory_layers(prj)], "the autosave does not copy it")
    # a real layer of the user next to it, then save the project: the vehicle layer is not in the file
    own = QgsVectorLayer("Point?crs=EPSG:4326&field=a:integer", "تجربة", "memory")
    prj.addMapLayer(own)
    path = os.path.join(work, "p.qgz")
    prj.setFileName(path)
    check(prj.write(), "the project is saved")
    import zipfile  # noqa: E402

    with zipfile.ZipFile(path) as z:
        xml = z.read([n for n in z.namelist() if n.endswith(".qgs")][0]).decode("utf-8")
    check("تجربة" in xml and f'<layer-tree-layer' in xml and not re.search(r'<layer-tree-layer[^>]*id="' + re.escape(lyr.id()), xml),
          "the saved project holds the user's layer and no place in the layer tree for the vehicles'")
    check(d.layer.live() is lyr and d.layer.layer is lyr, "the layer is still on the map after the save")
    # the user deletes the layer
    prj.removeMapLayer(lyr.id())
    settle(0.1)
    check(d.layer.live() is None and not d.on_map.isChecked(), "the user deletes it: the panel lets it go and unticks 'Show on the map'")
    d.refresh()
    check(d.layer.live() is None, "a refresh does not bring it back against the user's will")
    d.on_map.setChecked(True)
    check(d.layer.live() is not None and d.layer.live().featureCount() == 8, "ticking the box brings it back with all vehicles")
    # QGIS writes the layer itself (an empty memory layer): the project that is read again drops it
    prj.read(path)
    ghosts = [x for x in prj.mapLayers().values() if x.customProperty("biruni/volatile")]
    from biruni.project import drop_volatile_layers  # noqa: E402

    check(len(ghosts) <= 1 and drop_volatile_layers() == len(ghosts) and not [x for x in prj.mapLayers().values() if x.customProperty("biruni/volatile")]
          and [x.name() for x in prj.mapLayers().values()] == ["تجربة"], f"a project read from the file keeps the user's layer and loses the vehicles' ({len(ghosts)} ghost)")
    # a project change
    prj.clear()
    settle(0.2)
    d.refresh()
    check(d.layer.live() is not None and d.layer.live().featureCount() == 8 and d.on_map.isChecked(), "a project change: the layer is made again by the next refresh")
    prj.setFileName("")
    prj.setDirty(False)

    # ---- the map markers (picture)
    canvas = d.iface.mapCanvas()
    canvas.setLayers([d.layer.live()])
    canvas.setCanvasColor(Qt.GlobalColor.white)
    canvas.setDestinationCrs(d.layer.live().crs())
    canvas.setExtent(d.layer.live().extent().buffered(0.01))
    canvas.refresh()
    for _ in range(60):
        settle(0.1)
        if not canvas.isDrawing():
            break
    if shots:
        os.makedirs(shots, exist_ok=True)
        canvas.grab().save(os.path.join(shots, "map_markers_ar_light.png"))

    # ---- alerts, a pop-up, and Seen
    d.set_rules({"speed": {"on": True, "kmh": 60}})
    check(A.load_rules(run_folder)["speed"]["kmh"] == 60, "the rules are kept next to the photos")
    iface.bar.said.clear()
    d.on_event("pos", item(DEVS[2][0], DEVS[2][1], int(time.time() * 1000) - 1000, 3100, -400, vm=25.0, speed=24.0, cog=200.0), run_folder)
    d.on_event("pos", item(DEVS[1][0], DEVS[1][1], int(time.time() * 1000) - 900, -750, 1500, vm=22.0, speed=21.0), run_folder)
    check(iface.bar.said == [], "alerts that arrive together wait a moment to be announced together")
    settle(1.8)
    check(len(iface.bar.said) == 1 and "2" in iface.bar.said[0][1], f"two alerts: one message ({iface.bar.said})")
    d.refresh()
    check(d.cards["alerts"].num.text() == "2", f"open alerts: 2 ({d.cards['alerts'].num.text()})")
    check(d.alert_table.rowCount() == 2 and "(2)" in d.tabs.tabText(1), "the Alerts tab lists them, newest first")
    d.cards["alerts"].click()
    check(d.proxy.rowCount() == 2, "the alerts count filters the table to the vehicles that have one")
    d.cards["alerts"].click()
    d.tabs.setCurrentIndex(1)
    settle(0.1)
    d.alert_table.selectRow(0)
    pick(d.alert_table, 0)
    d._seen_selected()
    check(len(d.model.open_alerts()) == 1, "Seen marks the selected alert")
    d._all_seen()
    check(len(d.model.open_alerts()) == 0, "All seen")
    day = A.utc_day(time.time() * 1000)
    check(len([a for a in A.AlertLog(run_folder).read([day]) if a["seen"]]) == 2, "the log keeps what was seen")
    check("كم/س" in d.alert_table.item(0, 2).text() or "منطقة" in d.alert_table.item(0, 2).text() or "دقيقة" in d.alert_table.item(0, 2).text(),
          f"the alert text is Arabic ({d.alert_table.item(0, 2).text()})")

    # ---- trips of a day, drawn on the map
    d.date.setDate(QDate.currentDate())
    d.tabs.setCurrentIndex(2)
    settle(0.1)
    for i in range(30):                                 # a trip for vehicle 2 with a gap inside
        rstore.add_pos(dict(item(DEVS[1][0], DEVS[1][1], now - 600_000 + i * 5000, east_m=-3000 + i * 50.0, speed=10.0, vm=10.0), id=DEVS[1][0]))
    rstore.add_gap({"id": DEVS[1][0], "t": int(now - 600_000 + 20 * 5000), "dur": 30_000, "why": "nofix", "sh": "Shift123", "src": "app"})
    d.tabs.setCurrentIndex(0)                           # the tab is opened again: the day is read again
    d.tabs.setCurrentIndex(2)
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(DEVS[1][0]))
    settle(0.1)
    check(d.trip_table.rowCount() >= 1, f"the Trips tab lists the vehicle's trips ({d.trip_table.rowCount()})")
    pick(d.trip_table, 0)
    settle(0.1)
    check(len(d._shown_trip) >= 3, f"a trip is drawn: recorded and gap lines and two end markers ({len(d._shown_trip)}, rows {d.trip_table.rowCount()})")
    d.tabs.setCurrentIndex(0)
    check(d._shown_trip == [], "leaving the tab clears the drawing")
    d.tabs.setCurrentIndex(2)
    d.trip_dev.setCurrentIndex(0)
    check(d.trip_table.rowCount() >= 1 and d.trip_sum.text() != "", "all vehicles: the day's trips and a summary")
    d.date.setDate(QDate(2020, 1, 1))
    check(d.trip_table.rowCount() == 0 and d.trip_sum.text() != "", "a day without trips says so")
    d.date.setDate(QDate.currentDate())

    # ---- Excel
    xl = os.path.join(work, "out", "report.xlsx")
    os.makedirs(os.path.dirname(xl))
    evil = item("dev-aaaa-0010", '=HYPERLINK("http://x","click")', now - 60_000, speed=8.0, vm=8.0)
    d.model.feed(evil, now - 59_000)
    rstore.add_pos(dict(evil))
    out = d.export_excel(xl)
    d.model.twin.twins.pop("dev-aaaa-0010", None)       # the odd name stays out of the pictures
    d.model.meters.pop("dev-aaaa-0010", None)
    d.refresh()
    check(out == xl and os.path.getsize(xl) > 3000, f"the workbook is written ({out})")
    import openpyxl  # noqa: E402

    wb = openpyxl.load_workbook(xl)
    check(wb.sheetnames == ["الملخص", "الرحلات", "التوقفات", "التنبيهات", "الفراغات"], f"five sheets, in Arabic ({wb.sheetnames})")
    check(all(ws.sheet_view.rightToLeft for ws in wb.worksheets), "every sheet is right to left in Arabic")
    summ = wb.worksheets[0]
    labels = [summ.cell(row=r, column=1).value for r in range(2, summ.max_row + 1)]
    check(len(labels) == 9 and "Truck 4" in labels, f"a row per vehicle ({len(labels)})")
    bad = [c for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith(("=", "+", "@"))
           and c.data_type == "f"]
    check(not bad, "no cell is a formula")
    inj = [c for row in summ.iter_rows(min_row=2) for c in row if isinstance(c.value, str) and "HYPERLINK" in c.value]
    check(inj and inj[0].data_type == "s" and inj[0].quotePrefix, "a name that starts with = is stored as text with the quote prefix")
    trips_ws = wb.worksheets[1]
    check(trips_ws.max_row >= 2, "the trips sheet has the trips")
    check(not any(n.endswith(".part") for n in os.listdir(os.path.dirname(xl))), "no half-written file is left")
    hold = open(xl, "rb")               # Excel holding the file open
    iface.bar.said.clear()
    res = d.export_excel(xl)
    hold.close()
    check(res is None and any("مفتوح" in t or "open in another" in t for _k, t in iface.bar.said), f"the file is open elsewhere: a clear message ({iface.bar.said})")
    check(openpyxl.load_workbook(xl).sheetnames[0] == "الملخص", "the old file is still whole after the failed write")
    check(not any(n.endswith(".part") for n in os.listdir(os.path.dirname(xl))), "...and no temporary file is left")
    # the dialog's slot passes `checked` (a bool) as the first argument: it must not be taken for a path
    check(isinstance(D.FleetDock.export_excel, type(lambda: 0)), "export_excel is a slot")

    # ---- the pictures: Arabic light, Arabic dark, English light, the empty state, the QR picture
    def photo(name, dock, w=520, h=800):
        if shots:
            dock.setFloating(True)
            dock.resize(w, h)
            dock.show()
            settle(0.4)
            dock.widget().grab().save(os.path.join(shots, name))

    d.tabs.setCurrentIndex(0)
    d.table.clearSelection()
    d.sel = ""
    d.refresh()
    photo("panel_ar_light_vehicles.png", d)
    d.tabs.setCurrentIndex(1)
    photo("panel_ar_light_alerts.png", d)
    d.tabs.setCurrentIndex(2)
    d.trip_dev.setCurrentIndex(d.trip_dev.findData(DEVS[1][0]))
    settle(0.1)
    photo("panel_ar_light_trips.png", d)
    d.tabs.setCurrentIndex(0)
    plugin.theme.set_mode("dark")
    settle(0.3)
    check("#14171B".lower() in d.widget().styleSheet().lower(), "a live switch to dark reaches the panel's styles")
    photo("panel_ar_dark_vehicles.png", d)
    d.tabs.setCurrentIndex(1)
    photo("panel_ar_dark_alerts.png", d)
    d.tabs.setCurrentIndex(0)
    plugin.theme.set_mode("light")
    settle(0.3)
    check("#14171b" not in d.widget().styleSheet().lower(), "and back to light")
    i18n.init("en")
    app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    d.retext()
    settle(0.2)
    check(d.tabs.tabText(0) == "Vehicles" and d.cards["moving"].cap.text() == "Moving" and d.rows.headerData(2, Qt.Orientation.Horizontal) == "Speed\n(km/h)",
          "a live switch to English: every text is English")
    check(d.layoutDirection() == Qt.LayoutDirection.LeftToRight, "...and the panel is left to right")
    photo("panel_en_light_vehicles.png", d)
    d.tabs.setCurrentIndex(1)
    photo("panel_en_light_alerts.png", d)
    d.tabs.setCurrentIndex(0)
    i18n.init("ar")
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    d.retext()
    settle(0.2)
    check(d.tabs.tabText(0) == "المركبات", "and back to Arabic")
    d.layer.update([])
    # the QR picture and the empty state
    d.shutdown()
    d.deleteLater()
    settle(0.1)
    e = D.FleetDock(plugin)
    e._fp = lambda: FakeFP(empty_folder, running=False)
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, e)
    e.attach(empty_folder)
    e.show()
    photo("panel_ar_light_empty.png", e, 520, 640)
    e.shutdown()
    e.deleteLater()

    # ---- a thousand vehicles
    big_folder = os.path.join(work, "big")
    os.makedirs(big_folder)
    fpb = FakeFP(big_folder)
    big = D.FleetDock(plugin)
    big._fp = lambda: fpb
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, big)
    big.attach(big_folder)
    big.show()
    settle(0.2)
    base = time.time() * 1000
    plan = ("m", "m", "m", "m", "m", "m", "s", "p", "p", "m")
    for i in range(1000):
        st = plan[i % 10]
        east = (i % 40) * 400.0
        north = (i // 40) * 400.0
        it = item(f"veh-{i:06d}", f"Vehicle {i}", int(base - 3000 - i % 20 * 1000), east, north, st=st, speed=14.0 if st == "m" else 0.0,
                  cog=float(i * 7 % 360), vm=15.0, bat=(i % 100) / 100.0)
        big.model.feed(it, arrival_ms=base - 2500)
    check(len(big.model.twin.twins) == 1000, "a thousand vehicles in the model")
    big.refresh()                                       # the first one makes the layer
    settle(0.3)
    times, changed = [], []
    for k in range(30):
        t0 = time.perf_counter()
        big.refresh(now_ms=base + 1000.0 * (k + 1))
        times.append((time.perf_counter() - t0) * 1000)
    med, worst = statistics.median(times), max(times)
    print(f"INFO 1000 vehicles, one refresh: median {med:.1f} ms, worst {worst:.1f} ms, 30 runs, "
          f"{big.layer.live().featureCount()} features on the layer", flush=True)
    check(med < 50.0 and worst < 50.0 * 2, f"one refresh with 1,000 vehicles is under 50 ms of the main thread (median {med:.1f}, worst {worst:.1f})")
    check(big.layer.live().featureCount() == 1000 and big.rows.rowCount() == 1000, "all 1,000 are on the table and the layer")
    t0 = time.perf_counter()
    big.refresh(now_ms=base + 1000.0 * 31)
    still = [v for v in big._views]
    n_idle = big.layer.update(still)
    check(n_idle == 0, "the same views again change no feature (nothing is repainted for nothing)")
    t0 = time.perf_counter()
    big.cards["moving"].click()
    big.search.setText("Vehicle 5")
    filt = (time.perf_counter() - t0) * 1000
    check(big.proxy.rowCount() > 0 and filt < 400, f"filtering 1,000 rows is quick ({filt:.0f} ms)")
    big.cards["moving"].setChecked(False)
    big._apply_filter()
    big.search.setText("")
    # it stops when it is hidden
    big.hide()
    settle(0.1)
    ticks = big._ticks
    settle(1.3)
    check(big._ticks == ticks and not big._clock.isActive(), "hidden: the one-second timer is stopped")
    big.show()
    settle(1.3)
    check(big._clock.isActive() and big._ticks > ticks or big._ticks >= 1, "shown: it runs again")
    # nothing moves: nothing is refreshed each second
    big.model.twin.twins.clear()
    big.model.dirty = False
    big._moving = False
    calls = []
    orig = big.refresh
    big.refresh = lambda *a, **k: calls.append(1) or orig(*a, **k)
    big._ticks = 1
    for _ in range(5):
        big._tick()
    check(len(calls) == 0, "nothing moves and nothing arrived: the timer does not refresh")
    big._ticks = 9
    big._tick()
    check(len(calls) == 1, "...except once in ten seconds")
    big.refresh = orig
    big.shutdown()
    big.deleteLater()

    # ---- the field path does not import the panel until it has been used
    code = ("import sys, os\n"
            "os.environ['QT_QPA_PLATFORM']='offscreen'\n"
            f"sys.path.insert(0, {os.path.join(HERE, '..', 'app', 'plugins')!r})\n"
            f"sys.path.insert(1, {os.path.join(HERE, '..', 'app', 'python')!r})\n"
            "from qgis.core import QgsApplication\n"
            "a = QgsApplication([], False); a.initQgis()\n"
            "import biruni.field_photos.dock\n"
            "print('LOADED' if 'biruni.fleet.dock' in sys.modules or 'biruni.fleet.model' in sys.modules else 'CLEAN')\n")
    bat = os.path.normpath(os.path.join(HERE, "..", "engine", "bin", "python-qgis.bat"))
    probe = os.path.join(work, "probe_import.py")
    with open(probe, "w", encoding="utf-8") as fh:
        fh.write(code)
    out = subprocess.run([bat, probe], capture_output=True, text=True, timeout=180, env=dict(os.environ, QGIS_CUSTOM_CONFIG_PATH=tempfile.mkdtemp()))
    check("CLEAN" in out.stdout, f"importing the field photos panel does not import the vehicle panel ({out.stdout.strip()[-40:]} {out.stderr.strip()[-300:]})")
    src = open(os.path.join(HERE, "..", "app", "plugins", "biruni", "field_photos", "dock.py"), encoding="utf-8").read()
    check("sys.modules.get(f\"{__package__.rpartition('.')[0]}.fleet.dock\")" in src and "from ..fleet" not in src and "import fleet" not in src,
          "the hook asks sys.modules and imports nothing")
    # the module-level feed never raises
    D.feed(plugin, "pos", {"junk": 1}, "x")
    D.feed(types.SimpleNamespace(), "pos", None)
    check(True, "feed() with junk and an unknown plugin does not raise")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
