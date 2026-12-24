r"""Every door to a coordinate system opens Biruni's window: our own nine places, the engine's selection widgets,
its dialogs and the layer menu. Where the engine's widget is not the one proved, its own dialog stays.

Run:  engine\bin\python-qgis.bat tests\test_crs_doors.py
"""
import re
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python"), str(ROOT / "tests")]
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")

from qgis.core import QgsCoordinateReferenceSystem as CRS, QgsProject  # noqa: E402
from qgis.gui import (QgsCoordinateReferenceSystemProxyModel as Proxy, QgsProjectionSelectionDialog,  # noqa: E402
                      QgsProjectionSelectionWidget)
from qgis.PyQt.QtCore import QTimer, Qt  # noqa: E402
from qgis.PyQt.QtGui import QAction  # noqa: E402
from qgis.PyQt.QtTest import QSignalSpy, QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QDialog, QFrame, QMenu, QToolButton, QVBoxLayout  # noqa: E402

import crs_fakes  # noqa: E402
from biruni import crs_ui  # noqa: E402
from biruni.crs_ui import hook  # noqa: E402
from biruni.crs_ui.widget import CrsField  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin()
mw = plugin.mw

# ---- our own places ---------------------------------------------------------------------------------------------------
package = ROOT / "app/plugins/biruni"
users = sorted(str(p.relative_to(package)).replace("\\", "/") for p in package.rglob("*.py")
               if re.search(r"QgsProjectionSelection(Dialog|Widget)", p.read_text(encoding="utf-8")))
check(users == ["crs_ui/__init__.py", "crs_ui/hook.py"], f"only crs_ui names the engine's dialog and widget: {users}")
PLACES = {"coords_dock.py": ("crs_ui.field(", 1), "create_layers.py": ("crs_ui.field(", 1),
          "dwg/import_dialog.py": ("crs_ui.field(", 2), "new_layer.py": ("crs_ui.field(", 1),
          "smart_table_dialog.py": ("crs_ui.field(", 1), "survey/fieldbook_dialog.py": ("crs_ui.field(", 1),
          "quality/health_dialog.py": ("crs_ui.choose(", 1), "statusbar/bar.py": ("crs_ui.choose(", 1)}
total = 0
for name, (call, n) in PLACES.items():
    found = (package / name).read_text(encoding="utf-8").count(call)
    total += found
    check(found == n, f"{name}: {call} {found} of {n}")
check(total == 9, f"nine places ({total})")

# each window really builds its field
project = QgsProject.instance()
project.setCrs(CRS("EPSG:32636"))
layer = crs_fakes.point_layer("EPSG:22992", [(630000, 810000)])
project.addMapLayer(layer)
from biruni import coords_dock, smart_table_dialog  # noqa: E402

dock = coords_dock.CoordinatesDock(plugin)
check(isinstance(dock.crs, CrsField) and dock.crs.crs().isValid(), "the coordinates panel")
from biruni.survey import fieldbook_dialog  # noqa: E402

# ---- the engine's widgets ----------------------------------------------------------------------------------------------
dialogs_made = []
asked = []


def watch():
    for w in QApplication.topLevelWidgets():
        if w.isVisible() and w.metaObject().className() == "QgsProjectionSelectionDialog":
            dialogs_made.append(w)
            w.reject()


def answer(parent=None, current=None, purpose="pick", **kw):
    asked.append((current.authid(), kw.get("filters")))
    return CRS("EPSG:9358")


def click(widget):
    dialogs_made.clear()
    button = widget.findChildren(QToolButton, "", Qt.FindChildOption.FindDirectChildrenOnly)[0]
    QTimer.singleShot(150, watch)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    testing.pump(250)
    return len(dialogs_made)


def window(filters=None, show=True):
    host = QDialog(mw)
    lay = QVBoxLayout(host)
    widget = QgsProjectionSelectionWidget()
    if filters is not None:
        widget.setFilters(filters)
    widget.setCrs(CRS("EPSG:22992"))
    lay.addWidget(widget)
    if show:            # a window that is shown gets the focus, and the guard looks at it by itself
        host.show()
        testing.pump(0)
    return host, widget


host, widget = window()
check(click(widget) == 1, "before: the widget's button makes the engine's dialog")
host.close()

undo = hook.install(plugin)
guard = undo.__self__
with patch.object(crs_ui, "choose", answer):
    host, widget = window(show=False)
    spy = QSignalSpy(widget.crsChanged)
    check(guard.sweep(host) == 1, "the widget is wired")
    check(guard.sweep(host) == 0, "once")
    host.show()
    testing.pump(0)
    made = click(widget)
    check(made == 0 and asked and asked[-1][0] == "EPSG:22992", "its button calls Biruni, and no engine dialog")
    check(widget.crs().authid() == "EPSG:9358" and len(spy) == 1, "the answer is set, and crsChanged says so")

    host2, widget2 = window()
    guard.on_window(host2.windowHandle())
    check(widget2.property(hook.WIRED) is True, "a window that gets the focus is looked at")

    # a window the engine builds itself: its widgets do not come to Python under their own type
    from qgis.core import QgsProcessingContext, QgsProcessingParameterCrs
    from qgis.gui import QgsGui, QgsProcessingGui

    parameter = QgsProcessingParameterCrs("c", "c")        # the wrapper only points at it
    made_by_engine = QgsGui.processingGuiRegistry().createParameterWidgetWrapper(
        parameter, QgsProcessingGui.WidgetType.Standard)

    context = QgsProcessingContext()
    host5 = QDialog(mw)
    QVBoxLayout(host5).addWidget(made_by_engine.createWrappedWidget(context))
    found = hook.selection_widgets(host5)
    check(len(found) == 1 and guard.sweep(host5) == 1, f"a widget made by the engine is wired too ({len(found)})")

    host3, widget3 = window(Proxy.Filter.FilterVertical)
    asked.clear()
    check(guard.sweep(host3) == 0 and click(widget3) == 1 and not asked,
          "filters Biruni does not offer: the engine's dialog stays")

    host4, widget4 = window(show=False)
    widget4.findChildren(QToolButton, "", Qt.FindChildOption.FindDirectChildrenOnly)[0].setToolTip("Something else")
    check(guard.sweep(host4) == 0 and click(widget4) == 1 and not asked,
          "a button Biruni does not recognise: the engine's dialog stays")
    check(widget4.property(hook.WIRED) is None, "also after its window was looked at")

    host5, widget5 = window()
    QToolButton(widget5).setToolTip("Select CRS")
    check(guard.sweep(host5) == 0, "two buttons: left alone")

    widget.setFilters(Proxy.Filter.FilterVertical)
    asked.clear()
    check(click(widget) == 1 and not asked, "filters changed after wiring: the engine's dialog")
    widget.setFilters(Proxy.Filter.FilterHorizontal)
    crs_ui.set_engine_only(True)
    check(click(widget) == 1 and not asked, "the setting returns the door to the engine")
    crs_ui.set_engine_only(False)

with patch.object(crs_ui, "choose", side_effect=RuntimeError("broken")):
    check(click(widget) == 1, "when Biruni's window fails, the engine's dialog opens")

# ---- the engine's dialogs ----------------------------------------------------------------------------------------------
engine = QgsProjectionSelectionDialog(mw)
engine.setCrs(CRS("EPSG:22992"))
engine.show()
testing.pump(0)
guard.on_window(engine.windowHandle())
strip = engine.findChild(QFrame, hook.STRIP)
check(strip is not None and engine.layout().itemAt(0).widget() is strip, "an engine dialog gets the strip at its top")
guard.on_window(engine.windowHandle())
check(len(engine.findChildren(QFrame, hook.STRIP)) == 1, "once")
with patch.object(crs_ui, "own", lambda *a, **k: CRS("EPSG:32638")):
    strip.button.click()
check(engine.result() == QDialog.DialogCode.Accepted and engine.crs().authid() == "EPSG:32638",
      "Biruni's answer is set into the dialog and accepted")
heights = QgsProjectionSelectionDialog(mw)
heights.setFilters(Proxy.Filter.FilterVertical)
heights.show()
testing.pump(0)
guard.on_window(heights.windowHandle())
check(heights.findChild(QFrame, hook.STRIP) is None, "a dialog for height systems is left alone")
heights.close()


def inspect_own():
    w = app.activeModalWidget()
    guard.on_window(w.windowHandle())
    seen.append(w.findChild(QFrame, hook.STRIP))
    w.reject()


seen = []
QTimer.singleShot(200, inspect_own)
crs_ui.engine_dialog(mw, CRS("EPSG:4326"))
check(seen == [None], "the full list opened from Biruni's window has no strip")
crs_ui.set_engine_only(True)
seen = []
QTimer.singleShot(200, inspect_own)
crs_ui.engine_dialog(mw, CRS("EPSG:4326"))
check(seen and seen[0] is not None, "with the engine's list as the setting, the strip is the way back")
crs_ui.set_engine_only(False)

# ---- undo ----------------------------------------------------------------------------------------------------------
wired = [widget, widget2]
undo()
testing.pump(20)
asked.clear()
with patch.object(crs_ui, "choose", answer):
    check(all(click(w) == 1 for w in wired) and not asked, "after undo every button is the engine's again")

# ---- the layer menu ----------------------------------------------------------------------------------------------------
menu = QMenu(mw)
engine_action = QAction("Set CRS of Layer(s)", mw)
engine_action.setObjectName("mActionSetLayerCRS")
fired = []
engine_action.triggered.connect(fired.append)
menu.addAction(engine_action)


class View:
    def selectedLayers(self):
        return [layer, second]


second = crs_fakes.point_layer("EPSG:22992", [(631000, 811000)], "second")
project.addMapLayer(second)
plugin.iface.layerTreeView = View
plugin.iface.activeLayer = lambda: layer
undo = hook.install(plugin)
ours = [a for a in menu.actions() if a.objectName() == "biruni_mActionSetLayerCRS"]
check(len(ours) == 1 and not engine_action.isVisible(), "the layer menu's action is Biruni's")
calls = []


def define(parent=None, current=None, purpose="pick", layer=None, **kw):
    calls.append((purpose, layer.name()))
    return CRS("EPSG:32636")


with patch.object(crs_ui, "choose", define):
    ours[0].trigger()
check(calls == [("define", "parcels")] and not fired, "it asks Biruni in define mode")
check(layer.crs().authid() == "EPSG:32636" and second.crs().authid() == "EPSG:32636", "for every selected layer")
undo()
check(engine_action.isVisible() and not [a for a in menu.actions() if a.objectName().startswith("biruni_")],
      "undo gives the menu back")

try:
    testing.assert_no_closures(str(package / "crs_ui"))
    check(True, "no closure is connected")
except AssertionError as e:
    check(False, str(e))

sys.exit(done())
