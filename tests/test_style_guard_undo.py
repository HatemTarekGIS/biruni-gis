r"""Style: detailed styles are never replaced silently, "Replace" keeps a named copy, undo is byte-equal, copy changes only
symbology and labels of the target.

Run:  engine\bin\python-qgis.bat tests\test_style_guard_undo.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from qgis.core import (QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsInvertedPolygonRenderer, QgsMarkerSymbol,  # noqa: E402
                       QgsMergedFeatureRenderer, QgsPalLayerSettings, QgsPalettedRasterRenderer, QgsPointDisplacementRenderer,
                       QgsProject, QgsProperty, QgsRasterLayer, QgsRendererCategory, QgsRuleBasedLabeling,
                       QgsRuleBasedRenderer, QgsSingleSymbolRenderer, QgsSymbol, QgsSymbolLayer,
                       QgsVectorLayerSimpleLabeling)

from biruni.style_ui import apply, copy, guard, undo  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
plugin = T.make_plugin("light")
L = T.add_layers("point", "line", "polygon", n=300)
poly, pts, line = L["polygon"], L["point"], L["line"]
look = apply.Look()

# ---- the guard on renderer type and symbol structure ------------------------------------------------------------------
apply.single(poly, look)
check(guard.inspect_layer(poly).simple, "a plain one-symbol layer is simple")
apply.categorized(poly, "use", [("residential", 5), ("park", 3)], look, "text", nulls=1)
check(guard.inspect_layer(poly).simple, "a categorized layer made by a card is simple")


def verdict_for(make, layer):
    make(layer)
    v = guard.inspect_layer(layer)
    apply.single(layer, look)
    layer.setLabeling(None)
    layer.setLabelsEnabled(False)
    return v


def rule_based(layer):
    layer.setRenderer(QgsRuleBasedRenderer(QgsRuleBasedRenderer.Rule(QgsSymbol.defaultSymbol(layer.geometryType()))))


def displaced(layer):
    inner = QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({}))
    layer.setRenderer(QgsPointDisplacementRenderer())
    layer.renderer().setEmbeddedRenderer(inner)


def inverted(layer):
    layer.setRenderer(QgsInvertedPolygonRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({}))))


def merged(layer):
    layer.setRenderer(QgsMergedFeatureRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({}))))


def two_layers(layer):
    sym, extra = QgsFillSymbol.createSimple({}), QgsFillSymbol.createSimple({})
    sym.appendSymbolLayer(extra.symbolLayer(0).clone())
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def generator(layer):
    sym = QgsFillSymbol.createSimple({"color": "red"})
    from qgis.core import QgsGeometryGeneratorSymbolLayer

    gen = QgsGeometryGeneratorSymbolLayer.create({"geometryModifier": "buffer($geometry, 10)"})
    sym.changeSymbolLayer(0, gen)
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def data_defined(layer):
    sym = QgsFillSymbol.createSimple({})
    sym.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.PropertyFillColor, QgsProperty.fromExpression("'red'"))
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def merged_values(layer):
    cats = [QgsRendererCategory(["a", "b"], QgsFillSymbol.createSimple({}), "a and b", True)]
    layer.setRenderer(QgsCategorizedSymbolRenderer("use", cats))


def rule_labels(layer):
    root = QgsRuleBasedLabeling.Rule(None)
    root.appendChild(QgsRuleBasedLabeling.Rule(QgsPalLayerSettings()))
    layer.setLabeling(QgsRuleBasedLabeling(root))
    layer.setLabelsEnabled(True)


def order_by(layer):
    sym = QgsFillSymbol.createSimple({})
    r = QgsSingleSymbolRenderer(sym)
    from qgis.core import QgsFeatureRequest

    r.setOrderBy(QgsFeatureRequest.OrderBy([QgsFeatureRequest.OrderByClause("area")]))
    r.setOrderByEnabled(True)
    layer.setRenderer(r)


def svg_marker(layer):
    from qgis.core import QgsSvgMarkerSymbolLayer

    sym = QgsMarkerSymbol()
    sym.changeSymbolLayer(0, QgsSvgMarkerSymbolLayer(""))
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


for name, make, layer in (("rule based", rule_based, poly), ("displacement", displaced, pts), ("inverted", inverted, poly),
                          ("merged", merged, poly), ("two symbol layers", two_layers, poly),
                          ("geometry generator", generator, poly), ("data defined", data_defined, poly),
                          ("merged category values", merged_values, poly), ("rule based labels", rule_labels, poly),
                          ("order by", order_by, poly), ("svg marker", svg_marker, pts)):
    v = verdict_for(make, layer)
    check(not v.simple and v.why, f"guard: {name} is detailed ({v.why})")
for layer in (poly, pts, line):
    apply.single(layer, look)
    check(guard.inspect_layer(layer).simple, f"{layer.name()}: back to simple")
apply.labels(poly, "name")
check(guard.inspect_layer(poly).simple, "simple labels are fine")
apply.labels(poly, "")

tmp = tempfile.mkdtemp(prefix="style_guard_")
dem_path, photo_path = T.make_rasters(tmp)
dem = QgsRasterLayer(dem_path, "dem")
check(guard.inspect_layer(dem).simple, "a grey raster is simple")
dem.setRenderer(QgsPalettedRasterRenderer(dem.dataProvider(), 1, []))
check(not guard.inspect_layer(dem).simple, "a paletted raster is detailed")

# ---- the panel does not replace a detailed style without "Replace" -------------------------------------------------------
rule_based(poly)
dock = T.open_dock(plugin, poly)
xml_before = undo.export(poly)
check(dock._locked and dock.lock_banner.isVisible() and dock.lock_row.isVisible(), "the banner and its two buttons show")
check(not dock.parts.isEnabled(), "the cards are locked behind the banner")
check(dock.choose("single") is False and poly.renderer().type() == "RuleRenderer", "choosing a card does nothing while locked")
check(undo.export(poly) == xml_before, "the style is byte-equal after the refused choice")
styles_before = len(poly.styleManager().styles())
dock.replace_btn.click()
T.settle(dock)
check(len(poly.styleManager().styles()) == styles_before + 1, "Replace adds one named style")
added = [s for s in poly.styleManager().styles() if s.startswith("Before Biruni style")]
check(len(added) == 1, f"its name starts as the string says: {added}")
check(poly.renderer().type() == "RuleRenderer" and not dock._locked, "Replace unlocks but changes nothing yet")
check(dock.choose("single"), "now a card may be chosen")
T.settle(dock)
check(poly.renderer().type() == "singleSymbol", "the card replaced the detailed style")
check(dock.undo_btn.isEnabled(), "undo is open")
dock.undo_btn.click()
T.settle(dock)
check(poly.renderer().type() == "RuleRenderer", "undo brings the detailed style back")
check(undo.export(poly) == xml_before, "and it is byte-equal to what it was")

# ---- undo is byte-equal ------------------------------------------------------------------------------------------------
apply.single(poly, look)
poly.setOpacity(1.0)
dock.set_layer(poly.id(), force=True)
T.settle(dock)
dock._replace_ok.add(poly.id())
base = undo.export(poly)
dock.choose("type", "use")
T.settle(dock)
check(poly.renderer().type() == "categorizedSymbol", "by type applied")
xml_cat = undo.export(poly)
dock._on_set("vivid")
T.settle(dock)
dock.s_transp.slider.setSliderDown(True)       # a drag: press, move twice, release
dock.s_transp.began.emit()
dock.s_transp.slider.setValue(40)
dock.s_transp.slider.setValue(55)
dock.s_transp.slider.setSliderDown(False)
dock.s_transp.ended.emit()
T.settle(dock)
check(abs(poly.opacity() - 0.45) < 0.01, "transparency 55% gives opacity 0.45")
check(dock._undo.depth(poly.id()) == 3, f"three groups were pushed (card, set, one slider drag) -> {dock._undo.depth(poly.id())}")
check(dock.undo_last() and abs(poly.opacity() - 1.0) < 1e-9, "undo 1: the slider drag is one step")
T.settle(dock)
check(dock.undo_last(), "undo 2: the set")
check(undo.export(poly) == xml_cat, "after two undos the symbology XML is byte-equal to after the card")
check(dock.undo_last() and undo.export(poly) == base, "after three undos it is byte-equal to the start")
check(not dock.undo_last() and not dock.undo_btn.isEnabled(), "nothing left to undo, the button is dim")

# ---- the store's limits ----------------------------------------------------------------------------------------------------
store = undo.UndoStore()
for i in range(45):
    poly.setOpacity(0.01 * (i + 1))
    store.push(poly)
check(store.depth(poly.id()) == 30, "30 steps at most per layer")
small = undo.UndoStore(step_bytes=100)
check(small.push(poly) == "big" and small.depth(poly.id()) == 0 and small.skipped == 1, "a snapshot over the step limit is skipped and counted")
one = len(undo.export(poly).encode("utf-8"))
tight = undo.UndoStore(total_bytes=one * 5 // 2)
for lyr in (poly, pts, line):
    for i in range(3):
        lyr.setOpacity(0.2 + 0.1 * i)
        tight.push(lyr)
check(tight.total_bytes() <= one * 5 // 2 + one, f"the total limit evicts the oldest steps ({tight.total_bytes()} bytes)")
store.forget(poly.id())
check(store.depth(poly.id()) == 0 and store.total_bytes() == 0, "forgetting a layer frees its steps")
poly.setOpacity(1.0)

# ---- copy: only symbology and labels of the target change --------------------------------------------------------------------
other = testing.make_layer("polygon", 50)
other.setName("Other parcels")
QgsProject.instance().addMapLayer(other)
other.setOpacity(0.5)
other.setMapTipTemplate("tip [% name %]")
other.setFieldAlias(1, "Alias kept")
apply.single(other, look)
apply.categorized(poly, "use", [("residential", 5), ("park", 3)], look, "text", nulls=1)
apply.labels(poly, "name")
poly.setOpacity(0.9)
check(("Other parcels" in [n for _i, n in copy.targets(poly.id())]) and all(i != poly.id() for i, _n in copy.targets(poly.id())),
      "targets: the same kind of geometry, never the layer itself")
check(all(n != "Wells" and n != "Roads" for _i, n in copy.targets(poly.id())), "targets: points and lines are not offered for polygons")
ok, msg = copy.copy_style(poly.id(), other.id(), store)
check(ok, f"copy works ({msg})")
check(other.renderer().type() == "categorizedSymbol" and apply.label_field(other) == "name", "the target has the renderer and the labels")
check(abs(other.opacity() - 0.5) < 1e-9, "its opacity (rendering) is its own")
check(other.mapTipTemplate() == "tip [% name %]" and other.attributeAlias(1) == "Alias kept", "map tips and aliases are untouched")
check(store.depth(other.id()) == 1, "the target got its own undo step")
xml_after = undo.export(other)
check(undo.load(other, store.pop(other.id()))[0] and other.renderer().type() == "singleSymbol", "undoing the copy restores the target")
poor = testing.make_layer("polygon", 10)
poor.setName("No use field")
poor.dataProvider().deleteAttributes([poor.fields().indexOf("use")])
poor.updateFields()
QgsProject.instance().addMapLayer(poor)
ok, msg = copy.copy_style(poly.id(), poor.id(), store)
check(not ok and "use" in msg and poor.renderer().type() == "singleSymbol", f"a missing field refuses and changes nothing ({msg})")
check(copy.missing_fields(poly, other) == [], "no missing fields between layers that have them")
raise SystemExit(done())
