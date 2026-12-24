r"""Review 12-24, phase 4: L03-05, L03-06, L19-05, L29-04, L29-06, D-17, L14-16, L22-15.

Run:  engine\bin\python-qgis.bat tests\test_phase4_tools.py        (offscreen only)

Ground sizes are checked with geographiclib's geodesic through pyproj.
"""
import os
import sys
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()

from pyproj import Geod  # noqa: E402
from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsAdvancedDigitizingDockWidget, QgsMapToolPan  # noqa: E402

from biruni import select_ui  # noqa: E402
from biruni.editing import create_pane, modify_pane  # noqa: E402
from biruni.select_ui import engine  # noqa: E402
from biruni.ui_kit import sources  # noqa: E402

GEOD = Geod(ellps="WGS84")
proj = QgsProject.instance()
proj.setEllipsoid("EPSG:7030")
plugin = testing.FakePlugin("light")
plugin.mw.resize(1100, 900)
plugin.mw.show()
canvas = plugin.iface.mapCanvas()
cad = QgsAdvancedDigitizingDockWidget(canvas)
_active = [None]
plugin.iface.cadDockWidget = lambda: cad
plugin.iface.activeLayer = lambda: _active[0]
plugin.iface.setActiveLayer = lambda lyr: _active.__setitem__(0, lyr)
CRS = QgsCoordinateReferenceSystem


def use(code):
    proj.setCrs(CRS(code))
    canvas.setDestinationCrs(CRS(code))


def make(kind, wkts, code, fields="field=n:integer", name=None):
    lyr = QgsVectorLayer(f"{kind}?crs={code}&{fields}", name or kind, "memory")
    feats = []
    for i, w in enumerate(wkts):
        f = QgsFeature(lyr.fields())
        f.setAttributes([i] + [None] * (lyr.fields().count() - 1))
        f.setGeometry(QgsGeometry.fromWkt(w))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    proj.addMapLayer(lyr)
    return lyr


def sq(x0, y0, x1, y1):
    return f"POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))"


def part(name):
    print(f"---- {name}")


def attempt(name, fn):
    part(name)
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - on the old code a part may not even run
        check(False, f"{name}: {type(e).__name__}: {e}")
    _active[0] = None
    proj.removeAllMapLayers()
    testing.pump(50)


# ---- L03-05: a layer comes or goes while drawing -------------------------------------------------------------------
def l03_05():
    use("EPSG:32638")
    canvas.setExtent(QgsRectangle(700000, 2700000, 700100, 2700100))
    lyr = make("LineString", [], "EPSG:32638", name="Roads")
    pane = create_pane.open_pane(plugin)
    testing.pump(50)
    pane.select_template(lyr, "Roads")
    tool = pane.start_tool("polyline")
    for p in ((700010, 2700010), (700030, 2700010), (700030, 2700030)):
        tool.click(p)
    other = make("Point", [], "EPSG:32638", name="Photo")
    testing.pump(100)
    check(pane.tool is tool and canvas.mapTool() is tool and len(tool.verts) == 3,
          "a layer added: the same tool, the three vertices are kept")
    check(pane.tool_buttons["polyline"].isChecked(), "... and its button stays down")
    pan = QgsMapToolPan(canvas)
    canvas.setMapTool(pan)
    verts = list(tool.verts) if pane.tool is tool else []
    proj.removeMapLayer(other.id())
    testing.pump(100)
    check(canvas.mapTool() is pan, "a layer removed while panning: the map tool is not taken back")
    check(pane.tool is tool and len(verts) >= 0, "... and the drawing tool is still the same one")
    canvas.setMapTool(pane.tool)
    proj.removeMapLayer(lyr.id())
    testing.pump(100)
    check(pane.tool is None, "the layer being drawn on is removed: the tool is put away")
    create_pane.close_pane(plugin)


# ---- L03-06: selected before the tool was opened --------------------------------------------------------------------
def l03_06():
    use("EPSG:32638")
    lyr = make("Polygon", [sq(700000, 2700000, 700010, 2700010), sq(700010, 2700000, 700020, 2700010)],
               "EPSG:32638", "field=n:integer&field=owner:string", "Lots")
    lyr.selectAll()
    plugin.iface.setActiveLayer(lyr)
    pane = modify_pane.open_pane(plugin)
    testing.pump(50)
    pane.open_tool("change_values")
    check(pane.widgets["field"].count() == 2, f"Change values lists the fields: {pane.widgets['field'].count()}")
    pane.open_tool("merge")
    check(pane.widgets["main"].count() == 2 and pane.widgets["rules"].rowCount() == 2,
          f"Merge lists {pane.widgets['main'].count()} features and {pane.widgets['rules'].rowCount()} fields")
    lyr.selectByIds([1])
    testing.pump(150)
    pane.open_tool("edit_vertices")
    check(pane.widgets["vertices"].table.rowCount() >= 4, "Edit vertices lists the vertices")
    modify_pane.close_pane(plugin)


# ---- L19-05: the astrolabe in Web Mercator ---------------------------------------------------------------------------
def l19_05():
    from qgis.core import QgsCoordinateTransform, QgsPointXY

    from biruni.astrolabe import layers

    for code in ("EPSG:3857", "EPSG:4326", "EPSG:32638", "EPSG:2227"):
        use(code)
        place = (-121.5, 38.5) if code == "EPSG:2227" else (46.7, 24.7)
        wgs = CRS("EPSG:4326")
        c = QgsCoordinateTransform(wgs, CRS(code), proj).transform(QgsPointXY(*place))
        half = 0.01 if code == "EPSG:4326" else 1000
        canvas.setExtent(QgsRectangle(c.x() - half, c.y() - half, c.x() + half, c.y() + half))
        work = layers.work_crs(proj, canvas)
        mid = QgsCoordinateTransform(CRS(code), work, proj).transform(c)
        ring = QgsGeometry.fromPointXY(mid).buffer(100.0, 16)
        ring.transform(QgsCoordinateTransform(work, wgs, proj))
        d = [GEOD.inv(*place, v.x(), v.y())[2] for v in ring.vertices()]
        check(max(abs(x - 100) for x in d) < 0.15, f"{code}: a 100 m buffer is {min(d):.2f}..{max(d):.2f} m")


# ---- L29-04 and L29-06: the Select window ----------------------------------------------------------------------------
def wait_count(d, limit=20.0):
    t0 = time.perf_counter()
    testing.pump(0)
    while time.perf_counter() - t0 < limit:
        testing.pump(20)
        if d._fresh and not d._jobs.busy():
            return True
    return False


def l29_04():
    use("EPSG:32638")
    roads = make("LineString", [f"LINESTRING({x} 5,{x + 2} 5)" for x in (704, 744, 784)], "EPSG:32638", name="Roads")
    parcels = make("Polygon", [sq(x, 0, x + 10, 10) for x in (700, 740, 780)], "EPSG:32638", name="Parcels")
    canvas.setLayers([roads, parcels])
    canvas.setExtent(QgsRectangle(690, -20, 800, 30))
    roads.selectByIds([1])
    dock = select_ui.open(plugin, "location", parcels.id())
    testing.pump(50)
    dock._reference_chosen(roads.id())
    dock._relation_chosen("intersect")
    dock._only_selected(True)
    check(wait_count(dock) and sorted(dock._ids) == [1], "only the selected road: parcel 1")
    roads.selectByIds([3])
    testing.pump(5)
    check(not dock.select_btn.isEnabled() or sorted(dock._ids) == [3], "another road: Select is not armed with parcel 1")
    check(wait_count(dock) and sorted(dock._ids) == [3], f"... and the count is made again: {list(dock._ids or [])}")

    # edits of either layer
    parcels.startEditing()
    parcels.changeGeometry(1, QgsGeometry.fromWkt(sq(783, 0, 793, 10)))
    testing.pump(5)
    check(not dock._fresh, "a target edit: the old count is not armed")
    check(wait_count(dock) and sorted(dock._ids) == [1, 3], f"... counted again: {list(dock._ids or [])}")
    parcels.rollBack()
    wait_count(dock)
    roads.startEditing()
    roads.changeGeometry(3, QgsGeometry.fromWkt("LINESTRING(744 5,746 5)"))
    testing.pump(5)
    check(wait_count(dock) and sorted(dock._ids) == [2], f"a reference edit: {list(dock._ids or [])}")
    roads.rollBack()

    # only what is in view, with the picture of the matches off
    dock._only_selected(False)
    dock.show_map.setChecked(False)
    canvas.setExtent(QgsRectangle(695, -5, 715, 15))
    dock._in_view(True)
    check(wait_count(dock) and sorted(dock._ids) == [1], f"in view: parcel 1 ({list(dock._ids or [])})")
    canvas.setExtent(QgsRectangle(775, -5, 795, 15))
    testing.pump(5)
    check(not dock.select_btn.isEnabled(), "the view moved: Select waits")
    check(wait_count(dock) and sorted(dock._ids) == [3], f"... then parcel 3: {list(dock._ids or [])}")
    dock.shutdown()


def l29_06():
    use("EPSG:4326")
    lyr = make("Polygon", [sq(46.7, 24.7, 46.71, 24.71), sq(46.8, 24.7, 46.80001, 24.70001)], "EPSG:4326")
    area = abs(GEOD.polygon_area_perimeter([46.7, 46.71, 46.71, 46.7], [24.7, 24.7, 24.71, 24.71])[0])
    ids, _ = engine.matching_ids(sources.snapshot(lyr), "$area > 1000")
    check(ids == {1}, f"$area in square metres on a layer in degrees ({area:,.0f} m²): {ids}")
    ids, _ = engine.matching_ids(sources.snapshot(lyr), f"abs($area - {area}) < {area * 0.001}")
    check(ids == {1}, "... and it is the ground area")
    from biruni import selection_sets

    ids = selection_sets.set_ids(lyr, {"expression": "$area > 1000 AND @layer_name = 'Polygon'"})
    check(ids == {1}, f"a saved set made of an expression: {ids}")
    canvas.setLayers([lyr])
    dock = select_ui.open(plugin, "data", lyr.id())
    testing.pump(50)
    dock._expression_edited("$area > 1000 AND @layer_name = 'Polygon'")
    check(wait_count(dock) and sorted(dock._ids) == [1], f"the window, in its worker: {list(dock._ids or [])}")
    dock.shutdown()


# ---- D-17, L14-16, L22-15 -----------------------------------------------------------------------------------------
def d_17():
    from biruni.insight import common, learned

    for code, box, step in (("EPSG:4326", (46.7, 30.0), 0.001), ("EPSG:3857", (5200000.0, 3500000.0), 100.0)):
        x, y = box
        lyr = make("Polygon", [sq(x + i * step * 2, y, x + i * step * 2 + step, y + step) for i in range(80)]
                   + [sq(x + step / 2, y, x + step * 1.5, y + step)], code)
        snap = common.Snapshot(lyr)
        rules = learned._mine_overlaps(snap)
        said = [float(str(e[2]["area"]).replace(",", "")) for e in rules[0].exceptions] if rules else []
        from qgis.core import QgsCoordinateTransform

        over = QgsGeometry.fromWkt(sq(x + step / 2, y, x + step, y + step))
        over.transform(QgsCoordinateTransform(CRS(code), CRS("EPSG:4326"), proj))
        pts = list(over.vertices())
        want = abs(GEOD.polygon_area_perimeter([p.x() for p in pts], [p.y() for p in pts])[0])
        check(said and abs(said[0] - want) <= want * 0.002, f"{code}: overlap {said[:1]} m², ground {want:,.1f}")


def l14_16():
    from biruni.team import hub

    for code, (x, y), side in (("EPSG:4326", (46.7, 24.7), 0.0001), ("EPSG:32638", (670000, 2730000), 10.0),
                               ("EPSG:3857", (5200000, 2840000), 10.0)):
        lyr = make("Polygon", [sq(x, y, x + side, y + side), sq(x + side * 3, y, x + side * 4, y + side)], code)
        states = {f.id(): {"g": bytes(f.geometry().asWkb()).hex()} for f in lyr.getFeatures()}
        batch = types.SimpleNamespace(state=lambda key, fid: states.get(fid))
        me = types.SimpleNamespace(_log_error=lambda m: print(m))
        moved = QgsGeometry.fromWkt(sq(x + side * 3.5, y, x + side * 4.5, y + side))
        said = hub.Hub._topo_check(me, lyr, 1, bytes(moved.asWkb()).hex(), batch, "k")
        check(said == "topology: overlap detected", f"{code}: half a parcel over its neighbour is reported: {said!r}")
        apart = QgsGeometry.fromWkt(sq(x + side * 6, y, x + side * 7, y + side))
        check(hub.Hub._topo_check(me, lyr, 1, bytes(apart.asWkb()).hex(), batch, "k") == "", f"{code}: apart: nothing")


def l22_15():
    from biruni.geoai import ui

    for code, (x, y), side in (("EPSG:4326", (46.7, 24.0), 0.0002), ("EPSG:3857", (5200000, 2750000), 20.0)):
        lyr = make("Polygon", [], code)
        said = []
        shape = QgsGeometry.fromWkt(sq(x, y, x + side, y + side))
        me = types.SimpleNamespace(
            image_layer=lambda: lyr, raw=shape, mode=types.SimpleNamespace(currentData=lambda: "as is"),
            tool=types.SimpleNamespace(show=lambda *a: None), points=[], score=0.9, say=said.append,
            _segmenter=lambda: types.SimpleNamespace(last_encode=1.0, last_decode=0.1))
        cls = next(c for c in vars(ui).values() if isinstance(c, type) and "accept_shape" in vars(c))
        cls.refresh(me)
        g = QgsGeometry(shape)
        from qgis.core import QgsCoordinateTransform

        g.transform(QgsCoordinateTransform(CRS(code), CRS("EPSG:4326"), proj))
        pts = list(g.vertices())
        want = abs(GEOD.polygon_area_perimeter([p.x() for p in pts], [p.y() for p in pts])[0])
        got = float(said[-1].split("m²")[0].split()[-1].replace(",", ""))
        check(abs(got - want) <= want * 0.002, f"{code}: the found shape is said as {got} m², ground {want:.1f}")


for name, fn in (("L03-05", l03_05), ("L03-06", l03_06), ("L19-05", l19_05), ("L29-04", l29_04), ("L29-06", l29_06),
                 ("D-17", d_17), ("L14-16", l14_16), ("L22-15", l22_15)):
    attempt(name, fn)

done()
