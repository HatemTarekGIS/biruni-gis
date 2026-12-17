r"""SELECT: the window as a whole. Both tabs give one count, four ways of selecting, saved conditions, layers that go,
a very large layer, right to left, a theme switch, memory.

Run:  engine\bin\python-qgis.bat tests\test_select_dock.py        (offscreen only)
"""
import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("ar")
check, done = testing.checker()
from biruni import i18n  # noqa: E402

with open(os.path.join(HERE, "data", "strings", "select.json"), encoding="utf-8") as f:
    _data = json.load(f)
for _k, _v in (_data.get(i18n._code) or _data.get(i18n.lang()) or {}).items():
    i18n._strings.setdefault(_k, _v)

from qgis.core import QgsFeature, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QObject, QTimer  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QWidget  # noqa: E402

from biruni import select_ui, selection_sets  # noqa: E402
from biruni.select_ui import engine  # noqa: E402
from biruni.select_ui.spec import Condition, Group  # noqa: E402
from biruni.ui_kit import sources  # noqa: E402

plugin = testing.FakePlugin("light")
plugin.mw.resize(1100, 900)
plugin.mw.show()
proj = QgsProject.instance()


def wait_count(d, limit=20.0):
    """Until the window shows a finished count for what the tabs say."""
    t0 = time.perf_counter()
    testing.pump(0)
    while time.perf_counter() - t0 < limit:
        testing.pump(20)
        if d._fresh and not d._jobs.busy():
            return time.perf_counter() - t0
    return -1.0


def setg(d, group):
    d.data_tab.set_group(group)
    d._data_changed()


def how(d, key):
    d.how.set_current(key)
    d._how_changed(key)


def selected(lyr):
    return sorted(lyr.selectedFeatureIds())


# ---- no layer ----------------------------------------------------------------------------------------------------
dock = select_ui.open(plugin, "location")
testing.pump(50)
check(not dock.empty.isHidden() and dock.main.isHidden() and dock.footer_frame.isHidden(),
      "no vector layer: the page asks to add data, the rest is hidden")

streets = testing.make_layer("line", 300)
streets.setName("Streets")
parcels = testing.make_layer("polygon", 500)
parcels.setName("Parcels")
table = QgsVectorLayer("NoGeometry?field=id:integer&field=name:string", "Table", "memory")
for i in range(5):
    f = QgsFeature(table.fields())
    f.setAttributes([i, f"n{i}"])
    table.dataProvider().addFeatures([f])
proj.addMapLayers([streets, parcels, table])
plugin.iface.mapCanvas().setLayers([streets, parcels])
plugin.iface.mapCanvas().setExtent(parcels.extent())
testing.pump(150)
check(dock.empty.isHidden() and not dock.main.isHidden() and not dock.footer_frame.isHidden(),
      "a layer added: the window shows its tabs")
check(len(dock._layers) == 3 and dock.spec.target in [x[0] for x in dock._layers], "the layers of the project are listed")

# ---- one count for both tabs -------------------------------------------------------------------------------------
dock = select_ui.open(plugin, "location", streets.id())
check(dock.spec.target == streets.id() and dock.spec.location, "open(location): Streets is the target and the location part is on")
dock.spec.reference = parcels.id()
fd_nothing = dock.why.text()
dock.location_tab.cards.chosen.emit("intersect")
check(dock.why.text() != fd_nothing and not dock.why.isHidden(),
      f"a relation is chosen: the reason under Select changes at once ({dock.why.text()})")
t = wait_count(dock)
want, _ = engine.matching_ids(sources.snapshot(streets), loc={"relation": "intersect", "distance": 0.0}, ref=sources.snapshot(parcels))
check(t >= 0 and set(dock._ids) == set(want) and dock._last[0] == len(want),
      f"location only: the window counts what the engine says ({len(want)} of 300)")
check(dock.select_btn.isEnabled(), "a count above zero: Select is available")

setg(dock, Group("all", [Condition("use", "is", ["park"])]))
t = wait_count(dock)
parks = {f.id() for f in streets.getFeatures() if f["use"] == "park"}
brute = set()
refs = [g.geometry() for g in parcels.getFeatures()]
for f in streets.getFeatures():
    if f["use"] == "park" and any(f.geometry().intersects(r) for r in refs):
        brute.add(f.id())
check(t >= 0 and set(dock._ids) == brute, f"data and location together: one count ({len(brute)}) equal to the plain predicates")
check(len(parks) > len(brute) or len(parks) == len(brute), "the data part alone would be wider or equal")

# data tab only
dock.spec.location = False
dock._push()
dock._changed()
t = wait_count(dock)
check(t >= 0 and set(dock._ids) == parks, f"data only: {len(parks)} parks")
dock._show_tab("data")
check(dock.pages.currentWidget() is dock.data_tab and dock.tabs.current() == "data", "the Data tab can be shown")
check(len(dock.chips.findChildren(QWidget)) > 0 and dock._chip_data is not None and dock._chip_loc is None,
      "the footer says what is chosen: one chip for the data part")

# ---- the four operations ----------------------------------------------------------------------------------------
streets.removeSelection()
ids = sorted(dock._ids)
how(dock, "new")
dock._apply()
check(selected(streets) == ids, "New: the selection is the matches")
setg(dock, Group("all", [Condition("use", "is", ["road"])]))
wait_count(dock)
roads = sorted(dock._ids)
how(dock, "add")
dock._apply()
check(selected(streets) == sorted(set(ids) | set(roads)), "Add: the matches join the selection")
setg(dock, Group("all", [Condition("use", "is", ["park"])]))
wait_count(dock)
how(dock, "remove")
dock._apply()
check(selected(streets) == sorted((set(ids) | set(roads)) - set(ids)), "Remove: the matches leave the selection")
streets.selectByIds(ids + roads[:3])
setg(dock, Group("all", [Condition("use", "is", ["road"])]))
wait_count(dock)
how(dock, "common")
dock._apply()
check(selected(streets) == sorted(set(ids + roads[:3]) & set(roads)), "Common: only what is in both stays")
how(dock, "new")
check(not dock.banner.isHidden(), "a message is shown after selecting")

# ---- saved conditions -------------------------------------------------------------------------------------------
setg(dock, Group("all", [Condition("use", "one_of", ["park", "school"]), Condition("area", "gt", ["500"])]))
dock.spec.location = True
dock.spec.relation = "intersect"
dock.spec.reference = parcels.id()
dock._push()
dock._changed()
wait_count(dock)
saved_ids = sorted(dock._ids)
dock._save_conditions("Mine")
dock.data_tab.clear()
dock.spec.location = False
dock._push()
dock._changed()
wait_count(dock)
check(sorted(dock._ids or []) != saved_ids or not saved_ids, "after clearing the tabs the count is different")
dock._load_saved("Mine")
wait_count(dock)
check(sorted(dock._ids) == saved_ids, f"a saved set restores the same {len(saved_ids)} ids")
via = selection_sets.set_ids(streets, next(e for e in selection_sets.sets(streets) if e["name"] == "Mine"))
check(sorted(int(i) for i in via) == saved_ids, "selection_sets runs the saved spec to the same ids")
dock._delete_saved("Mine")
check("Mine" not in [s["name"] for s in selection_sets.sets(streets)], "a saved set can be deleted")

# ---- a layer that goes while counting ---------------------------------------------------------------------------
dock.data_tab.clear()
dock.spec.location = True
dock.spec.reference = parcels.id()
dock.spec.relation = "intersect"
dock._push()
dock._changed()
wait_count(dock)
big_ref = testing.make_layer("polygon", 200000)
big_ref.setName("Big")
proj.addMapLayer(big_ref)
testing.pump(100)
dock.spec.reference = big_ref.id()
dock._reference_chosen(big_ref.id())
testing.pump(500)
busy = dock._jobs.busy()
proj.removeMapLayer(big_ref.id())
big_ref = None
t0 = time.perf_counter()
while time.perf_counter() - t0 < 10 and (dock._jobs.busy() or dock.banner.isHidden()):
    testing.pump(20)
check(not dock._jobs.busy(), f"a layer removed while counting: the count is over (was busy: {busy})")
check(not dock.banner.isHidden() and not dock.select_btn.isEnabled(),
      "a layer removed while counting: an error is shown and Select is off")
dock._reference_chosen(parcels.id())
wait_count(dock)
check(dock.banner.isHidden() or dock._fresh, "choosing another reference counts again")

# the target removed: the window moves to another layer
spare = testing.make_layer("point", 50)
spare.setName("Spare")
proj.addMapLayer(spare)
testing.pump(100)
dock._target_chosen(spare.id())
testing.pump(100)
check(dock.spec.target == spare.id(), "another target can be chosen")
proj.removeMapLayer(spare.id())
spare = None
testing.pump(300)
check(dock.spec.target in [x[0] for x in dock._layers], "the target removed: the window moves to a layer that is still there")

# ---- a non-spatial table ----------------------------------------------------------------------------------------
dock._target_chosen(table.id())
testing.pump(100)
dock._show_tab("location")
check(not dock.location_tab.cards.isEnabled() or dock.spec.location is False, "a table without shapes: no location part")
dock._show_tab("data")
setg(dock, Group("all", [Condition("name", "is", ["n2"])]))
wait_count(dock)
check(dock._ids is not None and len(dock._ids) == 1, "a table without shapes is selected by data")
dock._target_chosen(streets.id())
testing.pump(100)

# ---- the whole path through a very large layer ------------------------------------------------------------------
big = testing.make_layer("polygon", 300000)
big.setName("Large")
proj.addMapLayer(big)
testing.pump(200)
dock._target_chosen(big.id())
dock.spec.location = False
dock._push()
dock.data_tab.clear()
setg(dock, Group("all", [Condition("use", "is", ["park"])]))
gaps, last = [], [time.perf_counter()]


class Beat(QObject):
    def tick(self):
        now = time.perf_counter()
        gaps.append(now - last[0])
        last[0] = now


beat = Beat()
timer = QTimer(beat)
timer.setInterval(4)
timer.timeout.connect(beat.tick)
timer.start()
last[0] = time.perf_counter()
t = wait_count(dock, 40.0)
timer.stop()
check(t >= 0 and dock._last == (len(dock._ids), 300000), f"300,000 features counted in {t:.1f} s ({dock._last[0]} match)")
worst = max(gaps[1:]) * 1000 if len(gaps) > 1 else 0
print(f"  main thread: longest gap between events while counting 300,000 features: {worst:.0f} ms ({len(gaps)} beats)")
check(worst < 100, f"the window stays alive while a large layer is counted (longest gap {worst:.0f} ms)")

# cancel
setg(dock, Group("all", [Condition("use", "is", ["road"])]))
testing.pump(450)
t0 = time.perf_counter()
dock._cancel_count()
testing.pump(0)
check(not dock._jobs.busy(), f"cancel: stops at once ({(time.perf_counter() - t0) * 1000:.0f} ms)")
check(not dock.select_btn.isEnabled(), "cancel: nothing to apply")
wait_count(dock, 15.0)
proj.removeMapLayer(big.id())
big = None
testing.pump(200)
dock._target_chosen(streets.id())
dock.data_tab.clear()
setg(dock, Group("all", [Condition("use", "is", ["park"])]))
t = wait_count(dock)
print(f"  full round trip, 300 features, data only: {t * 1000:.0f} ms")

# 10,000 features inside the 150 ms of the plan
mid = testing.make_layer("point", 10000)
mid.setName("Ten thousand")
proj.addMapLayer(mid)
testing.pump(150)
dock._target_chosen(mid.id())
dock.data_tab.clear()
setg(dock, Group("all", [Condition("area", "gt", ["1000"])]))
dock.later.call("_recount")
t = wait_count(dock)
print(f"  10,000 features, one condition, change to finished count: {t * 1000:.0f} ms")
check(0 <= t < 1.0, f"10,000 features counted in under a second including the debounce ({t * 1000:.0f} ms)")
proj.removeMapLayer(mid.id())
mid = None
testing.pump(150)
dock._target_chosen(streets.id())

# ---- right to left, theme, memory -------------------------------------------------------------------------------
try:
    testing.assert_rtl(dock.root)
    check(True, "right to left: every row runs from the right (Arabic)")
except AssertionError as e:
    check(False, f"right to left: {str(e)[:300]}")


def widgets_of(d):
    return len(d.findChildren(QWidget))


dock._show_tab("data")
setg(dock, Group("all", [Condition("use", "is", ["park"])]))
testing.pump(300)
before = widgets_of(dock)
for mode in ("dark", "light", "dark", "light"):
    plugin.set_theme(mode)
    testing.pump(30)
check(widgets_of(dock) == before, f"a theme switch makes no new widget ({before})")
plugin.set_theme("dark")
testing.pump(30)
check(dock.root.styleSheet() != "" and dock.data_tab.root.isVisible(), "dark: the window is repainted")
plugin.set_theme("light")

# ---- teardown ---------------------------------------------------------------------------------------------------
streets.removeSelection()
select_ui.close(plugin)
testing.gc_storm()
testing.pump(100)
from qgis.PyQt.QtWidgets import QDockWidget  # noqa: E402

check(plugin.mw.findChild(QDockWidget, "BiruniSelect") is None, "closed: the dock is gone from the window")
left = [type(w).__name__ for w in QApplication.allWidgets()
        if type(w).__name__ in ("SelectDock", "DataTab", "LocationTab", "ConditionRow", "GroupView", "AfterBar")]
check(not left, "closed: none of its widgets are left" + (f" ({left[:4]})" if left else ""))
proj.clear()
testing.gc_storm()

# ---- no closures connected to signals or timers ---------------------------------------------------------------
pkg = os.path.join(HERE, "..", "app", "plugins", "biruni")
found = testing.closures_in(os.path.join(pkg, "select_ui")) + testing.closures_in(os.path.join(pkg, "selection_sets.py"))
check(not found, "no lambda, partial or nested function is connected to a signal or a timer" + (": " + "; ".join(found) if found else ""))

raise SystemExit(done())
