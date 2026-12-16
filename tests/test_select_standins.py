r"""SELECT: the engine's Select by Expression / Select by Value actions are replaced by ours everywhere, and given back.

Run:  engine\bin\python-qgis.bat tests\test_select_standins.py        (offscreen only)
"""
import json
import os
import sys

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
for _k, _v in (_data.get(i18n._code) or {}).items():
    i18n._strings.setdefault(_k, _v)

from qgis.core import QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QObject  # noqa: E402
from qgis.PyQt.QtGui import QAction, QKeySequence  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QToolBar  # noqa: E402

from biruni import select_ui  # noqa: E402

plugin = testing.FakePlugin("light")
mw = plugin.mw
mw.resize(900, 700)


class Counter(QObject):
    def __init__(self):
        super().__init__()
        self.n = 0

    def hit(self, *_a):
        self.n += 1


menu = mw.menuBar().addMenu("Vector")
bar = QToolBar("selection", mw)
mw.addToolBar(bar)
stock = {}
counts = {}
for name, text, key in (("mActionSelectByExpression", "Select by Expression", "Ctrl+F3"), ("mActionSelectByForm", "Select by Value", "F3")):
    a = QAction(text, mw)
    a.setObjectName(name)
    a.setShortcut(QKeySequence(key))
    c = Counter()
    a.triggered.connect(c.hit)
    for w in (menu, bar):
        w.addAction(a)
    stock[name], counts[name] = a, c
mw.show()
testing.pump(50)
keys_before = {n: a.shortcuts() for n, a in stock.items()}
shown_before = {n: a.isVisible() for n, a in stock.items()}

streets = testing.make_layer("line", 100)
streets.setName("Streets")
QgsProject.instance().addMapLayer(streets)
plugin.iface.mapCanvas().setLayers([streets])

undo = select_ui.install(plugin)
st = plugin.__dict__["_select_ui"]["standins"]
check(st.installed() == [True, True], "install(): both engine actions were found and covered")
for n, a in stock.items():
    check(not a.isVisible() and a.shortcuts() == [], f"{n}: hidden, shortcut taken away")
ours = [x.action for x in st._items]
for w, what in ((menu, "menu"), (bar, "toolbar")):
    check(all(o in w.actions() for o in ours), f"our two actions sit in the {what}")
check(ours[0].shortcuts() == keys_before["mActionSelectByExpression"] and ours[1].shortcuts() == keys_before["mActionSelectByForm"],
      "the shortcuts (F3 and Ctrl+F3) moved to ours")
check(ours[0].text() == i18n.tr("Select by data") and ours[1].text() == i18n.tr("Select by values"), "the texts are ours, translated")

ours[1].trigger()
testing.pump(300)
dock = plugin.__dict__["_select_ui"]["dock"]
check(dock is not None and dock.isVisible() and counts["mActionSelectByForm"].n == 0,
      "Select by values (F3) opens our window and not the engine's action")
check(dock.tabs.current() == "data", "it opens on the Data tab")
dock.hide()
ours[0].trigger()
testing.pump(300)
check(dock.isVisible() and dock.tabs.current() == "data" and counts["mActionSelectByExpression"].n == 0,
      "Select by data (Ctrl+F3) shows the same window again")
check(plugin.mw.findChildren(QDockWidget) and len([d for d in plugin.mw.findChildren(QDockWidget) if d.objectName() == "BiruniSelect"]) == 1,
      "only one Select window exists")

# a menu the engine builds later is covered at the next opening
late = mw.menuBar().addMenu("Edit")
late.addAction(stock["mActionSelectByExpression"])
select_ui.open(plugin, "data")
check(any(o in late.actions() for o in ours), "a menu that got the engine action later is covered when the window opens")

# unload
select_ui.close(plugin)
testing.gc_storm()
testing.pump(100)
for n, a in stock.items():
    check(a.isVisible() == shown_before[n] and a.shortcuts() == keys_before[n], f"unload: {n} is back as it was")
for w in (menu, bar, late):
    check(not any(o.objectName().startswith("biruni_mActionSelect") for o in w.actions()), "unload: none of ours is left in a menu or a toolbar")
stock["mActionSelectByForm"].trigger()
check(counts["mActionSelectByForm"].n == 1, "unload: the engine's own action works again")
check(mw.findChild(QDockWidget, "BiruniSelect") is None, "unload: the dock is gone")
select_ui.close(plugin)
check(True, "closing twice does nothing")
undo()
QgsProject.instance().clear()
raise SystemExit(done())
