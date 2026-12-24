r"""The office side of the field photos (review of 2026-12-24: L05-4/5/7/8/9/10, L06-03/05/07/08, L08-4..8,
B-F8, B-R2-5, B-R2-9). Off screen; nothing leaves this computer.

Run:  engine\bin\python-qgis.bat tests\test_p7_field_office.py
"""
import datetime as dt
import http.client
import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["BIRUNI_BRIDGE_RELAYS"] = "ws://127.0.0.1:9"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtCore import QDate, QTime  # noqa: E402
from qgis.PyQt.QtWidgets import QCheckBox, QMainWindow, QWidget  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    """One item: a fault in it does not hide the ones after it."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


work = tempfile.mkdtemp(prefix="biruni-p7office-")


def settle(cond, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def photo(folder, pid, taken="2026-03-10T09:00:00+00:00"):
    day = os.path.join(folder, "2026-03-10")
    os.makedirs(day, exist_ok=True)
    path = os.path.join(day, pid + ".jpg")
    with open(path, "wb") as f:
        f.write(b"\xff\xd8 " + pid.encode() + b" \xff\xd9")
    return {"id": pid, "photo": path, "taken": taken, "lat": 24.7, "lon": 46.6, "surveyor": "Ali", "device_id": "d1"}


def write_log(folder, records):
    with open(os.path.join(folder, "photos.jsonl"), "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


# ---- L05-4, L05-5, B-F8: the second copy catches up, off the window's thread; the day tracks go too -----------------
def second_copy():
    from biruni.field_photos import copies
    from biruni.field_photos.server import PhotoStore
    from biruni.field_photos.shift_tracks import TrackStore

    folder, mirror = os.path.join(work, "a"), os.path.join(work, "a-mirror")
    os.makedirs(folder)
    write_log(folder, [photo(folder, f"ph{i:03d}") for i in range(40)])
    store = PhotoStore(folder, ())
    now_ms = int(time.time() * 1000)
    TrackStore(folder).add_pos({"id": "device_00000001", "t": now_ms, "lat": 24.7, "lon": 46.6, "acc": 5,
                                     "sh": "s1"})
    store.set_mirror_folder(mirror, sync=False)
    check(not os.path.isdir(os.path.join(mirror, "2026-03-10")), "choosing the folder copies nothing on the window's thread")
    job = copies.MirrorSync(store.ledger, list(store.records.values()), keep_days=30)
    check(job.total == 40, f"the catch-up knows how many photos wait ({job.total})")
    job.start()
    job.join(30)
    n = len(os.listdir(os.path.join(mirror, "2026-03-10")))
    check(n == 40 and job.done == 40 and job.failed == 0 and store.ledger.count("ph000") == 2,
          f"every earlier photo gets its second copy ({n}, {job.done})")
    days = os.listdir(os.path.join(mirror, "tracks"))
    back = TrackStore(mirror).read("device_00000001", days[0]) if days else []
    check(len(back) == 1 and back[0]["lat"] == 24.7, f"the positions of the second copy are read back ({back})")


def panel():
    from biruni.field_photos import dock as fd

    class Bar:
        said = []

        def pushWarning(self, *a):  # noqa: N802
            Bar.said.append(a[-1])

        pushSuccess = pushWarning

        def createMessage(self, title, text):  # noqa: N802
            from qgis.PyQt.QtWidgets import QHBoxLayout

            w = QWidget()
            QHBoxLayout(w)
            w.text = text
            return w

        def pushWidget(self, item, level, duration=0):  # noqa: N802
            Bar.said.append(item.text)

    class Iface:
        def __init__(self):
            from qgis.gui import QgsMapCanvas

            self.mw = QMainWindow()
            self.canvas = QgsMapCanvas(self.mw)

        def mainWindow(self):  # noqa: N802
            return self.mw

        def mapCanvas(self):  # noqa: N802
            return self.canvas

        def messageBar(self):  # noqa: N802
            return Bar()

    class Any_:
        def __getattr__(self, _n):
            return lambda *a, **k: {}

    class Plugin:
        iface = Iface()
        theme = type("T", (), {"tokens": lambda self: {k: "#888888" for k in (
            "text", "text_dim", "accent", "panel", "border", "accent_text", "accent_hover", "mid", "icon")}})()
        activity = Any_()
        toolbox = None

    folder, mirror = os.path.join(work, "p"), os.path.join(work, "p-mirror")
    os.makedirs(folder)
    write_log(folder, [photo(folder, f"q{i}") for i in range(5)])
    QgsSettings().setValue(fd.KEY + "folder", folder)
    d = fd.FieldPhotosDock(Plugin())
    d.set_mirror_folder(mirror, allow_same_volume=True)
    check(settle(lambda: os.path.isdir(os.path.join(mirror, "2026-03-10"))
                 and len(os.listdir(os.path.join(mirror, "2026-03-10"))) == 5),
          "a folder chosen while receiving is off gets the earlier photos")
    d.set_mirror_folder("")
    Bar.said.clear()
    d._offer_second_copy()
    d._offer_second_copy()
    check(len(Bar.said) == 1 and "second copy" in Bar.said[0].lower(), f"asked for a second copy once ({Bar.said})")

    # L05-10: more than 200 selected features are not cut in silence
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    lyr = QgsVectorLayer("Point?crs=EPSG:4326", "stakes", "memory")
    feats = []
    for i in range(205):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(46 + i / 1000, 24)))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.selectAll()
    d.iface.activeLayer = lambda: lyr
    said = []
    d._say = lambda text, *a: said.append(text)
    d.server = type("S", (), {"set_guide": lambda self, items: len(items)})()
    d._send_guide()
    d.server = None
    check(said and "200" in said[0] and "205" in said[0], f"the guide says what was left out ({said})")


# ---- L05-9: a filtered, edited photo layer gets no duplicate --------------------------------------------------------
def duplicate_points():
    from biruni.field_photos import dock as fd

    folder = os.path.join(work, "dup")
    os.makedirs(folder)
    lyr = fd.open_layer(folder, add=False)
    recs = [photo(folder, "one"), photo(folder, "two")]
    fd.add_records(lyr, recs)
    lyr.setSubsetString("\"photo_id\" = 'one'")
    lyr.startEditing()
    fd.add_records(lyr, [dict(recs[1], surveyor="Badr")])
    lyr.rollBack()
    lyr.setSubsetString("")
    ids = sorted(f["photo_id"] for f in lyr.getFeatures())
    check(ids == ["one", "two"], f"a resent photo is found behind the filter, not added again ({ids})")
    who = {f["photo_id"]: f["surveyor"] for f in lyr.getFeatures()}
    check(who["two"] == "Badr", f"and its new name is written ({who})")


# ---- L05-10: one local day per photo; the daily PDF right to left ----------------------------------------------------
def daily():
    from biruni.field_photos import dock as fd

    local = dt.datetime(2026, 3, 11, 0, 20).astimezone()
    taken = local.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    recs = [{"id": "m", "taken": taken, "surveyor": "Ali", "device_id": "d1", "acc": 4.0}]
    counts = [fd.daily_report_data(recs, day=d)["total_today"] for d in ("2026-03-10", "2026-03-11")]
    check(counts == [0, 1], f"a photo just after local midnight counts on one day only ({counts})")

    from qgis.PyQt import QtGui

    real, drawn = QtGui.QPainter, []

    class Spy(real):
        def drawText(self, *a):  # noqa: N802
            drawn.append((a[0].x(), a[-1], self.layoutDirection().name))
            return super().drawText(*a)

    old = fd.lang
    QtGui.QPainter, fd.lang = Spy, lambda: "ar"
    try:
        fd.write_daily_report(os.path.join(work, "r.pdf"), recs, day="2026-03-11")
    finally:
        QtGui.QPainter, fd.lang = real, old
    xs = {text: x for x, text, _d in drawn}
    check(all(d == "RightToLeft" for _x, _t, d in drawn) and xs.get("Field member", 0) > xs.get("Device ID", 1e9),
          "the Arabic PDF is drawn right to left, the first column on the right")
    check("Accuracy" in xs and any("4.0" in str(t) for _x, t, _d in drawn), "and has the accuracy column")


# ---- L05-7, L05-8: nothing typed is changed or dropped, nothing unanswered is recorded ------------------------------
def wizard():
    from biruni.field_photos.capture_wizard import QuestionsForm, _number

    check(_number("1,500") is None and _number("12,5") == 12.5 and _number("0,125") == 0.125 and _number("nan") is None,
          f"\"1,500\" is asked again, not read as 1.5 ({_number('1,500')})")
    form = QuestionsForm([{"name": "n", "type": "number", "label": "Count", "min": 1, "max": 10, "req": True},
                          {"name": "y", "type": "yesno", "label": "Safe?"},
                          {"name": "d", "type": "date", "label": "Visit"},
                          {"name": "h", "type": "time", "label": "At"},
                          {"name": "r", "type": "yesno", "label": "Read?", "req": True}])
    form.set_value("n", "55")
    check(form.invalid() == ["Count"] and "range" in form.problems()[0][1], "a number out of range is said, not dropped")
    form.set_value("n", "5")
    check(form.values() == {"n": 5.0} and "Read?" in form.missing_required(),
          f"a date, time or yes/no nobody gave is not an answer ({form.values()})")
    form.set_value("y", False)
    form.set_value("d", "2026-03-10")
    form._rows["h"]["w"].findChild(QCheckBox).setChecked(True)
    v = form.values()
    check(v.get("y") is False and v.get("d") == "2026-03-10" and len(v.get("h", "")) == 5, f"given answers are kept ({v})")
    form2 = QuestionsForm([{"name": "d", "type": "date", "label": "Visit"}])
    from qgis.PyQt.QtWidgets import QDateEdit

    form2._rows["d"]["w"].findChild(QDateEdit).setDate(QDate(2026, 1, 2))
    check(form2.values() == {"d": "2026-01-02"}, "changing a date answers it")


def refused_job():
    from biruni.field_photos.capture_jobs import JobStore

    store = JobStore(os.path.join(work, "jobs"))
    job = store.create({"id": "s", "title": "S", "nodes": [{"id": "n1", "name": "a", "type": "text", "label": "A"}]}, title="Too big")
    path = store._safe_job_dir(job["id"])[1]
    store.discard_new(job["id"])
    check(not store.list_jobs() and not os.path.exists(path), "a job that could not be sent leaves nothing behind")


# ---- L06-03, L06-05, L06-07, L06-08 --------------------------------------------------------------------------------
def relay_dialog():
    from biruni.field_photos.org_relay_dialog import OrgRelayDialog

    class Ev:
        ignored = False

        def ignore(self):
            self.ignored = True

    self_ = type("D", (), {})()
    self_._busy = True
    said = []
    self_.status_lbl = type("L", (), {"setText": lambda s, t: said.append(t)})()
    self_._stay = lambda: OrgRelayDialog._stay(self_)
    ev = Ev()
    OrgRelayDialog.closeEvent(self_, ev)
    OrgRelayDialog.reject(self_)
    check(ev.ignored and said, "the deploy window stays until the deployment has finished")


def tunnel_thread():
    from biruni.field_photos import ladder

    real = ladder.urllib.request.urlopen

    def bad(*a, **k):
        raise http.client.BadStatusLine("portal")

    ladder.urllib.request.urlopen = bad
    try:
        cls = next(c for c in vars(ladder).values() if isinstance(c, type) and "_offline_wait" in vars(c))
        check(cls._online() is False and cls._reachable("http://x") is False, "a broken HTTP reply does not end the tunnel")
    finally:
        ladder.urllib.request.urlopen = real


def files_and_map():
    from biruni.field_photos import recipients
    from biruni.field_photos.server import PhotoStore

    store = PhotoStore(os.path.join(work, "imp"), ())
    out = recipients.import_files([], store, type("H", (), {"kid": "k"})(), None)
    check(out.get("records") == [], "opened files hand their records on, for the map")
    from biruni.field_photos import keys_dialogs

    check("disk" in keys_dialogs._not_saved(OSError("full")), "a file error is a sentence, not a traceback")


# ---- L08-4: an overnight period --------------------------------------------------------------------------------------
def overnight():
    from biruni.field_photos import policy, tracking_dialog as td

    class Dock(QWidget):
        server = None

        def _cert_folder(self):
            return os.path.join(work, "cert")

        def _active_folder(self):
            return os.path.join(work, "trk")

    os.makedirs(os.path.join(work, "trk"), exist_ok=True)
    dock = Dock()
    dlg = td.TrackingDialog(dock)
    dlg.use_hours_chk.setChecked(True)
    for d, chk, f, t in dlg.day_rows:
        chk.setChecked(d in (1, 6))
        f.setTime(QTime(22, 0))
        t.setTime(QTime(6, 0))
    dlg.save_policy()
    hours = sorted(map(tuple, policy.load(dock._cert_folder())["hours"]))
    check(hours == [(0, 0, 360), (1, 1320, 1440), (2, 0, 360), (6, 1320, 1440)],
          f"22:00 to 06:00 is kept as the evening and the next morning ({hours})")
    dlg.load_current()
    shown = {d: (f.time().toString("HH:mm"), t.time().toString("HH:mm")) for d, c, f, t in dlg.day_rows if c.isChecked()}
    check(shown == {1: ("22:00", "06:00"), 6: ("22:00", "06:00")}, f"and is shown again as one period ({shown})")
    check(sorted(map(tuple, dlg.collect_hours())) == hours, "saving it again changes nothing")
    for d, chk, f, t in dlg.day_rows:
        chk.setChecked(d == 2)
        f.setTime(QTime(8, 0))
        t.setTime(QTime(0, 0))
    check(dlg.collect_hours() == [[2, 480, 1440]], f"a period that ends at midnight stays so ({dlg.collect_hours()})")
    for _d, chk, _f, _t in dlg.day_rows:
        chk.setChecked(False)
    seq = policy.load(dock._cert_folder())["seq"]
    check(dlg.save_policy() is None and policy.load(dock._cert_folder())["seq"] == seq,
          "a restriction with no day is not saved as no restriction")


# ---- L08-5: a second store on the same folder does not lose its lines ------------------------------------------------
def two_stores():
    from biruni.field_photos.server import PhotoStore, read_log

    folder = os.path.join(work, "two")
    os.makedirs(folder)
    write_log(folder, [photo(folder, "first")])
    a = PhotoStore(folder, ())
    with open(os.path.join(folder, "photos.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(photo(folder, "second"), surveyor="Sara", device_id="d2")) + "\n")
    a.unify_name("Ali M", old_names=("Ali",))
    got = {r["id"]: r["surveyor"] for r in read_log(folder)}
    check(got == {"first": "Ali M", "second": "Sara"}, f"the other store's photo stays in the log ({got})")


# ---- L08-6, L08-7: the vehicle panel ---------------------------------------------------------------------------------
def vehicles():
    from biruni.fleet import dock as D

    class Fake:
        def __getattr__(self, n):
            return lambda *a, **k: None

    said = []
    self_ = Fake()
    self_.layer = Fake()
    self_.folder, self_._store, self_.sel, self_.model = "old", object(), "v", object()
    self_._server = lambda: None
    self_.isVisible = lambda: False
    self_._detach = lambda: D.FleetDock._detach(self_)
    D.FleetDock._project_changed(self_)
    check(self_.folder == "" and self_._store is None and self_.model.folder == "",
          "with receiving off, a new project does not get the old one's vehicles")
    self_.date = type("Dt", (), {"date": lambda s: QDate(2026, 3, 10)})()
    self_._say = said.append
    D.QFileDialog.getSaveFileName = lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked for a file"))
    check(D.FleetDock.export_excel(self_) is None and said, "with no tracks the Excel export says so before asking")


# ---- L08-8: the track is not cut at UTC midnight ---------------------------------------------------------------------
def midnight_track():
    from biruni.field_photos import dock as fd, shift_layer
    from biruni.field_photos.shift_tracks import TrackStore

    mid = dt.datetime(2026, 3, 10, tzinfo=dt.timezone.utc)
    if mid.astimezone().utcoffset().total_seconds() == 0:
        print("SKIP the midnight track: this computer is on UTC")
        return
    folder = os.path.join(work, "night")
    store = TrackStore(folder)
    for i, minutes in enumerate((-2, -1, 1, 2)):
        store.add_pos({"id": "device_00000001", "t": int((mid.timestamp() + 60 * minutes) * 1000),
                            "lat": 24.7 + i * 0.001, "lon": 46.6, "acc": 5, "sh": "s1"})
    os.makedirs(folder, exist_ok=True)
    lyr = shift_layer.shift_layer(os.path.join(folder, fd.GPKG), fd._gpkg_layer)
    shift_layer.redraw(lyr, store, "device_00000001", "2026-03-10")
    shift_layer.redraw(lyr, store, "device_00000001", "2026-03-09")
    rec = [f for f in lyr.getFeatures() if f["kind"] == "rec"]
    pts = [len(f.geometry().asPolyline()) for f in rec]
    check(pts == [4], f"a track across UTC midnight is one line, drawn once ({pts})")
    QgsProject.instance().removeMapLayer(lyr.id())


# ---- B-R2-9 ----------------------------------------------------------------------------------------------------------
def rooms():
    from biruni.team_compute.worker import MemberLink as ComputeLink
    from biruni.team_vault.net import LinkError, MemberLink

    node = type("N", (), {"client": None, "member": None})()
    for cls, err in ((MemberLink, LinkError), (ComputeLink, Exception)):
        try:
            cls(node).call("/x", {})
        except err as e:
            check("Google Drive" in str(e), f"{cls.__name__}: the refusal says why a Drive room cannot ({e})")


for item in (second_copy, panel, duplicate_points, daily, wizard, refused_job, relay_dialog, tunnel_thread,
             files_and_map, overnight, two_stores, vehicles, midnight_track, rooms):
    section(item)

shutil.rmtree(work, ignore_errors=True)
print(f"\n{len(failures)} failure(s)", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
