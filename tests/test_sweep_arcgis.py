"""ArcGIS reading faults from the review of 2026-12-24 (L02-9, L02-10, L02-12).

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_arcgis.py
"""
import ast
import os
import struct
import sys
import tempfile
import threading

from qgis.core import QgsApplication, QgsRasterLayer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], False)
app.initQgis()
from osgeo import gdal  # noqa: E402

from biruni.arcgis import cim, mxd  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


# ---- L02-9: a semicolon or a keyword inside quotes is not code --------------------------------------------------------
for engine, src in (("Arcade", '$feature.BLOCK + "; " + $feature.PLOT'),
                    ("Arcade", "$feature.BLOCK + ' for ' + $feature.PLOT"),
                    ("Arcade", '$feature["BLOCK"] + " if (x) { } " + $feature.PLOT'),
                    ("VBScript", '[BLOCK] & "; for " & [PLOT]')):
    out, is_expr, _exact = cim.translate_expression(src, engine)
    check(is_expr and "BLOCK" in out and "PLOT" in out, f"both fields are kept: {src!r} -> {out!r}")
for engine, src in (("Arcade", "var a = $feature.BLOCK; return a;"), ("VBScript", "Function f(a)\n f = a\nEnd Function")):
    check(cim.translate_expression(src, engine)[2] is False, f"real code is still not called exact: {src!r}")

# ---- L02-10: a directory entry that links to itself -------------------------------------------------------------------
tree = ast.parse(open(os.path.join(HERE, "test_mxd.py"), encoding="utf-8").read())
ns = {"struct": struct}
exec(compile(ast.Module([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "compound_file"], []),
             "test_mxd.py", "exec"), ns)
data = bytearray(ns["compound_file"]({"Maps": b"x" * 100}))
at = data.index("Maps".encode("utf-16-le"))
struct.pack_into("<2I", data, at + 68, 1, 1)        # left and right: itself
done = []
t = threading.Thread(target=lambda: done.append(mxd._streams(bytes(data))), daemon=True)
t.start()
t.join(10)
check(bool(done) and done[0].get("Maps") == b"x" * 100, "a self-linked entry is read once and the walk ends")

# ---- L02-12: Pro leaves a zero band index out of the file -------------------------------------------------------------
tmp = tempfile.mkdtemp(prefix="biruni_arc_")
tif = os.path.join(tmp, "rgb.tif")
ds = gdal.GetDriverByName("GTiff").Create(tif, 4, 4, 3, gdal.GDT_Byte)
ds = None


def bands(cz):
    layer = QgsRasterLayer(tif, "r")
    cim.Converter().apply_raster(layer, dict(cz, type="CIMRasterRGBColorizer"))
    r = layer.renderer()
    return r.redBand(), r.greenBand(), r.blueBand()


check(bands({"redBandIndex": 2, "greenBandIndex": 1}) == (3, 2, 1), "BGR with the blue index left out is BGR")
check(bands({"greenBandIndex": 1, "blueBandIndex": 2}) == (1, 2, 3), "RGB with the red index left out is RGB")
check(bands({}) == (1, 2, 3), "no index at all: the usual order")

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
