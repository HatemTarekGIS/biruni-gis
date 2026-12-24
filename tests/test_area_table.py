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

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,  # noqa: E402
                       QgsDistanceArea, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature,
                       QgsGeometry, QgsLayoutExporter, QgsLayoutItemMap, QgsProject, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from pypdf import PdfReader  # noqa: E402

from biruni.map_studio import products  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def i_id(item):
    return item.id() if hasattr(item, "id") else ""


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

# beside the table the map is narrower: legend, scale bar and north arrow find their places again
for lang in ("en", "ar"):
    layout = products.subdivision_plan(parcels, project, purpose="report", lang=lang)
    boxes = [(type(i).__name__[13:], i.sceneBoundingRect()) for i in layout.items()
             if type(i).__name__ in ("QgsLayoutItemLegend", "QgsLayoutItemScaleBar") or i_id(i) == "north"]
    hits = [(a[0], b[0]) for k, a in enumerate(boxes) for b in boxes[k + 1:] if a[1].intersects(b[1])]
    check(len(boxes) == 3 and not hits, f"{lang}: {[b[0] for b in boxes]} do not cover each other: {hits}")

# the column says m²: also in a project that shows acres, and in one that measures flat on Web Mercator
truth = 600.0
for units, ellipsoid, code in ((Qgis.AreaUnit.Acres, "EPSG:7030", "EPSG:32637"), (Qgis.AreaUnit.SquareMeters, "NONE", "EPSG:3857"),
                               (Qgis.AreaUnit.SquareMeters, "NONE", "EPSG:32637")):
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem(code))
    project.setEllipsoid(ellipsoid)
    project.setAreaUnits(units)
    lyr = QgsVectorLayer(f"Polygon?crs={code}&field=parcel_no:string", "Parcels", "memory")
    g = QgsGeometry.fromWkt("POLYGON((500000 2700000,500020 2700000,500020 2700030,500000 2700030,500000 2700000))")
    g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32637"), lyr.crs(), project))
    f = QgsFeature(lyr.fields())
    f.setGeometry(g)
    lyr.dataProvider().addFeatures([f])
    project.addMapLayer(lyr)
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(lyr))
    context.setFeature(next(lyr.getFeatures()))
    e = QgsExpression(products.area_expression(lyr, project))
    e.prepare(context)
    e.setAreaUnits(project.areaUnits())
    da = QgsDistanceArea()
    da.setSourceCrs(lyr.crs(), project.transformContext())
    da.setEllipsoid(ellipsoid)
    e.setGeomCalculator(da)
    got = e.evaluate(context)
    check(abs(got - truth) < 1.0, f"{code}, {ellipsoid}: {got:.2f} m² (600)")
app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
