r"""Bill of quantities: the unit printed beside a quantity is the unit it is in (review 12-24: L17-07). A rate per
km or per hectare converts what was measured; a rate whose unit measures something else prices nothing, and says so.

Run:  engine\bin\python-qgis.bat tests\test_boq_units.py
"""
import csv
import os
import sys
import tempfile

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProcessingContext, QgsProcessingFeedback,
                       QgsProject, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
import openpyxl  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.i18n import tr  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_units_")
X0, Y0 = 500000.0, 2400000.0   # UTM 37N, on the central meridian


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.errors, self.infos = [], []

    def reportError(self, error, fatalError=False):  # noqa: N802
        self.errors.append(error)

    def pushInfo(self, info):  # noqa: N802
        self.infos.append(info)


def layer(kind, name, wkts):
    lyr = QgsVectorLayer(f"{kind}?crs=EPSG:32637&field=type:string&field=zone:string", name, "memory")
    for wkt, item in wkts:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes([item, "Z1"])
        lyr.dataProvider().addFeatures([f])
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def run(layers, rates, name):
    path = os.path.join(TMP, name + ".csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([["Layer", "Item", "Unit", "Rate"]] + rates)
    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    ctx.setEllipsoid("EPSG:7030")
    fb = Feedback()
    xlsx = os.path.join(TMP, name + ".xlsx")
    res = processing.run("biruni:quantities", {
        "LAYERS": layers, "ITEM_FIELD": "type", "GROUP_FIELDS": "zone", "RATES": path, "VAT": 0, "XLSX": xlsx,
        "OUTPUT": "memory:"}, context=ctx, feedback=fb)
    table = ctx.getMapLayer(res["OUTPUT"]) if isinstance(res["OUTPUT"], str) else res["OUTPUT"]
    rows = {(f["layer"], f["item"]): (f["quantity"], f["unit"], f["rate"]) for f in table.getFeatures()}
    return res, rows, openpyxl.load_workbook(xlsx), fb


def line(y, length, item):
    return f"LINESTRING({X0} {Y0 + y},{X0 + length} {Y0 + y})", item


def square(x, side, item):
    a, b, c, d = X0 + x, Y0 + 5000, X0 + x + side, Y0 + 5000 + side
    return f"POLYGON(({a} {b},{c} {b},{c} {d},{a} {d},{a} {b}))", item


def near(a, b):
    return isinstance(a, (int, float)) and abs(a - b) <= 0.003 * b


# ---- converted --------------------------------------------------------------------------------------------------
kerbs = layer("LineString", "kerb", [line(0, 1000, "K")])
land = layer("Polygon", "land", [square(0, 100, "ha"), square(500, 100, "fed")])
res, rows, wb, fb = run([kerbs, land], [["kerb", "K", "km", "1000"], ["land", "ha", "Hectare", "500"],
                                        ["land", "fed", "فدان", "420"]], "convert")
q, unit, _r = rows[("kerb", "K")]
check(near(q, 1.0) and unit == "km", f"1 km of kerb priced per km is 1 km ({q} {unit})")
check(near(rows[("land", "ha")][0], 1.0) and near(rows[("land", "fed")][0], 10000 / 4200.833),
      f"hectares and feddans ({rows})")
check(near(res["TOTAL_AMOUNT"], 1000 + 500 + 420 * 10000 / 4200.833), f"total {res['TOTAL_AMOUNT']}")
ws = wb["Details"]
det = {(ws.cell(r, 1).value, ws.cell(r, 3).value): (ws.cell(r, 6).value, ws.cell(r, 7).value) for r in (2, 3, 4)}
check(near(det[("kerb", "K")][0], 1.0) and det[("kerb", "K")][1] == "km", f"the detail rows are in km too ({det})")
gws = wb["By zone"]
pivot = {gws.cell(1, c).value: gws.cell(4, c).value for c in range(2, 5)}
check(near(pivot["kerb - K"], 1.0), f"and the zone sheet ({pivot})")
ws = wb.worksheets[0]
check(near(ws["F6"].value, 1.0) and ws["F6"].number_format == "#,##0.000", "summary: km with three decimals")
check(any("kerb - K (km)" in i for i in fb.infos), f"the conversion is said ({fb.infos})")

# ---- refused ----------------------------------------------------------------------------------------------------
pipes = layer("LineString", "pipe", [line(100, 200, "T"), line(110, 300, "Q"), line(120, 50, "OK")])
slabs = layer("Polygon", "slab", [square(1000, 10, "S")])
poles = layer("Point", "pole", [(f"POINT({X0} {Y0})", "P"), (f"POINT({X0 + 1} {Y0})", "M")])
res, rows, wb, fb = run([pipes, slabs, poles], [
    ["pipe", "T", "ton", "900"], ["pipe", "Q", "trip", "70"], ["pipe", "OK", "م.ط", "10"],
    ["slab", "S", "m3", "300"], ["pole", "P", "عمود", "5"], ["pole", "M", "m", "8"]], "refuse")
check(all(rows[k][2] is None for k in (("pipe", "T"), ("pipe", "Q"), ("slab", "S"), ("pole", "M"))),
      f"a unit that does not fit prices nothing ({rows})")
check(rows[("pipe", "T")][1] == tr("m") and rows[("slab", "S")][1] == tr("m²") and near(rows[("pipe", "T")][0], 200),
      "and the quantity keeps the unit it was measured in")
check(rows[("pipe", "OK")][2] == 10 and rows[("pole", "P")][2] == 5, "the units that fit are priced")
check(near(res["TOTAL_AMOUNT"], 505) and res["UNPRICED_COUNT"] == 4, f"{res['TOTAL_AMOUNT']} {res['UNPRICED_COUNT']}")
said = " ".join(fb.errors)
check(all(n in said for n in ("pipe - T", "pipe - Q", "slab - S", "pole - M", "ton")), f"each one is named ({said})")
ws = wb["Rates"]
notes = [ws.cell(r, 5).value or "" for r in range(2, 8)]
check(sum("ton" in n or "trip" in n or "m3" in n for n in notes) == 3, f"and marked in the workbook ({notes})")

# two layers with one name, lines and areas: metres are not added to square metres, and both find their rate
one = layer("LineString", "works", [(f"LINESTRING({X0} {Y0},{X0 + 100} {Y0})", "A")])
two = layer("Polygon", "works", [(f"POLYGON(({X0} {Y0},{X0 + 10} {Y0},{X0 + 10} {Y0 + 10},{X0} {Y0 + 10},{X0} {Y0}))", "A")])
out = run([one, two], [["works", "A", "", "2"]], "same_name")
got = sorted((r["layer"], round(r["quantity"], 1), r["unit"], r["rate"]) for r in out[0]["OUTPUT"].getFeatures())
check(len(got) == 2 and {g[2] for g in got} == {tr("m"), tr("m²")} and all(near(g[1], 100) and g[3] == 2 for g in got),
      f"two layers of one name stay apart ({got})")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
