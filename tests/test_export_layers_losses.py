"""Export Layers says what a format cannot hold, and keeps Arabic (review 12-24, D-06, D-13).

Run:  engine\\bin\\python-qgis.bat tests\\test_export_layers_losses.py
"""
import csv
import os
import sys
import tempfile
import time

from qgis.core import (QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsProcessingContext,
                       QgsProcessingFeedback, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QDateTime, QMetaType

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from osgeo import ogr  # noqa: E402

from biruni.algorithms import BiruniProvider  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
ogr.UseExceptions()
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_exp_loss_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Log(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.lines = []

    def pushWarning(self, t):  # noqa: N802
        self.lines.append(t)

    def reportError(self, t, fatalError=False):  # noqa: N802
        self.lines.append("ERROR " + t)


def export(layers, fmt, name, **extra):
    log, ctx = Log(), QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    folder = os.path.join(TMP, name)
    try:
        processing.run("biruni:exportlayers", dict({"LAYERS": layers, "FORMAT": fmt, "FOLDER": folder}, **extra),
                       context=ctx, feedback=log)
    except Exception as ex:  # noqa: BLE001
        log.lines.append("ERROR " + str(ex))
    return folder, " | ".join(log.lines)


def layer(uri, name, fields, rows):
    lyr = QgsVectorLayer(uri, name, "memory")
    lyr.dataProvider().addAttributes([QgsField(n, t) for n, t in fields])
    lyr.updateFields()
    out = []
    for wkt, values in rows:
        f = QgsFeature(lyr.fields())
        if wkt:
            f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(values)
        out.append(f)
    lyr.dataProvider().addFeatures(out)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


S, DT = QMetaType.Type.QString, QMetaType.Type.QDateTime
A, B, NOTE = "\u0627\u0633\u0645_\u0627\u0644\u0645\u0627\u0644\u0643_\u0627\u0644\u0623\u0648\u0644", "\u0627\u0633\u0645_\u0627\u0644\u0645\u0627\u0644\u0643_\u0627\u0644\u062b\u0627\u0646\u064a", "note"
LONG = "\u0645\u0644\u0627\u062d\u0638\u0629 " * 60
own = layer("Point?crs=EPSG:32637", "owners", [(A, S), (B, S), (NOTE, S), ("surveyed_on_day", DT)],
            [("POINT(500000 2700000)", ["\u0623\u062d\u0645\u062f", "\u0633\u0627\u0644\u0645", LONG,
                                         QDateTime.fromString("2026-01-02 10:20:30", "yyyy-MM-dd hh:mm:ss")]),
             ("POINT(500001 2700001)", ["\u0639\u0644\u064a", "\u0639\u0645\u0631", "short", None])])

folder, log = export([own], 1, "shp")
ds = ogr.Open(os.path.join(folder, "owners.shp"))
lyr = ds.GetLayer(0)
names = [lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())]
first = lyr.GetNextFeature()
check(len(set(names)) == 4 and all("\ufffd" not in n and len(n.encode("utf-8", "surrogateescape")) <= 10 and n.isprintable() for n in names)
      and first.GetField(0) == "\u0623\u062d\u0645\u062f" and first.GetField(1) == "\u0633\u0627\u0644\u0645",
      f"short field names, whole letters, values kept: {names!a}")
ds = None
table = os.path.join(folder, "owners.shp.fields.csv")
rows = list(csv.reader(open(table, encoding="utf-8-sig"))) if os.path.exists(table) else []
check([r[1] for r in rows[1:]] == [A, B, "surveyed_on_day"] and all(r[0] in names for r in rows[1:]),
      f"the old and new names are written beside: {rows!a}")
check(A in log and "owners.shp.fields.csv" in log, "the shortened names are said: " + log[:120])
check(NOTE in log and "254" in log and ": 1 " in log, "the cut text is said, with its field and count")
check("surveyed_on_day" in log, "the date and time field is mentioned")

plain = layer("Point?crs=EPSG:32637", "plain", [("name", S)], [("POINT(500000 2700000)", ["a"])])
folder, log = export([plain], 1, "plain")
check(log == "" and not os.path.exists(os.path.join(folder, "plain.shp.fields.csv")), "nothing lost, nothing said: " + log)
folder, log = export([own], 0, "gpkg")
check(log == "", "GeoPackage holds it all: no warning " + log[:80])

# ---- DXF (D-13) -----------------------------------------------------------------------------------------------
pts = layer("Point?crs=EPSG:32637", "\u062d\u062f\u0648\u062f \u0627\u0644\u0642\u0637\u0639", [("n", S)],
            [("POINT(500000 2700000)", ["1"])])
folder, log = export([pts], 6, "dxf")
path = os.path.join(folder, "export.dxf")
raw = open(path, "rb").read() if os.path.exists(path) else b""
check("\u062d\u062f\u0648\u062f \u0627\u0644\u0642\u0637\u0639".encode("cp1256") in raw and b"????" not in raw and b"ANSI_1256" in raw,
      "DXF: the Arabic layer name is kept (one point too) " + log[:100])
flat = layer("NoGeometry", "table only", [("name", S)], [(None, ["a"])])
folder, log = export([pts, flat], 6, "dxf2")
check("table only" in log, "DXF: a table without shapes is named as left out: " + log[:100])

# ---- what else a format drops ------------------------------------------------------------------------------------
curve = layer("CompoundCurve?crs=EPSG:32637", "bends", [("name", S)],
              [("COMPOUNDCURVE(CIRCULARSTRING(500000 2700000,500010 2700010,500020 2700000))", ["a"])])
folder, log = export([curve], 2, "gj")
check("bends" in log and "curve" in log, "GeoJSON: curves said to be straightened: " + log[:100])
folder, log = export([own], 5, "xl")
check("owners" in log and "Excel" in log, "Excel: the shapes are said to be left out: " + log[:100])
own.setSubsetString("\"note\" = 'short'")
folder, log = export([own], 0, "filtered")
check("owners" in log and "filter" in log, "a filtered layer: said that only those rows went: " + log[:100])
own.setSubsetString("")

big = layer("Point?crs=EPSG:32637", "big", [(A, S), (NOTE, S)],
            [("POINT(500000 2700000)", ["x", "y" * (300 if i % 1000 == 0 else 10)]) for i in range(20000)])
t0 = time.time()
folder, log = export([big], 1, "big")
print(f"     20,000 rows to shapefile in {time.time() - t0:.1f} s")
check(": 20 " in log, "20,000 rows: the cut values counted: " + log[-150:])

print()
print("FAILED: %d" % len(failures) if failures else "ALL PASSED")
sys.exit(1 if failures else 0)
