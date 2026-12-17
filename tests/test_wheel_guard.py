r"""The mouse wheel scrolls the page; it does not change a control nobody clicked.

Run:  engine\bin\python-qgis.bat tests\test_wheel_guard.py
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsDoubleSpinBox, QgsMapCanvas, QgsSymbolSelectorDialog  # noqa: E402
from qgis.PyQt.QtCore import QPoint, QPointF, Qt  # noqa: E402
from qgis.PyQt.QtGui import QWheelEvent  # noqa: E402
from qgis.PyQt.QtWidgets import (QAbstractSpinBox, QComboBox, QDialog, QMainWindow, QScrollArea,  # noqa: E402
                                 QSlider, QVBoxLayout, QWidget)

app = QgsApplication([], True)
app.initQgis()
from biruni import wheel_guard  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def spin(ms=150):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents()


def wheel(w, mods=Qt.KeyboardModifier.NoModifier):
    c = QPointF(w.rect().center())
    ev = QWheelEvent(c, QPointF(w.mapToGlobal(w.rect().center())), QPoint(), QPoint(0, -120),
                     Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(w, ev)
    app.processEvents()


def page(parent):
    area = QScrollArea(parent)
    area.setWidgetResizable(True)
    inner = QWidget()
    lay = QVBoxLayout(inner)
    combo = QComboBox()
    combo.addItems([str(i) for i in range(20)])
    edit = QComboBox()
    edit.setEditable(True)
    edit.addItems([str(i) for i in range(20)])
    num = QgsDoubleSpinBox()
    slider = QSlider(Qt.Orientation.Horizontal)
    combo.setCurrentIndex(5)
    edit.setCurrentIndex(5)
    num.setValue(5)
    slider.setValue(5)
    for w in (combo, edit, num, slider):
        lay.addWidget(w)
    for _ in range(40):
        lay.addWidget(QComboBox())
    area.setWidget(inner)
    QVBoxLayout(parent).addWidget(area)
    parent.resize(300, 200)
    return area, combo, edit, num, slider


def values(ws):
    return [w.currentIndex() if isinstance(w, QComboBox) else w.value() for w in ws]


bare = QDialog()
_a, *ws = page(bare)
bare.show()
bare.activateWindow()
spin()
for w in ws:
    wheel(w)
check(all(v != 5 for v in values(ws)), f"without the guard the wheel changes them {values(ws)}")
bare.close()

stop = wheel_guard.install()
dlg = QDialog()
area, *ws = page(dlg)
dlg.show()
dlg.activateWindow()
area.setFocus()
spin()
for w in ws:
    was = area.verticalScrollBar().value()
    wheel(w)
    check(area.verticalScrollBar().value() > was, f"{type(w).__name__}: the page scrolls")
check(values(ws) == [5, 5, 5, 5], f"nothing changed {values(ws)}")
for w in ws:
    w.setFocus()
    spin(10)
    wheel(w)
check(all(v != 5 for v in values(ws)), f"after a click (focus) the wheel works {values(ws)}")

# a page made later
late = QComboBox()
late.addItems(["a", "b", "c"])
area.widget().layout().insertWidget(0, late)
area.setFocus()
spin()
wheel(late)
check(late.currentIndex() == 0, "a control added later is covered at the next change of focus")

# bars are left alone
win = QMainWindow()
bar = win.addToolBar("t")
on_bar = QComboBox()
on_bar.addItems(["a", "b", "c"])
bar.addWidget(on_bar)
win.show()
win.activateWindow()
on_bar.clearFocus()
win.setFocus()
spin()
check(not on_bar.property(wheel_guard.DONE), "a drop-down of a tool bar is as it was")

# the engine's own window: the symbol selector, with a page that is made when a symbol layer is picked
layer = QgsVectorLayer("Point?field=a:int", "x", "memory")
QgsProject.instance().addMapLayer(layer)
symbol = layer.renderer().symbol()
from qgis.core import QgsStyle  # noqa: E402

sel = QgsSymbolSelectorDialog(symbol, QgsStyle.defaultStyle(), layer)
sel.show()
sel.activateWindow()
spin(300)
from qgis.PyQt.QtWidgets import QTreeView  # noqa: E402

tree = sel.findChild(QTreeView)
if tree is not None:
    root = tree.model().index(0, 0)
    tree.setFocus()
    tree.setCurrentIndex(tree.model().index(0, 0, root))
    spin(300)
boxes = [w for w in sel.findChildren(QAbstractSpinBox) + sel.findChildren(QComboBox) if w.isVisibleTo(sel)]
check(len(boxes) > 5 and all(w.property(wheel_guard.DONE) for w in boxes),
      f"every control of the engine's symbol window has the rule ({len(boxes)})")
t = time.perf_counter()
g = wheel_guard.WheelGuard()
g.guard(sel)
check(time.perf_counter() - t < 0.05, f"a look at the window is short ({(time.perf_counter() - t) * 1000:.1f} ms)")
sel.close()
stop()
QgsProject.instance().clear()
print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
