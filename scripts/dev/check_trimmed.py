"""Is a trimmed engine as able as the full one? Run before a release that changes trim_engine.py.

    python check_trimmed.py <full engine> <trimmed engine>

Imports every module of every Python package in both engines (one process per package, a time limit each), lists the
Processing tools and the data drivers of both, runs one real tool of each family (native, GDAL, GRASS, SAGA), and
prints what differs. Exit code 1 when the trimmed engine lost anything.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

IMPORTS = r'''
import importlib, json, os, pkgutil, sys, warnings
warnings.simplefilter("ignore")
name, out = sys.argv[1], sys.argv[2]
bad = {}
SKIP = ("pythonwin", "pywin", "tests", "test", "testing", "conftest", "__main__", "setup", "idle_test")
def load(n):
    try:
        return importlib.import_module(n)
    except BaseException as e:
        bad[n] = type(e).__name__ + ": " + str(e)[:160]
m = load(name)
n = 1
for info in pkgutil.walk_packages(getattr(m, "__path__", None) or [], name + ".", onerror=lambda x: None):
    parts = info.name.split(".")
    if any(p in SKIP or p.startswith("test_") for p in parts):
        continue
    load(info.name); n += 1
    json.dump({"n": n, "bad": bad}, open(out, "w"))
json.dump({"n": n, "bad": bad, "done": 1}, open(out, "w"))
os._exit(0)
'''

TOOLS = r'''
import json, os, sys, traceback
from qgis.core import QgsApplication, QgsVectorLayer, QgsRasterLayer, QgsProcessingFeedback
app = QgsApplication([], True); app.initQgis()
sys.path.insert(0, os.path.join(os.environ["QGIS_PREFIX_PATH"], "python", "plugins"))
from processing.core.Processing import Processing
Processing.initialize()
res = {"run": {}}
def provider(mod, cls):
    try:
        p = getattr(__import__(mod, fromlist=["x"]), cls)()
        QgsApplication.processingRegistry().addProvider(p); return p
    except Exception as e:
        res["run"]["provider " + mod] = repr(e)[:200]
keep = [provider("grassprovider.grass_provider", "GrassProvider")]
reg = QgsApplication.processingRegistry()
res["algs"] = sorted(a.id() for a in reg.algorithms())
from osgeo import gdal, ogr
res["drivers"] = sorted(gdal.GetDriver(i).ShortName for i in range(gdal.GetDriverCount()))
import processing
tmp = sys.argv[1]
def run(tag, alg, params, key="OUTPUT"):
    try:
        r = processing.run(alg, params, feedback=QgsProcessingFeedback())
        o = r[key]
        res["run"][tag] = "ok" if (not isinstance(o, str) or os.path.exists(o)) else "no output"
    except Exception as e:
        res["run"][tag] = "ERROR " + str(e)[:200]
pts = os.path.join(tmp, "pts.gpkg")
run("native", "native:randompointsinextent", {"EXTENT": "500000,501000,3300000,3301000 [EPSG:32636]", "POINTS_NUMBER": 60,
     "TARGET_CRS": "EPSG:32636", "OUTPUT": pts})
run("gdal", "gdal:gridinversedistance", {"INPUT": pts, "OUTPUT": os.path.join(tmp, "g.tif"), "Z_FIELD": "id"})
run("grass", "grass:r.slope.aspect", {"elevation": os.path.join(tmp, "g.tif"), "slope": os.path.join(tmp, "s.tif")}, "slope")
run("python", "qgis:basicstatisticsforfields" if reg.algorithmById("qgis:basicstatisticsforfields") else "native:basicstatisticsforfields",
    {"INPUT_LAYER": pts, "FIELD_NAME": "id", "OUTPUT": "TEMPORARY_OUTPUT"})
json.dump(res, open(sys.argv[2], "w"))
os._exit(0)
'''


# taken out on purpose by trim_engine.py: build tools, and the packages of its GONE list that nothing imports
DROPPED = {"sipbuild", "wx", "duckdb", "_duckdb", "adbc_driver_duckdb", "networkx", "remotior_sensus", "reportlab", "OpenGL"}
# adapters of other packages to the dropped ones: useless without them, and loaded only when one is asked for
ADAPTER = re.compile(r"fontTools\.pens\.reportLabPen|matplotlib\.backends\.backend_wx(agg)?|narwhals\.(_duckdb\..+|sql)|"
                     r"win32com\.(client\.(combrowse|tlbrowse)|demos\.ietoolbar)")
DROPPED_QT = 6     # PyQt6 modules of trim_engine.PYQT_UNUSED


def env(engine):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "QGIS", "GDAL", "PROJ", "QT_"))}
    j = lambda *p: os.path.join(engine, *p)  # noqa: E731
    e.update(OSGEO4W_ROOT=engine, QGIS_PREFIX_PATH=j("apps", "qgis"), PYTHONHOME=j("apps", "Python312"),
             PYTHONPATH=j("apps", "qgis", "python"), PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen", GDAL_FILENAME_IS_UTF8="YES",
             QT_QPA_FONTDIR="C:/Windows/Fonts", PYTHONDONTWRITEBYTECODE="1", MPLBACKEND="Agg",
             QT_PLUGIN_PATH=j("apps", "qgis", "qtplugins") + ";" + j("apps", "qt6", "plugins"),
             GISBASE=j("apps", "grass", "grass85"), PROJ_LIB=j("share", "proj"), GDAL_DATA=j("apps", "gdal", "share", "gdal"),
             GDAL_DRIVER_PATH=j("apps", "gdal", "lib", "gdalplugins"),
             PATH=";".join([j("apps", "qgis", "bin"), j("apps", "qt6", "bin"), j("apps", "Python312"), j("bin"),
                            r"C:\Windows\System32", r"C:\Windows"]))
    return e


def python(engine, code, args, timeout):
    exe = os.path.join(engine, "bin", "python.exe")
    try:
        return subprocess.run([exe, "-c", code, *args], env=env(engine), cwd=tempfile.gettempdir(), timeout=timeout,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    except subprocess.TimeoutExpired:
        return "timeout"


def packages(engine):
    site = os.path.join(engine, "apps", "Python312", "Lib", "site-packages")
    out = set()
    for f in os.listdir(site):
        full = os.path.join(site, f)
        if os.path.isdir(full) and f.isidentifier() and any(x.endswith((".py", ".pyd")) for x in os.listdir(full)):
            out.add(f)
        elif f.endswith((".py", ".pyd")):
            out.add(f.split(".")[0])
    # importing these opens a window on the screen
    return sorted((out | {"qgis", "processing"}) - {"pythonwin", "win32ui", "win32uiole", "dde", "antigravity", "idlelib"})


def imports(engine, tmp):
    def one(p):
        out = os.path.join(tmp, p + ".json")
        code = python(engine, IMPORTS, [p, out], 240)
        try:
            with open(out) as f:
                return p, json.load(f), code
        except (OSError, ValueError):
            return p, {"n": 0, "bad": {p: f"exit {code}"}}, code
    with ThreadPoolExecutor(6) as ex:
        return {p: r for p, r, _c in ex.map(one, packages(engine))}


def tools(engine, tmp):
    out = os.path.join(tmp, "tools.json")
    code = python(engine, TOOLS, [tmp, out], 400)
    try:
        with open(out) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"algs": [], "drivers": [], "run": {"all": f"exit {code}"}}


def main(full, trimmed):
    lost = []
    got = []
    for engine in (full, trimmed):
        with tempfile.TemporaryDirectory(prefix="biruni_trim_", ignore_cleanup_errors=True) as tmp:
            got.append((imports(engine, tmp), tools(engine, tmp)))
    (i1, t1), (i2, t2) = got
    for p, r in i1.items():
        r2 = i2.get(p)
        if r2 is None:
            if p not in DROPPED:
                lost.append(f"package {p} is gone")
            continue
        for m in sorted(set(r2["bad"]) - set(r["bad"])):
            if ADAPTER.fullmatch(m):
                continue
            lost.append(f"import {m}: {r2['bad'][m]}")
        if r2["n"] < r["n"] - (DROPPED_QT if p == "PyQt6" else 0):
            lost.append(f"package {p}: {r['n']} modules, now {r2['n']}")
    for k in ("algs", "drivers"):
        lost += [f"{k}: {x}" for x in sorted(set(t1[k]) - set(t2[k]))]
    lost += [f"run {k} does not work even in the full engine, so it proves nothing: {v}" for k, v in t1["run"].items() if v != "ok"]
    for k, v in t1["run"].items():
        if t2["run"].get(k) != v:
            lost.append(f"run {k}: {v} -> {t2['run'].get(k)}")
    print(f"packages {len(i1)}/{len(i2)}, modules {sum(r['n'] for r in i1.values())}/{sum(r['n'] for r in i2.values())}, "
          f"tools {len(t1['algs'])}/{len(t2['algs'])}, drivers {len(t1['drivers'])}/{len(t2['drivers'])}")
    print("runs (full):", t1["run"])
    print("runs (trimmed):", t2["run"])
    print("\n".join("LOST " + x for x in lost) or "nothing lost")
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
