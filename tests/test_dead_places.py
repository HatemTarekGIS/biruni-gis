r"""A project with layers on computers that are off opens at once, keeps their places, and connects them again.

Run:  engine\bin\python-qgis.bat tests\test_dead_places.py
"""
import os
import random
import re
import sys
import tempfile
import time
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPathResolver, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QUrl  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from osgeo import gdal  # noqa: E402

from biruni import dead_places as dp  # noqa: E402

failures = []
ROOT = tempfile.mkdtemp()
prj = QgsProject.instance()


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def spin(cond, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


# ---- names of computers in paths ------------------------------------------------------------------------------------
def hosts(t, mapped=lambda _l: ""):
    return sorted(dp.places(t, mapped))


for text, want in (
        (r"\\SRV1\gis\a b\ملف.shp", ["srv1"]), ("//srv1/gis/a.shp", ["srv1"]),
        (r"\\10.0.0.5\d$\x.gpkg|layername=طبقة|subset=\"a\"='b'", ["10.0.0.5"]),
        (r'GPKG:\\srv2\r\x.gpkg:dem', ["srv2"]), (r'NETCDF:"\\srv2\r\x.nc":t', ["srv2"]),
        ("file://srv3/d/x.csv?type=csv", ["srv3"]), ("file://///srv3/d/x.csv?type=csv", ["srv3"]),
        ("file:///C:/d/x.csv?type=csv", []), ("type=mbtiles&url=%5C%5Csrv4%5Cr%5Cx.mbtiles", ["srv4"]), ("https://tiles.example.com/a/b", []),
        ("type=xyz&url=https://tiles.example.com/{z}/{x}", []), ("http://mrcc.com/qgis.dtd", []),
        ("C:/data/x.shp", []), ("./x.shp", []), ("../a//b/c.shp", []), (r"\\?\C:\x.shp", []),
        (r"\\wsl$\Ubuntu\x.shp", []), (r"\\dav.example.com@SSL\DavWWWRoot\x.shp", []), (r"\\localhost\d$\x", []),
        (r"C:/a.gpkg|layername=x|subset=\"p\" LIKE '\\srv\share%'", []), (r"\\tsclient\C\x.shp", []),
        (r"service='g' sql=\"p\" LIKE '\\srv\share%'", []), ("dbname='gis' host=10.1.1.1 port=5432", []), ("Point?crs=EPSG:4326&field=id:integer", []), ("", [])):
    check(hosts(text) == want, f"computers in {text!r}: {hosts(text)}")
check(hosts(r"Z:\gis\x.shp", lambda l: r"\\filer\maps" if l == "Z" else "") == ["filer"], "a mapped drive")
check(hosts("C:/x.shp") == [], "a real local drive is never asked")


# ---- a project ------------------------------------------------------------------------------------------------------
def gpkg(name):
    m = QgsVectorLayer("Point?crs=EPSG:22992&field=id:integer&field=name:string", "m", "memory")
    f = QgsFeature(m.fields())
    f.setAttributes([1, "س"])
    f.setGeometry(QgsGeometry.fromWkt("Point(600000 800000)"))
    m.dataProvider().addFeature(f)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.layerName = "lay"
    path = os.path.join(ROOT, name).replace("\\", "/")
    QgsVectorFileWriter.writeAsVectorFormatV3(m, path, QgsCoordinateTransformContext(), o)
    return path


def xml(path):
    with zipfile.ZipFile(path) as z:
        return z.read([n for n in z.namelist() if n.endswith(".qgs")][0]).decode()


def put(path, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("p.qgs", text)


def clean(t):
    return re.sub(r'<ProjectStyleSettings[^>]*>|saveDateTime="[^"]*"', "", t)


good = gpkg("good.gpkg")
far = [gpkg(f"far{i}.gpkg") for i in range(3)]
csv = os.path.join(ROOT, "t.csv").replace("\\", "/")
open(csv, "w").write("x,y\n1,2\n")
tif = os.path.join(ROOT, "r.tif").replace("\\", "/")
gdal.GetDriverByName("GTiff").Create(tif, 4, 4).SetGeoTransform((600000, 1, 0, 800000, 0, -1))
layers = [QgsVectorLayer(good + "|layername=lay", "قريبة", "ogr")]
layers += [QgsVectorLayer(p + "|layername=lay", f"بعيدة {i}", "ogr") for i, p in enumerate(far)]
layers.append(QgsVectorLayer(QUrl.fromLocalFile(csv).toString() + "?type=csv&xField=x&yField=y", "جدول", "delimitedtext"))
layers.append(QgsRasterLayer(tif, "صورة", "gdal"))
for lyr in layers:
    assert lyr.isValid(), lyr.name()
layers[1].renderer().symbol().setColor(QColor("#123456"))
layers[1].setSubsetString('"id"=1')
layers[1].setFieldAlias(1, "الاسم")
layers[1].setCustomProperty("k", "v")
prj.addMapLayers(layers)
P = os.path.join(ROOT, "p.qgz")
prj.writeEntryBool("Paths", "/Absolute", True)
prj.write(P)
prj.clear()

b = random.randint(1, 250)
H = [f"10.255.{b}.{i}" for i in (11, 12, 13)]          # a private range where nothing answers
t = xml(P)
for i, p in enumerate(far):
    t = t.replace(p, f"//{H[i]}/share/م/far{i}.gpkg" if i == 1 else f"\\\\{H[i]}\\share\\م\\far{i}.gpkg")
t = t.replace("file:///" + csv, f"file://{H[0]}/share/t.csv").replace(tif, f"\\\\{H[0]}\\share\\r.tif")
check(all(h in t for h in H) and t.count(H[0]) >= 3, "the project names three computers that are off")
put(P, t)

guard = dp.DeadPlaces()
guard.install()
asked = []
real_ask = guard.known.ask
guard.known.ask = lambda h, s, a: (asked.append(h), real_ask(h, s, a))
t0 = time.perf_counter()
ok = prj.read(P)
took = time.perf_counter() - t0
check(ok and took < 5, f"opens in {took:.1f} s (21 s for each computer without the guard)")
check(sorted(asked) == sorted(H), f"each computer is asked once: {len(asked)}")
by = {lyr.name(): lyr for lyr in prj.mapLayers().values()}
check(by["قريبة"].isValid(), "the layer on this computer is there")
check([n for n, lyr in by.items() if not lyr.isValid()] and len(guard.waiting()) == 5, f"five layers wait: {[(n, x.source()) for n, x in by.items()]}")
spin(lambda: guard.said)
check(len(guard.said) == 1 and H[0] in guard.said[0] and "5" in guard.said[0], "one message names them")

# ---- saving keeps the places -----------------------------------------------------------------------------------------
S = os.path.join(ROOT, "saved.qgz")
t0 = time.perf_counter()
prj.write(S)
saved = xml(S)
check(time.perf_counter() - t0 < 5, "saving does not wait either")
check(dp.PREFIX not in saved, "no trace of the prefix in the saved project")


def sources(text):
    return sorted(x for x in re.findall(r"<datasource>(.*?)</datasource>", text) if x)


want = sources(t)
check(sources(saved) == want, f"the same sources: {[a for a in sources(saved) if a not in want]}")
prj.write(P)
prj.clear()

# ---- the computers come back ------------------------------------------------------------------------------------------
prj.read(S)
spin(lambda: len(guard.said) > 1)
up = {"on": False}
guard.known.ask = lambda h, s, a: a(up["on"])
guard.try_again()
spin(lambda: len(guard.said) > 2)
check(len(guard.waiting()) == 5 and H[0] in guard.said[-1], "still off: says so, nothing is touched")

up["on"] = True
orig = QgsVectorLayer.setDataSource
back = {f"\\\\{H[0]}\\share\\م\\far0.gpkg": far[0], f"//{H[1]}/share/م/far1.gpkg": far[1],
        f"\\\\{H[2]}\\share\\م\\far2.gpkg": far[2], f"file://{H[0]}/share/t.csv": QUrl.fromLocalFile(csv).toString(), f"\\\\{H[0]}\\share\\r.tif": tif}
seen = []
keep_real = dp.held_source


def near(source):                              # the shares are not there, so their files here stand in for them
    src = keep_real(source)
    for k, v in back.items():
        if k in src:
            seen.append(src)
            return src.replace(k, v) if up.get("swap") else src
    return src


dp.held_source = near
real_places = dp.places
states = dp.Places.state
dp.Places.state = lambda self, h: True if up["on"] else states(self, h)
up["swap"] = True
guard._connect_again()
by = {lyr.name(): lyr for lyr in prj.mapLayers().values()}
check(all(lyr.isValid() for lyr in by.values()), f"all connected: {[n for n, x in by.items() if not x.isValid()]}")
one = by["بعيدة 0"]
check(one.renderer().symbol().color().name() == "#123456" and one.attributeAlias(1) == "الاسم"
      and one.subsetString() == '"id"=1' and one.customProperty("k") == "v" and one.featureCount() == 1,
      "style, alias, filter and properties are kept")
check(not guard.waiting() and "5" in guard.said[-1], "says how many are connected again")
dp.held_source, dp.Places.state = keep_real, states
prj.clear()

# ---- a slow computer --------------------------------------------------------------------------------------------------
import threading  # noqa: E402

guard.known.wait = 0.3
guard.known.ask = lambda h, s, a: threading.Timer(1.0, a, (True,)).start()
dp.held_source = near
n = len(guard.said)
t0 = time.perf_counter()
prj.read(S)
check(time.perf_counter() - t0 < 1, "a slow computer does not hold the window")
check(spin(lambda: not guard.waiting(), 5) and all(x.isValid() for x in prj.mapLayers().values()),
      "its layers come by themselves when it answers")
check("5" in guard.said[-1], f"and it says so: {guard.said[n:]}")
dp.held_source = keep_real
guard.known.wait = dp.WAIT
prj.clear()

# ---- what counts as dead ---------------------------------------------------------------------------------------------
now = time.perf_counter()
k = dp.Places(wait=0.3)
k.ask = lambda h, s, a: {"up": lambda: a(True), "off": lambda: a(False), "silent": lambda: None,
                         "cached": lambda: (a(False), a(True))}[h]()
check(k.check({"up": "", "off": "", "silent": "", "cached": ""}) == {"off", "silent"}, "only silence is dead")
check(time.perf_counter() - now < 1, "the wait is for all together")
check(dp.Places(wait=6).check({"127.0.0.1": r"\\127.0.0.1\nosuchshare"}) == set(),
      "a computer that answers is not dead, even without that share")
many = {f"h{i}": "" for i in range(500)}
k.ask = lambda h, s, a: a(True)
check(k.check(many) == set(), "500 computers in one project")

guard.known = dp.Places()
guard.known.ask = lambda h, s, a: 1 / 0
check(guard.on_read(r"\\srv9\a\b.shp") == r"\\srv9\a\b.shp", "an error inside never stops a project")
check(dp.real("offline:C:/a.shp|subset=\"s\"='offline: now'") == "C:/a.shp|subset=\"s\"='offline: now'",
      "the same word in a filter is left alone")
check(guard.on_read(dp.PREFIX + "C:/a.shp") == "C:/a.shp", "a prefix left in a file is dropped")
big = "\n".join(f"<datasource>C:/data/{i}/a.shp</datasource>" for i in range(200_000))
t0 = time.perf_counter()
dp.places(big)
check(time.perf_counter() - t0 < 2, f"200,000 sources are read in {time.perf_counter() - t0:.2f} s")

guard.uninstall()
check(QgsPathResolver("").readPath(r"\\srv9\a\b.shp").replace("/", "\\") == r"\\srv9\a\b.shp", "uninstall takes the hook away")
print("FAILED" if failures else "ALL OK", len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
