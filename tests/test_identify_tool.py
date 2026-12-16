r"""IDENTIFY: the tool and the card as a whole. Overlapping features give "1 of 3" in top-down order, next and previous, a raster
gives a values card, records and the tool hold no engine object, a layer removed while shown closes its card, the
actions, links that open only on a click, photos, long values, a very wide attribute list, the time of a click.

Run:  engine\bin\python-qgis.bat tests\test_identify_tool.py        (offscreen only)
"""
import gc
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identify_testlib as lib  # noqa: E402

lib.boot("en")
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
from qgis.core import (QgsFeature, QgsGeometry, QgsMapLayer, QgsPointXY, QgsProject, QgsRasterLayer,  # noqa: E402
                       QgsVectorLayer)
from qgis.gui import QgsMapMouseEvent, QgsMapToolIdentify  # noqa: E402
from qgis.PyQt.QtCore import QEvent, QPoint, Qt  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402

from biruni import identify_ui  # noqa: E402
from biruni.identify_ui import card as card_mod  # noqa: E402
from biruni.identify_ui import links, records, textview  # noqa: E402

folder = lib.temp_folder()
png = lib.photo(folder, "site.png")
png2 = lib.photo(folder, "site2.png", rgb=(20, 120, 200))
plugin = lib.make_plugin("light")
mw = plugin.mw
mw.resize(1300, 900)
mw.show()


def overlapping(name):
    layer = lib.parcels_layer(folder, photos=(png, png2))
    layer.setName(name)
    return layer


top, middle, bottom = overlapping("Top"), overlapping("Middle"), overlapping("Bottom")
canvas = lib.show_layer(plugin, top)
for extra in (middle, bottom):
    QgsProject.instance().addMapLayer(extra)
canvas.setLayers([top, middle, bottom])
canvas.refresh()
testing.pump(30)

ctrl_undo = identify_ui.install(plugin)
dock = identify_ui.open(plugin)
dock.resize(300, 900)
testing.pump(60)
tool = plugin.__dict__["_identify_ui"]["controller"].tool()
x, y = lib.click_at(canvas, 30.0005, 30.0005)


def release(px, py, button=Qt.MouseButton.LeftButton, settle=30):
    ev = QgsMapMouseEvent(canvas, QEvent.Type.MouseButtonRelease, QPoint(px, py), button, button, Qt.KeyboardModifier.NoModifier)
    tool.canvasReleaseEvent(ev)
    testing.pump(settle)


check("canvasMoveEvent" not in vars(type(tool)) and "canvasPressEvent" not in vars(type(tool)), "the tool overrides only the release (no Python on mouse moves)")
check(tool.parent() is canvas, "one tool instance, its parent the canvas")

# ---- a click on overlapping features --------------------------------------------------------------------------------
t0 = time.perf_counter()
release(x, y, settle=0)
elapsed_ms = (time.perf_counter() - t0) * 1000
check(dock.count() == 3 and dock.pager.label.text() == "1 of 3", f"three overlapping features give '1 of 3' ({dock.pager.label.text()!r})")
check([r.layer_name for r in dock.records] == ["Top", "Middle", "Bottom"], "top down order")
check(dock.card is not None and dock.card.title.text() == "Parcel 1042", "the card shows the first one")
check(True, f"the first click, which also builds the dock: {elapsed_ms:.1f} ms")
times = []
for _ in range(7):
    t0 = time.perf_counter()
    release(x, y, settle=0)                  # the click, the records, the card, the outline and one paint of it
    dock.card.grab()
    times.append((time.perf_counter() - t0) * 1000)
    testing.pump(20)
check(min(times) < 60, f"click to card within 60 ms on local data (best of 7: {min(times):.1f} ms, all {[round(t) for t in times]})")
dock.next()
check(dock.index == 1 and dock.pager.label.text() == "2 of 3" and dock.card.subtitle.text().startswith("Middle"), "next goes to 2 of 3")
dock.next()
dock.next()
check(dock.index == 2 and not dock.pager.next_button.isEnabled(), "next stops at the last")
dock.previous()
check(dock.index == 1, "previous goes back")
check(records.is_plain(dock.records) and records.is_plain(dock.refs), "what the dock keeps is plain data")

# active layer first
plugin.iface.active = bottom
release(x, y)
check(dock.records[0].layer_name == "Bottom", "the selected layer comes first")
plugin.iface.active = None

# ---- nothing here ---------------------------------------------------------------------------------------------------
fx, fy = lib.click_at(canvas, 30.0035, 29.9988)
release(fx, fy)
check(dock.count() == 0 and dock.stack.state() == "empty", "a click on nothing gives the empty page")
release(x, y)
check(dock.stack.state() == "content", "the next click on a feature gives a card again")

# ---- an engine object is never kept ---------------------------------------------------------------------------------
ENGINE = (QgsMapLayer, QgsFeature, QgsGeometry, QgsMapToolIdentify.IdentifyResult)


def engine_things(obj, seen=None, depth=0):
    seen = seen if seen is not None else set()
    if id(obj) in seen or depth > 4:
        return []
    seen.add(id(obj))
    found = []
    if isinstance(obj, ENGINE):
        return [type(obj).__name__]
    if isinstance(obj, dict):
        for v in list(obj.values()):
            found += engine_things(v, seen, depth + 1)
    elif isinstance(obj, (list, tuple, set)):
        for v in list(obj):
            found += engine_things(v, seen, depth + 1)
    elif hasattr(obj, "__dict__") and not hasattr(obj, "metaObject"):
        for v in list(vars(obj).values()):
            found += engine_things(v, seen, depth + 1)
    return found


holders = {"dock": dock, "tool": tool, "controller": plugin.__dict__["_identify_ui"]["controller"], "card": dock.card}
for name, obj in holders.items():
    attrs = {k: v for k, v in vars(obj).items() if not k.startswith("__")}
    check(not engine_things(attrs), f"{name} keeps no layer, feature, geometry or identify result ({engine_things(attrs)})")

# ---- the card: values, links, long text, copy -----------------------------------------------------------------------
dock.show_record(0)
testing.pump(60)
cd = dock.card
labels = [r.label for r in cd.rows]
check("Parcel name" in labels and "Use" in labels, "the card lists the values with human names")
link_row = next(r for r in cd.rows if r.kind == "link")
opened = []
real_url, real_path = links.open_url, links.open_path
links.open_url = lambda text: opened.append(("url", text)) or True
links.open_path = lambda path: opened.append(("path", path)) or True
dock.show_record(0)
testing.pump(60)
cd = dock.card
link_row = next(r for r in cd.rows if r.kind == "link")
doc_row = next(r for r in cd.rows if r.kind == "path")
check(opened == [], "nothing opened by itself")
grab = cd.grab()
QTest.mouseMove(link_row)
QTest.mouseClick(link_row, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, link_row._link_rect.center())
check(opened == [("url", "https://example.com/p/1042")], f"a link opens on a click ({opened})")
QTest.mouseClick(doc_row, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, doc_row._link_rect.center())
check(opened[-1][0] == "path" and opened[-1][1].endswith("deed-1042.pdf"), "an existing file opens on a click")
QTest.mouseClick(link_row, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(2, 2))
check(len(opened) == 2, "a click outside the text opens nothing")
tiles = list(cd.tiles.values())
QTest.mouseClick(tiles[0], Qt.MouseButton.LeftButton)
check(opened[-1] == ("path", tiles[0].path), "a photo opens on a click")
links.open_url, links.open_path = real_url, real_path

notes = next(r for r in cd.rows if r.label == "Notes")
h1 = notes.height()
check(notes.is_folded() and notes._fold_rect.isValid(), "a text over 400 characters is folded behind Show all")
QTest.mouseClick(notes, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, notes._fold_rect.center())
testing.pump(30)
check(not notes.is_folded() and notes.height() > h1, f"Show all opens it in full ({h1} -> {notes.height()} px)")

# ---- photos: ready as the job finishes -----------------------------------------------------------------------------
t0 = time.perf_counter()
while time.perf_counter() - t0 < 5 and not all(t.has_image() for t in cd.tiles.values()):
    testing.pump(20)
check(len(cd.tiles) == 2 and all(t.has_image() for t in cd.tiles.values()), "the photos arrive from the job")
check(len(dock._cache) == 2, "and are kept in the cache")
dock.show_record(0)
check(all(t.has_image() for t in dock.card.tiles.values()), "a second look takes them from the cache at once")

# ---- measures and copy ----------------------------------------------------------------------------------------------
texts = [m.text for m in dock.card.measure_rows]
check(any("m²" in t or "m2" in t for t in texts) and any(t.startswith("⁦") for t in texts), f"measures with units and a coordinate ({texts})")
m0 = dock.card.measure_rows[0]
m0.button.click()
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

check(QApplication.clipboard().text() == m0.text, "a copy button copies the value")

# ---- the actions ----------------------------------------------------------------------------------------------------
dock.show_record(0)
rec = dock.current()
layer = QgsProject.instance().mapLayer(rec.layer_id)
dock._select()
check(layer.selectedFeatureIds() == [rec.fid], "Select selects the feature")
before = canvas.extent()
canvas.setExtent(canvas.extent().scaled(6))
dock._zoom()
check(canvas.extent().width() < before.width() * 4, "Zoom brings the feature into view")
dock._table()
check(plugin.iface.calls[-1] == ("table", rec.layer_id, f"$id = {rec.fid}"), "Table opens the attribute table of this feature")
check(dock.buttons["edit"].isEnabled(), "Edit is available on an editable layer")
dock._edit()
check(plugin.iface.calls[-1] == ("form", rec.layer_id, rec.fid) and layer.isEditable(), "Edit opens the feature form")
layer.rollBack()
layer = None

# ---- a wide table gets a search box ---------------------------------------------------------------------------------
wide = QgsVectorLayer("Point?crs=EPSG:4326&" + "&".join(f"field=f{i:03d}:string" for i in range(80)), "Wide", "memory")
wf = QgsFeature(wide.fields())
wf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(30.0004, 30.0004)))
wf.setAttributes([f"value {i}" for i in range(80)])
wide.dataProvider().addFeatures([wf])
QgsProject.instance().addMapLayer(wide)
canvas.setLayers([wide, top])
res = [QgsMapToolIdentify.IdentifyResult(wide, f, {}) for f in wide.getFeatures()]
recs, refs, _t = records.from_results(res, "", (30.0004, 30.0004), "EPSG:4326")
dock.show_results({"records": recs, "refs": refs, "click": (30.0004, 30.0004), "crs": "EPSG:4326"})
testing.pump(60)
check(dock.card.search is not None, "above 60 fields the card has a search box")
dock.card.search.setText("value 7")
testing.pump(20)
shown = [r for r in dock.card.rows if not r.isHidden()]
check(0 < len(shown) < 20 and all("value 7" in r.search_text() for r in shown), f"the search narrows the list ({len(shown)} rows)")
check(dock.card.search.placeholderText() == "Search the fields…", "its words")

# ---- a raster gives a values card; an HTML answer is shown safely ----------------------------------------------------
try:
    import numpy as np
    from osgeo import gdal, osr

    gdal.UseExceptions()
    tif = os.path.join(folder, "dem.tif")
    ds = gdal.GetDriverByName("GTiff").Create(tif, 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((29.998, 0.0015, 0, 30.002, 0, -0.001))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.arange(16, dtype="float32").reshape(4, 4) + 100.5)
    ds = None
    raster = QgsRasterLayer(tif, "Elevation")
    QgsProject.instance().addMapLayer(raster)
    canvas.setLayers([raster])
    canvas.refresh()
    testing.pump(30)
    rx, ry = lib.click_at(canvas, 30.0, 30.0)
    release(rx, ry)
    rr = dock.current()
    check(rr is not None and rr.kind == "raster" and rr.fid == -1, "a click on a raster gives a values card")
    check(any(r.label == "Band 1" and r.kind == "number" for r in rr.rows), f"with the band value ({[(r.label, r.text) for r in rr.rows]})")
    check(not dock.buttons["zoom"].isVisibleTo(dock) and not dock.buttons["edit"].isVisibleTo(dock), "no feature actions for a raster")
    check("lonlat" in rr.measures and dock.card.measure_rows, "the click position is shown as coordinates")
    rec_html = records.values_record(raster.id(), "Service", "service", {"Feature info": "<table><tr><td>Zone</td><td><b>A-17</b></td></tr></table><script>x()</script><img src='http://e.example/x.png'>"}, {"contentType": "text/html"}, (30, 30), "EPSG:4326")
    dock.show_results({"records": [rec_html], "refs": [], "click": (30, 30), "crs": "EPSG:4326"})
    testing.pump(60)
    br = dock.card.browser
    check(br is not None and "A-17" in br.toPlainText() and "x()" not in br.toPlainText(), "a service's HTML answer is shown in the safe browser")
    check(br.loadResource(2, __import__("qgis.PyQt.QtCore", fromlist=["QUrl"]).QUrl("http://e.example/x.png")) is None, "the browser loads nothing")
    check(not br.openLinks() and not br.openExternalLinks(), "and opens no link by itself")
except ImportError as e:
    print("SKIP raster:", e)
canvas.setLayers([top, middle, bottom])

# ---- a service that asks over the network: one paint first ----------------------------------------------------------
dock.show_asking()
check(dock.stack.state() == "loading", "'Asking the map service' shows before the blocking call")

# ---- a layer removed while shown ------------------------------------------------------------------------------------
release(x, y)
check(dock.count() == 3, "three again")
QgsProject.instance().removeMapLayer(top.id())
testing.pump(60)
check(dock.count() == 2 and all(r.layer_name != "Top" for r in dock.records), "a removed layer leaves the pager")
check(not dock.banner.isHidden() and "no longer" in dock.banner.text(), "with one line saying so")
QgsProject.instance().removeMapLayer(middle.id())
QgsProject.instance().removeMapLayer(bottom.id())
testing.pump(60)
check(dock.count() == 0 and dock.stack.state() == "empty", "when the last one goes the card closes")
check(dock.preview.band_count() == 0, "and no outline is left on the map")

# ---- show_feature by ids --------------------------------------------------------------------------------------------
extra = overlapping("Extra")
QgsProject.instance().addMapLayer(extra)
fid = next(extra.getFeatures()).id()
check(identify_ui.show_feature(plugin, extra.id(), fid) is True and dock.current().layer_name == "Extra", "show_feature shows one feature by ids")
check(dock.preview.band_count() == 1, "its outline is on the map")
check(identify_ui.show_feature(plugin, "nope", 1) is False and dock.stack.state() == "empty", "a layer that is gone gives the empty page")

# ---- hidden dock clears the outline, shown again brings it back ------------------------------------------------------
identify_ui.show_feature(plugin, extra.id(), fid)
dock.hide()
testing.pump(30)
check(dock.preview.band_count() == 0, "a hidden card leaves no outline on the map")
dock.show()
testing.pump(30)
check(dock.preview.band_count() == 1, "a shown card draws it again")

# ---- memory: no closure, no leak ------------------------------------------------------------------------------------
pkg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins", "biruni", "identify_ui")
try:
    testing.assert_no_closures(pkg)
    check(True, "no lambda, partial or nested function reaches a signal or a timer")
except AssertionError as e:
    check(False, str(e))
for _ in range(20):
    dock.show_feature(extra.id(), fid)
testing.gc_storm(3)
n_cards = len(dock.findChildren(card_mod.Card))
check(n_cards == 1, f"twenty cards in a row leave one card alive ({n_cards})")
n_rows = len(dock.findChildren(textview.FieldRow))
check(n_rows < 40, f"and no pile of rows ({n_rows})")

identify_ui.close(plugin)
testing.gc_storm(3)
check(len(canvas.findChildren(type(tool))) == 0, "after close no tool of ours is left on the canvas")
shutil.rmtree(folder, ignore_errors=True)
QgsProject.instance().clear()
gc.collect()
raise SystemExit(done())
