r"""Recovery and project windows, units and shapefiles, packages, published maps and field copies, room details.

Run:  engine\bin\python-qgis.bat tests\test_sweep_projects_rooms.py
"""
import ctypes
import os
import sqlite3
import sys
import tempfile
import time
import traceback
import types
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("BIRUNI_PLUGINS") or os.path.join(HERE, "..", "app", "plugins"))
sys.path.append(os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtWidgets import QDialog, QMessageBox  # noqa: E402

from biruni import autosave, bearings, coords, history, project_package as pkg, regional_crs, relink  # noqa: E402
from biruni import shapefile_guard, units  # noqa: E402
from biruni.coords_dock import CoordinatesDock  # noqa: E402
from biruni.migrate import scanner  # noqa: E402
from biruni.pubmap import maps  # noqa: E402
from biruni.secure import dialogs  # noqa: E402
from biruni.share import qfield  # noqa: E402
from biruni.survey import fieldbook  # noqa: E402
from biruni.team import code as codes, merge  # noqa: E402

FAILS = []
TMP = tempfile.mkdtemp(prefix="biruni_sweep_")
prj = QgsProject.instance()


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def part(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001 - one area must not hide the others
        traceback.print_exc()
        check(False, fn.__name__ + " raised")


def folder(name):
    path = os.path.join(TMP, name)
    os.makedirs(path, exist_ok=True)
    return path


class Bar:
    def __init__(self):
        self.said = []

    def pushWarning(self, title, text):
        self.said.append(text)

    pushSuccess = pushWarning

    def pushMessage(self, title, text, *a):
        self.said.append(text)


def fake_iface():
    bar = Bar()
    return types.SimpleNamespace(messageBar=lambda: bar), bar


def hidden(path):
    return bool(ctypes.windll.kernel32.GetFileAttributesW(path) & 2)


def recovery():
    d = folder("recovery")
    project, rec = os.path.join(d, "Plan.qgz"), os.path.join(d, "Plan.recovery.qgz")
    prj.clear()
    prj.writeEntry("t", "/v", "saved")
    prj.write(project)
    prj.writeEntry("t", "/v", "newer")
    prj.write(rec)
    ctypes.windll.kernel32.SetFileAttributesW(rec, 2)
    saver = autosave.AutoSaver(temp_dir=folder("saver"))
    check(saver.restore(rec, project), "a hidden recovery copy is restored")
    check(not hidden(project), "the restored project file is not hidden")
    with open(rec, "wb") as f:
        f.write(b"not a project")
    saver.iface, bar = fake_iface()
    good = open(project, "rb").read()
    check(not saver.restore(rec, project), "a damaged copy is reported as not restored")
    check(open(project, "rb").read() == good, "and the project file is as it was before")
    check(os.path.exists(rec) and any(rec in t for t in bar.said), "the copy is kept and its path is told")


def small_texts():
    check(not bearings.format(359.99999999, "wcb").startswith("360"), "a bearing just under a turn is not 360 (dms)")
    check(bearings.format(359.999999, "gon", gon_decimals=4).startswith("0.0000"), "nor 400 gon")
    check(bearings.format(359.999999, "azimuth_decimal").startswith("0.0000"), "nor 360.0000 degrees")
    check("60.0000" not in coords._ddm(29.9999999999, "N", "S"), "no 60.0000 minutes")
    dock = CoordinatesDock.__new__(CoordinatesDock)
    dock.position, dock.layer_id, dock.layer = (31.0, 30.0), None, None
    dock.input = types.SimpleNamespace(text=lambda: "31 30")
    dock.go_to = lambda: None
    prj.clear()
    CoordinatesDock.add_point(dock)
    prj.removeAllMapLayers()
    CoordinatesDock.add_point(dock)
    check(len(prj.mapLayers()) == 1, "a point is added again after its layer was removed")
    items = [scanner.Item("a", "shapefiles", "problem", counts={"shapefiles": 5, "incomplete": 1}),
             scanner.Item("b.gdb", "geodatabase", "ok")]
    check("5 of 6" in scanner.summary_text(items), "the data sentence counts datasets, not folders")


def users_window():
    class Window(dialogs.UsersDialog):
        def __init__(self, works):
            QDialog.__init__(self)
            self.s = types.SimpleNamespace(model_dirty=True, closed=False)
            self.works = works

        def save(self):
            self.s.model_dirty = not self.works

    asked = []
    real = QMessageBox.question
    answer = [QMessageBox.StandardButton.Cancel]
    QMessageBox.question = lambda *a: asked.append(1) or answer[0]
    try:
        w = Window(True)
        w.show()
        w.reject()
        check(asked and w.isVisible(), "Esc asks about unsaved users, and Cancel keeps the window")
        answer[0] = QMessageBox.StandardButton.Save
        bad = Window(False)
        bad.show()
        bad.reject()
        check(bad.isVisible(), "a save that failed keeps the window")
        w.reject()
        check(not w.isVisible() and not w.s.model_dirty, "Save saves and closes")
    finally:
        QMessageBox.question = real


def project_bound_lists():
    prj.clear()
    relink.clear_arcgis_skipped()
    report = types.SimpleNamespace(skipped=[("Wells", "data not found: C:/x/wells.shp")], source="")
    check(len(relink.remember_arcgis_report(report)) == 1, "a skipped ArcGIS layer is remembered")
    prj.clear()
    check(not relink._ARCGIS_SKIPPED, "another project does not inherit the list")
    live = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "Vehicles (live)", "memory")
    live.setCustomProperty("biruni/volatile", True)
    res = pkg.store_memory_layers([live], os.path.join(folder("mem"), "p.gpkg"))
    check(res[0].status == "live", "a panel's temporary layer is not written into the project")


def package_databases():
    root = folder("packroot")
    db = os.path.join(root, "notes.sqlite")
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE t(v)")
    con.execute("INSERT INTO t VALUES (7)")
    con.commit()                                # the row is only in the -wal file while this is open
    prj.clear()
    project = os.path.join(root, "p.qgz")
    prj.write(project)
    out = os.path.join(folder("packout"), "p.zip")
    pkg.build_package(root, out, project, [])
    con.close()
    with zipfile.ZipFile(out) as z:
        name = next(n for n in z.namelist() if n.endswith("notes.sqlite"))
        z.extract(name, folder("unpacked"))
    copy = sqlite3.connect(os.path.join(folder("unpacked"), name))
    try:
        rows = copy.execute("SELECT v FROM t").fetchall()
    except sqlite3.Error:
        rows = []
    copy.close()
    check(rows == [(7,)], "an .sqlite file travels with its newest rows")


def areas_and_feet():
    u = units.get("marla").size
    text = units.area_text(39.999999 * u, ["kanal", "marla"], "en", 2)
    check("20" not in text and text.startswith("2 "), f"a rounded remainder carries up ({text})")
    check(units.CAPE_FT == regional_crs.CAPE_FOOT, "one Cape foot everywhere")


def two_layers_one_shapefile():
    mem = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "p", "memory")
    f = QgsFeature(mem.fields())
    f.setAttributes([1])
    f.setGeometry(QgsGeometry.fromWkt("POINT(1 1)"))
    mem.dataProvider().addFeatures([f])
    path = os.path.join(folder("shp"), "p.shp")
    opt = QgsVectorFileWriter.SaveVectorOptions()
    opt.driverName = "ESRI Shapefile"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, prj.transformContext(), opt)
    a, b = QgsVectorLayer(path, "first", "ogr"), QgsVectorLayer(path, "second", "ogr")
    prj.clear()
    guard = shapefile_guard.ShapefileGuard()
    said = []
    guard._show = lambda lyr, kind, text, buttons, level, *x: said.append((kind, text))
    guard.relays = {a.id(): types.SimpleNamespace(stop_editing=None), b.id(): types.SimpleNamespace(stop_editing=None)}
    guard._started(a)
    guard._started(b)
    check(said and "already editing" in said[-1][1], "the second layer says the editor is this user")
    guard._stopped(a)
    check(guard.sessions[b.id()].mark is not None, "the mark stays for the layer still being edited")
    guard._stopped(b)


def big_database():
    d = folder("big")
    qgz, gpkg = os.path.join(d, "p.qgz"), os.path.join(d, "p.gpkg")
    for p in (qgz, gpkg):
        with open(p, "wb") as f:
            f.write(b"x" * 10)
    h = history.ProjectHistory.__new__(history.ProjectHistory)
    history.QObject.__init__(h)
    h.iface, bar = fake_iface()
    h._restoring = h._own_save = h._warned_space = h._warned_big = False
    h._last = None
    h.enabled = lambda: True
    h._paths = lambda: (d, qgz, gpkg)
    real, history.MAX_AUTO_BYTES = history.MAX_AUTO_BYTES, 5
    try:
        h._keep_version()
        h._keep_version()
    finally:
        history.MAX_AUTO_BYTES = real
    check(len(bar.said) == 1 and "1.5 GB" in bar.said[0], "no automatic copy of a huge database is said, once")


def published_map_follows():
    d = folder("pub")
    old, new, copy = (os.path.join(d, n) for n in ("a.qgz", "b.qgz", "c.qgz"))
    prj.clear()
    prj.write(old)
    m = maps.new()
    m["title"] = "Site"
    check(maps.save(m), "the map is kept")
    prj.write(old)
    os.rename(old, new)
    prj.read(new)
    check(maps.load()["id"] == m["id"], "a renamed project keeps its published link")
    prj.write(copy)                                                    # Save As: the original stays
    check(maps.load()["id"] != m["id"], "a copy of the project does not take the original's link")


def field_copies():
    one, two, out = folder("r1"), folder("r2"), folder("rout")
    for d, data in ((one, b"first"), (two, b"second!")):
        with open(os.path.join(d, "dem.tif"), "wb") as f:
            f.write(data)
    a = qfield._copy_with_sidecars(os.path.join(one, "dem.tif"), out)
    b = qfield._copy_with_sidecars(os.path.join(two, "dem.tif"), out)
    check(a != b and open(b, "rb").read() == b"second!", "two rasters of one name stay two files")
    check(qfield._copy_with_sidecars(os.path.join(one, "dem.tif"), out) == a, "the same raster is not copied twice")
    osm = QgsVectorLayer("Point", "x", "memory")
    osm.source = lambda: "type=xyz&url=https%3A%2F%2Ftile.openstreetmap.org%2F%7Bz%7D%2F%7Bx%7D%2F%7By%7D.png"
    try:
        qfield._refuse_bulk_osm([osm])
        check(False, "OpenStreetMap tiles are not downloaded in bulk")
    except ValueError:
        check(True, "OpenStreetMap tiles are not downloaded in bulk")


def room_details():
    check(merge._point_on_segment((0.3, 0.0), (0.0, 0.0), (500.0, 0.0), 0.001),
          "a junction 30 cm from the end of a 500 m edge is found")
    check(not merge._point_on_segment((0.0005, 0.0), (0.0, 0.0), (500.0, 0.0), 0.001), "the end vertex itself is not")
    code = codes.new_code()
    arabic = code.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    check(codes.normalize(arabic) == codes.normalize(code), "a room code typed with Arabic digits is read")
    why = fieldbook._Why("unrecognised SDR33 record type '{rec}'", rec="{x}")
    check(why == "unrecognised SDR33 record type '{x}'" and why.text.endswith("'{rec}'"),
          "a skipped line keeps its sentence apart from its values, so it can be translated")


for fn in (recovery, small_texts, users_window, project_bound_lists, package_databases, areas_and_feet,
           two_layers_one_shapefile, big_database, published_map_follows, field_copies, room_details):
    part(fn)
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED", flush=True)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
