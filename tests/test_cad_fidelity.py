"""CAD to GIS keeps what the drawing holds, or says what it left out (review 12-24, G1-02, G1-06, G1-08, G1-10).

Run:  engine\\bin\\python-qgis.bat tests\\test_cad_fidelity.py
"""
import os
import sys
import tempfile
import time

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProcessingFeedback, QgsProject, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.dwg import ui as dwg_ui  # noqa: E402
from biruni.survey import dxf as dxfmod  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_cad_fid_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def dxf(name, entities, header=(), encoding="utf-8", version="AC1032", eof=True):
    pairs = [0, "SECTION", 2, "HEADER", 9, "$ACADVER", 1, version, *header, 0, "ENDSEC", 0, "SECTION", 2, "ENTITIES",
             *entities, 0, "ENDSEC"] + ([0, "EOF"] if eof else [])
    path = os.path.join(TMP, name)
    with open(path, "wb") as fh:
        fh.write("".join(f"{pairs[i]}\n{pairs[i + 1]}\n" for i in range(0, len(pairs), 2)).encode(encoding))
    return path


class Log(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushInfo(self, t):  # noqa: N802
        self.lines.append(t)

    def pushWarning(self, t):  # noqa: N802
        self.lines.append("WARNING " + t)

    def warnings(self):
        return " | ".join(x for x in self.lines if x.startswith("WARNING"))


def run(path, name, **extra):
    log = Log()
    out = os.path.join(TMP, name + ".gpkg")
    try:
        res = processing.run("biruni:cadtogis", dict({"INPUT": path, "CRS": "EPSG:32637", "OUTPUT": out}, **extra),
                             feedback=log)
    except Exception as ex:  # noqa: BLE001
        log.lines.append("ERROR " + str(ex))
        res = None
    layers = {}
    for t in (res or {}).get("LAYERS", []):
        lyr = QgsVectorLayer(f"{out}|layername={t}", t, "ogr")
        layers[t] = list(lyr.getFeatures())
    return res, layers, log


def zs(f):
    return sorted({round(v.z(), 3) for v in f.geometry().constGet().vertices() if f.geometry().constGet().is3D()})


def val(f, name):
    return f[name] if name in f.fields().names() else "no field"


def square(layer, x, y, side, extra=()):
    return [0, "LWPOLYLINE", 8, layer, *extra, 90, 4, 70, 1, 10, x, 20, y, 10, x + side, 20, y,
            10, x + side, 20, y + side, 10, x, 20, y + side]


# ---- heights (G1-02) -------------------------------------------------------------------------------------------
p = dxf("z.dxf", [
    0, "LWPOLYLINE", 8, "CONTOUR", 90, 3, 70, 0, 38, 612.5, 10, 500000, 20, 2700000, 10, 500010, 20, 2700005,
    10, 500020, 20, 2700000,
    0, "POINT", 8, "SPOT", 10, 500005, 20, 2700010, 30, 613.27,
    0, "LINE", 8, "L3", 10, 500000, 20, 2700020, 30, 605.1, 11, 500050, 21, 2700020, 31, 604.2,
    0, "POLYLINE", 8, "P3", 66, 1, 70, 8, 0, "VERTEX", 8, "P3", 10, 500000, 20, 2700030, 30, 601.0, 70, 32,
    0, "VERTEX", 8, "P3", 10, 500010, 20, 2700030, 30, 602.0, 70, 32,
    0, "VERTEX", 8, "P3", 10, 500020, 20, 2700030, 30, 603.0, 70, 32, 0, "SEQEND",
    0, "INSERT", 8, "PINS", 2, "PIN", 10, 500001, 20, 2700001, 30, 610.0,
    0, "TEXT", 8, "T", 10, 500002, 20, 2700002, 30, 611.0, 40, 1, 1, "BM",
])
res, L, log = run(p, "z")
lines = {f["cad_layer"]: f for f in L.get("lines", [])}
check(zs(lines["CONTOUR"]) == [612.5] and val(lines["CONTOUR"], "elevation") == 612.5, "a contour keeps its elevation")
check(zs(lines["L3"]) == [604.2, 605.1] and zs(lines["P3"]) == [601.0, 602.0, 603.0], "3D lines keep their heights")
check(zs(L["points"][0]) == [613.27] and val(L["points"][0], "elevation") == 613.27, "a spot level keeps its height")
check(zs(L["blocks"][0]) == [610.0] and zs(L["texts"][0]) == [611.0], "blocks and texts keep theirs")
res, L, log = run(dxf("flat.dxf", square("A", 500000, 2700000, 10)), "flat")
check("elevation" not in L["polygons"][0].fields().names() and not L["polygons"][0].geometry().constGet().is3D(),
      "a flat drawing stays flat, with no elevation field")

# ---- units (G1-02) -----------------------------------------------------------------------------------------------
mm = dxf("mm.dxf", square("A", 500000000, 2700000000, 10000), header=(9, "$INSUNITS", 70, 4))
res, L, log = run(mm, "mm")
check(abs(L["polygons"][0].geometry().boundingBox().xMinimum() - 500000000) < 1 and "millimet" in log.warnings(),
      "millimetre drawing: not changed unasked, and said so: " + log.warnings()[:90])
res, L, log = run(mm, "mm2", SCALE_UNITS=True)
g = L["polygons"][0].geometry()
check(abs(g.boundingBox().xMinimum() - 500000) < 0.001 and abs(g.area() - 100) < 0.001,
      f"converted when asked: x {g.boundingBox().xMinimum():.0f}, area {g.area():.0f}")
res, L, log = run(dxf("m.dxf", square("A", 500000, 2700000, 10), header=(9, "$INSUNITS", 70, 6)), "m")
check("units" not in log.warnings(), "a metre drawing in a metre system: no warning")

# ---- what is left out is said (G1-10) -----------------------------------------------------------------------------
p = dxf("skip.dxf", square("A", 500000, 2700000, 10) + [
    0, "DIMENSION", 8, "D", 10, 0, 20, 0, 0, "DIMENSION", 8, "D", 10, 1, 20, 1, 0, "WIPEOUT", 8, "W",
    0, "MLEADER", 8, "M", 0, "REGION", 8, "R"])
res, L, log = run(p, "skip")
w = log.warnings()
check("DIMENSION: 2" in w and "WIPEOUT: 1" in w and "MLEADER: 1" in w and "REGION: 1" in w, "skipped types named: " + w[:120])
check(res is not None and any("DIMENSION" in n for n in res.get("NOTES", [])), "and handed to the import window")
res, L, log = run(dxf("noeof.dxf", square("A", 500000, 2700000, 10), eof=False), "noeof")
check(res is not None and "incomplete" in log.warnings(), "no end of file: said so: " + log.warnings()[:80])
cut = os.path.join(TMP, "cut.dxf")
with open(dxf("whole.dxf", square("A", 500000, 2700000, 10) * 3), "rb") as fh:
    raw = fh.read()
with open(cut, "wb") as fh:
    fh.write(raw[:len(raw) // 2 + 60])
res, L, log = run(cut, "cut")
check(res is None and "incomplete" in " ".join(log.lines), "cut in the middle of the drawing: refused: " + log.lines[-1][:100])

# ---- Arabic in cp1256 under a Western header (G1-06) ----------------------------------------------------------------
ar = square("\u0623\u0631\u0636", 500000, 2700000, 10) + [
    0, "TEXT", 8, "\u0623\u0631\u0636", 10, 500005, 20, 2700005, 40, 1, 1, "\u0642\u0637\u0639\u0629 \u0631\u0642\u0645 7",
    0, "HATCH", 5, "H1", 8, "\u0623\u0631\u0636", 100, "AcDbEntity", 100, "AcDbHatch", 10, 0, 20, 0, 30, 0, 2, "SOLID",
    70, 1, 71, 0, 91, 1, 92, 2, 72, 0, 73, 1, 93, 3, 10, 500020, 20, 2700000, 10, 500030, 20, 2700000,
    10, 500030, 20, 2700010, 97, 0, 75, 0, 76, 1, 98, 0]
head = (9, "$DWGCODEPAGE", 3, "ANSI_1252")
p = dxf("ar.dxf", ar, header=head, encoding="cp1256", version="AC1015")
res, L, log = run(p, "ar")
polys = L.get("polygons", [])
check(sorted({f["cad_layer"] for f in polys}) == ["\u0623\u0631\u0636"] and
      any(f["label"] == "\u0642\u0637\u0639\u0629 \u0631\u0642\u0645 7" for f in polys) and "1256" in " ".join(log.lines),
      "cp1256 Arabic read as Arabic, hatches too, and said so: %s" % [f["cad_layer"] for f in polys])
fr = dxf("fr.dxf", [0, "TEXT", 8, "B\u00e2timents", 10, 1, 20, 1, 40, 1, 1, "Propri\u00e9t\u00e9 priv\u00e9e \u00e0 c\u00f4t\u00e9",
                    0, "TEXT", 8, "Stra\u00dfen", 10, 2, 20, 2, 40, 1, 1, "Gr\u00fcnfl\u00e4che \u00d6st"],
         header=head, encoding="cp1252", version="AC1015")
d = dxfmod.read(fr)
check(d.encoding == "cp1252" and d.entities[0].layer == "B\u00e2timents", "a French and German drawing stays Western")

# ---- DXF export and back: each parcel once (G1-08) ------------------------------------------------------------------
parcels = QgsVectorLayer("Polygon?crs=EPSG:32637", "parcels", "memory")
f = QgsFeature()
f.setGeometry(QgsGeometry.fromWkt(
    "POLYGON((500000 2700000,500100 2700000,500100 2700100,500000 2700100,500000 2700000),"
    "(500010 2700010,500020 2700010,500020 2700015,500010 2700015,500010 2700010))"))
g = QgsFeature()
g.setGeometry(QgsGeometry.fromWkt("POLYGON((500200 2700000,500210 2700000,500210 2700010,500200 2700010,500200 2700000))"))
parcels.dataProvider().addFeatures([f, g])
spots = QgsVectorLayer("PointZ?crs=EPSG:32637", "spots", "memory")
s = QgsFeature()
s.setGeometry(QgsGeometry.fromWkt("POINT Z(500050 2700050 613.27)"))
spots.dataProvider().addFeatures([s])
QgsProject.instance().addMapLayers([parcels, spots])
back = os.path.join(TMP, "back.dxf")
dwg_ui.export_layers_dxf([parcels, spots], back)
res, L, log = run(back, "back")
areas = sorted(round(x.geometry().area()) for x in L["polygons"])
check(areas == [100, 9950], f"each parcel once, the hole a hole: {areas}")
check(any(round(x.geometry().length()) == 30 for x in L.get("lines", [])), "the hole's outline is kept as a line")
check(any(zs(x) == [613.27] for x in L.get("blocks", []) + L.get("points", [])), "the spot keeps its height")

# ---- speed ------------------------------------------------------------------------------------------------------------
many = []
for i in range(20000):
    x, y = 500000 + (i % 200) * 20, 2700000 + (i // 200) * 20
    many += square("A", x, y, 10, extra=(38, 5.0))
    many += [0, "HATCH", 5, f"H{i:X}", 8, "A", 100, "AcDbEntity", 100, "AcDbHatch", 10, 0, 20, 0, 30, 0, 2, "SOLID",
             70, 1, 71, 0, 91, 1, 92, 2, 72, 0, 73, 1, 93, 4, 10, x, 20, y, 10, x + 10, 20, y, 10, x + 10, 20, y + 10,
             10, x, 20, y + 10, 97, 0, 75, 0, 76, 1, 98, 0]
p = dxf("many.dxf", many)
t0 = time.time()
res, L, log = run(p, "many")
print(f"     20,000 parcels with hatches imported in {time.time() - t0:.1f} s")
check(res is not None and len(L["polygons"]) == 20000, "20,000 hatched parcels: 20,000 polygons")

print()
print("FAILED: %d" % len(failures) if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
