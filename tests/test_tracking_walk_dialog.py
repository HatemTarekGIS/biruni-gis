r"""The walk flag in the office's tracking dialog, and the team list's words for a walker.

* the checkbox "Walk track for surveyors (Biruni app on Android)" sits beside the vehicles one, reads and writes the signed
  flag, and the two switches exclude each other (a room is vehicles or walkers);
* the dialog reads right to left in Arabic and in the dark theme (pictures when a folder is given);
* the dock's team-list text for a walker who is standing ("here", no GPS) and for the saving mode.

Run:  engine\bin\python-qgis.bat tests\test_tracking_walk_dialog.py [folder for pictures]
"""
import json
import os
import shutil
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(1, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow, QWidget  # noqa: E402

from biruni import i18n  # noqa: E402

i18n.init("ar")
try:       # the Arabic of the new texts, from the fragment (set WALK_STRINGS to its path), for the pictures
    with open(os.environ.get("WALK_STRINGS", ""), encoding="utf-8") as f_:
        i18n._strings.update(json.load(f_)["ar"])
except (OSError, ValueError, KeyError):
    pass
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setFont(QFont("Segoe UI", 9))
from biruni.field_photos import policy  # noqa: E402
from biruni.field_photos import tracking_dialog as td  # noqa: E402
from biruni.field_photos.dock import FieldPhotosDock  # noqa: E402
from biruni.theme import ThemeManager  # noqa: E402

shots = sys.argv[1] if len(sys.argv) > 1 else None
fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what, flush=True)


work = tempfile.mkdtemp(prefix="biruni_walk_dlg_")
try:
    mw = QMainWindow()
    theme = ThemeManager(mw)
    theme.set_mode("light")

    class FakeDock(QWidget):
        server = None

        def _cert_folder(self):
            return os.path.join(work, "cert")

        def _active_folder(self):
            return os.path.join(work, "photos")

        def _photos_folder(self):
            return os.path.join(work, "photos")

        def _show_team(self):
            pass

    dock = FakeDock()
    dlg = td.TrackingDialog(dock, parent=dock)
    check(dlg.walk_chk.text() == i18n.tr("Walk track for surveyors (Biruni app on Android)"), "the checkbox is there with its words")
    lay = dlg.layout()
    idx_v, idx_w = lay.indexOf(dlg.veh_chk), lay.indexOf(dlg.walk_chk)
    check(idx_w == idx_v + 1, "it sits right below the vehicles one")
    check(not dlg.walk_chk.isChecked() and not dlg.veh_chk.isChecked(), "both are off for a room that never set them")
    dlg.walk_chk.setChecked(True)
    check(not dlg.veh_chk.isChecked(), "switching walk on leaves vehicles off")
    dlg.veh_chk.setChecked(True)
    check(not dlg.walk_chk.isChecked(), "switching vehicles on switches walk off")
    dlg.walk_chk.setChecked(True)
    check(not dlg.veh_chk.isChecked(), "and the other way round")
    doc = dlg.save_policy()
    check(doc.get("walk") is True and "veh" not in doc and policy.load(dock._cert_folder())["walk"] is True,
          "saving writes the walk flag into the policy")
    dlg2 = td.TrackingDialog(dock, parent=dock)
    check(dlg2.walk_chk.isChecked() and not dlg2.veh_chk.isChecked(), "a new dialog reads the flag back")
    dlg2.walk_chk.setChecked(False)
    doc2 = dlg2.save_policy()
    check("walk" not in doc2, "switching it off and saving removes it")
    check(not dlg.walk_chk.layoutDirection() == Qt.LayoutDirection.LeftToRight, "in Arabic the dialog reads right to left")

    # ---- the team list's words ----
    me = types.SimpleNamespace()
    note = lambda kind, **kw: FieldPhotosDock._note_walk(me, kind, dict({"id": "dev-aaaa-1111", "t": 1000}, **kw))  # noqa: E731
    text = lambda: FieldPhotosDock._walk_text(me, "dev-aaaa-1111")  # noqa: E731
    check(text() == "", "a phone that never walked has no words")
    note("still", t=5000)
    check(text() == i18n.tr("Here (standing, no GPS)"), f"a standing beat says 'here' ({text()})")
    note("shev", ev="saver", t=6000)
    check(text() == i18n.tr("Here (standing, no GPS)") + " · " + i18n.tr("Saving mode"), "the saving mode is added")
    note("walk", t=4000)
    check(i18n.tr("Here (standing, no GPS)") in text(), "an older walk chunk does not end the standing")
    note("walk", t=9000)
    check(text() == i18n.tr("Saving mode"), "a walk chunk after the beat ends the standing")
    note("shev", ev="saveroff", t=9500)
    check(text() == "", "saving mode off clears the words")
    note("shev", ev="saver", t=9600)
    note("shev", ev="start", t=9700)
    check(text() == "", "a new shift starts clean")
    note("walk", id="x")
    for i in range(600):
        FieldPhotosDock._note_walk(me, "still", {"id": "dev-%08d" % i, "t": 1})
    check(len(me._walk_info) <= 512, "the walker state is bounded in memory")

    # ---- pictures ----
    if shots:
        os.makedirs(shots, exist_ok=True)
        for what in ("light", "dark"):
            theme.set_mode(what)
            d3 = td.TrackingDialog(dock, parent=None)
            d3.walk_chk.setChecked(True)
            d3.resize(640, 480)
            d3.show()
            app.processEvents()
            d3.grab().save(os.path.join(shots, f"tracking_dialog_walk_{what}.png"))
            d3.close()
        print("pictures written to", shots)
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not fails else f"{fails} FAILED", flush=True)
os._exit(1 if fails else 0)
