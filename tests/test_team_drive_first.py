"""A new room goes over Google Drive first: its folder is made at once and the window says the two things to share."""
import os
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.ui_kit import testing  # noqa: E402

testing.boot("ar")
from qgis.core import QgsProject, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import drive  # noqa: E402
from biruni.team import dock as td, drive_ui, session  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin("light")
root = tempfile.mkdtemp()
office, mydrive = os.path.join(root, "office"), os.path.join(root, "My Drive")
os.makedirs(office)
os.makedirs(mydrive)
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "قطع الأراضي", "memory")
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName, o.layerName = "GPKG", "parcels"
gpkg = os.path.join(office, "parcels.gpkg")
prj = QgsProject.instance()
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, prj.transformContext(), o)
lyr = QgsVectorLayer(gpkg + "|layername=parcels", "قطع الأراضي", "ogr")
prj.addMapLayer(lyr)
prj.write(os.path.join(office, "office.qgz"))
shots = os.environ.get("SHOTS")


def shot(w, name):
    if shots:
        testing.pump(80)
        testing.grab(w, os.path.join(shots, name + ".png"))


with mock.patch.object(drive, "suggest_roots", return_value=[]):
    d = td.OpenDialog(None)
    check(d.way_net.isChecked() and not d.no_drive.isHidden() and not d.office_only.isHidden()
          and not hasattr(d, "outside"),
          "without Google Drive on this computer the direct way is offered, and the reason is written")
    j = td.JoinDialog(None)
    check(j.mode_net.isChecked() and j.drive_box.isHidden(), "joining starts with the network then")
with mock.patch.object(drive, "suggest_roots", return_value=[mydrive]):
    d = td.OpenDialog(None)
    check(d.way_drive.isChecked() and d.no_drive.isHidden() and d.office_only.isHidden(),
          "with Google Drive it is the first choice, and the office-network note is not shown")
    d.resize(540, 580)
    shot(d, "open")
    d.way_net.setChecked(True)
    check(not d.office_only.isHidden(), "the direct way says it is for the office network")
    j = td.JoinDialog(None)
    check(j.mode_drive.isChecked() and not j.drive_box.isHidden(), "joining starts with Google Drive too")
    shot(j, "join")

    node = session.open_room([lyr], "مساحة الحي", approve=True)
    w = drive_ui.DriveRoomDialog(node)
    check(w.web_btn.isHidden() and not w.create_btn.isHidden(), "before the folder there is nothing to share")
    made = w.create_folder()
    check(made and os.path.isdir(made) and w.create_btn.isHidden() and not w.web_btn.isHidden(),
          "the folder is made, and the two things to share are shown")
    check(session.room_code(node) in w.code_label.text(), "the code is written in full")
    w._copy_code()
    check(QApplication.clipboard().text() == session.room_code(node), "and copied alone, with no hidden marks")
    inside = [f for _r, _d, fs in os.walk(made) for f in fs]
    check(not any(session.room_code(node) in f for f in inside), "the code is in no file name of the folder")
    shot(w, "share")
session.close_room(node)
prj.clear()
testing.gc_storm()
sys.exit(done())
