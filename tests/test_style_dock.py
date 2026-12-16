r"""Style: the panel as a whole. Class order by drag, the 80 ms throttle, too many types, the swap with the stock dock,
"Advanced options", the states, theme switch, memory rules, Arabic and narrow widths.

Run:  engine\bin\python-qgis.bat tests\test_style_dock.py
"""
import gc
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from qgis.core import (QgsAnnotationLayer, QgsFeature, QgsGeometry, QgsMapLayer, QgsPointXY, QgsProject,  # noqa: E402
                       QgsVectorLayer)
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QMimeData, QModelIndex, Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QWidget  # noqa: E402

import biruni.style_ui as style_ui  # noqa: E402
from biruni.style_ui import apply, categories, undo  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
plugin = T.make_plugin("light")
mw = plugin.iface.mainWindow()
L = T.add_layers("point", "line", "polygon", n=400)
poly, pts, line = L["polygon"], L["point"], L["line"]

# the engine's own dock, as a stand-in with its object name
stock = QDockWidget("Layer Styling", mw)
stock.setObjectName("LayerStyling")
stock.setWidget(QWidget())
mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, stock)
stock.hide()
mw.resize(900, 920)
mw.show()
testing.pump(30)

# ---- install: the stock dock gives way ------------------------------------------------------------------------------------
undo_fn = style_ui.install(plugin)
check(callable(undo_fn), "install returns the undo function")
plugin.iface.active = poly
stock.show()
T.wait_until(lambda: mw.findChild(QDockWidget, "BiruniStyle") is not None, 1500)
dock = mw.findChild(QDockWidget, "BiruniStyle")
testing.pump(80)
check(dock is not None and dock.isVisible() and stock.isHidden(), "showing the stock dock shows ours and closes the stock one")
check(dock.layer_id() == poly.id(), "it opened on the active layer")
T.wait_until(lambda: bool(dock._profile), 3000)
check(dock.header.title.full_text() == "Parcels", "the header names the layer")
check("Polygons" in dock.header.subtitle.full_text() and "400" in dock.header.subtitle.full_text(), "and says what it is and how many")

stock.show()          # the same key again closes ours
testing.pump(150)
check(dock.isHidden() and stock.isHidden(), "the key that opened it closes it again")
stock.show()
testing.pump(150)
check(dock.isVisible(), "and opens it again")

# Advanced options lets the stock dock through, once
dock.advanced_btn.click()
testing.pump(150)
check(stock.isVisible(), "Advanced options shows the stock dock")
stock.hide()
testing.pump(150)
check(stock.isHidden(), "closing the stock dock leaves it closed (the swap did not reopen ours at once)")
stock.show()
testing.pump(200)
check(stock.isHidden() and dock.isHidden(), "the swap is back: the stock dock opens ours again, the same key closes it")
style_ui.open(plugin)
testing.pump(150)
check(dock.isVisible() and stock.isHidden(), "and the panel can be opened again")

# ---- states ------------------------------------------------------------------------------------------------------------
dock.set_layer("")
T.settle(dock)
check(dock.stack.isVisible() and not dock.content.isVisible(), "no layer: the empty page")
check(not dock.advanced_btn.isEnabled() and not dock.undo_btn.isEnabled(), "no layer: the footer is dim")
check(dock.header.title.full_text() == "Style", "no layer: the header says Style")
dock.set_layer(poly.id())
T.settle(dock)
check(dock.content.isVisible() and not dock.stack.isVisible(), "a layer: the controls")
ann = QgsAnnotationLayer("Notes", QgsAnnotationLayer.LayerOptions(QgsProject.instance().transformContext()))
QgsProject.instance().addMapLayer(ann)
dock.set_layer(ann.id())
T.settle(dock)
check(dock.stack.isVisible() and dock.stack._empty_btn.isVisible() and dock.stack._empty_btn.text() == "Advanced options",
      "an annotation layer: the page that sends to the advanced options")
dock.stack.act.emit()
testing.pump(100)
check(stock.isVisible(), "its button shows the stock dock")
stock.hide()
testing.pump(150)
dock.set_layer(poly.id())
T.settle(dock)

# removing the layer that is shown
temp = testing.make_layer("polygon", 30)
temp.setName("Temp")
QgsProject.instance().addMapLayer(temp)
dock.set_layer(temp.id())
T.settle(dock)
check(dock.header.title.full_text() == "Temp", "a second layer")
QgsProject.instance().removeMapLayer(temp.id())
T.settle(dock)
check(dock.layer_id() == "" and dock.stack.isVisible(), "the layer was removed: back to the empty page")
dock.set_layer(poly.id())
T.settle(dock)

# ---- cards on a polygon layer -----------------------------------------------------------------------------------------------
dock.cards.card("heat").click()
testing.pump(50)
check(poly.renderer().type() != "heatmapRenderer", "a dimmed card does not change the layer")
check("point" in dock.cards.line.text().lower(), f"and the line under the cards says why: {dock.cards.line.text()!r}")

# ---- class order by drag ---------------------------------------------------------------------------------------------------
dock.choose("type", "use")
T.settle(dock)
check(poly.renderer().type() == "categorizedSymbol", "by type")
view, model = dock.cat_view, dock.cat_view.model_()
labels = [r["label"] for r in model.rows()]
check(len(labels) >= 6 and view.isVisible(), f"the list shows the classes: {labels}")
check(all(r["count"] for r in model.rows() if not r["rest"]), "every class shows its count")
check(sum(r["count"] for r in model.rows()) == 400, "the counts add up to the features")
mime = model.mimeData([model.index(0)])
check(model.dropMimeData(mime, Qt.DropAction.MoveAction, 3, 0, QModelIndex()) is False, "a drop is taken by the panel, the view removes nothing")
T.settle(dock)
order = [c.label() for c in poly.renderer().categories()]
check(order[:4] == labels[1:3] + [labels[0], labels[3]] or order[:3] == [labels[1], labels[2], labels[0]],
      f"dropping the first class before the fourth moves it to third place -> {order[:4]}")
check([r["label"] for r in model.rows()] == order, "the list shows the new order")
mime = model.mimeData([model.index(1)])
model.dropMimeData(mime, Qt.DropAction.MoveAction, 99, 0, QModelIndex())
T.settle(dock)
after = [c.label() for c in poly.renderer().categories()]
check(after[-1] == order[1] and len(model.rows()) == len(order) and sorted(after) == sorted(order),
      f"dropping past the end puts the class last (no rest class here): {after}")
index = model.index(0)
view.setCurrentIndex(index)
dock.cat_view.keyPressEvent(__import__("qgis.PyQt.QtGui", fromlist=["x"]).QKeyEvent(
    __import__("qgis.PyQt.QtCore", fromlist=["x"]).QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
T.settle(dock)
check(poly.renderer().categories()[0].renderState() is False, "Space ticks a class off")
check(dock._undo.depth(poly.id()) >= 3, "every edit was an undo step")
model.setData(model.index(0), "Renamed", Qt.ItemDataRole.EditRole)
T.settle(dock)
check(poly.renderer().categories()[0].label() == "Renamed", "a label edited in place reaches the renderer")

# ---- the 80 ms throttle -----------------------------------------------------------------------------------------------------
T.settle(dock)
start = dock.applied
t0 = time.monotonic()
for i in range(60):
    dock.s_edge.slider.setValue(1 + i % 38)
    testing.pump(0)
    if time.monotonic() - t0 > 0.5:
        break
elapsed = time.monotonic() - t0
T.settle(dock)
made = dock.applied - start
check(made <= elapsed / 0.08 + 2, f"60 slider moves over {elapsed * 1000:.0f} ms wrote the layer {made} times (at most once per 80 ms)")
check(made >= 1, "and the last value was written")
cats = poly.renderer().categories()      # copies: keep the list while a symbol of it is used
check(abs(cats[1].symbol().symbolLayer(0).strokeWidth() - dock._look.outline_w) < 1e-6,
      "the newest value is the one in the layer")

# ---- too many types -----------------------------------------------------------------------------------------------------------
big = QgsVectorLayer("Polygon?crs=EPSG:4326&field=code:string&field=pop:double", "Many", "memory")
feats = []
for i in range(1000):
    f = QgsFeature(big.fields())
    f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(i * 0.01, 0), QgsPointXY(i * 0.01 + 0.005, 0), QgsPointXY(i * 0.01 + 0.005, 0.005),
                                                QgsPointXY(i * 0.01, 0)]]))
    f.setAttributes([f"c{i % 250}", float(i)])
    feats.append(f)
big.dataProvider().addFeatures(feats)
QgsProject.instance().addMapLayer(big)
dock.set_layer(big.id())
T.settle(dock)
dock.choose("type", "code")
T.settle(dock, 3000)
check(len(big.renderer().categories()) == apply.MAX_SHOWN + 1, f"250 types: {apply.MAX_SHOWN} classes and the rest as one")
check(dock.many.isVisible() and "250" in dock.many.text() and "50" in dock.many.text(), f"the banner says so: {dock.many.text()!r}")
check(dock.many_chip.isVisible() and dock.many_chip.text() == "By number: colour", "a chip offers the number instead")
dock.many_chip.click()
T.settle(dock, 3000)
check(big.renderer().type() == "graduatedSymbol", "the chip switches to colour by number")
check(not dock.many.isVisible(), "and the banner goes")
dock.set_layer(poly.id())
T.settle(dock)

# ---- the cards for points and lines -------------------------------------------------------------------------------------------
for layer, want in ((pts, "heatmapRenderer"), (pts, "pointCluster"), (pts, "graduatedSymbol")):
    dock.set_layer(layer.id())
    T.settle(dock)
    card = {"heatmapRenderer": "heat", "pointCluster": "cluster", "graduatedSymbol": "size"}[want]
    ok = dock.choose(card, "area" if card == "size" else "")
    T.settle(dock, 2500)
    check(ok and layer.renderer().type() == want, f"points: {card} -> {want}")
    check(dock.cards.current() == card, f"the card {card} shows as chosen")
dock.set_layer(line.id())
T.settle(dock)
check(dock.choose("size", "area") and (T.settle(dock, 2500) or True) and line.renderer().type() == "graduatedSymbol", "lines: size by width")
check(dock.s_width.isVisible() and not dock.s_size.isVisible(), "lines: a width slider, no size slider")
dock.set_layer(pts.id())
T.settle(dock)
check(dock.s_size.isVisible() and not dock.s_width.isVisible(), "points: a size slider")
dock.set_layer(poly.id())
T.settle(dock)
check(dock.s_edge.isVisible() and not dock.s_size.isVisible(), "polygons: an outline slider")

# ---- labels, copy ---------------------------------------------------------------------------------------------------------------
dock.label_slot.pick("name")
T.settle(dock)
check(apply.label_field(poly) == "name", "the labels chooser sets the field")
dock.label_slot.pick("")
T.settle(dock)
check(apply.label_field(poly) == "", "and switches them off")
check(dock.copy_slot.isEnabled(), "copy is open when there is another polygon layer")
other = testing.make_layer("polygon", 20)
other.setName("Second")
QgsProject.instance().addMapLayer(other)
T.settle(dock, 600)
check(("Second" in [t for _k, t in dock.copy_slot._items]), "the copy list shows the other layers")
dock.copy_slot.pick(other.id())
T.settle(dock)
check(other.renderer().type() == poly.renderer().type() and dock.note.isVisible() and dock.note.kind == "success", "copy works and says so")
check(dock.copy_slot.text().startswith("Copy to another layer"), "the copy chooser keeps its own words")

# ---- theme switch ---------------------------------------------------------------------------------------------------------------
before = len(dock.findChildren(QWidget))
plugin.set_theme("dark")
testing.pump(60)
plugin.set_theme("light")
testing.pump(60)
check(len(dock.findChildren(QWidget)) == before, "a theme switch makes no new widget")

# ---- memory rules -----------------------------------------------------------------------------------------------------------------
testing.assert_no_closures(os.path.join(os.path.dirname(style_ui.__file__)))
check(True, "no lambda, partial or nested function reaches a signal or a timer in style_ui")
held = [n for n, v in vars(dock).items() if isinstance(v, QgsMapLayer)]
check(not held, f"the dock holds no layer object ({held})")
bad = [n for n, v in vars(dock).items() if isinstance(v, (list, tuple, dict)) and any(isinstance(x, QgsMapLayer) for x in
                                                                                       (v.values() if isinstance(v, dict) else v))]
check(not bad, "and no list of layers")
testing.gc_storm(3)

# ---- a layer removed while a job runs ends clean -----------------------------------------------------------------------------------
doomed = testing.make_layer("polygon", 30000)
doomed.setName("Doomed")
QgsProject.instance().addMapLayer(doomed)
dock.set_layer(doomed.id())
testing.pump(120)
QgsProject.instance().removeMapLayer(doomed.id())
T.settle(dock)
check(dock.layer_id() == "" and not dock._values_jobs.busy() and not dock._profile_jobs.busy(), "removing the layer mid-job ends cleanly")
dock.set_layer(poly.id())
T.settle(dock)

# ---- 300 px: nothing is wider than the panel -------------------------------------------------------------------------------------------
dock.resize(300, 800)
testing.pump(80)
for layer in (poly, pts, line):
    dock.set_layer(layer.id())
    T.settle(dock)
    over = []
    root = dock.scroll.viewport()
    for w in dock.body_widget.findChildren(QWidget):
        if not w.isVisibleTo(dock.body_widget) or w.width() <= 0:
            continue
        pos = w.mapTo(dock.body_widget, w.rect().topLeft())
        if pos.x() < -1 or pos.x() + w.width() > dock.body_widget.width() + 1:
            over.append((type(w).__name__, pos.x(), w.width()))
    check(not over and dock.body_widget.width() <= dock.scroll.viewport().width() + 1,
          f"300 px: {layer.name()} has nothing wider than the panel {over[:3]}")

# ---- Arabic: right to left, labels, a long name -------------------------------------------------------------------------------------------
undo_fn()
testing.pump(150)
check(mw.findChild(QDockWidget, "BiruniStyle") is None, "unload removes our dock from the window")
check(stock.isHidden() and mw.findChild(QDockWidget, "LayerStyling") is stock, "the stock dock is still there, as it was")
stock.show()
testing.pump(150)
check(stock.isVisible(), "after unload the stock dock opens as the engine made it")
stock.hide()

T.boot("ar")
plugin2 = T.make_plugin("dark")
long_name = "طبقة قطع الأراضي السكنية والتجارية في المنطقة الشمالية من المدينة الجديدة - المرحلة الثانية"
poly.setName(long_name)
dock2 = T.open_dock(plugin2, poly, 300, 820)
T.settle(dock2)
try:
    testing.assert_rtl(dock2.content)
    check(True, "Arabic: every row runs from the right")
except AssertionError as e:
    check(False, f"Arabic rows: {e}")
check(dock2.isRightToLeft(), "Arabic: the panel is right to left")
check(dock2.header.title.full_text() == long_name, "the long Arabic name is kept whole (shortened on screen, full in the tip)")
dock2.choose("type", "use")
T.settle(dock2)
testing.pump(60)
rows = dock2.cat_view.model_().rows()
check(len(rows) >= 6, "Arabic: classes listed")
style_ui.close(plugin2)
testing.pump(100)
check(style_ui._host(plugin2, create=False) is None, "close() ends the host")
testing.gc_storm(3)
raise SystemExit(done())
