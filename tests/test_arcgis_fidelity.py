"""What Biruni writes for ArcGIS Pro (and reads back) means what the source means: <Null> classes, unique values
on two fields, turned layout graphics, logos that are not north arrows, map-unit sizes and white-to-black rasters.

The geometry of turned graphics was checked once in ArcGIS Pro 3 (arcpy exportToPNG): Pro turns the stored shape
by "rotation" around "rotationCenter" (text by the angle of its symbol), so the file must hold it unturned.

Run:  engine\\bin\\python-qgis.bat tests\\test_arcgis_fidelity.py
"""
import math
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsFillSymbol,  # noqa: E402
                       QgsGeometry, QgsLayoutItemLabel, QgsLayoutItemPicture, QgsLayoutItemPolygon,
                       QgsLayoutItemShape, QgsLayoutPoint, QgsLayoutSize, QgsMarkerSymbol, QgsPointXY,
                       QgsPrintLayout, QgsProject, QgsRasterLayer, QgsRenderContext, QgsRendererCategory,
                       QgsSingleBandGrayRenderer, QgsVectorLayer)
from qgis.PyQt.QtCore import QPointF  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QPolygonF  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
from osgeo import gdal  # noqa: E402

from biruni.arcgis.cim import Converter  # noqa: E402
from biruni.arcgis.cim_write import SymbolWriter  # noqa: E402
from biruni.arcgis.layouts import LayoutReader, LayoutWriter  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


tmp = tempfile.mkdtemp(prefix="biruni_arcgis_fidelity_")
project = QgsProject.instance()


# ---- <Null> classes ----------------------------------------------------------
def points(fields, rows):
    lyr = QgsVectorLayer("Point?crs=EPSG:32637&" + "&".join("field=" + f for f in fields), "p", "memory")
    feats = []
    for row in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes(list(row))
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 1)))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def drawn(layer, renderer):
    """For every feature: the label of the class whose symbol draws it, or None."""
    renderer = renderer.clone()
    names = {}
    for i, c in enumerate(renderer.categories()):
        sym = c.symbol().clone()
        sym.setColor(QColor(10 * (i + 1), 0, 0))
        renderer.updateCategorySymbol(i, sym)
        names[sym.color().name()] = c.label()
    ctx = QgsRenderContext()
    renderer.startRender(ctx, layer.fields())
    out = []
    for f in layer.getFeatures():
        ctx.expressionContext().setFeature(f)
        sym = renderer.symbolForFeature(f, ctx) if renderer.willRenderFeature(f, ctx) else None
        out.append(names.get(sym.color().name()) if sym is not None else None)
    renderer.stopRender(ctx)
    return out


def marker():
    return {"type": "CIMSymbolReference", "symbol": {"type": "CIMPointSymbol", "symbolLayers": []}}


def unique(fields, classes, default=False):
    r = {"type": "CIMUniqueValueRenderer", "fields": fields, "fieldDelimiter": ",", "groups": [{"classes": [
        {"label": label, "symbol": marker(), "values": [{"fieldValues": v} for v in values]}
        for label, values in classes]}]}
    if default:
        r.update(useDefaultSymbol=True, defaultSymbol=marker(), defaultLabel="other")
    return r


point = Qgis.GeometryType.Point
for kind, a, x in (("string", "1", "9"), ("integer", 1, 9), ("double", 1.0, 9.5)):
    lyr = points([f"k:{kind}"], [(a,), (None,), (x,)])
    cim = [("one", [["1"]]), ("empty", [["<Null>"]])]
    got = drawn(lyr, Converter().renderer(unique(["k"], cim), point))
    check(got == ["one", "empty", None], f"{kind}: the <Null> class does not take unlisted values: {got}")
    got = drawn(lyr, Converter().renderer(unique(["k"], cim, default=True), point))
    check(got == ["one", "empty", "other"], f"{kind}: <Null> and 'other' stay apart: {got}")
lyr = points(["k:string", "n:integer"], [("a", 1), ("a", None), (None, None), ("b", 2)])
two = unique(["k", "n"], [("a1", [["a", "1"]]), ("a-", [["a", "<Null>"]]), ("--", [["<Null>", "<Null>"]])])
rend = Converter().renderer(two, point)
got = drawn(lyr, rend)
check(got == ["a1", "a-", "--", None], f"two fields with empty values: {got}")

# written back for ArcGIS: the same fields and values, nothing of QGIS's expression
sw = SymbolWriter()
d = sw.renderer(rend)
values = [v["fieldValues"] for c in d["groups"][0]["classes"] for v in c["values"]]
check(d["fields"] == ["k", "n"] and d["fieldDelimiter"] == ","
      and values == [["a", "1"], ["a", "<Null>"], ["<Null>", "<Null>"]] and not sw.warnings,
      f"two fields are written as two fields: {d['fields']} {values} {sw.warnings}")
sw = SymbolWriter()
d = sw.renderer(Converter().renderer(unique(["k"], [("empty", [["<Null>"]])]), point))
check(d["fields"] == ["k"] and d["groups"][0]["classes"][0]["values"][0]["fieldValues"] == ["<Null>"]
      and not sw.warnings, f"a <Null> class on one field is written back: {d['fields']} {sw.warnings}")


# QGIS's own "all other values" goes to ArcGIS as the default symbol, not as a <Null> class
rend = QgsCategorizedSymbolRenderer("k", [QgsRendererCategory("a", QgsMarkerSymbol(), "a"),
                                          QgsRendererCategory(None, QgsMarkerSymbol(), "rest")])
d = SymbolWriter().renderer(rend)
check(d["useDefaultSymbol"] and d["defaultLabel"] == "rest" and len(d["groups"][0]["classes"]) == 1,
      "all other values stays all other values")

# ---- turned graphics ---------------------------------------------------------
def make_layout(name):
    lay = QgsPrintLayout(project)
    lay.initializeDefaults()
    lay.setName(name)
    return lay


def add(lay, item, pos, size, angle, ident):
    lay.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(*pos))
    item.attemptResize(QgsLayoutSize(*size))
    item.setItemRotation(angle)
    item.setId(ident)
    return item


layout = make_layout("turned")
red = QgsFillSymbol.createSimple({"color": "255,0,0"})
box = add(layout, QgsLayoutItemShape(layout), (100, 60), (80, 20), 30, "box")
box.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
box.setSymbol(red.clone())
oval = add(layout, QgsLayoutItemShape(layout), (30, 120), (60, 25), 45, "oval")
oval.setShapeType(QgsLayoutItemShape.Shape.Ellipse)
oval.setSymbol(red.clone())
poly = QgsLayoutItemPolygon(QPolygonF([QPointF(150, 120), QPointF(230, 120), QPointF(230, 150)]), layout)
layout.addLayoutItem(poly)
poly.setItemRotation(20)
poly.setId("poly")
text = add(layout, QgsLayoutItemLabel(layout), (200, 30), (60, 12), 30, "text")
text.setText("Riyadh")


def corners(item):
    r = item.rect()
    return [item.mapToScene(p) for p in (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft())]


lw = LayoutWriter(project, {}, None, {})
cim = lw.convert(layout)
by = {e["name"]: e for e in cim["elements"]}
def pro_draws(element, pts):
    """The stored points turned the way ArcGIS Pro turns them (counter-clockwise about rotationCenter)."""
    a, c = math.radians(element.get("rotation", 0)), element["rotationCenter"]
    return [(c["x"] + (x - c["x"]) * math.cos(a) - (y - c["y"]) * math.sin(a),
             c["y"] + (x - c["x"]) * math.sin(a) + (y - c["y"]) * math.cos(a)) for x, y in pts]


def bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def close(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


scale = cim["page"]["width"] / layout.pageCollection().page(0).pageSize().width()  # CIM page units per mm
page_h = cim["page"]["height"]


def on_page(pts):
    return [(p.x() * scale, page_h - p.y() * scale) for p in pts]


def scene(item, pts):
    return [item.mapToScene(p) for p in pts]


want = {"box": on_page(corners(box)), "oval": on_page(scene(oval, [
            QPointF(30 + 30 * math.cos(math.radians(a)), 12.5 + 12.5 * math.sin(math.radians(a)))
            for a in range(0, 360, 10)])), "poly": on_page(scene(poly, list(poly.nodes())))}
for name, pts in want.items():
    ring = by[name]["graphic"]["polygon"]["rings"][0]
    got = pro_draws(by[name], ring)
    check(close(bbox(got), bbox(pts), 0.2 * scale),
          f"{name}: Pro draws it where Biruni does ({[round(v) for v in bbox(got)]} / {[round(v) for v in bbox(pts)]})")
g = by["text"]["graphic"]
anchor = pro_draws(by["text"], [(g["shape"]["x"], g["shape"]["y"])])[0]
top_left = on_page([text.mapToScene(QPointF(text.marginX(), max(text.marginY(), 0)))])[0]
check(close(anchor, top_left, 0.2 * scale) and g["symbol"]["symbol"].get("angle") == -30,
      "turned text: its anchor and the angle of its symbol")

reader = LayoutReader(QgsProject(), {}, {}, lambda u: lw.binaries.get(u), lambda w: None)
back = reader.build(cim)
for name, item in (("box", box), ("oval", oval), ("poly", poly)):
    new = back.itemById(name)
    a, b = new.sceneBoundingRect(), item.sceneBoundingRect()
    check(close((a.x(), a.y(), a.width(), a.height()), (b.x(), b.y(), b.width(), b.height()), 1.5),
          f"{name} read back in the same place ({a.x():.1f} {a.y():.1f} {a.width():.1f} x {a.height():.1f})")
new = back.itemById("text")
check(new is not None and abs(new.itemRotation() - 30) < 0.01, "text read back turned once")

# ---- a logo is not a north arrow ---------------------------------------------
png = os.path.join(tmp, "North_Riyadh", "company_logo.png")
os.makedirs(os.path.dirname(png))
img = QImage(20, 20, QImage.Format.Format_RGB32)
img.fill(QColor("blue"))
img.save(png)
named = os.path.join(tmp, "north.png")
img.save(named)
layout = make_layout("logos")
for ident, path in (("logo", png), ("photo", named), ("arrow", ":/images/north_arrows/layout_default_north_arrow.svg")):
    pic = add(layout, QgsLayoutItemPicture(layout), (10, 10), (20, 20), 0, ident)
    pic.setPicturePath(path)
lw = LayoutWriter(project, {}, None, {})
kinds = {e["name"]: e["type"] for e in lw.convert(layout)["elements"]}
check(kinds == {"logo": "CIMGraphicElement", "photo": "CIMGraphicElement", "arrow": "CIMMarkerNorthArrow"},
      f"pictures stay pictures: {kinds}")
check(len(lw.binaries) == 1, "the logo is embedded")

# ---- sizes and colours that cannot be kept, or must be -------------------------
sw = SymbolWriter()
sym = QgsMarkerSymbol.createSimple({"size": "5"})
sym.setSizeUnit(Qgis.RenderUnit.MetersInMapUnits)
sw.symbol(sym)
check(any("map units" in w for w in sw.warnings), f"a size in metres is named: {sw.warnings}")

tif = os.path.join(tmp, "g.tif")
ds = gdal.GetDriverByName("GTiff").Create(tif, 10, 10, 1, gdal.GDT_Byte)
ds.GetRasterBand(1).WriteRaster(0, 0, 10, 10, struct.pack("100B", *range(100)))
ds = None
raster = QgsRasterLayer(tif, "g")
gray = QgsSingleBandGrayRenderer(raster.dataProvider(), 1)
gray.setGradient(QgsSingleBandGrayRenderer.Gradient.WhiteToBlack)
raster.setRenderer(gray)
ramp = SymbolWriter().colorizer(raster)["colorRamp"]
check(ramp["fromColor"]["values"][:3] == [255, 255, 255] and ramp["toColor"]["values"][:3] == [0, 0, 0],
      "white to black stays white to black")

print("FAILED: %d" % len(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
