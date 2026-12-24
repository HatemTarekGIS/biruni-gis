r"""The parcel area table of a subdivision plan lists every parcel, on further pages when one is not enough.

Run:  engine\bin\python-qgis.bat tests\test_area_table.py
"""
import os
import re
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsLayoutExporter, QgsLayoutItemMap,  # noqa: E402
                       QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from pypdf import PdfReader  # noqa: E402

from biruni.map_studio import products  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


work = tempfile.mkdtemp(prefix="biruni_areas_")
project = QgsProject.instance()
for n in (6, 140, 700):
    project.clear()
    parcels = QgsVectorLayer("Polygon?crs=EPSG:32637&field=parcel_no:string", "Parcels", "memory")
    feats = []
    for k in range(n):
        f = QgsFeature(parcels.fields())
        x, y = 500000 + (k % 28) * 20, 2700000 + (k // 28) * 30
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y},{x + 20} {y},{x + 20} {y + 30},{x} {y + 30},{x} {y}))"))
        f.setAttributes([f"NO{k:04d}X"])
        feats.append(f)
    parcels.dataProvider().addFeatures(feats)
    project.addMapLayer(parcels)
    layout = products.subdivision_plan(parcels, project, purpose="report", lang="en")
    pages = layout.pageCollection().pageCount()
    for item in list(layout.items()):
        if isinstance(item, QgsLayoutItemMap):
            layout.removeLayoutItem(item)          # what is left to read is the table
    pdf = os.path.join(work, f"{n}.pdf")
    settings = QgsLayoutExporter.PdfExportSettings()
    settings.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
    QgsLayoutExporter(layout).exportToPdf(pdf, settings)
    reader = PdfReader(pdf)
    text = "".join("".join((p.extract_text() or "").split()) for p in reader.pages)
    found = set(re.findall(r"NO\d{4}X", text))
    check(len(found) == n, f"{n} parcels: the table lists {len(found)} of them on {pages} page(s)")
    check(len(reader.pages) == pages and (pages == 1) == (n == 6), f"{n} parcels: {len(reader.pages)} PDF page(s)")
    check(len(re.findall(r"NO\d{4}X", text)) == n, f"{n} parcels: each is listed once")
    sample = os.environ.get("BIRUNI_REPORT_SAMPLE")
    if sample and n == 140:
        layout = products.subdivision_plan(parcels, project, purpose="report", lang="ar")
        QgsLayoutExporter(layout).exportToPdf(sample, settings)
app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
