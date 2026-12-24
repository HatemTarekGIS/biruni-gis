"""Thematic maps: hexagons add up the field, dates and decimal years draw, legends say the real class limits,
no value is no class, losses show, and per km² does not guess the coordinate system.

Run:  engine\\bin\\python-qgis.bat tests\\test_thematic_fixes.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsLayoutExporter, QgsLayoutItemMap, QgsMapRendererParallelJob, QgsMapSettings, QgsPointXY,
                       QgsProject, QgsRectangle, QgsRenderContext, QgsVectorLayer)
from qgis.PyQt.QtCore import QDate, QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402,F401
from processing.core.Processing import Processing  # noqa: E402
from qgis.analysis import QgsNativeAlgorithms  # noqa: E402

Processing.initialize()
if not QgsApplication.processingRegistry().providerById("native"):
    QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())
from biruni.map_studio import thematic as T  # noqa: E402

OUT = os.environ.get("BIRUNI_TEST_PNG", tempfile.mkdtemp())
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


P = QgsProject.instance()
X0, Y0 = 600000.0, 2700000.0


def mem(kind, name, rows, fields, crs="EPSG:32638"):
    lyr = QgsVectorLayer(f"{kind}?{fields}", name, "memory")
    lyr.setCrs(crs if isinstance(crs, QgsCoordinateReferenceSystem) else QgsCoordinateReferenceSystem(crs))
    feats = []
    for wkt, attrs in rows:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(attrs)
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    P.addMapLayer(lyr)
    return lyr


def box(i, size=900.0):
    x = X0 + i * 1000
    return f"POLYGON(({x} {Y0},{x + size} {Y0},{x + size} {Y0 + size},{x} {Y0 + size},{x} {Y0}))"


def drawn(layer):
    """How many features get a symbol."""
    ctx = QgsRenderContext()
    r = layer.renderer().clone()
    r.startRender(ctx, layer.fields())
    n = 0
    for f in layer.getFeatures():
        ctx.expressionContext().setFeature(f)
        n += r.symbolForFeature(f, ctx) is not None
    r.stopRender(ctx)
    return n


def render(layer, name):
    ms = QgsMapSettings()
    ms.setLayers([layer])
    ms.setDestinationCrs(layer.crs())
    ext = layer.extent().buffered(600)
    ms.setExtent(ext)
    ms.setOutputSize(QSize(600, 300))
    ms.setBackgroundColor(QColor("white"))
    job = QgsMapRendererParallelJob(ms)
    job.start()
    job.waitForFinished()
    job.renderedImage().save(os.path.join(OUT, name + ".png"))


# ---- hexagons add up the chosen field (L24-07) ------------------------------------------------------------------
pts = mem("Point", "towns", [(f"POINT({X0 + i * 10} {Y0 + (i % 7) * 10})", [100 if i % 2 else -100])
                             for i in range(21)], "field=population:integer")
res = T.apply(pts, "population", "hexbin", {"classes": 3})
total = sum(f["n"] for f in res["layer"].getFeatures())
check(total == sum(f["population"] for f in pts.getFeatures()), f"hexagons add up the field ({total})")
check("population" in res["layer"].name() and "population" in res["message"],
      f"the map says what it adds up: {res['layer'].name()}")
T.undo(pts)
res = T.apply(pts, "population", "hexbin", {"stat": "count"})
check(sum(f["n"] for f in res["layer"].getFeatures()) == 21, "counting stays possible")
T.undo(pts)

# ---- dates and decimal years (L24-08) ---------------------------------------------------------------------------
dates = [QDate(2025, 1, 1), QDate(2026, 3, 5), QDate(2026, 3, 5)]
dl = mem("Polygon", "permits", [(box(i), [d, float(d.year())]) for i, d in enumerate(dates)],
         "field=issued:date&field=year:double")
T.apply(dl, "issued", "categorized")
labels = [c.label() for c in dl.renderer().categories()]
check(drawn(dl) == 3, f"date categories draw every feature ({drawn(dl)} of 3)")
check(sorted(labels) == ["2025-01-01 (1)", "2026-03-05 (2)"], f"the legend writes the dates: {labels}")
render(dl, "dates")
T.undo(dl)
for field, want in (("year", ["2025", "2026"]), ("issued", ["2025-01-01", "2026-03-05"])):
    res = T.apply(dl, field, "small_multiples")
    maps = [i for i in res["layout"].items() if isinstance(i, QgsLayoutItemMap)]
    clone = maps[0].layers()[0]
    counts = []
    for m in maps:
        ctx = QgsRenderContext()
        ectx = m.createExpressionContext()
        ectx.lastScope().setVariable("map_id", m.id())  # what the map's own render sets
        ectx.setFields(clone.fields())
        ctx.setExpressionContext(ectx)
        r = clone.renderer().clone()
        r.startRender(ctx, clone.fields())
        n = 0
        for f in clone.getFeatures():
            ctx.expressionContext().setFeature(f)
            n += bool(r.willRenderFeature(f, ctx))
        r.stopRender(ctx)
        counts.append(n)
    check(dict(zip([m.id() for m in maps], counts)) == dict(zip(want, [1, 2])), f"{field}: each small map has its features "
          f"{[m.id() for m in maps]} {counts}")
    QgsLayoutExporter(res["layout"]).exportToImage(os.path.join(OUT, f"multiples_{field}.png"),
                                                   QgsLayoutExporter.ImageExportSettings())
    T.undo(dl)
many = mem("Polygon", "lots", [(box(i), [i]) for i in range(15)], "field=phase:integer")
res = T.apply(many, "phase", "small_multiples")
check("15" in res["message"] and "12" in res["message"], f"maps left out are said: {res['message']}")
T.undo(many)

# ---- the legend writes the real limits (L24-09, L24-10) ---------------------------------------------------------
vals = [-7.0, -4.0, -1.0, 1.0, 4.0, 7.0]
ch = mem("Polygon", "change", [(box(i), [v]) for i, v in enumerate(vals)], "field=change:double")
T.apply(ch, "change", "diverging", {"classes": 6})
for rg in ch.renderer().ranges():
    a, b = (float(x) for x in rg.label().split(" (")[0].replace("−", "-").split("–"))
    check(abs(a - rg.lowerValue()) < 1e-9 and abs(b - rg.upperValue()) < 1e-9,
          f"class {rg.lowerValue()}..{rg.upperValue()} labelled {rg.label()}")
cols = [rg.symbol().color().name().upper() for rg in ch.renderer().ranges()]
check(cols == T.DIVERGING[:3] + T.DIVERGING[4:], f"both sides get their own three colours: {cols}")
render(ch, "diverging")
T.undo(ch)
check(T._decimals(0.25) == 2 and T._decimals(2.5) == 1 and T._decimals(100) == 0, "decimals follow the step")

# ---- bivariate: no value is no class (L24-11) -------------------------------------------------------------------
bi = mem("Polygon", "areas", [(box(i), [a, b]) for i, (a, b) in enumerate([(1, 1), (5, 5), (9, 9), (None, None),
                                                                        (2, None)])],
         "field=a:integer&field=b:integer")
T.apply(bi, "a", "bivariate", {"second_field": "b"})
got = {}
ctx = QgsRenderContext()
r = bi.renderer().clone()
r.startRender(ctx, bi.fields())
for f in bi.getFeatures():
    ctx.expressionContext().setFeature(f)
    s = r.symbolForFeature(f, ctx)
    got[f.id()] = s.color().name().upper() if s is not None else None
r.stopRender(ctx)
check(got[4] == got[5] == "#BDBDBD" and got[3] != "#BDBDBD", f"empty values are «No data», not high: {got}")
render(bi, "bivariate")
T.undo(bi)

# ---- proportional circles for gains and losses (L24-12) ---------------------------------------------------------
gl = mem("Point", "balance", [(f"POINT({X0 + i * 1000} {Y0})", [v]) for i, v in enumerate([-90, -10, 10, 90])],
         "field=net:integer")
T.apply(gl, "net", "proportional")
sizes, colours = [], []
ctx = QgsRenderContext()
ctx.expressionContext().setFields(gl.fields())
r = gl.renderer().clone()
r.startRender(ctx, gl.fields())
for f in gl.getFeatures():
    ctx.expressionContext().setFeature(f)
    s = r.symbolForFeature(f, ctx)
    sizes.append(round(s.dataDefinedSize().valueAsDouble(ctx.expressionContext(), s.size())[0], 2))
    colours.append(s.color().name())
r.stopRender(ctx)
check(sizes[0] == sizes[3] and sizes[1] == sizes[2] and sizes[0] > sizes[1], f"size follows the amount {sizes}")
check(colours[0] == colours[1] != colours[2] == colours[3], f"colour follows the sign {colours}")
render(gl, "gains_losses")
T.undo(gl)

# ---- per km² (L24-20) -------------------------------------------------------------------------------------------
custom = QgsCoordinateReferenceSystem()
custom.createFromProj("+proj=tmerc +lat_0=0 +lon_0=46 +k=1 +x_0=500000 +y_0=0 +datum=WGS84 +units=m")
assert custom.isValid() and not custom.authid().startswith("EPSG")
local = QgsCoordinateReferenceSystem()
local.createFromWkt('ENGCRS["site",EDATUM["site datum"],CS[Cartesian,2],AXIS["x",east],AXIS["y",north],'
                    'LENGTHUNIT["metre",1]]')
square = "POLYGON((500000 2700000,501000 2700000,501000 2701000,500000 2701000,500000 2700000))"
for crs, what in ((custom, "a system with no code"), (local, "a local site grid")):
    if not crs.isValid():
        print("SKIP", what)
        continue
    lay = mem("Polygon", what, [(square, [1000])], "field=people:integer", crs)
    name = T.normalise(lay, "people")
    v = next(lay.getFeatures())[name]
    check(v is not None and abs(float(v) - 1000.0) < 3.0, f"per km² in {what}: {v}")
none = mem("Polygon", "no crs", [(square, [1000])], "field=people:integer", QgsCoordinateReferenceSystem())
try:
    T.normalise(none, "people")
    check(False, "no coordinate system is said")
except ValueError as e:
    check("coordinate system" in str(e), f"no coordinate system is said: {e}")

print("pictures in", OUT)
print("ALL PASS" if not failures else f"{len(failures)} FAILURE(S)")
sys.stdout.flush()
os._exit(1 if failures else 0)
