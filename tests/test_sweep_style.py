r"""Style and table labels: a slider changes only what it moves, styling never hides features it did not count,
labelling keeps the user's settings, and field aliases are given to Biruni's own layers only.

Run:  engine\bin\python-qgis.bat tests\test_sweep_style.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from qgis.core import (Qgis, QgsFeature, QgsGeometry, QgsPalLayerSettings, QgsPointXY, QgsProject, QgsTextFormat,  # noqa: E402
                       QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtGui import QColor  # noqa: E402

from biruni.style_ui import apply, dock as dockmod  # noqa: E402
from biruni.tables_ui import aliases  # noqa: E402
from biruni.ui_kit import stats, testing  # noqa: E402

check, done = testing.checker()


def add(layer):
    QgsProject.instance().addMapLayer(layer)
    return layer


def strokes(layer):
    return [layer.renderer().symbol().symbolLayer(0).strokeColor().name(),
            round(layer.renderer().symbol().symbolLayer(0).strokeWidth(), 2)]


plugin = T.make_plugin()
dock = dockmod.StyleDock(plugin)
plugin.mw.addDockWidget(__import__("qgis.PyQt.QtCore", fromlist=["Qt"]).Qt.DockWidgetArea.RightDockWidgetArea, dock)
plugin.mw.show()
dock.show()

# ---- L30-02: a red boundary styled elsewhere keeps its colour when a slider moves ---------------------------
parcels = add(testing.make_layer("polygon", 40))
sym = parcels.renderer().symbol().clone()
sl = sym.symbolLayer(0)
sl.setFillColor(QColor(0, 0, 0, 0))
sl.setStrokeColor(QColor("#ff0000"))
sl.setStrokeWidth(0.5)
parcels.renderer().setSymbol(sym)
del sym, sl       # the engine owns it now: a name kept here would give its old type to a later symbol at that address
dock.set_layer(parcels.id())
T.settle(dock)
dock.s_edge.slider.setValue(20)
T.settle(dock)
check(strokes(parcels) == ["#ff0000", 1.0], f"outline width slider keeps the outline colour: {strokes(parcels)}")
dock._on_fill("#00ff00")
T.settle(dock)
check(strokes(parcels) == ["#ff0000", 1.0], f"a new fill colour keeps a chosen outline and its width: {strokes(parcels)}")
check(dock.edge_swatch.color() == "#ff0000" if hasattr(dock.edge_swatch, "color") else True, "the swatch shows it")
# an outline that follows the fill keeps following it
plain = add(testing.make_layer("polygon", 20))
apply.single(plain, apply.Look(color="#2a9d8f"))
dock.set_layer(plain.id())
T.settle(dock)
dock._on_fill("#ff8800")
T.settle(dock)
check(strokes(plain)[0] == apply.sets.darken("#ff8800", 0.4), "an automatic outline follows the new fill")
dock._on_edge_color("#0000ff")
T.settle(dock)
check(strokes(plain)[0] == "#0000ff", "the outline colour the user picks is written")
dock._on_edge_auto()
T.settle(dock)
check(strokes(plain)[0] == apply.sets.darken("#ff8800", 0.4), "automatic gives the darker shade again")

# ---- L30-03: "size by number" opened again shows the base size, not the smallest class --------------------------
SUMMARY = {"min": 0.0, "max": 100.0, "bins": [1] * 24, "partial": False, "count": 24, "nulls": 0}
for kind in ("point", "line"):
    layer = add(testing.make_layer(kind, 30))
    apply.graduated(layer, "area", SUMMARY, apply.Look(size=4.0, width=1.0), by="size")

    def sizes(lay):
        out = []
        ranges = lay.renderer().ranges()     # copies: kept while their symbols are read
        for r in ranges:
            s = r.symbol().clone()
            out.append(round(s.size() if kind == "point" else s.width(), 3))
        return out

    before = sizes(layer)
    got = apply.read_look(layer, apply.Look())
    check((got.size if kind == "point" else got.width) == (4.0 if kind == "point" else 1.0),
          f"{kind}: the base size is read back ({got.size}, {got.width})")
    apply.restyle(layer, got)
    check(sizes(layer) == before, f"{kind}: writing what was read changes nothing: {before} -> {sizes(layer)}")

# ---- many colour changes of one layer leave nothing behind: a later symbol is never read as another kind --------
import gc  # noqa: E402

from qgis.core import QgsGraduatedSymbolRenderer, QgsMarkerSymbol, QgsRendererRange, QgsSymbol  # noqa: E402

busy = add(testing.make_layer("polygon", 5))
apply.single(busy, apply.Look())         # a renderer made in Python: its names live as long as the layer has it
wrong = 0
for turn in range(40):
    for i in range(30):
        apply.set_color(busy, apply.Look(), "#%06x" % (turn * 1000 + i))
    fresh = QgsGraduatedSymbolRenderer("a", [
        QgsRendererRange(k, k + 1, QgsMarkerSymbol.createSimple({}), str(k)) for k in range(30)])
    copies = fresh.ranges()              # symbols that the engine makes: Python sees them here for the first time
    wrong += sum(not isinstance(r.symbol(), QgsMarkerSymbol) for r in copies)
check(wrong == 0, f"a point symbol is read as a point symbol after 1200 changes of a polygon layer ({wrong} wrong)")
left = [o for o in gc.get_objects() if isinstance(o, QgsSymbol)]
check(len(left) < 200, f"no old symbols are kept ({len(left)})")
del left, fresh, copies

# ---- L30-04: edited values are counted again --------------------------------------------------------------------
jobs = add(QgsVectorLayer("Point?crs=EPSG:4326&field=status:string&field=v:double", "jobs", "memory"))
feats = []
for i in range(30):
    f = QgsFeature(jobs.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31 + i * 0.001, 30)))
    f.setAttributes(["done" if i % 2 else "open", float(i)])
    feats.append(f)
jobs.dataProvider().addFeatures(feats)
dock.set_layer(jobs.id())
T.settle(dock)
dock.choose("type", "status")
T.settle(dock)
dock.choose("color", "v")
T.settle(dock)
dock.choose("single")
T.settle(dock)
jobs.startEditing()
for f in list(jobs.getFeatures())[:5]:
    jobs.changeAttributeValue(f.id(), 0, "later")
    jobs.changeAttributeValue(f.id(), 1, 500.0 + f.id())
jobs.commitChanges()
dock.choose("type", "status")
T.settle(dock)
values = sorted(c.value() for c in jobs.renderer().categories())
check("later" in values, f"a value written after the first choice has its class: {values}")
dock.choose("color", "v")
T.settle(dock)
top = max(r.upperValue() for r in jobs.renderer().ranges())
check(top >= 505, f"the number classes reach the new maximum: {top}")

# ---- L30-05: a partial scan hides nothing and NULL is said ------------------------------------------------------
nums = add(testing.make_layer("polygon", 50))
partial = {"min": 10.0, "max": 20.0, "bins": [1] * 24, "partial": True, "count": 10, "nulls": 0}
apply.graduated(nums, "area", partial, apply.Look(), by="color")
ranges = nums.renderer().ranges()
check(ranges[0].lowerValue() <= -1e300 and ranges[-1].upperValue() >= 1e300,
      f"a partial scan opens the end classes: {ranges[0].lowerValue()} .. {ranges[-1].upperValue()}")
check("inf" not in ranges[0].label().lower() and "e+" not in ranges[-1].label(), "and keeps readable labels")

from biruni.style_ui import undo  # noqa: E402

store = undo.UndoStore()
store.push(nums)
nums.setRenderer(nums.renderer().clone())
undo.load(nums, store.pop(nums.id()))
ranges = nums.renderer().ranges()
check(ranges[0].lowerValue() <= -1e299 and ranges[-1].upperValue() >= 1e299,
      f"the open ends survive a saved style: {ranges[0].lowerValue()} .. {ranges[-1].upperValue()}")

seen = {}
real_summary = stats.number_summary


def spy(args, feedback):
    seen.update(args)
    return real_summary(args, feedback)


stats.number_summary = spy
holes = add(testing.make_layer("polygon", 40))
holes.startEditing()
for f in list(holes.getFeatures())[:3]:
    holes.changeAttributeValue(f.id(), holes.fields().indexOf("area"), None)
holes.commitChanges()
dock.set_layer(holes.id())
T.settle(dock)
dock.choose("color", "area")
T.settle(dock)
stats.number_summary = real_summary
check(seen.get("max_seconds", 0) >= 30, f"number classes read the whole layer in the background: {seen.get('max_seconds')}")
check(dock.note.isVisible() and "3" in dock.note.text(), f"features without a value are reported: {dock.note.text()!r}")

# a choice made while numbers are still being read is not overwritten by them
dock.choose("color", "id")
dock.choose("single")
T.settle(dock)
testing.pump(200)
check(holes.renderer().type() == "singleSymbol", f"the last choice wins: {holes.renderer().type()}")

# ---- L30-13: the labels box keeps the settings it did not change ------------------------------------------------
lab = add(testing.make_layer("polygon", 10))
settings = QgsPalLayerSettings()
settings.fieldName = "name"
fmt = QgsTextFormat()
fmt.setSize(17)
fmt.setColor(QColor("#aa0000"))
settings.setFormat(fmt)
settings.dist = 3.5
lab.setLabeling(QgsVectorLayerSimpleLabeling(settings))
lab.setLabelsEnabled(True)
apply.labels(lab, "use")
s = lab.labeling().settings()
check(s.fieldName == "use" and s.format().size() == 17 and s.format().color().name() == "#aa0000" and s.dist == 3.5,
      f"changing the label field keeps size, colour and offset ({s.format().size()}, {s.dist})")
apply.labels(lab, "")
check(not lab.labelsEnabled(), "labels off")
apply.labels(lab, "name")
check(lab.labelsEnabled() and lab.labeling().settings().format().size() == 17, "and on again with the same look")
s = lab.labeling().settings()
s.fieldName, s.isExpression = "upper(\"name\")", True
lab.setLabeling(QgsVectorLayerSimpleLabeling(s))
dock.set_layer(lab.id())
T.settle(dock)
check(dock.label_slot.value_key() == "upper(\"name\")",
      "expression labels are not shown as off")

# ---- L30-12: aliases only on layers Biruni made -----------------------------------------------------------------
mine = add(QgsVectorLayer("Point?field=kind:string&field=note:string&field=unit_id:string&field=seen:string", "sites",
                          "memory"))
mine.setCustomProperty("biruni/style/set", "safe")
aliases.apply(mine)
check([mine.attributeAlias(i) for i in range(4)] == ["", "", "", ""],
      f"a styled layer of the user keeps its field names: {[mine.attributeAlias(i) for i in range(4)]}")
team = add(QgsVectorLayer("Point?field=seen:string&field=name:string", "Team", "memory"))
team.setCustomProperty("biruni/field-team", "x")
aliases.apply(team)
check(team.attributeAlias(0) == "Last seen", "the team layer keeps its labels")
pics = add(QgsVectorLayer("Point?field=photo_id:string&field=note:string", "site pictures", "memory"))
aliases.apply(pics)
check(pics.attributeAlias(0) == "Photo number", "a photo layer under another name keeps its labels")

dock.shutdown()
raise SystemExit(done())
