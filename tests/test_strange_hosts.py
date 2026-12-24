r"""A received project that names a shared folder or a database outside the office: nothing is contacted until the user
allows that computer, no password box opens, saving keeps every source, and after "Allow" the layers connect.

Run:  engine\bin\python-qgis.bat tests\test_strange_hosts.py
"""
import faulthandler
import html
import os
import re
import socket
import sys
sys.stdout.reconfigure(line_buffering=True)
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "app", "plugins"), os.path.join(HERE, "..", "app", "python")]

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
from qgis.core import QgsCredentials, QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorLayer  # noqa: E402

from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

from biruni import dead_places as dp, strange_hosts as sh  # noqa: E402

faulthandler.enable()
check, done = testing.checker()
TMP = tempfile.mkdtemp()
prj = QgsProject.instance()
QgsSettings().remove(sh.KEY)
os.environ["USERDNSDOMAIN"] = "CORP.EXAMPLE.ORG"

# ---- which computers are outside ------------------------------------------------------------------------------------
for host, want in (("filer", False), ("10.1.2.3", False), ("192.168.1.5", False), ("172.20.0.9", False), ("localhost", False),
                   ("127.0.0.1", False), ("nas.local", False), ("files.corp.example.org", False), ("gis.lan", False),
                   ("8.8.8.8", True), ("files.example.com", True), ("evil.example.com@SSL", True), ("134744072", True),
                   ("0x08080808", True), ("2001-4860--8888.ipv6-literal.net", True), ("fe80--1.ipv6-literal.net", False),
                   ("files.example.com.", True), ("notcorp.example.org", True)):
    check(sh.outside(host) is want, f"{host}: {'outside' if want else 'inside'}")
for src, want in (
        (r"\\files.example.com\s\a.shp", {"files.example.com"}), ("//files.example.com/s/a.shp", {"files.example.com"}),
        ("file://files.example.com/s/a.csv?type=csv", {"files.example.com"}),
        (r"\\dav.example.com@SSL\DavWWWRoot\x.shp", {"dav.example.com"}),
        ("type=mbtiles&url=%5C%5Cfiles.example.com%5Cr%5Cx.mbtiles", {"files.example.com"}),
        ("dbname='g' host=db.example.com port=5432 user='u' table=\"public\".\"t\" (geom)", {"db.example.com"}),
        ("dbname='g' host=10.0.0.4 port=5432 table=\"public\".\"t\" (geom)", set()),
        ("dbname='g' host='tcp:db.example.com,1433' table=\"dbo\".\"t\" (geom)", {"db.example.com"}),
        (r"dbname='g' host=db.example.com\SQLEXPRESS table=\"dbo\".\"t\"", {"db.example.com"}),
        ("dbname='g' host='a.example.com,b.example.com' table=\"p\".\"t\"", {"a.example.com", "b.example.com"}),
        ("dbname='g' hostaddr=8.8.8.8 table=\"p\".\"t\"", {"8.8.8.8"}),
        ("PG:host=db.example.com dbname=g|layername=t", {"db.example.com"}),
        ("MySQL:g,host=db.example.com,user=u|layername=t", {"db.example.com"}),
        ("MSSQL:server=db.example.com;database=g;trusted_connection=yes", {"db.example.com"}),
        ("type=xyz&url=https://tiles.example.com/{z}/{x}/{y}.png", set()), ("https://tiles.example.com/a/b", set()),
        ("url='https://gis.example.com/wfs' typename='t' host=x.example.com", set()),
        (r"C:/a.gpkg|layername=x|subset=\"p\" LIKE '\\files.example.com\share%'", set()),
        ("dbname='g' host=10.0.0.4 table=\"p\".\"t\" (geom) sql=\"h\" = 'host=db.example.com'", set()),
        ("Point?crs=EPSG:4326&field=host:string", set()), ("C:/x.shp", set()), ("", set())):
    check(sh.named(src) == want, f"named in {src[:70]!r}: {sorted(sh.named(src))}")
s = QgsSettings()
s.setValue("PostgreSQL/connections/office/host", "db.example.com")
check(not sh.strange("dbname='g' host=db.example.com table=\"p\".\"t\""), "a server of a saved connection is not strange")
s.remove("PostgreSQL/connections/office")
check(sh.strange("dbname='g' host=db.example.com table=\"p\".\"t\"") == {"db.example.com"}, "without it, it is")
check(not sh.strange(r"\\files.example.com\s\a.shp", r"\\files.example.com\projects\p.qgz"),
      "the computer the project itself was opened from is not strange")

# ---- a project, with this computer standing for a stranger's --------------------------------------------------------
hits = []
server = socket.socket()
server.bind(("127.0.0.1", 0))
server.listen(50)
port = server.getsockname()[1]


def listen():
    while True:
        c, _ = server.accept()
        hits.append(1)
        c.close()


threading.Thread(target=listen, daemon=True).start()


class Box(QgsCredentials):
    asked = 0

    def __init__(self):
        super().__init__()
        self.setInstance(self)

    def request(self, realm, user, password, message=None):
        Box.asked += 1
        return False, "", ""

    def requestMasterPassword(self, password, stored):
        Box.asked += 1
        return False, ""


box = Box()
real_outside = sh.outside
sh.outside = lambda h: h == "127.0.0.1" or real_outside(h)
good = os.path.join(TMP, "near.geojson")
open(good, "w").write('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"a":1},"geometry":'
                      '{"type":"Point","coordinates":[31,30]}}]}')
SOURCES = {
    "near": ("ogr", good), "share": ("ogr", r"\\127.0.0.1\nosuch\a.shp|layername=a"),
    "pg": ("postgres", f"dbname='g' host=127.0.0.1 port={port} user='u' key='id' type=Point table=\"public\".\"t\" (geom)"),
    "ms": ("mssql", f"dbname='g' host=127.0.0.1,{port} user='u' key='id' type=Point table=\"dbo\".\"t\" (geom)"),
    "ogrpg": ("ogr", f"PG:host=127.0.0.1 port={port} dbname=g|layername=t"),
    "csv": ("delimitedtext", "file://127.0.0.1/nosuch/a.csv?type=csv&xField=x&yField=y"),
}
P = os.path.join(TMP, "p.qgs")
for name in SOURCES:            # a real project; its sources are then written over
    lyr = QgsVectorLayer(good, name, "ogr")
    assert lyr.isValid()
    prj.addMapLayer(lyr)
prj.write(P)
prj.clear()
xml = open(P, encoding="utf-8").read()
parts = re.split(r"(?=<maplayer )", xml)
for k, part in enumerate(parts):
    name = re.search(r"<layername>(.*?)</layername>", part)
    if k and name:
        provider, src = SOURCES[name.group(1)]
        part = re.sub(r"<datasource>.*?</datasource>", lambda m: f"<datasource>{html.escape(src)}</datasource>", part)
        parts[k] = re.sub(r"(<provider[^>]*>).*?</provider>", lambda m: m.group(1) + provider + "</provider>", part)
xml = "".join(parts)
open(P, "w", encoding="utf-8").write(xml)


def layer(name):
    return next((x for x in prj.mapLayers().values() if x.name() == name), None)


class Iface:                    # with a real message bar
    def __init__(self):
        self.bar = QgsMessageBar()
        self.bar.resize(900, 60)
        self.bar.show()

    def messageBar(self):
        return self.bar


iface = Iface()
guard = dp.DeadPlaces(iface)
asked = []
guard.known.ask = lambda h, share, a: (asked.append(h), a(True))
guard.install()
t0 = time.perf_counter()
prj.read(P)
took = time.perf_counter() - t0
check(not hits and not asked and Box.asked == 0,
      f"opening contacts nobody and opens no password box (calls {len(hits)}, asked {asked}, boxes {Box.asked})")
check(took < 5, f"and does not wait ({took:.1f} s)")
check(layer("near") and layer("near").isValid(), "the layer on this computer is there")
held = {lyr.name() for lyr in guard.waiting()}
check(held == set(SOURCES) - {"near"}, f"the others are kept back: {sorted(held)}")
testing.pump(200)
check(len(guard.said) == 1 and "127.0.0.1" in guard.said[0] and "Allow" in guard.said[0], f"one message says so: {guard.said}")
guard.try_again()
testing.pump(600)
check(not hits and not asked, "Try again does not contact them either")

S = os.path.join(TMP, "saved.qgs")
prj.write(S)
saved = open(S, encoding="utf-8").read()


def sources(text):
    return sorted(html.unescape(x) for x in re.findall(r"<datasource>(.*?)</datasource>", text))


check(dp.PREFIX not in saved and [x for x in sources(saved) if "127.0.0.1" in x]
      == sorted(src for _p, src in SOURCES.values() if "127.0.0.1" in src),
      f"saving keeps every source as it was: {[x for x in sources(saved) if x not in sources(xml)]}")

# ---- the user allows it ----------------------------------------------------------------------------------------------
button = [b for b in iface.bar.currentItem().findChildren(QPushButton) if b.text() == "Allow"]
check(len(button) == 1, "the message has an Allow button")
button[0].click()
testing.pump(1500)
check(len(hits) >= 1, f"after Allow the databases are asked ({len(hits)} calls)")
check(layer("share").source().startswith("\\\\127.0.0.1"), f"its layer has its own source again: {layer('share').source()}")
check("127.0.0.1" in sh.allowed(), "it is remembered")
n = len(guard.said)
prj.clear()
prj.read(P)
testing.pump(300)
check(not any("outside your network" in t for t in guard.said[n:]), "the next opening asks nothing")
prj.clear()
sh.outside = real_outside
QgsSettings().remove(sh.KEY)

# ---- a project another tool wrote: the engine keeps no copy of its layers -----------------------------------------------
sh.outside = lambda h: h == "127.0.0.1" or real_outside(h)
two = [SOURCES["pg"][1], SOURCES["pg"][1].replace("dbname='g'", "dbname='h'")]
open(P, "w", encoding="utf-8").write(
    '<!DOCTYPE qgis PUBLIC "http://mrcc.com/qgis.dtd" "SYSTEM"><qgis version="4.2.3" projectname="p"><projectlayers>'
    + "".join(f'<maplayer type="vector" geometry="Point"><id>l{k}</id><datasource>{html.escape(src)}</datasource><layername>n'
              f'</layername><provider encoding="UTF-8">postgres</provider></maplayer>' for k, src in enumerate(two))
    + "</projectlayers></qgis>")
n = len(hits)
prj.read(P)
check(len(hits) == n and len(guard.waiting()) == 2, f"its databases are kept back too: {len(guard.waiting())}")
prj.write(S)
saved = [x for x in sources(open(S, encoding="utf-8").read()) if x]
check(saved == sorted(two), f"and a save keeps their addresses: {saved}")
prj.read(S)
check(len(guard.waiting()) == 2 and len(prj.mapLayers()) == 2, "also after it is opened again")
prj.clear()
testing.pump(100)
sh.outside = real_outside

# ---- the office's own server is as before -----------------------------------------------------------------------------
check(guard.on_read(r"\\filer\maps\a.shp") == r"\\filer\maps\a.shp", "a plain server name is not kept back")
check(guard.on_read("dbname='g' host=10.0.0.4 table=\"p\".\"t\"") == "dbname='g' host=10.0.0.4 table=\"p\".\"t\"", "nor a private address")
check(guard.on_read(r"\\files.example.com\s\pin.svg") == dp.PREFIX + r"\\files.example.com\s\pin.svg", "a symbol on a stranger's computer is kept back")
sh.allow({"files.example.com"})
check(guard.on_read(r"\\files.example.com\s\pin.svg") == r"\\files.example.com\s\pin.svg", "and read once it is allowed")

# ---- an ArcGIS layer file ---------------------------------------------------------------------------------------------
import json  # noqa: E402

from biruni.arcgis import reader  # noqa: E402

dp._instance = guard
lyrx = os.path.join(TMP, "a.lyrx")
json.dump({"type": "CIMLayerDocument", "layers": ["CIMPATH=m/a.json"], "layerDefinitions": [
    {"type": "CIMFeatureLayer", "name": "a", "uRI": "CIMPATH=m/a.json", "featureTable": {"dataConnection": {
        "type": "CIMStandardDataConnection", "workspaceFactory": "Shapefile", "dataset": "a",
        "workspaceConnectionString": r"DATABASE=\\gis.example.net\s", "datasetType": "esriDTFeatureClass"}}}]},
          open(lyrx, "w"))
looked = []
real_exists = os.path.exists
os.path.exists = lambda p: (looked.append(str(p)), False if "gis.example.net" in str(p) else real_exists(p))[1]
n = len(guard.said)
report = reader.open_arcgis_file(lyrx, prj)
os.path.exists = real_exists
testing.pump(100)
check(not [p for p in looked if "gis.example.net" in p], "importing an ArcGIS layer file does not look on the stranger's computer")
check(any("gis.example.net" in t for t in guard.said[n:]), "and the user is asked in the same way")
dp._instance = None
sh.allow({f"h{i}.example.com" for i in range(sh.MOST + 50)})
sh.allow({"last.example.com"})
check(len(sh.allowed()) <= sh.MOST + 50 and "last.example.com" in sh.allowed(), "the list has an end")
guard.uninstall()
code = done()
sys.stdout.flush()
os._exit(code)          # the listener and Qt's own threads are not waited for
