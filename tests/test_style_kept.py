"""Biruni symbols stay in saved maps, and a colour change can be taken back.

Run:  engine\\bin\\python-qgis.bat tests\\test_style_kept.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from qgis.core import (QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsFillSymbol,  # noqa: E402
                       QgsGeometry, QgsGraduatedSymbolRenderer, QgsMapRendererParallelJob, QgsMapSettings,
                       QgsMarkerSymbol, QgsPointXY, QgsProject, QgsRendererRange, QgsSingleSymbolRenderer, QgsStyle,
                       QgsSvgMarkerSymbolLayer, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

app = QgsApplication([], True)
app.initQgis()
from biruni.map_studio import symbols as sy  # noqa: E402

OUT = os.environ.get("BIRUNI_TEST_PNG", tempfile.mkdtemp())
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


P = QgsProject.instance()
work = tempfile.mkdtemp()


def points(name, path=None, fields="field=n:integer"):
    lyr = QgsVectorLayer(f"Point?crs=EPSG:32638&{fields}", name, "memory")
    feats = []
    for i in range(3):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(600000 + i * 100, 2700000)))
        f.setAttributes([i])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    if path:
        opt = QgsVectorFileWriter.SaveVectorOptions()
        opt.layerName = name
        QgsVectorFileWriter.writeAsVectorFormatV3(lyr, path, P.transformContext(), opt)
        lyr = QgsVectorLayer(path, name, "ogr")
    lyr.updateExtents()
    return lyr


def render(layer, name):
    ms = QgsMapSettings()
    ms.setLayers([layer])
    ms.setDestinationCrs(layer.crs())
    ms.setExtent(layer.extent().buffered(80))
    ms.setOutputSize(QSize(400, 160))
    ms.setBackgroundColor(QColor("white"))
    job = QgsMapRendererParallelJob(ms)
    job.start()
    job.waitForFinished()
    img = job.renderedImage()
    img.save(os.path.join(OUT, name + ".png"))
    return img


def old_marker(file):
    """A marker as Biruni 0.6.5 and earlier made it: the file's full path inside its own version folder."""
    layer = QgsSvgMarkerSymbolLayer(file, 8)
    layer.setFillColor(QColor("#2E8B57"))
    layer.setStrokeColor(QColor("#FFFFFF"))
    sym = QgsMarkerSymbol()
    sym.changeSymbolLayer(0, layer)
    return sym


# ---- a map saved by an earlier version (L24-04) -----------------------------------------------------------------
sy.generate()
old = os.path.join(work, "updates", "0.5.7", "biruni", "resources", "symbols", "poi")
os.makedirs(old)
shutil.copy(sy.path("mosque"), old)
kept = os.path.join(old, "mosque.svg")
layer = points("mosques", os.path.join(work, "m.gpkg"))
layer.setRenderer(QgsSingleSymbolRenderer(old_marker(kept)))
good = render(layer, "symbol_before")
P.addMapLayer(layer)
project = os.path.join(work, "old.qgz")
check(P.write(project), "a project of the earlier form is written")
P.clear()
shutil.rmtree(os.path.join(work, "updates"))  # two updates later

undo = sy.install()
check(P.read(project), "it opens")
layer = P.mapLayersByName("mosques")[0]
path = layer.renderer().symbol().symbolLayer(0).path()
check(path.startswith("base64:"), f"the symbol came back as its own drawing ({path[:60]})")
img = render(layer, "symbol_after")
check(img == good, "and draws as it did")
moved = os.path.join(work, "moved.qgz")
P.write(moved)
P.clear()
undo()
P.read(moved)  # without Biruni at all, as on another PC
img = render(P.mapLayersByName("mosques")[0], "symbol_moved")
check(img == good, "once saved again it needs no file and no Biruni")
P.clear()

sym = sy.marker("mosque", 8, "#2E8B57", "#FFFFFF")
check(sym.symbolLayer(0).path().startswith("base64:"), "new markers carry their drawing")
check(sy.repair_path("C:/data/roads.shp") == "C:/data/roads.shp" and
      sy.repair_path("C:/mine/symbols/mosque.svg") == "C:/mine/symbols/mosque.svg", "other paths are not touched")
seen, real = [], sy.embedded
sy.embedded = lambda i, file=None: seen.append(file) or real(i)
for far in ("//evil.example/s/biruni/resources/symbols/poi/mosque.svg", r"\\evil.example\s\biruni\resources\symbols\poi\mosque.svg"):
    check(sy.repair_path(far).startswith("base64:"), "a symbol path on another computer gets the drawing of this one")
check(seen == [None, None], "and that computer is never asked")
sy.embedded = real

style = QgsStyle()
style.createMemoryDatabase()
style.addSymbol("Biruni - Mosque", old_marker(os.path.join(old, "mosque.svg")), True)
style.tagSymbol(QgsStyle.StyleEntity.SymbolEntity, "Biruni - Mosque", ["Biruni", "Places"])
check(sy.repair_style(style) == 1 and style.symbol("Biruni - Mosque").symbolLayer(0).path().startswith("base64:")
      and "Places" in style.tagsOfSymbol(QgsStyle.StyleEntity.SymbolEntity, "Biruni - Mosque"),
      "the symbol library is mended too")

# ---- symbols by scale keeps every class (L24-14) ----------------------------------------------------------------
pts = points("wells")
ranges = [QgsRendererRange(i, i + 1, QgsMarkerSymbol.createSimple({"color": c}), c)
          for i, c in enumerate(("#ff0000", "#00ff00", "#0000ff"))]
pts.setRenderer(QgsGraduatedSymbolRenderer("n", ranges))
sy.scale_dependent(pts)
near = pts.renderer().rootRule().children()[1]
check(len(near.children()) == 3 or len(near.children()) == 1 and len(near.children()[0].children()) == 3,
      f"every class of a graduated layer stays ({len(near.children())})")

# ---- a colour change can be taken back (L24-14) -----------------------------------------------------------------
from biruni.map_studio import themes  # noqa: E402

land = QgsVectorLayer("Polygon?crs=EPSG:32638&field=kind:string", "land", "memory")
land.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({"color": "#123456"})))
P.addMapLayer(land)
background = P.backgroundColor().name()
snap = themes.snapshot([land], P)
themes.apply_theme([land], "bw", project=P)
check(land.renderer().symbol().color().name() != "#123456", "a theme changes the layer")
themes.restore(snap, P)
check(land.renderer().symbol().color().name() == "#123456" and P.backgroundColor().name() == background
      and themes.current_theme(land) is None, "and it can be taken back")

from biruni.map_studio import studio_dialog  # noqa: E402

dlg = studio_dialog.StudioDialog(None)
if dlg.theme is not None:
    check(not dlg.undo_btn.isEnabled(), "nothing to undo at first")
    dlg.theme.setCurrentIndex(1)
    dlg.apply_theme()
    check(dlg.undo_btn.isEnabled() and land.renderer().symbol().color().name() != "#123456", "Apply enables Undo")
    dlg.undo_colours()
    check(not dlg.undo_btn.isEnabled() and land.renderer().symbol().color().name() == "#123456", "Undo puts it back")

# the one-click tools offer the same way back
from types import SimpleNamespace  # noqa: E402

from biruni.map_studio import tools_ui  # noqa: E402
from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

bar = QgsMessageBar()
wells = points("wells2")
wells.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({"color": "#abcdef"})))
P.addMapLayer(wells)
plugin = SimpleNamespace(iface=SimpleNamespace(messageBar=lambda: bar, activeLayer=lambda: wells), mw=None)
tools_ui.symbols_by_scale(plugin)
undo_buttons = [b for b in bar.findChildren(QPushButton) if b.text() == "Undo"]
print("    ", wells.renderer().type(), [i.text() for i in bar.items()] if hasattr(bar, "items") else "", [b.text() for b in bar.findChildren(QPushButton)])
check(wells.renderer().type() == "RuleRenderer" and len(undo_buttons) == 1, "«Symbols by scale» offers Undo")
if undo_buttons:
    undo_buttons[0].click()
check(wells.renderer().type() == "singleSymbol" and wells.renderer().symbol().color().name() == "#abcdef",
      "and Undo brings the own symbol back")

print("pictures in", OUT)
print("ALL PASS" if not failures else f"{len(failures)} FAILURE(S)")
sys.stdout.flush()
os._exit(1 if failures else 0)
