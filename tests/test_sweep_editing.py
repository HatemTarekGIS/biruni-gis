"""Editing faults from the review of 2026-12-24 (L03-11, L03-17 to L03-24).

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_editing.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointXY, QgsProject, QgsRectangle, QgsSnappingConfig, QgsTolerance, QgsVectorLayer)
from qgis.PyQt.QtCore import QEvent, QPoint, Qt  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from osgeo import ogr  # noqa: E402
from qgis.gui import QgsAdvancedDigitizingDockWidget, QgsMapCanvas, QgsMapMouseEvent  # noqa: E402
from qgis.PyQt.QtWidgets import QFrame, QMainWindow, QMessageBox  # noqa: E402

from biruni.editing import construct, create_pane, modify_pane, modify_tools as mt, review_save as rs  # noqa: E402
from biruni.editing.review_save_dialog import ReviewDialog  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


CRS = QgsCoordinateReferenceSystem("EPSG:3395")
project = QgsProject.instance()
project.setCrs(CRS)
project.setEllipsoid("NONE")
canvas = QgsMapCanvas()
canvas.setFrameShape(QFrame.Shape.NoFrame)
canvas.resize(800, 800)
canvas.show()
canvas.setDestinationCrs(CRS)
canvas.setExtent(QgsRectangle(0, 0, 100, 100))
cad = QgsAdvancedDigitizingDockWidget(canvas)


def mem(kind, name, wkts=(), fields="field=kind:string"):
    lyr = QgsVectorLayer(f"{kind}?crs=EPSG:3395&{fields}", name, "memory")
    feats = []
    for w in wkts:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt(w))
        feats.append(f)
    if feats:
        lyr.dataProvider().addFeatures(feats)
        lyr.updateExtents()
    project.addMapLayer(lyr)
    return lyr


def added(lyr):
    return list(lyr.editBuffer().addedFeatures().values())


def tool_for(lyr, mode):
    canvas.setLayers([lyr])
    lyr.startEditing()
    t = construct.ConstructTool(canvas, cad, lyr, None, mode, {}, form_opener=lambda l, f: l.addFeature(f))
    canvas.setMapTool(t)
    return t


# ---- L03-17: a typed vertex that was undone ----------------------------------------------------------------------------
lines = mem("LineString", "lines")
t = tool_for(lines, "polyline")
t.click((10, 10))
t.locks = {"L": 5.0, "A": 90.0}
t.click(t.constrain((20, 10)))
check(t.typed == {1}, "a typed side is remembered as typed")
t.handle_key(Qt.Key.Key_Backspace)
t.click((12, 30))
check(t.typed == set(), f"the clicked point that takes its place is not: {t.typed}")

# ---- L03-18: several parts into a single-part layer -----------------------------------------------------------------
single = mem("Polygon", "single")
t = tool_for(single, "polygon")
said = []
t.message.connect(said.append)
t.commit([QgsGeometry.fromWkt("MultiPolygon(((0 0,5 0,5 5,0 0)),((10 10,15 10,15 15,10 10)))")])
check(len(added(single)) == 2 and said, f"each part is a feature of its own: {len(added(single))}, {said}")

# ---- L03-19: the height of a snapped vertex ----------------------------------------------------------------------------
src = mem("LineStringZ", "survey", ["LINESTRING Z (20 20 612.5, 40 20 615)"])
pts = mem("PointZ", "marks")
t = tool_for(pts, "point")
canvas.setLayers([pts, src])
cfg = QgsSnappingConfig()
cfg.setEnabled(True)
cfg.setMode(Qgis.SnappingMode.AllLayers)
cfg.setTypeFlag(Qgis.SnappingType.Vertex | Qgis.SnappingType.Segment)
cfg.setTolerance(12)
cfg.setUnits(QgsTolerance.UnitType.Pixels)
project.setSnappingConfig(cfg)
canvas.snappingUtils().setConfig(cfg)


def click(tool, x, y):
    p = canvas.getCoordinateTransform().transform(QgsPointXY(x, y))
    at = QPoint(round(p.x()), round(p.y()))
    for kind, handler in ((QEvent.Type.MouseMove, tool.canvasMoveEvent),
                          (QEvent.Type.MouseButtonPress, tool.canvasPressEvent),
                          (QEvent.Type.MouseButtonRelease, tool.canvasReleaseEvent)):
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        handler(QgsMapMouseEvent(canvas, kind, at, button, button, Qt.KeyboardModifier.NoModifier))


click(t, 20.2, 20.2)
z = [f.geometry().constGet().z() for f in added(pts)]
check(z == [612.5], f"a point snapped to a 3D vertex takes its height: {z}")
canvas.snappingUtils().setConfig(QgsSnappingConfig())


# ---- the panes --------------------------------------------------------------------------------------------------------
class Bar:
    said = []

    def pushInfo(self, title, text):  # noqa: N802
        self.said.append(text)

    pushSuccess = pushWarning = pushInfo


bar = Bar()
state = {}


class Iface:
    def __init__(self):
        self.mw = QMainWindow()

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return canvas

    def cadDockWidget(self):
        return cad

    def activeLayer(self):
        return state.get("active")

    def messageBar(self):
        return bar


class Theme:
    def tokens(self):
        from biruni.theme import TOKENS

        return TOKENS["light"]

    def is_dark(self):
        return False


class Plugin:
    iface = Iface()
    theme = Theme()
    toolbox = None


# ---- L03-20: what the drawing tool says is shown ----------------------------------------------------------------------
pane = create_pane.open_pane(Plugin())
pane.refresh()
pane.select_template(lines, "lines")
tool = pane.start_tool("polyline")
tool.message.emit("hello from the tool")
check("hello from the tool" in bar.said, "the tool's message reaches the message bar")

# ---- L03-21: a coordinate that cannot be read must not trap the user ---------------------------------------------------
mp = modify_pane.open_pane(Plugin())
polys = mem("Polygon", "polys", ["POLYGON((30 30,40 30,40 40,30 40,30 30))"])
polys.startEditing()
state["active"] = polys
canvas.setLayers([polys])
mp.open_tool("edit_vertices")
polys.selectByIds([1])
mp.selection_changed()
mp.widgets["vertices"].table.item(1, 0).setText("abc")
try:
    mp.go_back()
    check(not mp.in_tool(), "Back leaves the tool")
except mt.Refusal as ex:
    check(False, f"Back leaves the tool ({ex.message})")

# ---- L03-22: a refusal on the second layer ----------------------------------------------------------------------------
a = mem("Polygon", "a", ["POLYGON((0 0,1 0,1 1,0 0))"])
b = mem("Polygon", "b", ["POLYGON((0 0,1 0,1 1,0 0))"])
a.startEditing()
b.startEditing()
out = mt.Outcome()
out.edit(a).attrs[1] = {0: "changed"}
out.edit(b).attrs[1] = {99: "no such field"}
ctx = mt.Context(canvas, {}, None, None)
try:
    mt.write(out, "Test", ctx)
    check(False, "the second layer refuses")
except mt.Refusal:
    check(a.getFeature(1)["kind"] != "changed" and not a.isModified(), "nothing changed is then true of the first too")

# ---- L03-23: splitting an arc says it became straight segments ---------------------------------------------------------
curved = mem("CompoundCurve", "arcs", ["CompoundCurve(CircularString(10 60,20 70,30 60))"])
curved.startEditing()
state["active"] = curved
canvas.setLayers([curved])
mp.open_tool("split_sketch")
curved.selectByIds([1])
mp.selection_changed()
n = mp.apply({"line": QgsGeometry.fromWkt("LineString(20 50,20 80)")})
text = mp.strips.text() if hasattr(mp.strips, "text") else " ".join(
    w.text() for w in mp.strips.findChildren(__import__("qgis").PyQt.QtWidgets.QLabel))
check(n and "segments" in text, f"the split says the arcs became segments: {n} {text!r}")

# ---- L03-24: the review window ----------------------------------------------------------------------------------------
r = mem("Point", "review", ["Point(1 1)", "Point(2 2)"])
r.startEditing()
r.changeAttributeValue(1, 0, "x")
dlg = ReviewDialog(None, [r])
dlg.tree.topLevelItem(0).child(0).setCheckState(0, Qt.CheckState.Unchecked)
check(not dlg.save_btn.isEnabled(), "nothing ticked and kept: nothing to save")
dlg.rest.setCurrentIndex(1)
check(dlg.save_btn.isEnabled(), "choosing to discard enables Save at once")
QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.No
dlg.save()
check(r.isModified(), "discarding asks first, and 'no' keeps the edit")

# ---- L03-11: a save that is refused half way ---------------------------------------------------------------------------
path = os.path.join(tempfile.mkdtemp(), "u.gpkg")
ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
lyr = ds.CreateLayer("u", None, ogr.wkbPoint)
code = ogr.FieldDefn("code", ogr.OFTString)
code.SetUnique(True)
lyr.CreateField(code)
lyr.CreateField(ogr.FieldDefn("note", ogr.OFTString))
for c in "abc":
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("code", c)
    f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(1 1)"))
    lyr.CreateFeature(f)
ds = None
for keep_all in (True, False):
    u = QgsVectorLayer(f"{path}|layername=u", "u", "ogr")
    project.addMapLayer(u)
    u.startEditing()
    u.changeAttributeValue(1, u.fields().indexOf("note"), f"changed {keep_all}")
    u.changeAttributeValue(3, u.fields().indexOf("note"), "left out")
    new = QgsFeature(u.fields())
    new["code"] = "a"
    new.setGeometry(QgsGeometry.fromWkt("Point(2 2)"))
    u.addFeature(new)
    keys = {c.key for c in rs.changes(u) if keep_all or not (c.kind == "attributes" and c.fid == 3)}
    try:
        rs.save(u, keys)
        check(False, "a duplicate code is refused")
    except rs.SaveRefused as e:
        stored = u.dataProvider().getFeature(1) if hasattr(u.dataProvider(), "getFeature") else next(
            f for f in u.dataProvider().getFeatures() if f.id() == 1)
        check(stored["note"] == f"changed {keep_all}" and "nothing was saved" not in str(e) and "1" in str(e),
              f"part was saved and the message says so: {e}")
    left = rs.changes(u)
    check(len([c for c in left if c.kind == "add"]) == 1 and not [c for c in left if c.fid == 1],
          f"what was not saved is still there, once: {[(c.kind, c.fid) for c in left]}")
    u.rollBack()
    project.removeMapLayer(u.id())

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
