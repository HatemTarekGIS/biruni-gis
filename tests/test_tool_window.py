r"""The dressed tool window: the gate before the run, "Run anyway", the ways back to the engine's window, what happens
when a part of ours fails, and that taking the dressing off leaves the engine's window as it was.

The rules are another part (test_tool_check_rules.py): here ``rules.check`` is fed sample findings.

Run:  engine\bin\python-qgis.bat tests\test_tool_window.py
"""
import os

import tool_window_testlib as lib

plugin, check, done = lib.boot("en")

from biruni import tool_window  # noqa: E402
from biruni.tool_window import dress, findings as fd, host as host_mod, result, rules  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402
from processing.core.ProcessingConfig import ProcessingConfig  # noqa: E402
from processing.gui.algorithm_widget import AlgorithmWidget  # noqa: E402
from qgis.core import QgsProject, QgsSettings, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QMessageBox, QWidget  # noqa: E402

said, asked = [], []
QMessageBox.warning = staticmethod(lambda _p, _t, text, *a: said.append(text))


def _question(_p, _t, text, *a):
    asked.append(text)
    return QMessageBox.StandardButton.No


QMessageBox.question = _question
sample = []
rules.check = lambda facts, deep=None: list(sample)
layer = lib.make_file("polygon", 40, name="parcels")
lib.set_active(layer)
QUIET = {"INPUT": layer.id(), "DISTANCE": 3, "OUTPUT": "TEMPORARY_OUTPUT"}


def open_buffer(parameters=None):
    w = tool_window.open("native:buffer", parameters or QUIET)
    testing.pump(30)
    return w


def layers():
    return len(QgsProject.instance().mapLayers())


def runs(w, call=None):
    """Whether pressing Run really ran the tool: a new layer on the map."""
    before = layers()
    finished = []
    w.algorithmFinished.connect(lambda ok, _r: finished.append(ok))
    (call or w.runAlgorithm)()
    lib.wait(lambda: finished or not w.isRunning(), 30)
    lib.wait(lambda: not w.isRunning(), 30)
    testing.pump(50)
    return layers() == before + 1


# ---- the dressed window ----------------------------------------------------------------------------------------
w = open_buffer()
d = tool_window.dressing(w)
check(d is not None and w.isVisible(), "a tool opens shown and dressed")
check(w.findChild(QWidget, "biruniHeader") is not None and w.findChild(QWidget, "biruniCheck") is not None,
      "with the header and the strip")
check(w.layout().indexOf(d.header) == 1, "the header is under the message bar")
check([w.tabWidget().tabText(i) for i in range(w.tabWidget().count())] == ["Inputs", "Details"], "the pages' names")
check(w.cancelButton().isHidden(), "no progress row while nothing runs")
check(runs(w), "it runs")
check(w.cancelButton().isHidden(), "and the progress row is put away again")
w.close()

# ---- the gate --------------------------------------------------------------------------------------------------
sample[:] = [fd.Finding("x", fd.STOP, "Stop.", "DISTANCE")]
w = open_buffer()
d = tool_window.dressing(w)
testing.pump(600)
check(not w.runButton().isEnabled(), "a stop disables Run")
check("DISTANCE" in d._marked, "and marks the field")
check(not runs(w), "a run that is called anyway is refused")
check(d.view.anyway.isVisible(), "a soft stop offers to run anyway")
check(runs(w, d.view.anyway.click), "and that runs")
testing.pump(600)
check(not w.runButton().isEnabled() and not runs(w), "for that one run only")
sample[:] = [fd.Finding("x", fd.STOP, "Stop.", hard=True)]
d.check_now()
check(d.view.anyway.isHidden(), "a hard stop has no way past")


def anyway():
    d._allow = True
    w.runAlgorithm()


check(not runs(w, anyway), "not even when asked for")
w.close()
sample[:] = [fd.Finding("engine", fd.STOP, "The engine refuses this value.")]
w = open_buffer()
d = tool_window.dressing(w)
d.check_now()
check(w.runButton().isEnabled() and not d.findings, "the engine's own refusal waits for the first press of Run")
check(not runs(w) and d.findings and not w.runButton().isEnabled(), "which then says it and holds the run")
sample[:] = [fd.Finding("x", fd.WARN, "Careful.")]
d.check_now()
check(w.runButton().isEnabled() and not d._marked, "a warning leaves Run enabled, and the mark goes")
sample[:] = []
d.check_now()
check(d.view.isHidden(), "nothing to say: no strip")
w.close()

# the form is checked again by itself, after a change
sample[:] = []
seen = []
rules.check = lambda facts, deep=None: (seen.append(facts.values.get("DISTANCE")), list(sample))[1]
w = open_buffer()
testing.pump(600)
seen.clear()
d = tool_window.dressing(w)
d.host.set_value("DISTANCE", 7)
testing.pump(100)
d.host.set_value("DISTANCE", 9)
testing.pump(700)
check(seen == [9], f"two changes in a row are checked once, with the last value ({seen})")
seen.clear()
layer.selectByIds([1, 2])
testing.pump(700)
check(len(seen) == 1, "a change of the selection is checked too")
layer.removeSelection()
w.close()
testing.pump(600)
seen.clear()
layer.selectByIds([1])
testing.pump(700)
check(not seen, "a closed window is left alone")
layer.removeSelection()


def broken(*_a, **_k):
    raise RuntimeError("broken on purpose")


rules.check = broken
w = open_buffer()
testing.pump(600)
check(w.runButton().isEnabled() and runs(w), "a check that fails stops nothing")
w.close()
rules.check = lambda facts, deep=None: list(sample)

# ---- the engine's question about unmatched systems (rule 18) ---------------------------------------------------
other = lib.make_file("polygon", 5, "EPSG:4326", name="degrees")
pair = {"INPUT": layer.id(), "MASK": other.id(), "OUTPUT": "TEMPORARY_OUTPUT"}
CLIP = "gdal:clipvectorbypolygon"       # the one tool of the engine that asks
setting = ProcessingConfig.settings[ProcessingConfig.WARN_UNMATCHING_CRS]
setting.value = True
stored = QgsSettings().value("Processing/Configuration/" + ProcessingConfig.WARN_UNMATCHING_CRS)
sample[:] = []
w = tool_window.open(CLIP, pair)
w.runAlgorithm()
lib.wait(lambda: not w.isRunning())
check(len(asked) == 1, "with nothing said by the strip the engine asks, as before")
sample[:] = [fd.Finding(sorted(dress.CRS_WARNINGS)[0], fd.WARN, "Two systems.")]
asked.clear()
d = tool_window.dressing(w)
ran = []
w.algorithmFinished.connect(lambda ok, _r: ran.append(ok))
w.runAlgorithm()
lib.wait(lambda: ran and not w.isRunning())
check(ran and not asked, f"after the strip's warning the engine does not ask again ({ran}, {len(asked)})")
check(setting.value is True and QgsSettings().value(
    "Processing/Configuration/" + ProcessingConfig.WARN_UNMATCHING_CRS) == stored, "the setting is as it was")
w.close()
QgsProject.instance().removeMapLayer(other.id())

# ---- the tool guard stays underneath ---------------------------------------------------------------------------
sample[:] = []
path = layer.source().split("|")[0]
w = open_buffer({"INPUT": layer.id(), "DISTANCE": 1, "OUTPUT": path})
w.runAlgorithm()
lib.wait(lambda: not w.isRunning())
check(said and "also an input" in said[-1] and QgsVectorLayer(layer.source(), "x", "ogr").featureCount() == 40,
      "output equal to input is still refused and the file is whole")
w.close()

# ---- the lanes that are not here yet, and a result page that works ---------------------------------------------
calls = []
keep = (result.before_run, result.after_run, result.card, result.announce)
result.before_run = lambda host, parameters, facts: calls.append(("before", sorted(parameters))) or "ticket"
result.after_run = lambda ticket, ok, results, context, feedback: calls.append(("after", ticket, ok, sorted(results)))\
    or "record"
result.card = lambda record, host: calls.append(("card", record)) or QWidget()
result.announce = lambda record, plugin: calls.append(("announce", record))
w = open_buffer()
runs(w)
check([c[0] for c in calls] == ["before", "after", "card"] and calls[1][1:] == ("ticket", True, ["OUTPUT"]),
      f"the run is told to the result part, and its page is asked for ({calls})")
check(w.tabWidget().count() == 3 and w.tabWidget().currentIndex() == 2, "the result page is in front")
runs(w, lambda: (w.showParameters(), w.runAlgorithm()))
check(w.tabWidget().count() == 3, "a second run replaces the page")
w.close()
calls.clear()
ProcessingConfig.setSettingValue(ProcessingConfig.KEEP_DIALOG_OPEN, False)
w = open_buffer()
runs(w)
check([c[0] for c in calls] == ["before", "after", "announce"], "a window that closes itself announces instead")
ProcessingConfig.setSettingValue(ProcessingConfig.KEEP_DIALOG_OPEN, True)
result.before_run, result.after_run, result.card, result.announce = keep

# ---- the name of a temporary result ----------------------------------------------------------------------------
from biruni.tool_window import names  # noqa: E402

keep_name = names.result_name
names.result_name = lambda alg, parameters, context: "Buffer - parcels"
w = open_buffer()
runs(w)
check(any(x.name() == "Buffer - parcels" for x in QgsProject.instance().mapLayers().values()),
      "a temporary result carries the given name")
w.close()
out = os.path.join(lib.folder(), "kept.gpkg")
temporary = sum(x.name().startswith("Buffer - parcels") for x in QgsProject.instance().mapLayers().values())
buffers = [x.name() for x in QgsProject.instance().mapLayers().values() if x.name().startswith("Buffer - parcels")]
check(len(buffers) > 1 and len(set(buffers)) == len(buffers), f"no two results share a name: {buffers}")
w = open_buffer(dict(QUIET, OUTPUT=out))
runs(w)
check(any(x.name() == "Buffered" or x.name() == "kept" for x in QgsProject.instance().mapLayers().values())
      and sum(x.name().startswith("Buffer - parcels") for x in QgsProject.instance().mapLayers().values()) == temporary,
      "a file result keeps the engine's rule")
w.close()
names.result_name = keep_name

# ---- the host ---------------------------------------------------------------------------------------------------
w = open_buffer()
d = tool_window.dressing(w)
h = d.host
check(h.alg_id == "native:buffer" and h.parameters()["DISTANCE"] == 3 and h.window() is w, "host: the form")
got, fired = [], []
h.side_run("native:buffer", QUIET, lambda ok, r: got.append((ok, r.get("OUTPUT"))))
check(h.busy() and not w.runButton().isEnabled(), "a helper run holds Run")
lib.wait(lambda: got)
testing.pump(50)
check(got and got[0][0] and got[0][1].featureCount() == 40 and w.runButton().isEnabled(),
      "and hands back a layer")
h.for_next_run(fired.append)
runs(w)
runs(w, lambda: (w.showParameters(), w.runAlgorithm()))
check(len(fired) == 1 and hasattr(fired[0], "setInvalidGeometryCheck"), "a context change is for one run")
w.close()

# ---- the ways back ----------------------------------------------------------------------------------------------
w = tool_window.engine_window("native:buffer", QUIET)
check(tool_window.dressing(w) is None and w.isVisible(), "engine_window is shown, and plain")
w.close()
for turn_off, turn_on, what in (
        (lambda: tool_window.set_enabled(False), lambda: tool_window.set_enabled(True), "all tools"),
        (lambda: tool_window.set_keeps_engine("native:buffer", True),
         lambda: tool_window.set_keeps_engine("native:buffer", False), "this tool"),
        (lambda: os.environ.__setitem__("BIRUNI_SKIP_EXTRAS", "tool_window"),
         lambda: os.environ.pop("BIRUNI_SKIP_EXTRAS"), "support switch")):
    turn_off()
    w = open_buffer()
    check(tool_window.dressing(w) is None and w.findChild(QWidget, "biruniHeader") is None and runs(w),
          f"off for {what}: the plain window, which runs")
    w.close()
    turn_on()

opened = []
show = tool_window.show
tool_window.show = lambda widget: (opened.append(widget), show(widget))[1]
w = open_buffer()
tool_window.dressing(w)._plain_once()
check(len(opened) == 2 and tool_window.dressing(opened[-1]) is None and not w.isVisible()
      and opened[-1].mainWidget().createProcessingParameters()["DISTANCE"] == 3,
      "the header's way back keeps what was typed and closes this window")
opened[-1].close()
w = open_buffer()
tool_window.dressing(w)._plain_tool()
check(tool_window.keeps_engine("native:buffer") and tool_window.dressing(opened[-1]) is None, "always for this tool")
opened[-1].close()
tool_window.set_keeps_engine("native:buffer", False)
w = open_buffer()
tool_window.dressing(w)._plain_all()
check(not tool_window.enabled() and tool_window.dressing(opened[-1]) is None, "for all tools")
opened[-1].close()
tool_window.set_enabled(True)
w = open_buffer()
tool_window.dressing(w)._toggle_dock()
new = opened[-1]
testing.pump(50)
check(new.parentWidget().metaObject().className() == "QgsDockWidget" and tool_window.dressing(new) is not None
      and new.mainWidget().createProcessingParameters()["DISTANCE"] == 3, "the dock button docks it, values and all")
tool_window.dressing(new)._toggle_dock()
testing.pump(50)
check(opened[-1].window().metaObject().className() == "QDialog", "and makes it a window again")
opened[-1].close()
tool_window.show = show
check(tool_window.keeps_engine("model:x") and tool_window.keeps_engine("script:x"), "models and scripts stay")
QgsSettings().remove(tool_window.DOCKED_KEY)


# ---- taking off leaves the engine's window as it was ------------------------------------------------------------
def shape(widget):
    parts = sorted((c.metaObject().className(), c.objectName(), c.isHidden()) for c in widget.findChildren(QWidget))
    tabs = widget.tabWidget()
    return (parts, [tabs.tabText(i) for i in range(tabs.count())], widget.runButton().text(), widget.windowTitle(),
            widget.styleSheet(), sorted(b.text() for b in widget.buttonBox().buttons()))


for alg_id in ("native:buffer", "gdal:slope"):
    plain = tool_window.engine_window(alg_id)
    testing.pump(50)
    before = shape(plain)
    plain.close()
    w = tool_window.open(alg_id)
    testing.pump(50)
    d = tool_window.dressing(w)
    d.check_now()
    d.take_off()
    testing.gc_storm()
    after = shape(w)
    w.close()
    check(before == after, f"{alg_id}: taken off, nothing is left ({[i for i in range(6) if before[i] != after[i]]}"
                           f" {sorted(set(before[0]) ^ set(after[0]))[:6]})")

# ---- a failure at each step, and three of them ------------------------------------------------------------------
for step in ("_add_header", "_add_check", "_words", "_restyle", "_watch_form"):
    tool_window._state["failures"] = 0
    good = getattr(dress.Dress, step)
    setattr(dress.Dress, step, broken)
    try:
        w = open_buffer()
        check(tool_window.dressing(w) is None and w.findChild(QWidget, "biruniHeader") is None
              and w.findChild(QWidget, "biruniCheck") is None and w.tabWidget().tabText(0) != "Inputs" and runs(w),
              f"a fault in {step}: the engine's window, which runs")
        w.close()
    finally:
        setattr(dress.Dress, step, good)
tool_window._state["failures"] = 0
noted = []
from biruni import crashlog  # noqa: E402

crashlog.note = noted.append
dress.Dress._add_header = broken
for _ in range(4):
    open_buffer().close()
check(not tool_window.enabled() and len(noted) == 1, f"three failures switch it off, with one line ({len(noted)})")
tool_window._state["failures"] = 0

# ---- uninstall ---------------------------------------------------------------------------------------------------
undo = tool_window.install(plugin)
undo()
w = open_buffer()
check(tool_window.dressing(w) is None and runs(w), "uninstalled: the engine's window")
check(getattr(AlgorithmWidget.runAlgorithm, "_biruni_guarded", False), "the guard stays")
w.close()

testing.assert_no_closures(os.path.dirname(dress.__file__))
check(True, "no lambda or nested function is connected")
lib.finish(done())
