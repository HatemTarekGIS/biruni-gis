r"""Windows and panels: panels open wide enough for what they hold, Enter presses the primary button only, tall
windows scroll on a small screen, tool windows open at a usable size, closed windows are freed, small texts are right.

Run:  engine\bin\python-qgis.bat tests\test_sweep_windows.py [folder for pictures]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

LANG = os.environ.get("SWEEP_LANG", "en")
app = T.boot(LANG)
from qgis.core import QgsProject  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton, QScrollArea  # noqa: E402

from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
shots = sys.argv[1] if len(sys.argv) > 1 else None
plugin = T.make_plugin(os.environ.get("SWEEP_THEME", "light"))
plugin.activity = None
mw = plugin.iface.mainWindow()
mw.setCentralWidget(plugin.iface.mapCanvas())
mw.resize(1366, 728)
mw.show()


def picture(w, name):
    if shots:
        w.grab().save(os.path.join(shots, f"{name}.png"))


# ---- G3-04 and G3-06: the COGO and Phone GPS panels --------------------------------------------------------------
from biruni.survey.cogo_dock import CogoDock  # noqa: E402
from biruni.tracking import TrackingDock  # noqa: E402

for cls, name in ((CogoDock, "cogo"), (TrackingDock, "gps")):
    dock = cls(plugin)
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
    dock.show()
    if hasattr(dock, "refresh_theme"):
        dock.refresh_theme()
    testing.pump(60)
    mw.resizeDocks([dock], [1], Qt.Orientation.Horizontal)      # as narrow as the panel allows: how it opens in a full window
    testing.pump(120)
    area = dock.widget()
    need = area.widget().minimumSizeHint().width()
    have = area.viewport().width()
    check(need <= have, f"{name}: nothing is cut at the opening width (needs {need}, has {have}, dock {dock.width()})")
    check(area.horizontalScrollBar().maximum() == 0, f"{name}: no sideways scroll bar")
    check(dock.width() <= 420, f"{name}: and the panel stays narrow ({dock.width()})")
    picture(dock, f"{name}_{LANG}")
    if name == "cogo" and LANG == "en":      # the Arabic title has no "&"
        title = dock.windowTitle()
        shown = title.replace("&&", "\0").replace("&", "").replace("\0", "&")
        check("&" in shown, f"the & shows in the panel title: {shown!r}")
    dock.close()
    mw.removeDockWidget(dock)

# ---- G3-05: the bearing examples keep their order in a right to left sentence ------------------------------------
import json  # noqa: E402

for code in ("ar", "fa"):
    with open(os.path.join(os.path.dirname(__file__), "..", "app", "plugins", "biruni", "i18n", f"{code}.json"),
              encoding="utf-8") as f:
        data = json.load(f)
    from biruni.survey import cogo_dock  # noqa: E402

    real = cogo_dock.tr
    cogo_dock.tr = lambda s, d=data: d.get(s, s)
    text = cogo_dock.bearing_hint()
    cogo_dock.tr = real
    ok = all(f"\u2066{ex}\u2069" in text for ex in ("123.5", "123°30'15\"", "123 30 15", "N45°30'E"))
    check(ok, f"{code}: every bearing example is one left-to-right run")

# ---- G3-02 and G3-03: Enter presses nothing but the primary button -----------------------------------------------
from biruni.regions.custom_cadastre import CustomCadastreDialog  # noqa: E402

d = CustomCadastreDialog(plugin)
d.show()
testing.pump(50)
defaults = [b for b in d.findChildren(QPushButton) if b.isDefault() or b.autoDefault()]
check(defaults == [d.save_btn], f"parcel services: only Save is the default: {[b.text() for b in defaults]}")
d.save_btn.clicked.disconnect()
saved = []
d.save_btn.clicked.connect(lambda *_: saved.append(1))
d.name_edit.setText("Parcels")
d.url_edit.setText("https://example.org/FeatureServer/0")
from qgis.PyQt.QtTest import QTest  # noqa: E402

d.url_edit.setFocus()
QTest.keyClick(d.url_edit, Qt.Key.Key_Return)
check(d.name_edit.text() == "Parcels" and d.url_edit.text().startswith("https://"), "Enter keeps what was typed")
check(saved == [1], "and saves")
d.close()

from biruni.dwg import import_dialog  # noqa: E402

d = import_dialog.CadImportDialog(plugin)
d.show()
testing.pump(50)
opened = []
d._browse_in = lambda *a: opened.append(1)
defaults = [b.text() for b in d.findChildren(QPushButton) if b.isDefault() or b.autoDefault()]
check(defaults == [], f"CAD import: no button answers Enter by itself: {defaults}")
from qgis.PyQt import QtWidgets  # noqa: E402

real_get = QtWidgets.QFileDialog.getOpenFileName
QtWidgets.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (opened.append(1), ("", ""))[1])
d.search.setFocus()
d.search.setText("road")
QTest.keyClick(d.search, Qt.Key.Key_Return)
QtWidgets.QFileDialog.getOpenFileName = real_get
check(not opened, "Enter in the layer filter opens no file dialog")
d.close()

d = import_dialog.SaveDxfDialog(plugin)
defaults = [b.text() for b in d.findChildren(QPushButton) if b.isDefault() or b.autoDefault()]
check(defaults == [], f"save DXF: the same: {defaults}")
d.close()

# ---- G3-07: a tall window scrolls on a small screen --------------------------------------------------------------
from biruni.ui_kit import dialogs  # noqa: E402
from biruni.project_ui.new_project import ProjectDialog  # noqa: E402
from biruni.mapservice.dialog import MapServiceDialog  # noqa: E402
from biruni.peer_review.ui import DrawDialog  # noqa: E402
from biruni.share.sales_map_dialog import SalesMapDialog  # noqa: E402

layer = testing.make_layer("polygon", 30)
QgsProject.instance().addMapLayer(layer)
real_room = dialogs.screen_room
dialogs.screen_room = lambda w: 500
for make, name in ((lambda: ProjectDialog(mw, False, None, plugin), "newproject"),
                   (lambda: MapServiceDialog(plugin), "mapservice"), (lambda: DrawDialog(plugin), "draw"),
                   (lambda: SalesMapDialog(plugin), "salesmap")):
    w = make()
    w.show()
    testing.pump(80)
    if hasattr(w, "fit"):
        w.fit()                 # a window that grows again after it opened
        testing.pump(30)
    check(400 <= w.height() <= 500 and w.minimumSizeHint().height() <= 500,
          f"{name}: fits a 500 high screen ({w.height()}, least {w.minimumSizeHint().height()})")
    areas = [a for a in w.findChildren(QScrollArea) if a.objectName() == "Plain" or a.property("biruniFit")]
    check(bool(areas) and all(a.horizontalScrollBar().maximum() == 0 for a in areas if a.property("biruniFit")),
          f"{name}: the body scrolls, not sideways")
    buttons = [b for b in w.findChildren(QPushButton) if b.isVisible()]
    low = max(b.mapTo(w, b.rect().bottomLeft()).y() for b in buttons if not any(a.isAncestorOf(b) for a in areas))
    check(low < w.height(), f"{name}: the bottom buttons stay in view")
    picture(w, f"{name}_{LANG}")
    w.close()
dialogs.screen_room = real_room
w = MapServiceDialog(plugin)
w.show()
testing.pump(50)
if real_room(w) >= w.minimumSizeHint().height():
    check(not [a for a in w.findChildren(QScrollArea) if a.property("biruniFit")], "a big enough screen: no change")
w.close()

# ---- G3-08: a tool window opens at a usable size, once -----------------------------------------------------------
from qgis.core import QgsSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QDialog  # noqa: E402

from biruni import commands  # noqa: E402

QgsSettings().remove(commands.TOOL_SIZED)
tool = QDialog(mw)
tool.resize(534, 390)
tool.show()
commands.grow_tool_window(tool, mw)
room = tool.screen().availableGeometry()
check(tool.width() >= min(900, room.width() - 80) and tool.height() >= min(640, room.height() - 120),
      f"first time: {tool.width()}x{tool.height()}")
tool.resize(500, 300)
commands.grow_tool_window(tool, mw)
check(tool.width() == 500, "afterwards the user's own size is left alone")

# ---- G3-12: one and many -----------------------------------------------------------------------------------------
from biruni import spatial_filter, timesheet  # noqa: E402

check(spatial_filter.shown_text(1, 12) == "1 layer shows only the 12 features inside the area." or LANG != "en",
      spatial_filter.shown_text(1, 12))
check(spatial_filter.shown_text(3, 1) == "3 layers show only 1 feature inside the area." or LANG != "en",
      spatial_filter.shown_text(3, 1))
check(timesheet.days_text(1) == "1 day" or LANG != "en", timesheet.days_text(1))

# ---- G3-12: a ticked layer chip and the vault's column titles are not cut -----------------------------------------
from qgis.PyQt.QtGui import QFontMetrics  # noqa: E402

from biruni.ui_kit.chips import Chip  # noqa: E402
from biruni.ui_kit.flow import FlowLayout  # noqa: E402
from qgis.PyQt.QtWidgets import QWidget  # noqa: E402

host = QWidget()
flow = FlowLayout(host)
chip = Chip("parcels", checkable=True)
flow.addWidget(chip)
host.resize(300, 60)
host.show()
testing.pump(50)
chip.click()
testing.pump(80)
need = QFontMetrics(chip._font()).horizontalAdvance(chip.text()) + 20
check(chip.width() >= need, f"a ticked chip holds its bold text ({chip.width()} >= {need})")
host.close()

# ---- G3-09: windows that stay beside the map do not pile up --------------------------------------------------------
from qgis.PyQt.QtCore import QCoreApplication, QEvent  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402


def freed():
    testing.pump(30)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


from biruni import from_pro, smart_table_dialog  # noqa: E402
from biruni.mapservice import dialog as mapservice  # noqa: E402
from biruni.project_ui import health_ui  # noqa: E402
from biruni.pubmap import dialog as pubmap  # noqa: E402

for name, opener, cls in (("points from a table", smart_table_dialog.open_dialog, "SmartTableDialog"),
                          ("coming from ArcGIS Pro", from_pro.open_dialog, "FromProDialog"),
                          ("map service", mapservice.open_dialog, "MapServiceDialog"),
                          ("publish my map", pubmap.open_dialog, "PublishMapDialog"),
                          ("office safety check", health_ui.open_health_dialog, "HealthDialog")):
    def count():
        return len([x for x in QApplication.allWidgets() if type(x).__name__ == cls])

    before = count()
    for _ in range(4):
        w = opener(plugin)
        testing.pump(30)
        w.close()
        freed()
    check(count() - before <= 1, f"{name}: {count() - before} more after four openings")

raise SystemExit(done())
