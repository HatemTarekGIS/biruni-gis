r"""Style: every card gives the renderer it promises, on points, lines, polygons and rasters; dimmed cards say why.

Run:  engine\bin\python-qgis.bat tests\test_style_apply.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from qgis.core import Qgis, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from qgis.PyQt.QtTest import QSignalSpy  # noqa: E402

from biruni.style_ui import apply, cards, raster, sets  # noqa: E402
from biruni.ui_kit import stats, testing  # noqa: E402
from biruni.ui_kit.cards import CardGrid  # noqa: E402

check, done = testing.checker()
L = T.add_layers("point", "line", "polygon", n=400)
look = apply.Look()
USES = [("residential", 114), ("commercial", 58), ("industrial", 57), ("park", 57), ("road", 57), ("school", 57)]
SUMMARY = {"min": 0.5, "max": 1995.0, "bins": [16 + (i % 5) for i in range(24)], "partial": False, "count": 400, "nulls": 0}

# ---- the vector cards -----------------------------------------------------------------------------------------
for kind, layer in L.items():
    apply.single(layer, look)
    check(layer.renderer().type() == "singleSymbol", f"{kind}: one symbol")
    n = apply.categorized(layer, "use", USES, look, "text")
    r = layer.renderer()
    check(r.type() == "categorizedSymbol" and n == 6 and len(r.categories()) == 6, f"{kind}: by type gives 6 classes")
    check([c.label() for c in r.categories()] == [u for u, _n in USES], f"{kind}: classes follow the count order")
    check(len({c.symbol().color().name() for c in r.categories()}) == 6, f"{kind}: every class has its own colour")
    apply.categorized(layer, "use", USES, look, "text", nulls=3)
    cats = layer.renderer().categories()
    check(cats[-1].label() == "All other values" and cats[-1].value() == "", f"{kind}: nulls give the grey class of other values")
    apply.graduated(layer, "area", SUMMARY, look, by="color")
    r = layer.renderer()
    check(r.type() == "graduatedSymbol" and r.graduatedMethod() == Qgis.GraduatedMethod.Color, f"{kind}: colour by number")
    rg = r.ranges()
    check(rg[0].lowerValue() <= 0.5 and rg[-1].upperValue() >= 1995.0 and
          all(a.upperValue() == b.lowerValue() for a, b in zip(rg, rg[1:])), f"{kind}: the classes cover the whole range with no gap")
    check(len({x.symbol().color().name() for x in rg}) == len(rg), f"{kind}: the classes have different colours")

for kind in ("point", "line"):
    apply.graduated(L[kind], "area", SUMMARY, look, by="size")
    r = L[kind].renderer()
    sizes = [(x.symbol().size() if kind == "point" else x.symbol().width()) for x in r.ranges()]
    check(r.graduatedMethod() == Qgis.GraduatedMethod.Size and sizes == sorted(sizes) and sizes[0] < sizes[-1],
          f"{kind}: size by number grows with the value {[round(s, 2) for s in sizes]}")

apply.heat(L["point"], look)
check(L["point"].renderer().type() == "heatmapRenderer", "points: heat map")
apply.cluster(L["point"], look)
check(L["point"].renderer().type() == "pointCluster" and L["point"].renderer().embeddedRenderer().type() == "singleSymbol",
      "points: clusters with one symbol inside")

# a whole-number field gives typed values; more types than the limit leave the rest as one class
many = [(str(i), 100 - i // 2) for i in range(1, 121)]
n = apply.categorized(L["polygon"], "id", many, look, "int")
cats = L["polygon"].renderer().categories()
check(n == apply.MAX_SHOWN and len(cats) == apply.MAX_SHOWN + 1 and cats[0].value() == 1 and cats[-1].value() == "",
      f"120 types: {apply.MAX_SHOWN} classes and one for the rest, values are numbers")
try:
    apply.categorized(L["polygon"], "nothing", USES, look)
    check(False, "a missing field raises")
except apply.ApplyError as e:
    check("nothing" in str(e), "a missing field raises ApplyError and names the field")
try:
    apply.graduated(L["polygon"], "area", dict(SUMMARY, min=None), look)
    check(False, "an empty summary raises")
except apply.ApplyError:
    check(True, "a field without numbers raises ApplyError")

# ---- in place: sliders, sets, the class list ---------------------------------------------------------------------
poly = L["polygon"]
apply.categorized(poly, "use", USES, look, "text", nulls=1)
before = [c.label() for c in poly.renderer().categories()]
look2 = look.copy()
look2.outline_w = 0.8
apply.restyle(poly, look2)
check(all(abs(c.symbol().symbolLayer(0).strokeWidth() - 0.8) < 1e-6 for c in poly.renderer().categories()),
      "outline width reaches every class")
check([c.label() for c in poly.renderer().categories()] == before, "labels stay after a restyle")
apply.recolor(poly, look, sets.VIVID)
cats = poly.renderer().categories()
check(cats[0].symbol().color().name().lower() == sets.TYPE_COLOURS["vivid"][0], "a new set recolours the classes")
check(cats[-1].symbol().color().name().lower() == sets.OTHER, "the class of other values keeps its grey")
apply.set_row_label(poly, 1, "Shops")
apply.set_row_shown(poly, 2, False)
apply.set_row_color(poly, 0, "#123456", look)
rows = apply.rows(poly)
check(rows[1][1] == "Shops" and rows[2][3] is False and rows[0][2] == "#123456", "label, tick and colour of a class")
check(rows[-1][4] and not rows[0][4], "the last class is marked as the rest")
apply.move_row(poly, 0, 3)
check([r[0] for r in apply.rows(poly)][:4] == ["commercial", "industrial", "park", "residential"], "moving a class changes the order")
apply.single(L["line"], look)
apply.set_color(L["line"], look, "#ff0000")
check(L["line"].renderer().symbol().color().name() == "#ff0000", "the colour of a one-symbol renderer")
apply.labels(poly, "name")
check(apply.label_field(poly) == "name" and poly.labelsEnabled(), "labels from a field")
apply.labels(poly, "")
check(apply.label_field(poly) == "" and not poly.labelsEnabled(), "labels off")
d = apply.describe(L["point"])
check(d["card"] == "cluster", "describe tells the card of the layer")

# ---- which cards each kind gets and why the others are dimmed -----------------------------------------------------
def reasons(kind):
    return {c[0]: c[4] for c in cards.vector_cards(kind)}


check(not any(reasons("point").values()), "points: all six cards are open")
check(reasons("line")["heat"] and reasons("line")["cluster"] and not reasons("line")["size"], "lines: size is open, heat and clusters dimmed")
check(all(reasons("polygon")[k] for k in ("size", "heat", "cluster")) and not any(reasons("polygon")[k] for k in ("single", "type", "color")),
      "polygons: size, heat and clusters dimmed, the rest open")
check(reasons("polygon")["heat"] == "For point layers", "the reason is said in words")
grid = CardGrid()
grid.set_cards(cards.vector_cards("polygon"))
grid.resize(300, 300)
grid.show()
testing.pump(30)
chosen, refused = QSignalSpy(grid.chosen), QSignalSpy(grid.refused)
grid.card("heat").click()
check(len(refused) == 1 and len(chosen) == 0 and refused[0][1] == "For point layers", "a dimmed card refuses with its reason")
grid.card("type").click()
check(len(chosen) == 1, "an open card is chosen")
check([k for k in grid.keys()] == ["single", "type", "color", "size", "heat", "cluster"], "cards in reading order")

# ---- rasters -------------------------------------------------------------------------------------------------------
from qgis.core import QgsRasterLayer  # noqa: E402

folder = tempfile.mkdtemp(prefix="style_raster_")
dem_path, photo_path = T.make_rasters(folder)
dem, photo = QgsRasterLayer(dem_path, "dem"), QgsRasterLayer(photo_path, "photo")
QgsProject.instance().addMapLayer(dem)
QgsProject.instance().addMapLayer(photo)
check(dem.isValid() and photo.isValid(), "test rasters are valid")
check(apply.kind_of(dem) == "raster", "a raster is a raster")
check(raster.mode_of(dem) == "gray" and raster.mode_of(photo) == "rgb", "the mode of the layer as loaded")
want = {"gray": "singlebandgray", "color": "singlebandpseudocolor", "shade": "hillshade"}
dem.renderer().setOpacity(0.6)
for mode, rtype in want.items():
    raster.apply(dem, mode)
    check(dem.renderer().type() == rtype, f"one band: {mode} gives {rtype}")
check(abs(dem.renderer().opacity() - 0.6) < 1e-9, "opacity stays across modes")
try:
    raster.apply(dem, "rgb")
    check(False, "true colours need three bands")
except ValueError as e:
    check("three" in str(e), "one band refuses true colours with a reason")
raster.apply(photo, "rgb")
check(photo.renderer().type() == "multibandcolor", "three bands: true colours")
raster.apply(photo, "gray")
check(photo.renderer().type() == "singlebandgray", "three bands: grey of the first band")
try:
    raster.apply(photo, "shade")
    check(False, "hillshade needs one band")
except ValueError as e:
    check("one band" in str(e), "three bands refuse hillshade with a reason")
rc = {c[0]: c[4] for c in cards.raster_cards(dem)}
check(rc["rgb"] and not rc["gray"] and not rc["shade"], "one band: only true colours is dimmed")
rc = {c[0]: c[4] for c in cards.raster_cards(photo)}
check(rc["shade"] and not rc["rgb"], "three bands: only hillshade is dimmed")
raster.apply(dem, "color", sets.VIVID)
first = dem.renderer().shader().rasterShaderFunction().colorRampItemList()[0].color.name()
check(raster.recolor(dem, sets.SAFE), "a new set for colours by value")
second = dem.renderer().shader().rasterShaderFunction().colorRampItemList()[0].color.name()
check(first != second, "the colours changed")
raster.set_brightness(dem, 30)
raster.set_contrast(dem, -20)
raster.set_transparency(dem, 40)
check((raster.brightness(dem), raster.contrast(dem), raster.transparency(dem)) == (30, -20, 40), "brightness, contrast, transparency")
lo, hi = raster.value_range(dem)
check(lo < hi and lo >= 0, f"the value range of a band comes from a sample ({lo}, {hi})")

# ---- the worker that feeds the cards: counts and summaries ------------------------------------------------------------
snap = __import__("biruni.ui_kit.sources", fromlist=["x"]).snapshot(L["polygon"])
from qgis.core import QgsFeedback  # noqa: E402

c = stats.distinct_counts({"snap": snap, "field": "use", "limit": 200}, QgsFeedback())
check(len(c["values"]) == 6 and sum(n for _t, n in c["values"]) == 400, "distinct counts of the use field")
s = stats.number_summary({"snap": snap, "field": "area"}, QgsFeedback())
check(s["min"] is not None and len(s["bins"]) == 24, "number summary of the area field")
raise SystemExit(done())
