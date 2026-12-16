"""What leaves the office: only the chosen columns, and columns that look personal only when the user chooses them."""
import json
import os
import re
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import (QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsGeometry, QgsPalLayerSettings,
                       QgsProject, QgsRendererCategory, QgsSymbol, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QMainWindow, QMessageBox

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))
app = QgsApplication([], True)
app.initQgis()
from biruni import i18n  # noqa: E402

i18n._lang = "en"
from biruni.map_studio import thematic  # noqa: E402
from biruni.mapservice.dialog import MapServiceDialog  # noqa: E402
from biruni.share import webmap_dialog as wd  # noqa: E402
from biruni.share.widgets import LayerColumns  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", what)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


tmp = tempfile.mkdtemp(prefix="biruni_cols_")
lyr = QgsVectorLayer("Polygon?crs=EPSG:32636&field=use:string&field=owner:string&field=contact:string", "plots", "memory")
for i in range(3):
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({330000 + i * 20} 3320000,{330010 + i * 20} 3320000,"
                                      f"{330010 + i * 20} 3320010,{330000 + i * 20} 3320000))"))
    f.setAttributes([["house", "shop", "house"][i], f"SECRETNAME{i}", f"01000000{i}00"])
    lyr.dataProvider().addFeatures([f])
lyr.updateExtents()
st = QgsPalLayerSettings()
st.fieldName = "owner"
lyr.setLabeling(QgsVectorLayerSimpleLabeling(st))
lyr.setLabelsEnabled(True)
lyr.setRenderer(QgsCategorizedSymbolRenderer("owner", [
    QgsRendererCategory(f"SECRETNAME{i}", QgsSymbol.defaultSymbol(lyr.geometryType()), f"SECRETNAME{i}") for i in range(3)]))
QgsProject.instance().addMapLayer(lyr)

pick = LayerColumns()
check(pick.fields() == {lyr.id(): ["use"]}, f"the name and the phone numbers are not chosen at first ({pick.fields()})")
check(pick.hidden() == {lyr.id(): ["owner", "contact"]} and pick.personal() == 0, "they are listed as hidden")
pick.topLevelItem(0).child(1).setCheckState(0, Qt.CheckState.Checked)
check(pick.fields()[lyr.id()] == ["use", "owner"] and pick.personal() == 1, "the user can choose one, and it is counted")
pick.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
check(pick.fields() == {} and pick.selected_layers() == [], "a layer switched off gives nothing")
other = LayerColumns(checked=[])
check(other.topLevelItem(0).childCount() == 0, "the columns of a layer that is not chosen are not read")
other.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
check(other.fields() == {lyr.id(): ["use"]}, "they are read when it is chosen")


class Plugin:
    class iface:  # noqa: N801
        window = QMainWindow()
        mainWindow = staticmethod(lambda: Plugin.iface.window)  # noqa: N815

        class bar:  # noqa: N801
            pushSuccess = staticmethod(lambda *a: None)  # noqa: N815
        messageBar = staticmethod(lambda: Plugin.iface.bar)  # noqa: N815


said = []
QMessageBox.information = staticmethod(lambda *a: said.append(a[2]))
QMessageBox.question = staticmethod(lambda *a, **k: said.append(a[2]) or QMessageBox.StandardButton.No)
QMessageBox.critical = staticmethod(lambda *a: said.append("ERROR " + a[2]))
wd.QDesktopServices.openUrl = staticmethod(lambda *a: None)

d = wd.WebMapDialog(Plugin)
check([w for w in d.findChildren(wd.ColumnsWarning)][0].isHidden(), "no warning while nothing personal is chosen")
d.layers.topLevelItem(0).child(2).setCheckState(0, Qt.CheckState.Checked)
check(not d.findChildren(wd.ColumnsWarning)[0].isHidden(), "the warning comes with a personal column")
d.layers.topLevelItem(0).child(2).setCheckState(0, Qt.CheckState.Unchecked)
d.out.edit.setText(os.path.join(tmp, "map.html"))
d._run()
page = read(os.path.join(tmp, "map.html"))
data = json.loads(re.search(r'id="biruni-data">(.*?)</script>', page, re.S).group(1).replace("<\\/", "</"))
check("SECRETNAME" not in page and "01000000" not in page, "web map: no name or number anywhere, also not in labels or legend")
check(data["layers"][0]["fields"] == ["use"] and len(data["layers"][0]["geojson"]["features"]) == 3, "web map: the rest is there")
check(len(said) == 1 and "labels" in said[0] and "legend" in said[0], f"the user is told what was left out {said}")

said.clear()
d = wd.KmzDialog(Plugin)
d.out.edit.setText(os.path.join(tmp, "map.kmz"))
d._run()
with zipfile.ZipFile(os.path.join(tmp, "map.kmz")) as z:
    kml = "".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".kml"))
check("SECRETNAME" not in kml and "01000000" not in kml and "house" in kml, "KMZ: the same")
check(len(said) == 1, "KMZ: the user is told")

said.clear()
d = wd.SiteDialog(Plugin, [lyr.id()])
site = os.path.join(tmp, "site")
d.out.edit.setText(site)
d._run()
blob = read(os.path.join(site, "index.html"))
check("SECRETNAME" not in blob and "house" in blob and not any(s.startswith("ERROR") for s in said), f"website: the same {said}")

LOGIN = QgsApplication.userLoginName()
meta = QgsProject.instance().metadata()
meta.setAuthor(LOGIN)              # as the engine does for every new project
QgsProject.instance().setMetadata(meta)
d = MapServiceDialog(Plugin)
d.folder.edit.setText(os.path.join(tmp, "svc"))
info = d.run(quiet=True)
found = []
for root, _dirs, names in os.walk(os.path.join(tmp, "svc")):
    for n in names:
        with open(os.path.join(root, n), "rb") as f:
            b = f.read()
        found += [n for s in (b"SECRETNAME", b"01000000", LOGIN.encode()) if s in b]
check(bool(info) and not found, f"map service: no name, number or Windows user in any file {found}")
check(json.loads(read(os.path.join(tmp, "svc", "manifest.json")))["signer"]["name"] == "", "unnamed: the signature has no name")

meta.setAuthor("North Office")
QgsProject.instance().setMetadata(meta)
check(MapServiceDialog(Plugin).signer.text() == "North Office", "an author the user wrote is proposed")
check(thematic.first_field(lyr) == "use", "a thematic map starts with a real column")
print("FAILED" if bad else "ALL PASS", bad or "")
sys.stdout.flush()
os._exit(1 if bad else 0)
