r"""See My Map: what the user leaves out never reaches a viewer - layers, columns (also through labels and titles) and
the map outside the chosen part.

Run:  engine\bin\python-qgis.bat tests\test_live_share_scope.py
Pictures of the window:  set BIRUNI_SHOTS=<folder>
"""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsFillSymbol, QgsGeometry,  # noqa: E402
                       QgsMapRendererParallelJob, QgsPalLayerSettings, QgsProject, QgsRectangle, QgsSingleSymbolRenderer,
                       QgsVectorLayer, QgsVectorLayerSimpleLabeling)

app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402

from biruni.live_share.scope import ENTRY, GROUP, Scope, ScopeDialog  # noqa: E402
from biruni.live_share.share import MapService  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what, flush=True)


P = QgsProject.instance()
canvas = QgsMapCanvas()
canvas.resize(400, 400)
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
tree = QgsLayerTreeMapCanvasBridge(P.layerTreeRoot(), canvas)


def squares(name, colour, x0):
    lyr = QgsVectorLayer("Polygon?crs=EPSG:3857&field=number:string&field=owner_name:string", name, "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromRect(QgsRectangle(x0, 0, x0 + 1000, 1000)))
    f.setAttributes(["17", "SECRET"])
    lyr.dataProvider().addFeatures([f])
    lyr.updateExtents()
    lyr.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({"color": colour, "outline_style": "no"})))
    lyr.setDisplayExpression('"owner_name"')
    return P.addMapLayer(lyr)


red, blue = squares("Plots", "#ff0000", 0), squares("Other", "#0000ff", 1000)
for _ in range(10):
    app.processEvents()
canvas.setExtent(QgsRectangle(0, -500, 2000, 1500))


class Server:
    version, stopping = 1, False

    def bump(self):
        pass


VIEW = {"x0": 0, "y0": -500, "x1": 2000, "y1": 1500, "pw": 400, "ph": 400, "d": 1}


class Job:
    cancelled = False

    def __init__(self):
        self.args, self.vid = VIEW, ""

    def finish(self, code, data=b"", *_a):
        self.code, self.data = code, data


def picture(m):
    from qgis.PyQt.QtGui import QImage

    ms = m.map_settings(VIEW)
    rj = QgsMapRendererParallelJob(ms)
    rj.start()
    rj.waitForFinished()
    j = Job()
    m._pack(j, rj.renderedImage(), ms)
    return QImage.fromData(j.data)


def colours(img):
    return img.pixelColor(100, 200).name(), img.pixelColor(300, 200).name()


m = MapService(canvas, Server())
check(m.info()["layers"] and set(m.info()["layers"]) == {"Plots", "Other"}, "no choice: every layer on the map, as before")
check(colours(picture(m)) == ("#ff0000", "#0000ff"), "and both are drawn")
check(len(m.identify(500, 500, 10)["features"][0]["attrs"]) == 2, "and every column shows")

Scope({red.id(): ["number"]}).save()
m = MapService(canvas, Server())
check(m.info()["layers"] == ["Plots"], "a layer that was not chosen is not named")
check(colours(picture(m)) == ("#ff0000", "#ffffff"), "nor drawn")
check(not m.identify(1500, 500, 10)["features"], "nor found by a tap")
got = json.dumps(m.identify(500, 500, 10))
check('"17"' in got and "SECRET" not in got and "owner_name" not in got, "a column left out shows neither in the details nor in the title")
green = squares("Added later", "#00ff00", 0)
for _ in range(10):
    app.processEvents()
check(m.info()["layers"] == ["Plots"] and colours(picture(m))[0] == "#ff0000", "a layer added later stays out")
P.removeMapLayer(green.id())
for _ in range(10):
    app.processEvents()

s = QgsPalLayerSettings()
s.fieldName = "owner_name"
red.setLabeling(QgsVectorLayerSimpleLabeling(s))
red.setLabelsEnabled(True)
m = MapService(canvas, Server())
img = picture(m)
plain = {img.pixelColor(x, y).name() for x in range(5, 195) for y in range(105, 295)}
check(plain == {"#ff0000"}, "a label that shows the column left out is not drawn: %s" % sorted(plain)[:4])
check(red.labelsEnabled(), "the project's own labels stay as they are")
check(len(m.identify(500, 500, 10)["features"]) == 1, "and the feature still answers a tap")
Scope({red.id(): ["number", "owner_name"]}).save()
m.rescope()
img = picture(m)
check(len({img.pixelColor(x, y).name() for x in range(5, 195) for y in range(105, 295)}) > 1, "the label is back when the column is chosen")
red.setLabelsEnabled(False)

Scope(None, [0, 0, 500, 1000]).save()
m = MapService(canvas, Server())
img = picture(m)
check(img.pixelColor(50, 200).name() == "#ff0000" and colours(img)[1] == "#ffffff" and img.pixelColor(150, 200).name() == "#ffffff",
      "outside the chosen part nothing is drawn")
check(m.identify(250, 500, 10)["features"] and not m.identify(700, 500, 10)["features"], "nor found by a tap")
e = m.extent()
check(e[0] >= 0 and e[2] <= 500 and e[1] >= 0 and e[3] <= 1000, "the viewers start inside it")

P.writeEntry(GROUP, ENTRY, "{broken")
check(MapService(canvas, Server()).info()["layers"] == [], "a choice that cannot be read shows nothing, not everything")
P.writeEntry(GROUP, ENTRY, json.dumps({"layers": None, "area": [5, 5, 1, 1]}))
check(MapService(canvas, Server()).info()["layers"] == [], "nor one with an impossible area")

# ---- the window ------------------------------------------------------------------------------------------------
Scope().save()
check(not Scope.load().limited(), "'show everything' leaves no choice behind")
d = ScopeDialog(canvas, [0, 0, 1000, 1000])
top = [d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount())]
plots = next(t for t in top if t.text(0) == "Plots")
ticks = {plots.child(k).data(0, Qt.ItemDataRole.UserRole): plots.child(k).checkState(0) == Qt.CheckState.Checked for k in range(2)}
check(ticks == {"number": True, "owner_name": False}, "a personal column is not ticked at first")
next(t for t in top if t.text(0) == "Other").setCheckState(0, Qt.CheckState.Unchecked)
d.part.setChecked(True)
d._apply()
s = Scope.load()
check(s.layers == {red.id(): ["number"]} and s.area == [0, 0, 1000, 1000], "the choice is kept in the project")
d = ScopeDialog(canvas, [0, 0, 1, 1])
check(d.kept.isChecked() and d.scope().area == [0, 0, 1000, 1000], "opened again, it keeps the part chosen before")
out = os.environ.get("BIRUNI_SHOTS")
if out:
    d.grab().save(os.path.join(out, "scope.png"))
print("ALL PASS" if not fails else f"{fails} FAILED", flush=True)
os._exit(1 if fails else 0)
