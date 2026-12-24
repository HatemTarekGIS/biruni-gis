"""The portal and visitor parts of test_published_fields.py (files of another lane: in other_files.patch).

Run:  engine\bin\python-qgis.bat tests\test_published_other.py
"""
import json
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtWidgets import QDialog, QMessageBox

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))
app = QgsApplication([], True)
app.initQgis()
from biruni import i18n  # noqa: E402

i18n._lang = "en"
from biruni.dashboard import accounts, data, model  # noqa: E402
from biruni.portal import dialog as portal  # noqa: E402
from biruni.share import columns  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", what)


prj = QgsProject.instance()


def layer(name, col):
    lyr = QgsVectorLayer(f"Point?crs=EPSG:4326&field=use:string&field={col}:string", name, "memory")
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt("POINT(39 21)"))
    f.setAttributes(["house", "ZQMARK1"])
    lyr.dataProvider().addFeatures([f])
    lyr.updateExtents()
    return prj.addMapLayer(lyr)


lyr = layer("plots", "secret")
columns.set_marks(lyr, {"secret": True})
tmp = tempfile.mkdtemp()
said, copies = [], []
QMessageBox.information = staticmethod(lambda _p, _t, text: said.append(text))


class Stand(QDialog):
    plugin = type("P", (), {"iface": type("I", (), {"activeLayer": staticmethod(lambda: lyr)})})

    def _need(self):
        return True

    def _add_file(self, path):
        copies.append(shutil.copy(path, tmp))

    def _warn(self, text):
        said.append(text)


portal.PortalDialog._add_layer(Stand())
raw = open(copies[0], "rb").read() if copies else b""
check(b"house" in raw and b"ZQMARK1" not in raw, "portal: the marked column is not in the file that is signed")
check(any("secret" in t for t in said), "and the user is told it was left out")

first = layer("a", "kind")
D = model.blank("V")


def widget(layers):
    return {"id": "m", "type": "map", "source": "s1", "x": 0, "y": 0, "w": 3, "h": 2, "options": {"layers": layers}}


D.update({"id": "dv", "sources": {"s1": {"layer": first.id()}},
          "widgets": [widget([{"source": "s1", "popup": ["use"]}])]})
accounts.set_visitor("dv", True, project=prj, definition=D)
late = layer("late", "mobile_x")
D["sources"]["s2"] = {"layer": late.id()}
D["widgets"] = [widget([{"source": "s1", "popup": ["use"]}, {"source": "s2", "popup": ["mobile_x"]}])]
model.save(prj, D)
_text, card = accounts.visitor_card("dv", prj)
got = json.dumps(data.Computer(D, prj).compute(card=card), default=str)
check('"geojson"' in got and "ZQMARK1" not in got, "a visitor sees nothing of a layer added after the access was saved")
accounts.set_visitor("dv", True, hide=["use"], project=prj, definition=D)
check(accounts.visitor_card("dv", prj)[1]["hide"] == ["use"], "a list chosen on purpose stays as it is")
prj.clear()
print("FAILED" if bad else "ok", bad)
sys.stdout.flush()
os._exit(1 if bad else 0)
