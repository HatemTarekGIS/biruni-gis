r"""The last runs, read from the engine's history, and opening one again filled in without starting it.

Run:  engine\bin\python-qgis.bat tests\test_tool_runs.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tool_run_lib as lib  # noqa: E402
from qgis.core import (Qgis, QgsProcessingFeatureSourceDefinition, QgsProject, QgsProperty,  # noqa: E402
                       QgsVectorFileWriter, QgsCoordinateTransformContext, QgsVectorLayer)
from qgis.gui import QgsGui  # noqa: E402

from biruni import tool_window, toolbox  # noqa: E402
from biruni.tool_window import runs  # noqa: E402

testing = lib.testing
check, done = testing.checker()
iface = lib.use_iface()
tmp = tempfile.mkdtemp(prefix="runs_")
opened = []


def stand_in(alg_id, parameters=None):
    w = lib.window(alg_id, parameters)
    opened.append((alg_id, dict(parameters or {}), w))
    return w


tool_window.open = stand_in
history = QgsGui.historyProviderRegistry()


def count():
    return len(history.queryEntries(providerId="processing"))


def command(widget, params):
    """What the window would run now, as the engine writes it."""
    return widget.algorithm().asPythonCommand(params, widget.processingContext())


history.clearHistory(Qgis.HistoryProviderBackend.LocalProfile, "processing")
parcels = lib.layer("parcels", 20)
roads = lib.layer("roads", 8)
check(runs.recent() == [], "an empty history: an empty list")
F = QgsProcessingFeatureSourceDefinition.Flag
cases = [
    ("native:buffer", {"INPUT": parcels, "DISTANCE": 7}),
    ("native:buffer", {"INPUT": QgsProcessingFeatureSourceDefinition(parcels.id(), True), "DISTANCE": 2}),
    ("native:buffer", {"INPUT": QgsProcessingFeatureSourceDefinition(
        parcels.id(), False, featureLimit=5, filterExpression="\"id\" < 9",
        flags=F.FlagOverrideDefaultGeometryCheck, geometryCheck=Qgis.InvalidGeometryCheck.SkipInvalid),
        "DISTANCE": 2}),
    ("native:buffer", {"INPUT": parcels, "DISTANCE": QgsProperty.fromExpression("1+1")}),
    ("native:mergevectorlayers", {"LAYERS": [parcels, roads]}),
]
parcels.selectByIds([1, 2])
for alg_id, params in cases:
    r = lib.run(alg_id, params)
    check(r is not None and r.ok, f"ran {alg_id} ({lib.boxes[-1:]})")
    used = r.ticket.parameters
    wanted = command(r.host.widget, used)
    before = count()
    entry = runs.recent(1)[0]
    check(entry["alg_id"] == alg_id, "the newest is first")
    runs.rerun(entry)
    _alg, got, w = opened[-1]
    again = command(w, w.createProcessingParameters())
    check(again == wanted, f"opened with the same settings\n     {wanted}\n     {again}")
    check(count() == before and not w.isRunning(), "and nothing was started")

found = runs.recent(10)
check(len(found) == 5 and found[0]["alg_id"] == "native:mergevectorlayers", "five, newest first")
check(found[1]["input"] == "parcels" and found[1]["name"], "with the tool's name and the input's")
check(len(runs.recent(2)) == 2, "n is kept")

# entries that must not break the list
history.addEntry("processing", {"algorithm_id": "gone:tool", "parameters": {"inputs": {"INPUT": "x"}}})
history.addEntry("processing", {"python_command": "processing.run('old', {})"})
history.addEntry("processing", {"algorithm_id": "native:buffer", "parameters": "processing.run(...)"})
history.addEntry("processing", {"algorithm_id": "native:buffer", "python_command": "not ( python",
                                "parameters": {"INPUT": "C:/nothing/here.shp", "DISTANCE": 3, "NO_SUCH": 1}})
found = runs.recent(10)
check(len(found) == 7 and all(e["alg_id"] != "gone:tool" for e in found), f"old and unknown entries ({len(found)})")
runs.rerun(found[0])
_alg, got, w = opened[-1]
check(got == {"DISTANCE": 3}, f"a deleted file and an unknown parameter are left out ({got})")
texts = [i.text() for i in w.messageBar().items()]
check(any("No longer there" in t for t in texts), f"and the user is told ({texts})")
runs.rerun(found[1])
check(opened[-1][1] == {}, "an entry without parameters opens the empty tool")

# a removed layer
runs_of_merge = [e for e in found if e["alg_id"] == "native:mergevectorlayers"][0]
QgsProject.instance().removeMapLayer(roads.id())
runs.rerun(runs_of_merge)
_alg, got, w = opened[-1]
check(got.get("LAYERS") == [parcels.id()], f"a removed layer is not brought back empty ({got.get('LAYERS')})")
QgsProject.instance().removeMapLayer(parcels.id())
runs.rerun(found[-2])
check("INPUT" not in opened[-1][1], "a removed memory layer leaves the input empty")
# the values of a ticket whose layer was removed since (the card's buttons)
runs.open_filled("native:buffer", {"INPUT": "gone_layer_id", "DISTANCE": 1})
check(opened[-1][1] == {"DISTANCE": 1}, "the card's buttons drop a removed layer too")

# a file input, renamed or not, is found again
path = os.path.join(tmp, "f.gpkg")
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
QgsVectorFileWriter.writeAsVectorFormatV3(testing.make_layer("polygon", 4, "EPSG:32636"), path,
                                          QgsCoordinateTransformContext(), o)
filed = QgsVectorLayer(path, "filed", "ogr")
QgsProject.instance().addMapLayer(filed)
r = lib.run("native:buffer", {"INPUT": filed, "DISTANCE": 1})
filed.setName("renamed since")
runs.rerun(runs.recent(1)[0])
check(opened[-1][1]["INPUT"] == filed.id(), "a layer of the map is chosen again, not its file loaded twice")
# a result named by us is found again by the run that used it
made = QgsProject.instance().mapLayer(r.outputs[0]["lid"])
lib.run("native:centroids", {"INPUT": made})
runs.rerun(runs.recent(1)[0])
check(opened[-1][1]["INPUT"] == made.id(), "a renamed temporary result is found again")

# ---- the toolbox -------------------------------------------------------------------------------------------------
plugin = testing.FakePlugin()


class Runner:
    def dock(self, _name):
        return None

    def open_algorithm(self, key):
        opened.append((key, {}, None))


plugin.runner = Runner()
box = toolbox.ToolboxDock(plugin)
box.load()
box.refresh_theme()
plugin.mw.addDockWidget(toolbox.Qt.DockWidgetArea.RightDockWidgetArea, box)
plugin.mw.resize(900, 700)
plugin.mw.show()
testing.pump(50)


def category():
    for i in range(box.tree.topLevelItemCount()):
        it = box.tree.topLevelItem(i)
        if it.data(0, toolbox.CATEGORY_ROLE) == toolbox.RUNS:
            return it
    return None


cat = category()
check(cat is not None and cat.childCount() == 9, f"the last runs are listed ({cat and cat.childCount()})")
first = cat.child(0)
check("parcels" not in first.text(0) and " - " in first.text(0), f"named with its input ({first.text(0)!r})")
box.tree.setCurrentItem(first)
check(box.run_btn.text() == "Open with the same settings" and not box.fav_btn.isVisible(), "the panel says what it does")
before, n = count(), len(opened)
box.run_btn.click()
check(len(opened) == n + 1 and opened[-1][0] == "native:centroids" and count() == before, "it opens, filled in")
# the list follows the history, without closing what the user opened
other = next(box.tree.topLevelItem(i) for i in range(box.tree.topLevelItemCount())
             if box.tree.topLevelItem(i).data(0, toolbox.CATEGORY_ROLE) not in ("", None, toolbox.RUNS))
other.setExpanded(True)
key = other.data(0, toolbox.CATEGORY_ROLE)
lib.run("native:convexhull", {"INPUT": made})
testing.pump(1300)
check("centroid" not in category().child(0).text(0).lower(), f"the newest run appears ({category().child(0).text(0)!r})")
check(next(box.tree.topLevelItem(i) for i in range(box.tree.topLevelItemCount())
           if box.tree.topLevelItem(i).data(0, toolbox.CATEGORY_ROLE) == key).isExpanded(),
      "and the open category stays open")
box.search.setText("renamed since")
testing.pump(20)
check(category() is not None and category().childCount() == 1, "search finds a run by its input")
box.search.setText("zzzz")
testing.pump(20)
check(category() is None, "no category when nothing matches")
box.search.setText("")
history.clearHistory(Qgis.HistoryProviderBackend.LocalProfile, "processing")
testing.pump(1300)
check(category() is None, "a cleared history: the category goes")
from qgis.core import QgsSettings  # noqa: E402

check(not box.ours_btn.isVisible(), "no way-back line while our window is on")
QgsSettings().setValue(tool_window.ENGINE_KEY, True)
box.hide()
box.show()
testing.pump(20)
check(box.ours_btn.isVisible(), "with the engine's window for all tools there is a way back")
asked = []
tool_window.set_enabled = lambda on: (asked.append(on), QgsSettings().setValue(tool_window.ENGINE_KEY, not on))
box.ours_btn.click()
check(asked == [True] and not box.ours_btn.isVisible(), "it turns ours back on")
rc = done()
sys.stdout.flush()
os._exit(rc)
