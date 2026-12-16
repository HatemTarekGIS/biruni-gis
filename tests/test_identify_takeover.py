r"""IDENTIFY: taking the click over from the engine and giving it back. A stand-in "engine" tool (a Python class with the
engine's class name) is swapped for ours once; "Detailed results" lets the next ones through; three errors turn the
card off for the session; the engine's results dock is hidden again when it was hidden before; unload leaves no tool
of ours on the canvas.

Run:  engine\bin\python-qgis.bat tests\test_identify_takeover.py        (offscreen only)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identify_testlib as lib  # noqa: E402

lib.boot("en")
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
from qgis.core import QgsProject  # noqa: E402
from qgis.gui import QgsMapMouseEvent  # noqa: E402
from qgis.PyQt.QtCore import QEvent, QPoint, Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QLabel  # noqa: E402

from biruni import identify_ui  # noqa: E402
from biruni.identify_ui import controller as ctl  # noqa: E402

plugin = lib.make_plugin("light")
mw = plugin.mw
mw.resize(1200, 800)
mw.show()
iface = plugin.iface
canvas = lib.show_layer(plugin, lib.parcels_layer(None))

# the engine's results dock: its tool shows it as soon as it is chosen (probe P0-1)
stock = QDockWidget("Identify Results", mw)
stock.setObjectName("IdentifyResultsDock")
stock.setWidget(QLabel("engine results"))
mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, stock)
stock.hide()
iface.engine_tool.activated.connect(stock.show)

cls = lambda: canvas.mapTool().metaObject().className() if canvas.mapTool() is not None else ""  # noqa: E731
check(iface.engine_tool.metaObject().className() == ctl.ENGINE_TOOL, "the stand-in has the engine tool's class name")

undo = identify_ui.install(plugin)
controller = plugin.__dict__["_identify_ui"]["controller"]
testing.pump(20)

# ---- chosen by any route: swapped once ------------------------------------------------------------------------------
iface.identify_action.trigger()
check(cls() == ctl.ENGINE_TOOL, "right after the action the engine's tool is current")
testing.pump(30)
check(cls() == ctl.OUR_TOOL and controller.swaps() == 1, f"one turn later ours is current, swapped once ({controller.swaps()})")
check(iface.identify_action.isChecked(), "the identify action stays checked")
check(stock.isHidden(), "the engine's results dock, shown by its tool, is hidden again (it was hidden before)")
testing.pump(60)
check(cls() == ctl.OUR_TOOL and controller.swaps() == 1, "and nothing swaps again by itself")

# a second trigger puts the engine's tool back and the swap works again
iface.identify_action.trigger()
testing.pump(40)
check(cls() == ctl.OUR_TOOL and controller.swaps() == 2, "a second trigger: the engine's tool comes and ours replaces it again")

# the dock was open and visible before: it stays
iface.pan_action.trigger()
testing.pump(30)
check(cls() == "PanStandIn", "another tool takes over normally")
stock.show()
iface.pan_action.trigger()
iface.identify_action.trigger()
testing.pump(40)
check(cls() == ctl.OUR_TOOL and stock.isVisible(), "an engine dock the user had open is left open")
stock.hide()

# ---- "Detailed results" lets the engine's tool serve ----------------------------------------------------------------
iface.pan_action.trigger()
testing.pump(20)
iface.identify_action.trigger()
testing.pump(40)
dock = identify_ui.open(plugin)
swaps = controller.swaps()
dock.detailed_button.click()
testing.pump(60)
check(cls() == ctl.ENGINE_TOOL and controller.is_through(), "Detailed results: the engine's tool is current and stays")
check(controller.swaps() == swaps, "and it is not swapped back")
iface.pan_action.trigger()
testing.pump(30)
check(not controller.is_through(), "choosing another tool clears the let-through")
iface.identify_action.trigger()
testing.pump(40)
check(cls() == ctl.OUR_TOOL and controller.swaps() == swaps + 1, "the next time identify is chosen ours serves again")

# ---- three errors turn the card off for the session -----------------------------------------------------------------
tool = controller.tool()
real_run = type(tool).run


def boom(self, x, y, click):
    raise RuntimeError("the engine failed")


type(tool).run = boom
x, y = lib.click_at(canvas, 30.0005, 30.0005)


def release():
    ev = QgsMapMouseEvent(canvas, QEvent.Type.MouseButtonRelease, QPoint(x, y), Qt.MouseButton.LeftButton,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    tool.canvasReleaseEvent(ev)
    testing.pump(20)


release()
check(controller.failures() == 1 and not controller.disabled() and cls() == ctl.OUR_TOOL, "one error is shown, the card still serves")
check(not dock.banner.isHidden() and dock.banner.action_button() is not None, "with a banner and a Detailed results button")
release()
check(controller.failures() == 2 and not controller.disabled(), "two errors")
release()
testing.pump(40)
check(controller.failures() == 3 and controller.disabled(), "three errors turn it off")
check(cls() == ctl.ENGINE_TOOL, "the engine's tool serves now")
swaps = controller.swaps()
iface.pan_action.trigger()
iface.identify_action.trigger()
testing.pump(60)
check(cls() == ctl.ENGINE_TOOL and controller.swaps() == swaps, "and it is not swapped any more for the session")
type(tool).run = real_run

# ---- unload ---------------------------------------------------------------------------------------------------------
undo()
testing.pump(30)
testing.gc_storm(3)
check(plugin.__dict__["_identify_ui"]["controller"] is None, "the controller is gone")
check(len(canvas.findChildren(type(tool))) == 0, "no tool of ours is left on the canvas")
iface.pan_action.trigger()
iface.identify_action.trigger()
testing.pump(60)
check(cls() == ctl.ENGINE_TOOL, "after unload the engine's identify works as it did")

# a second install and close, with our tool current at the time of closing
identify_ui.install(plugin)
controller = plugin.__dict__["_identify_ui"]["controller"]
testing.pump(60)
check(cls() == ctl.OUR_TOOL, "installed again with the engine's tool current: swapped at once")
identify_ui.close(plugin)
testing.pump(30)
testing.gc_storm(3)
check(cls() == "PanStandIn", "closing while ours is current hands the canvas to Pan")
check(len(canvas.findChildren(type(tool))) == 0, "and leaves none of our tools behind")
check(all(d.objectName() != "BiruniIdentify" for d in mw.findChildren(QDockWidget)), "the card's dock is removed")

QgsProject.instance().clear()
raise SystemExit(done())
