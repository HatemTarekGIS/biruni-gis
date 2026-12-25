r"""Every door opens Biruni's window; models, scripts, in-place edits, the batch window, other plugins' windows and
tools with a window of their own stay the engine's. The doors are the engine's and Biruni's own functions.

Run:  engine\bin\python-qgis.bat tests\test_tool_window_doors.py
"""
import gc
import os
import re
import sys
import types

import tool_window_testlib as lib

plugin, check, done = lib.boot("en")

import processing  # noqa: E402
from biruni import commands, tool_window  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402
from processing.gui import AlgorithmLocatorFilter as locator  # noqa: E402
from processing.gui.algorithm_widget import AlgorithmWidget  # noqa: E402
from processing.gui.BatchAlgorithmDialog import BatchAlgorithmDialog  # noqa: E402
from qgis.core import (QgsApplication, QgsProcessingAlgorithm, QgsProcessingModelAlgorithm,  # noqa: E402
                       QgsProcessingParameterNumber)
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QObject  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QWidget  # noqa: E402

lib.set_active(lib.make_file("polygon", 10, name="parcels"))


def _anything(*_a, **_k):
    return None


# the engine's plugin fills the program's menus when it is imported; only its "run this tool" method is wanted here
menus = types.ModuleType("processing.gui.menus")
menus.__getattr__ = lambda _name: _anything
sys.modules["processing.gui.menus"] = menus
opened = []


def seen(widget):
    opened.append(widget)
    widget.showWidget()
    testing.pump(10)


AlgorithmWidget.exec = seen                 # a blocking window would never give the test back its turn
batches = []
BatchAlgorithmDialog.exec = lambda self: batches.append(self)


def dressed(widget):
    return tool_window.dressing(widget) is not None and widget.findChild(QWidget, "biruniHeader") is not None


def plain(widget):
    return tool_window.dressing(widget) is None and widget.findChild(QWidget, "biruniHeader") is None


def door(what, call, want=dressed):
    opened.clear()
    result = call()
    widget = opened[-1] if opened else result
    check(widget is not None and want(widget), what)
    if widget is not None and hasattr(widget, "close"):
        widget.close()
    testing.pump(10)


IDS = ("native:buffer", "qgis:basicstatisticsforfields", "gdal:slope", "biruni:numberfeatures")
for alg_id in IDS:
    door(f"processing.createAlgorithmDialog (our call sites, history): {alg_id}",
         lambda a=alg_id: processing.createAlgorithmDialog(a))
    door(f"tool_window.open: {alg_id}", lambda a=alg_id: tool_window.open(a))
door("processing.execAlgorithmDialog", lambda: processing.execAlgorithmDialog("native:buffer"))


class Toolbox(QObject):
    def hide(self):
        pass


class Runner:
    """What CommandRunner.open_algorithm needs: the ribbon's commands, Biruni's toolbox and the search all end here."""
    _dialogs, mw, toolbox = [], plugin.mw, None


runner = Runner()
runner.toolbox = Toolbox()


def command():
    before = set(QApplication.allWidgets())
    commands.CommandRunner.open_algorithm(runner, "native:buffer")
    gc.collect()                            # nobody but the window itself may be needed to keep it
    testing.pump(50)
    new = [w for w in QApplication.allWidgets() if isinstance(w, AlgorithmWidget) and w not in before and w.isVisible()]
    return new[0] if new else None


door("Biruni's ribbon command, toolbox and search (CommandRunner.open_algorithm)", command)


class Plugin:
    tr = staticmethod(str)


from processing.ProcessingPlugin import ProcessingPlugin  # noqa: E402 - needs the menus above

execute = ProcessingPlugin.executeAlgorithm
door("the engine's toolbox (ProcessingPlugin.executeAlgorithm)",
     lambda: execute(Plugin(), "native:buffer", plugin.mw, False, False))


class Found:
    userData = "native:buffer"


door("the engine's search (AlgorithmLocatorFilter)",
     lambda: locator.AlgorithmLocatorFilter.triggerResult(Plugin(), Found()))

# ---- what stays the engine's ------------------------------------------------------------------------------------
door("an in-place edit",
     lambda: locator.InPlaceAlgorithmLocatorFilter.triggerResult(Plugin(), Found()), plain)
door("an in-place edit from the engine's toolbox",
     lambda: execute(Plugin(), "native:buffer", plugin.mw, True, False), plain)

model = QgsProcessingModelAlgorithm("my model", "mine")
model.addModelParameter(QgsProcessingParameterNumber("N", "A number"), __import__(
    "qgis.core", fromlist=["x"]).QgsProcessingModelParameter("N"))
door("a model", lambda: processing.createAlgorithmDialog(model), plain)


class Script(QgsProcessingAlgorithm):
    def createInstance(self):
        return Script()

    def name(self):
        return "script"

    def displayName(self):
        return "A script"

    def initAlgorithm(self, _config=None):
        self.addParameter(QgsProcessingParameterNumber("N", "A number"))

    def processAlgorithm(self, parameters, context, feedback):
        return {}


door("a script", lambda: AlgorithmWidget(Script().create(), parent=plugin.mw), plain)


class Theirs(AlgorithmWidget):
    pass


alg = QgsApplication.processingRegistry().createAlgorithmById("native:buffer")
door("another plugin's own subclass", lambda: Theirs(alg, parent=plugin.mw), plain)

execute(Plugin(), "native:buffer", plugin.mw, False, True)
check(len(batches) == 1 and batches[0].findChild(QWidget, "biruniHeader") is None, "the batch window is the engine's")
w = tool_window.open("native:buffer")
opened.clear()
w.runAsBatchButton.click()
testing.pump(10)
check(len(batches) == 2 and (sip.isdeleted(w) or not w.isVisible()), "our \"Batch\" button opens it too, and closes this window")

# ---- no call site of ours goes around the engine's door ---------------------------------------------------------
root = os.path.join(lib.HERE, "..", "app", "plugins", "biruni")
around = []
for folder, _dirs, files in os.walk(root):
    if os.path.basename(folder) in ("tool_window", "__pycache__"):
        continue
    for name in files:
        if name.endswith(".py"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                if re.search(r"\b(Gdal)?AlgorithmWidget\(|\bAlgorithmDialog\(alg\b", f.read()):
                    around.append(name)
check(not around, f"our own code builds no tool window by itself ({around})")
lib.finish(done())
