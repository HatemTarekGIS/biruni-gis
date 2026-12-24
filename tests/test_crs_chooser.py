r"""The chooser and the field: define writes no data file, convert writes a new file and never replaces one, the
out-of-area warning, the engine's list, speed, and the windows with the other parts missing.

Run:  engine\bin\python-qgis.bat tests\test_crs_chooser.py
"""
import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python"), str(ROOT / "tests")]
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsProject,  # noqa: E402
                       QgsField, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType, QTimer, Qt  # noqa: E402
from qgis.PyQt.QtTest import QSignalSpy, QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

import crs_fakes  # noqa: E402
from biruni import crs_ui  # noqa: E402
from biruni.crs import favourites  # noqa: E402
from biruni.crs_ui import convert, facts, field  # noqa: E402
from biruni.crs_ui.chooser import ChooserDialog  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin()
project = QgsProject.instance()
tmp = tempfile.mkdtemp(prefix="crs_chooser_")
cairo = [(630000, 810000), (634000, 812500), (632000, 808000)]


def shapefile(name, crs):
    memory = crs_fakes.point_layer(crs, cairo, name)
    path = os.path.join(tmp, name + ".shp")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    options.fileEncoding = "UTF-8"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, project.transformContext(), options)
    return QgsVectorLayer(path, name, "ogr")


def digest():
    out = {}
    for name in sorted(os.listdir(tmp)):
        path = os.path.join(tmp, name)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                out[name] = hashlib.sha1(f.read()).hexdigest()
    return out


project.setCrs(CRS("EPSG:32636"))
layer = shapefile("parcels", "EPSG:22992")
project.addMapLayer(layer)

# ---- define ---------------------------------------------------------------------------------------------------------
before = digest()
d = ChooserDialog(plugin.mw, None, "define", layer=layer, iface=plugin.iface)
check([c.entry.code for c in d.cards][0] == "EPSG:22992", "the system in use leads")
d.search.setText("Purple Belt")
d.refresh()
d.select("EPSG:22993")
check(d.outside(d.selected) is True and d.ok.text() == "Define anyway" and d.ok.isEnabled(),
      "outside the area: a warning, and the button still works")
check("Outside its area" in d.message.text() and d.map.would_be is not None,
      "the warning says so and the map shows where the data would fall")
d.search.setText("Red Belt")
d.refresh()
d.select("EPSG:22992")
check(d.outside(d.selected) is False and d.ok.text() == "Define the layer with this system" and d.map.would_be is None,
      "inside the area: no warning")
d.search.setText("32636")
d.refresh()
d.apply()
check(d.result_crs is not None and d.result_crs.authid() == "EPSG:32636" and layer.crs().authid() == "EPSG:32636",
      "define sets the system on the layer")
check(digest() == before, "define wrote no data file")
check(QgsApplication.coordinateReferenceSystemRegistry().recentCrs()[0].authid() == "EPSG:32636",
      "the choice is in the engine's recent list")
layer.setCrs(CRS("EPSG:22992"))

# ---- convert --------------------------------------------------------------------------------------------------------
d = ChooserDialog(plugin.mw, None, "define", layer=layer, iface=plugin.iface)
d.tabs["convert"].click()
d.search.setText("32636")
d.refresh()
path = d.path.text()
check(path.startswith(tmp) and path.endswith(".gpkg") and not os.path.exists(path), f"a free new file is proposed")
check("Operation used" in d.note.text() and "Egypt" in d.note.text(), "the operation is named before converting")
check(d.path_row.isVisibleTo(d) and d.ok.text() == "Convert into a new file", "the convert tab")
x, y = 632000, 810000
before = digest()
d.apply()
check(d.result_crs is None and d.converted is not None and d.converted.isValid(), "converted into a new layer")
check(layer.crs().authid() == "EPSG:22992" and all(digest()[k] == v for k, v in before.items()),
      "the source file and its layer are unchanged")
new = d.converted
check(new.crs().authid() == "EPSG:32636" and new.featureCount() == 3 and project.mapLayer(new.id()) is not None,
      "the new layer has the features in the new system")
old_point = next(layer.getFeatures()).geometry().asPoint()
moved = facts.transform_point(layer.crs(), new.crs(), old_point.x(), old_point.y())
new_point = next(new.getFeatures()).geometry().asPoint()
check(abs(new_point.x() - moved[0]) < 0.001 and abs(new_point.y() - moved[1]) < 0.001,
      "written through the project's operation")
with open(path, "rb") as f:
    first = f.read()
try:
    convert.write(layer, CRS("EPSG:4326"), path)
    check(False, "an existing file is refused")
except OSError:
    with open(path, "rb") as f:
        check(f.read() == first, "an existing file is refused and left as it is")
d = ChooserDialog(plugin.mw, None, "convert", layer=layer, iface=plugin.iface)
d.search.setText("32636")
d.refresh()
check(d.path.text() != path and not os.path.exists(d.path.text()), "the next proposal is another free name")
d.path.setText(path)
d._path_typed(path)
d.apply()
check(d.converted is None and "nothing is replaced" in d.message.text(), "the window says why, and stays")
d.close()
check(not [n for n in os.listdir(tmp) if n.startswith(".biruni_convert_")], "no half-written file is left")
memory = crs_fakes.point_layer("EPSG:22992", cairo)
memory.dataProvider().addAttributes([QgsField("fid", QMetaType.Type.QString)])
memory.updateFields()
out, count, _ = convert.write(memory, CRS("EPSG:4326"), os.path.join(tmp, "with fid.gpkg"))
check(out.isValid() and count == 3, "a field called fid does not break the conversion")
nocrs = crs_fakes.point_layer("", cairo)
try:
    convert.write(nocrs, CRS("EPSG:4326"), os.path.join(tmp, "none.gpkg"))
    check(False, "a layer without a system is not converted")
except OSError:
    check(not os.path.exists(os.path.join(tmp, "none.gpkg")), "a layer without a system is not converted")

# ---- a layer without a system ----------------------------------------------------------------------------------------
project.addMapLayer(nocrs)
plugin.iface.canvas.setDestinationCrs(CRS("EPSG:4326"))
plugin.iface.canvas.setExtent(QgsRectangle(31.0, 30.9, 31.4, 31.2))
d = ChooserDialog(plugin.mw, None, "define", layer=nocrs, iface=plugin.iface)
check(not d.tabs["convert"].isEnabled(), "a layer without a system can only be defined")
guessed = [e.code for e in d.guesses()]
check("EPSG:22992" in guessed[:3], f"its raw numbers are guessed ({guessed[:4]})")
d.close()

# ---- the engine's list and the setting -------------------------------------------------------------------------------
asked = []


def fake_dialog(parent=None, current=None, filters=None, title=None):
    asked.append(current)
    return CRS("EPSG:9358")


with patch.object(crs_ui, "engine_dialog", fake_dialog):
    d = ChooserDialog(plugin.mw, CRS("EPSG:4326"), "pick", iface=plugin.iface)
    d.engine_button.click()
    check(len(asked) == 1 and d.result_crs.authid() == "EPSG:9358", "the engine's full list answers for the window")
    asked.clear()
    crs_ui.set_engine_only(True)
    check(crs_ui.choose(plugin.mw, CRS("EPSG:4326")).authid() == "EPSG:9358" and len(asked) == 1,
          "with the setting, every question opens the engine's list")
    crs_ui.set_engine_only(False)
    asked.clear()
    from qgis.gui import QgsCoordinateReferenceSystemProxyModel as Proxy

    crs_ui.choose(plugin.mw, CRS("EPSG:5773"), filters=Proxy.Filter.FilterVertical)
    check(len(asked) == 1, "a question for a height system stays the engine's")
    asked.clear()
    with patch("biruni.crs_ui.chooser.ChooserDialog", side_effect=RuntimeError("broken")):
        check(crs_ui.choose(plugin.mw).authid() == "EPSG:9358" and len(asked) == 1,
              "when the window cannot be made, the engine's list opens")


def reject():
    w = app.activeModalWidget()
    if w is not None:
        seen.append(w)
        w.reject()
    else:
        QTimer.singleShot(50, reject)


# speed: after the first use
seen, times = [], []
for _ in range(3):
    start = time.perf_counter()
    d = ChooserDialog(plugin.mw, CRS("EPSG:22992"), "pick", iface=plugin.iface)
    d.show()
    testing.pump(0)
    times.append(time.perf_counter() - start)
    d.close()
check(times[-1] < 0.5, f"the window opens in {times[-1]:.2f} s after its first use ({[round(t, 2) for t in times]})")
QTimer.singleShot(100, reject)
check(crs_ui.choose(plugin.mw) is None and len(seen) == 1, "cancelled: None")

# keys: type, move, Enter. Enter must press no button (it once opened the engine's list behind the choice)
d = ChooserDialog(plugin.mw, None, "pick", iface=plugin.iface)
d.show()
d.search.setText("Red Belt")
opened = []
d.engine_button.clicked.connect(opened.append)
check(not [b for b in d.findChildren(QPushButton) if b.autoDefault() or b.isDefault()], "no button answers Enter")
QTest.keyClick(d.search, Qt.Key.Key_Return)        # typed and pressed at once: the list is searched first
QTest.keyClick(d.search, Qt.Key.Key_Down)
QTest.keyClick(d.search, Qt.Key.Key_Return)
check(d.result_crs is not None and d.result_crs.authid() == "EPSG:3355", "the keyboard chooses a system")
d = ChooserDialog(plugin.mw, None, "pick", iface=plugin.iface)
for code in favourites.load():
    favourites.toggle(code)
d.show()
d.search.setText("22992")
d.refresh()
d.cards[0].star.click()
testing.pump(20)
check(favourites.is_favourite("EPSG:22992") and d.cards[0].favourite, "the star on a card keeps a favourite")
d.set_place(46.68, 24.71)
check(d.cards and d.cards[0].entry.code in ("EPSG:22992", "EPSG:9358") and
      "EPSG:9358" in [c.entry.code for c in d.cards], "a click on the map lists the systems made for that place")
d.search.setText(CRS("EPSG:32638").toWkt())
d.refresh()
check([c.entry.code for c in d.cards] == ["EPSG:32638"], "a pasted definition becomes a card")
d.close()

# the parts of others missing
with crs_fakes.no_builders():
    d = ChooserDialog(plugin.mw, None, "define", layer=layer, iface=plugin.iface)
    d.show()
    check(d.cards and "Define" in d.ok.text(), "the chooser works without the other parts")
    d.close()

# ---- the field ------------------------------------------------------------------------------------------------------
f = field(plugin.mw, CRS("EPSG:22992"))
spy = QSignalSpy(f.crsChanged)
check(f.crs().authid() == "EPSG:22992", "the field holds its system")
f.setCrs(CRS("EPSG:22992"))
f.setCrs(CRS("EPSG:32636"))
check(len(spy) == 1 and f.crs().authid() == "EPSG:32636", "crsChanged once, when it changes")
with patch.object(crs_ui, "choose", lambda *a, **k: CRS("EPSG:9358")):
    f.button.click()
check(f.crs().authid() == "EPSG:9358" and len(spy) == 2, "the button asks the chooser")
with patch.object(crs_ui, "choose", lambda *a, **k: None):
    f.button.click()
check(f.crs().authid() == "EPSG:9358" and len(spy) == 2, "cancelled: unchanged")
index = next(i for i in range(f.combo.count()) if "32636" in f.combo.itemText(i))
f.combo.activated.emit(index)
check(f.crs().authid() == "EPSG:32636", "the list holds recent systems to pick from")
check(not field().crs().isValid(), "an empty field has no system")

from biruni.crs_ui.mapview import MapView  # noqa: E402

view = MapView()
view.show_state(None, None, [(42.0, 16.0, 48.0, 32.0)], "Saudi Arabia")
west, south, east, north = view._view
check(20 < west < 42 and 48 < east < 70 and south < 16 and north > 32, f"without data the map shows the system's own area: {west:.0f} to {east:.0f}")
view.show_state(None, None, [(-180.0, -90.0, 180.0, 90.0)], "World")
check(view._view[0] == -180.0, "and the world for a system of the whole world")

sys.exit(done())
