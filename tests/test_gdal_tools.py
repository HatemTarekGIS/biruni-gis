"""The engine's GDAL tools that are written in Python work, also in an engine whose scripts were never written.

Run:  engine\\bin\\python-qgis.bat tests\\test_gdal_tools.py
"""
import glob
import os
import re
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProcessingFeedback  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
sys.path.insert(0, os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
import processing  # noqa: E402
from osgeo import gdal, ogr, osr  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

from biruni import gdal_tools  # noqa: E402

gdal.UseExceptions()
ogr.UseExceptions()
Processing.initialize()
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- every Python tool the engine calls has a file here ---------------------------------------------------------------
wanted = set()
for path in glob.glob(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins", "processing", "algs", "gdal", "*.py")):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if '".bat"' in text and "class " in text and "def commandName" in text:
        wanted.add(re.search(r'def commandName\(self\):\s+return "(\w+)"', text).group(1))
check(len(wanted) > 8 and wanted <= set(gdal_tools.tools()), f"a file for each: missing {sorted(wanted - set(gdal_tools.tools()))}")

# ---- an engine without the scripts, one with them, and no engine -------------------------------------------------------
fake = tempfile.mkdtemp()
scripts = os.path.join(fake, "apps", "Python312", "Scripts")
os.makedirs(scripts)
check(gdal_tools.missing(fake) == [], "nothing is done outside an engine")
open(os.path.join(fake, "apps", "Python312", "python.exe"), "w").close()
check(gdal_tools.missing(fake) == gdal_tools.tools(), "an engine without the scripts is seen")
before = os.environ["PATH"]
undo = gdal_tools.install(fake)
check(os.environ["PATH"].startswith(gdal_tools.HERE), "the files come first in the search path")
undo()
check(os.environ["PATH"] == before, "and go away again")
for t in gdal_tools.tools():
    open(os.path.join(scripts, t + ".py"), "w").close()
check(gdal_tools.install(fake) is None and os.environ["PATH"] == before, "an engine with its scripts is left alone")

# ---- the tools themselves, with an Arabic folder name ----------------------------------------------------------------
os.environ["PATH"] = gdal_tools.HERE + os.pathsep + before
T = os.path.join(tempfile.mkdtemp(), "خرائط المشروع")
os.makedirs(T)
srs = osr.SpatialReference()
srs.ImportFromEPSG(32636)
tiles = []
for k in range(2):
    f = os.path.join(T, f"r{k}.tif")
    ds = gdal.GetDriverByName("GTiff").Create(f, 20, 20)
    ds.SetGeoTransform([300000 + k * 200, 10, 0, 3300000, 0, -10])
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).Fill(k + 1)
    ds.GetRasterBand(1).WriteRaster(5, 5, 1, 1, b"\x09")
    ds = None
    tiles.append(f)


class Said(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def reportError(self, text, fatalError=False):
        self.lines.append(text)


def run(tool, name, **params):
    out, said = os.path.join(T, name), Said()
    try:
        processing.run(tool, {**params, "OUTPUT": out}, feedback=said)
    except Exception as e:  # noqa: BLE001 - shown below
        said.lines.append(str(e))
    check(os.path.exists(out), f"{tool} writes its result {said.lines[:2] if not os.path.exists(out) else ''}")
    return out


def pixel(path, x, y):
    ds = gdal.Open(path)
    return ds.GetRasterBand(1).ReadAsArray(x, y, 1, 1)[0][0]


m = run("gdal:merge", "m.tif", INPUT=tiles, DATA_TYPE=0)
check(gdal.Open(m).RasterXSize == 40 and pixel(m, 0, 0) == 1 and pixel(m, 39, 0) == 2, "both tiles are in the merged raster")
c = run("gdal:rastercalculator", "c.tif", INPUT_A=tiles[0], BAND_A=1, FORMULA="A*2")
check(pixel(c, 0, 0) == 2 and pixel(c, 5, 5) == 18, "the calculator's numbers")
s = run("gdal:sieve", "s.tif", INPUT=tiles[0], THRESHOLD=2)
check(pixel(s, 5, 5) == 1, "the single cell is gone after the sieve")
p = run("gdal:polygonize", "p.gpkg", INPUT=tiles[0], BAND=1, FIELD="DN")
ds = ogr.Open(p)
check(sorted(f["DN"] for f in ds.GetLayer(0)) == [1, 9], "two polygons with their values")
ds = None
x = run("gdal:proximity", "x.tif", INPUT=tiles[0], BAND=1, VALUES="9")
check(pixel(x, 5, 5) == 0 and pixel(x, 8, 5) == 3, "the distances")
run("gdal:fillnodata", "f.tif", INPUT=tiles[0], BAND=1, DISTANCE=3)
run("gdal:rgbtopct", "pct.tif", INPUT=gdal.Translate(os.path.join(T, "rgb.tif"), tiles[0], bandList=[1, 1, 1]).GetDescription(), NCOLORS=8)
run("gdal:pcttorgb", "rgb2.tif", INPUT=os.path.join(T, "pct.tif"), BAND=1)
run("gdal:gdal2xyz", "a.csv", INPUT=tiles[0], BAND=1)

print("FAILED" if failures else "ALL PASSED", len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
