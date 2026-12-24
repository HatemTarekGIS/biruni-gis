"""Map book: arrows after reopening, a layout changed by hand stays, old pages are remade, a long route is not cut.

Run:  engine\\bin\\python-qgis.bat tests\\test_mapbook_kept.py
"""
import os
import sys
import tempfile
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsLayoutItemLabel, QgsPointXY, QgsProject, QgsVectorLayer)

work = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = work
app = QgsApplication([], True)
app.initQgis()
QgsApplication.bookmarkManager().initialize(os.path.join(work, "bookmarks.xml"))
from biruni.mapbook import book as B  # noqa: E402
from biruni.mapbook import pages as P  # noqa: E402
from biruni.mapbook import render as R  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


prj = QgsProject.instance()
prj.setCrs(QgsCoordinateReferenceSystem("EPSG:32638"))
gpkg = os.path.join(work, "route.gpkg")
mem = QgsVectorLayer("LineString?crs=EPSG:32638&field=name:string", "route", "memory")
f = QgsFeature(mem.fields())
f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(670000, 2725000), QgsPointXY(673000, 2725000)]))
mem.dataProvider().addFeatures([f])
from qgis.core import QgsVectorFileWriter  # noqa: E402

QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, prj.transformContext(), QgsVectorFileWriter.SaveVectorOptions())
road = QgsVectorLayer(gpkg, "route", "ogr")
prj.addMapLayer(road)

book = B.new_book(name="R", title="R", source="strips", layer=road.id(), scale=2500, qr=False, legend=False)
pages = B.build(book, prj)
arrows = [dict(p.neighbours) for p in pages]
check(len(pages) > 2 and any(arrows), f"{len(pages)} strip pages with neighbours")

# ---- reopening (L24-02) -----------------------------------------------------------------------------------------
B.save_book(book, prj, pages)
project = os.path.join(work, "p.qgz")
prj.write(project)
prj.clear()
prj.read(project)
again = B.load_book("R", prj)
back = B.page_list(again)
check([dict(p.neighbours) for p in back] == arrows, "the arrows to the next pages come back with the pages")

# ---- a layout changed in the designer is kept (L24-19) ----------------------------------------------------------
first = R.export_book(again, back, os.path.join(work, "a.pdf"), prj)
name = first["layout"].name()
second = R.export_book(again, back, os.path.join(work, "b.pdf"), prj)
check(not second["kept_layouts"] and len(prj.layoutManager().layouts()) == 1, "an untouched layout is made again")
prj.write(project)
prj.clear()
prj.read(project)
third = R.export_book(again, back, os.path.join(work, "c.pdf"), prj)
check(not third["kept_layouts"], f"reopening is not taken for a change {third['kept_layouts']}")
lay = prj.layoutManager().layoutByName(name)
label = next(i for i in lay.items() if isinstance(i, QgsLayoutItemLabel))
label.setText("My own words")
fourth = R.export_book(again, back, os.path.join(work, "d.pdf"), prj)
kept = prj.layoutManager().layoutByName(fourth["kept_layouts"][0]) if fourth["kept_layouts"] else None
check(kept is not None and any(isinstance(i, QgsLayoutItemLabel) and i.text() == "My own words" for i in kept.items())
      and prj.layoutManager().layoutByName(name) is not None, f"the changed layout is kept {fourth['kept_layouts']}")

# ---- pages made with other settings (L24-19) --------------------------------------------------------------------
check(not B.outdated(again), "the pages fit the settings")
again["paper"] = "A3"
check(B.outdated(again), "another paper size makes them old")

# ---- a route longer than 2000 pages is not cut in silence (L24-20) ----------------------------------------------
line = QgsGeometry.fromPolylineXY([QgsPointXY(0, 0), QgsPointXY(200000, 0)])
try:
    cut = P.strip_pages(line, "A4", True, 100)
    check(False, f"said instead of stopping at {len(cut)} pages, {cut[-1].chain[1]:.0f} m of 200000")
except ValueError as e:
    check(str(e) == "too many pages", "a route too long for the scale is refused in words")
auto = B.new_book(source="strips", layer=prj.mapLayersByName("route")[0].id(), max_pages=5000)
check(len(B.build(auto, prj)) <= 5000, "choosing the scale passes over the ones that need too many")

# ---- the panel remakes old pages when none was changed by hand --------------------------------------------------
from qgis.gui import QgsMapCanvas  # noqa: E402

from biruni.mapbook.panel import MapBookPanel  # noqa: E402

canvas = QgsMapCanvas()
canvas.setDestinationCrs(prj.crs())
bar = SimpleNamespace(pushSuccess=lambda *a: None)
plugin = SimpleNamespace(iface=SimpleNamespace(mapCanvas=lambda: canvas, messageBar=lambda: bar,
                                               mainWindow=lambda: None))
panel = MapBookPanel(plugin, prj)
panel.title.setText("Panel book")
panel._set_combo(panel.source, "grid")
panel.scale.setCurrentText("1:5,000")
panel.opt["qr"].setChecked(False)
panel.make_pages()
before = len(panel.pages)
panel.scale.setCurrentText("1:1,000")
res = panel.export(os.path.join(work, "e.pdf"))
check(res is not None and len(panel.pages) > before, f"export after a new scale uses new pages ({before} → "
                                                     f"{len(panel.pages)})")
panel.pages[0].manual = True
panel.scale.setCurrentText("1:5,000")
many = len(panel.pages)
res = panel.export(os.path.join(work, "f.pdf"))
check(res is not None and len(panel.pages) == many and "Make the pages" in panel.status.text(),
      "pages moved by hand are kept, and the export says they are old")

print("ALL PASS" if not failures else f"{len(failures)} FAILURE(S)")
sys.stdout.flush()
os._exit(1 if failures else 0)
