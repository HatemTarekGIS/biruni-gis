"""Biruni's icons inside the engine's windows: the fingerprint table, the swap, what must stay, the docks, the theme switch.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 \
          engine/bin/python-qgis.bat tests/test_window_icons.py
"""
import ast
import json
import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, "app/plugins")
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap, QStandardItem, QStandardItemModel
from qgis.PyQt.QtWidgets import (QApplication, QComboBox, QDialog, QDockWidget, QListView, QListWidget, QListWidgetItem, QMainWindow,
                                 QPushButton, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

app = QgsApplication([], True)
app.initQgis()
from biruni import theme, window_icons, window_look

bad = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name, extra)
    if not ok:
        bad.append(name)


def engine(name):
    return QIcon(window_icons.ENGINE_RES + name)


def fp(icon):
    return window_icons.fingerprint(icon)


# ---- the table -----------------------------------------------------------------------------------------------------
t0 = time.perf_counter()
tab = window_icons.table()
ms = (time.perf_counter() - t0) * 1000
check("the table is made once and fast", ms < 150 and len(tab) >= 900, f"{len(tab)} entries, {ms:.1f} ms")
check("the engine draws as when the table was made", not window_icons._state["rebuilt"])
check("every entry points to a file that exists", all(os.path.isfile(p) for p in tab.values()))
check("a second call is the same table", window_icons.table() is tab)
with open(window_icons.MAP_PATH, encoding="utf-8") as f:
    check("the map says which size it was made for", json.load(f)["side"] == window_icons.SIDE)

NAMES = ["mActionToggleEditing.svg", "mActionZoomIn.svg", "mActionOpenTable.svg", "mActionFilter2.svg", "mIconExpression.svg",
         "mActionAlignLeft.svg", "propertyicons/symbology.svg", "mActionSaveEdits.svg"]
for n in NAMES:
    check("the table knows the engine's " + n, fp(engine(n)) in tab)


def same_as_file(icon, name):
    return fp(icon) == fp(QIcon(os.path.join(window_icons.engine_icons.ENGINE_THEME_DIR, *name.split("/"))))


# ---- a window with every kind of holder ----------------------------------------------------------------------------
class FromBiruni(QToolButton):
    pass


FromBiruni.__module__ = "biruni.fake_panel"

win = QDialog()
lay = QVBoxLayout(win)
btn = QToolButton()
btn.setIcon(engine("mActionToggleEditing.svg"))
push = QPushButton("x")
push.setIcon(engine("mActionZoomIn.svg"))
tabs = QTabWidget()
tabs.addTab(QWidget(), engine("mActionOpenTable.svg"), "t")
lw = QListWidget()
QListWidgetItem(engine("mActionFilter2.svg"), "f", lw)
tw = QTreeWidget()
tw.setColumnCount(2)
ti = QTreeWidgetItem(tw, ["a", "b"])
ti.setIcon(0, engine("mIconExpression.svg"))
child = QTreeWidgetItem(ti, ["c"])
child.setIcon(0, engine("mActionAlignLeft.svg"))
model = QStandardItemModel()
model.appendRow(QStandardItem(engine("propertyicons/symbology.svg"), "m"))
lv = QListView()
lv.setModel(model)
combo = QComboBox()
combo.addItem(engine("mActionSaveEdits.svg"), "c")
act_btn = QToolButton()
action = win.addAction(engine("mActionZoomIn.svg"), "act")
act_btn.setDefaultAction(action)
user = QPixmap(16, 16)
user.fill(QColor("#c0392b"))
p = QPainter(user)
p.fillRect(3, 3, 8, 8, QColor("#27ae60"))
p.end()
user_btn = QToolButton()
user_btn.setIcon(QIcon(user))
mine = FromBiruni()
mine.setIcon(engine("mActionToggleEditing.svg"))
for w in (btn, push, tabs, lw, tw, lv, combo, act_btn, user_btn, mine):
    lay.addWidget(w)
user_fp, mine_fp = fp(user_btn.icon()), fp(mine.icon())

t0 = time.perf_counter()
n = window_icons.dress(win, None)
ms = (time.perf_counter() - t0) * 1000
check("an ordinary window is dressed inside 30 ms", ms < 30, f"{n} swapped, {ms:.1f} ms")
check("a button", same_as_file(btn.icon(), "mActionToggleEditing.svg") and fp(btn.icon()) != fp(engine("mActionToggleEditing.svg")))
check("a push button", same_as_file(push.icon(), "mActionZoomIn.svg"))
check("a tab", same_as_file(tabs.tabIcon(0), "mActionOpenTable.svg"))
check("a list item", same_as_file(lw.item(0).icon(), "mActionFilter2.svg"))
check("a tree item and its child", same_as_file(ti.icon(0), "mIconExpression.svg") and same_as_file(child.icon(0), "mActionAlignLeft.svg"))
check("a model row", same_as_file(model.item(0).icon(), "propertyicons/symbology.svg"))
check("a combo box item", same_as_file(combo.itemIcon(0), "mActionSaveEdits.svg"))
check("an action", same_as_file(action.icon(), "mActionZoomIn.svg") and same_as_file(act_btn.icon(), "mActionZoomIn.svg"))
check("a picture of the user is as it was", fp(user_btn.icon()) == user_fp)
check("a widget of Biruni is left alone", fp(mine.icon()) == mine_fp and fp(mine.icon()) == fp(engine("mActionToggleEditing.svg")))
check("a second pass changes nothing", window_icons.dress(win, None) == 0)

# a big list is data, not a menu of tools
big = QListWidget()
for i in range(window_icons.LIMIT + 50):
    QListWidgetItem(engine("mActionFilter2.svg"), str(i), big)
window_icons.dress(big)
swapped = sum(1 for i in range(big.count()) if same_as_file(big.item(i).icon(), "mActionFilter2.svg"))
check("a list of thousands is looked at only up to the limit", 0 < swapped <= window_icons.LIMIT + 1, str(swapped))

# a window of Biruni itself
box = FromBiruni()
box.setIcon(engine("mActionZoomIn.svg"))
check("a window made by Biruni is not touched", window_icons.dress(box) == 0)

# ---- the look of the windows, a theme switch, a dock -----------------------------------------------------------------
mw = QMainWindow()
mw.setStyleSheet("")
manager = theme.ThemeManager(mw)
manager.set_mode("light")
dock = QDockWidget("d", mw)
inner = QWidget()
dl = QVBoxLayout(inner)
dock_btn = QToolButton()
dock_btn.setIcon(engine("mActionFilter2.svg"))
dl.addWidget(dock_btn)
dock.setWidget(inner)
mw.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
dock.hide()
undo = window_look.install(SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: mw), theme=manager))
look = undo.__self__
check("the controller lives with the look", look.findChild(window_icons.Docks) is not None)
check("a hidden dock is left until it is shown", fp(dock_btn.icon()) == fp(engine("mActionFilter2.svg")))
mw.show()
dock.show()
QApplication.processEvents()
check("a dock is dressed when it is first shown", same_as_file(dock_btn.icon(), "mActionFilter2.svg"))

dlg = QDialog(mw)
dlg_btn = QToolButton(dlg)
dlg_btn.setIcon(engine("mActionZoomOut.svg"))
pages = QTabWidget(dlg)
pages.addTab(QWidget(), "one")
pages.addTab(QWidget(), "two")
dlg.show()
look.dress(dlg)
check("a window is dressed through the look", same_as_file(dlg_btn.icon(), "mActionZoomOut.svg"))
late = QToolButton(pages.widget(1))
late.setIcon(engine("mActionZoomIn.svg"))                  # a page built after the window was dressed
pages.setCurrentIndex(1)
for _ in range(5):
    QApplication.processEvents()
check("a page that is turned dresses its window again", same_as_file(late.icon(), "mActionZoomIn.svg"))
late2 = QToolButton(dlg)
late2.setIcon(engine("mActionFilter2.svg"))
t0 = time.time()
while time.time() - t0 < 1.2 and not same_as_file(late2.icon(), "mActionFilter2.svg"):
    QApplication.processEvents()
check("and a window is dressed once more a moment after it opened", same_as_file(late2.icon(), "mActionFilter2.svg"))
before = fp(dlg_btn.icon())
manager.set_mode("dark")
check("a theme switch leaves them, the files read on both", fp(dlg_btn.icon()) == before and not dlg_btn.icon().pixmap(16, 16).isNull())
manager.set_mode("light")
look.dress(dlg)
check("and back", fp(dlg_btn.icon()) == before)
undo()

# ---- the generator's picture rules -------------------------------------------------------------------------------------
root = window_icons.engine_icons.ENGINE_THEME_DIR
leftovers = []
for r, _d, fs in os.walk(root):
    for f in fs:
        if f.endswith(".svg"):
            raw = open(os.path.join(r, f), encoding="utf-8").read().lower()
            if 'fill="url(' in raw or 'stroke="url(' in raw or "<filter" in raw or "sodipodi" in raw or "inkscape" in raw:
                leftovers.append(f)
check("no gradient, filter or editor leftovers in the files", not leftovers, str(leftovers[:5]))

# ---- memory rules ----------------------------------------------------------------------------------------------------
src = os.path.join("app", "plugins", "biruni", "window_icons.py")
tree = ast.parse(open(src, encoding="utf-8").read())
check("no lambda in window_icons", not [x for x in ast.walk(tree) if isinstance(x, ast.Lambda)])
nested = [x.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for x in ast.walk(f)
          if isinstance(x, ast.FunctionDef) and x is not f]
check("no closure in window_icons", not nested, str(nested))

print("\nFAILED: %s" % bad if bad else "\nall ok")
sys.exit(1 if bad else 0)
