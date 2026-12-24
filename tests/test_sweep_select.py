"""Small faults around selecting and moving about: keyboard shortcuts, the area filter, saved selections, the view
history, saved views and the statistics advisor.

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_select.py        (offscreen only)
"""
import json
import os
import sys
import tempfile
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_sweep_cfg_")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")

from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtGui import QKeySequence  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QMainWindow  # noqa: E402

from biruni import select_ui, selection_sets, shell, spatial_filter  # noqa: E402
from biruni.select_ui.spec import Condition, Group  # noqa: E402
from biruni.spatial_stats import advisor  # noqa: E402
from biruni.stops import actions, formats  # noqa: E402

failures = []
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def attempt(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {type(e).__name__}: {e}")
    finally:
        prj.clear()


def shortcuts():
    window = QMainWindow()
    n = 0
    for m in range(40):
        menu = window.menuBar().addMenu(f"m{m}")
        for k in range(20):
            action = menu.addAction(f"a{m}.{k}")
            sub = menu.addMenu(f"s{m}.{k}").addAction(f"b{m}.{k}")
            del action, sub
            n += 2
    fake = SimpleNamespace(mw=window, _main_toolbars=lambda: [], _bound_actions=[])
    found = shell.Shell._all_ui_actions(fake)
    check(len({a.text() for a in found}) == n, f"the walk over the menus finds every action ({len(found)} of {n})")
    keyed = window.menuBar().actions()[7].menu().actions()[4]
    keyed.setShortcut(QKeySequence("Ctrl+Alt+F7"))
    fake._all_ui_actions = lambda: shell.Shell._all_ui_actions(fake)
    shell.Shell._bind_shortcuts(fake)
    check("a7.2" in {a.text() for a in window.actions()}, "an action with a shortcut is put on the window")


def _points(name, xs):
    lyr = QgsVectorLayer("Point?crs=EPSG:32637&field=n:int", name, "memory")
    feats = []
    for x in xs:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({x} 0)"))
        f.setAttributes([x])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    prj.addMapLayer(lyr)
    return lyr


def area_filter():
    a, b = _points("a", [1, 100]), _points("b", [1, 100])
    crs = QgsCoordinateReferenceSystem("EPSG:32637")
    box = lambda x0, x1: QgsGeometry.fromRect(QgsRectangle(x0, -1, x1, 1))  # noqa: E731
    spatial_filter.apply_to_layers([a, b], box(0, 10), crs)
    a.startEditing()
    spatial_filter.apply_to_layers([a, b], box(0, 200), crs)
    a.commitChanges()
    spatial_filter.clear_layers()
    check(a.featureCount() == 2 and not a.subsetString(), f"a layer being edited is freed later: {a.subsetString()!r}")
    check(not b.subsetString(), "the other layer is freed too")


def saved_selection():
    plugin = testing.FakePlugin("light")
    plugin.mw.show()
    parcels = testing.make_layer("polygon", 50)
    streets = testing.make_layer("line", 20)
    streets.setName("Streets")
    prj.addMapLayers([parcels, streets])
    testing.pump(100)
    dock = select_ui.open(plugin, "data", parcels.id())
    testing.pump(100)
    name = [f.name() for f in parcels.fields() if f.isNumeric()][0]
    saved = {"target": parcels.id(), "data": Group("all", [Condition(name, "gt", [0]),
                                                           Condition("gone", "is", ["x"])]).to_dict()}
    dock.load_spec(saved)
    testing.pump(600)
    check(not dock.select_btn.isEnabled() and "gone" in dock.why.text(),
          f"a saved condition on a missing field is said and Select waits ({dock.why.text()!r})")
    before = parcels.selectedFeatureCount()
    dock._apply()
    check(parcels.selectedFeatureCount() == before, "nothing is selected with half the conditions")
    dock.data_tab.set_group(Group("all", [Condition(name, "gt", [0])]))
    dock._data_changed()
    testing.pump(900)
    check(dock.select_btn.isEnabled(), f"changing the conditions releases it ({dock.why.text()!r})")
    # the reference layer was removed and added again: found by its name
    spec = {"target": parcels.id(), "location": True, "relation": "intersect", "reference": "old-id",
            "reference_name": "Streets"}
    dock.load_spec(spec)
    testing.pump(300)
    check(dock.spec.reference == streets.id(), "a reference layer is found again by its name")
    dock.load_spec(dict(spec, reference_name="Rivers"))
    testing.pump(600)
    check(not dock.select_btn.isEnabled() and "Rivers" in dock.why.text(),
          f"a missing reference layer is said ({dock.why.text()!r})")
    dock._save_conditions("s")
    entry = next(s for s in selection_sets.sets(parcels) if s["name"] == "s")
    check(entry["spec"].get("reference_name") == "Streets", "the reference's name is saved with the selection")

    def boom(*_a):
        raise OSError("disk")

    was = select_ui.after.save_selected if hasattr(select_ui, "after") else None
    from biruni.select_ui import after

    was, after.save_selected = after.save_selected, boom
    try:
        dock._save_layer("x")
    finally:
        after.save_selected = was
    text = dock.banner.findChild(QLabel, None).text() if dock.banner.findChildren(QLabel) else ""
    texts = " ".join(w.text() for w in dock.banner.findChildren(QLabel))
    check("saved" in texts and "count" not in texts, f"a failed save says the save failed ({texts or text!r})")
    select_ui.close(plugin) if hasattr(select_ui, "close") else None


def view_history_twice():
    from biruni import stops
    from biruni.stops import fly

    canvas = QgsMapCanvas()
    canvas.resize(400, 300)
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32637"))
    plugin = SimpleNamespace(iface=SimpleNamespace(mapCanvas=lambda: canvas, messageBar=lambda: None))
    history = actions.view_history(plugin)
    for x in (0, 5000, 10000, 15000):
        canvas.setExtent(QgsRectangle(x, 0, x + 1000, 750))
        history.record()
    was = actions.setting
    actions.setting = lambda key: True if key == "fly" else 450
    try:
        actions.go_history(plugin, -1)
        actions.go_history(plugin, -1)
        testing.pump(900)
        fly.stop_flight(canvas)
    finally:
        actions.setting = was
    check(history.suspended == 0, f"two quick steps back leave the history recording ({history.suspended})")
    assert stops


def saved_view_files():
    folder = tempfile.mkdtemp()
    kml = os.path.join(folder, "a.kml")
    with open(kml, "w", encoding="utf-8") as f:
        f.write('<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><name>x</name><Point><coordinates> '
                '</coordinates></Point></Placemark></kml>')
    check(formats.read_kml(kml) == [], "an empty coordinates tag is skipped")
    bad = os.path.join(folder, "a.stops")
    with open(bad, "w", encoding="utf-8") as f:
        json.dump({"format": "biruni-stops", "stops": 5}, f)
    warned = []
    was = (actions.QFileDialog.getOpenFileName, actions._warn, actions.store_for)
    actions.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (bad, ""))
    actions._warn = lambda _p, text: warned.append(text)
    actions.store_for = lambda _p: None
    try:
        actions.import_dialog(SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: None)))
    finally:
        actions.QFileDialog.getOpenFileName, actions._warn, actions.store_for = was
    check(len(warned) == 1, "a malformed views file is said, not raised")
    stop = SimpleNamespace(name="<b>a & b", scale=1000.0)
    dlg = actions.PhoneDialog(SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: None)), stop,
                              "https://example.org/")
    check(any("&lt;b&gt;a &amp; b" in w.text() for w in dlg.findChildren(QLabel)), "a view's name is shown as text")


def web_mercator_advice():
    for epsg, level in (("EPSG:3857", "warn"), ("EPSG:32637", "ok")):
        lyr = QgsVectorLayer(f"Point?crs={epsg}&field=v:int", "p", "memory")
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt("POINT(4500000 2800000)" if epsg == "EPSG:3857" else "POINT(500000 2700000)"))
        lyr.dataProvider().addFeatures([f] * 40)
        lyr.updateExtents()
        got = [lv for lv, text in advisor.inspect(lyr) if epsg in text]
        check(got == [level], f"{epsg}: the advisor says {level} ({got})")


for name, fn in (("shortcuts", shortcuts), ("area filter", area_filter), ("saved selection", saved_selection),
                 ("history", view_history_twice), ("view files", saved_view_files),
                 ("advisor", web_mercator_advice)):
    attempt(name, fn)

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED"), flush=True)
sys.exit(1 if failures else 0)
