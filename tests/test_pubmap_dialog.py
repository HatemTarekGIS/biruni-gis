"""The Publish My Map window: what is chosen at first, the warning about personal columns, saving the file, the same
link for the next version, and a new link on request.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubmap_dialog.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
SHOTS = os.environ.get("BIRUNI_SHOTS", "")
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsSettings,  # noqa: E402
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QSettings, Qt  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = root = tempfile.mkdtemp(prefix="pubmap_dlg_")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, root)      # never the user's own settings
app = QgsApplication([], True)
app.initQgis()
app.setOrganizationName("BiruniTest")
app.setApplicationName("pubmap")
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


check(root.replace("\\", "/").lower() in QgsSettings().fileName().replace("\\", "/").lower(), "settings of the test only")
from biruni import i18n  # noqa: E402
from biruni.mapservice import core as ms  # noqa: E402
from biruni.pubmap import dialog, maps, pack  # noqa: E402

ms._TEST_SEED.append(b"\x05" * 32)
lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=no:integer&field=kind:string&field=owner_name:string", "Wells", "memory")
for i in range(5):
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt(f"POINT({31 + i / 1000} 30)"))
    f.setAttributes([i, "deep", "Mona Elsayed"])
    lyr.dataProvider().addFeatures([f])
hidden = QgsVectorLayer("Point?crs=EPSG:4326&field=a:string", "Hidden layer", "memory")
f = QgsFeature(hidden.fields())
f.setGeometry(QgsGeometry.fromWkt("POINT(31 30)"))
hidden.dataProvider().addFeatures([f])
prj = QgsProject.instance()
prj.addMapLayers([lyr, hidden])
prj.layerTreeRoot().findLayer(hidden.id()).setItemVisibilityChecked(False)
app.processEvents()


class Plugin:
    pass


on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
d = dialog.open_dialog(Plugin())
layers, fields, personal = d.chosen()
check([x.name() for x in layers] == ["Wells"] and fields[lyr.id()] == ["no", "kind"] and not personal,
      "visible layers are chosen, personal columns are not")
check(not d.warn.isVisible(), "no warning at first")
item = next(d.tree.topLevelItem(i) for i in range(2) if d.tree.topLevelItem(i).text(0) == "Wells")
item.child(2).setCheckState(0, on)
check(d.warn.isVisible() and "1" in d.warn.text(), "choosing a personal column shows a warning")
item.child(2).setCheckState(0, off)
item.setCheckState(0, off)
check(not d.ok.isEnabled(), "nothing chosen: nothing to save")
item.setCheckState(0, on)

# a project that was never saved
p1 = os.path.join(root, "a.bmap")
r = d.run(p1, quiet=True)
check(r and os.path.getsize(p1) == r["size"] and not os.path.exists(p1 + ".part"), "the file is saved")
key = d.map["key"]
check(pack.unpack(open(p1, "rb").read(), key)[0]["rev"] == 1 and d.link == pack.link(key, r["pub"]), "its link opens it")
check(maps.load()["key"] != key, "an unsaved project keeps no link (the window says so)")

prj.setFileName(os.path.join(root, "p.qgz"))
r = d.run(p1, quiet=True)
link = d.link
check(QgsSettings().value(maps.SETTING, "") and pack.b64u(key) not in QgsSettings().value(maps.SETTING)
      and __import__("base64").b64encode(key).decode() not in QgsSettings().value(maps.SETTING), "the key is not kept in plain text")
item.child(1).setCheckState(0, off)
d.run(p1, quiet=True)
d2 = dialog.open_dialog(Plugin())
check(d2.chosen()[1][lyr.id()] == ["no"] and [x.name() for x in d2.chosen()[0]] == ["Wells"], "the choices are remembered")
d2.run(os.path.join(root, "b"), quiet=True)
check(d2.link == link and pack.unpack(open(os.path.join(root, "b.bmap"), "rb").read(), key)[0]["rev"] == 4,
      "the next version keeps the link and has a higher number")
d2.reset_link()
d2.run(p1, quiet=True)
check(d2.link != link and d2.map["rev"] == 1, "a new link on request")
before = open(p1, "rb").read()
bad = d2.run(os.path.join(root, "no such folder", "x.bmap"), quiet=True)
check(bad is None and open(p1, "rb").read() == before and d2.map["rev"] == 1, "a failed save changes nothing")

if SHOTS:
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QMainWindow

    from biruni.theme import ThemeManager

    app.setFont(QFont("Segoe UI", 9))
    mw = QMainWindow()
    th = ThemeManager(mw)
    for lang, mode in (("ar", "light"), ("ar", "dark"), ("en", "light")):
        i18n.init(lang)
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if lang == "ar" else Qt.LayoutDirection.LeftToRight)
        th.set_mode(mode)
        w = dialog.PublishMapDialog(Plugin(), mw)
        w.show()
        it = next(w.tree.topLevelItem(i) for i in range(2) if w.tree.topLevelItem(i).childCount() == 3)
        it.setCheckState(0, on)
        it.setExpanded(True)
        it.child(2).setCheckState(0, on)
        w.run(p1, quiet=True)
        w.resize(620, 900)
        app.processEvents()
        w.grab().save(os.path.join(SHOTS, f"dlg_{lang}_{mode}.png"))
        w.close()
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
os._exit(1 if failures else 0)
