r"""A join approved late never closes the map on screen by itself: the user is asked, "Later" keeps the invitation
(also over a restart), and a cancelled join does not come back.

Run:  engine\bin\python-qgis.bat tests\test_team_late_join.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsFeature, QgsProject, QgsSettings, QgsVectorLayer  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QHBoxLayout, QMainWindow, QPushButton, QWidget  # noqa: E402

from biruni.team import dock as td, session  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Item(QWidget):
    def __init__(self, text):
        super().__init__()
        self.text = text
        QHBoxLayout(self)


class Bar:
    def __init__(self):
        self.notices, self.items = [], []

    def pushMessage(self, title, text, level=0, duration=0):  # noqa: N802
        self.notices.append(text)

    def createMessage(self, title, text):  # noqa: N802
        return Item(text)

    def pushWidget(self, item, level=0, duration=0):  # noqa: N802
        self.items.append(item)

    def popWidget(self, item):  # noqa: N802
        if item in self.items:
            self.items.remove(item)


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.bar = Bar()
        self.asked, self.leaves = 0, True

    def mainWindow(self):  # noqa: N802
        return self.mw

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def messageBar(self):  # noqa: N802
        return self.bar

    def newProject(self, ask):  # noqa: N802
        """The engine's own questions (save edits, save the map); False when the user stays."""
        self.asked += 1
        if self.leaves:
            QgsProject.instance().clear()
        return self.leaves


class Theme:
    def tokens(self):
        return {k: "#888888" for k in ("text", "text_dim", "accent", "panel", "border", "accent_text",
                                       "accent_hover", "mid", "icon")}


class Plugin:
    def __init__(self):
        self.iface = Iface()
        self.theme = Theme()


prj = QgsProject.instance()
QgsSettings().remove(session.PENDING_KEY)

opened = []


class Node:
    pass


def fake_finish(res):
    """What finish_join does to the map, without a real room."""
    prj.clear()
    opened.append(res["name"])
    session.remove_pending_join(session.codes.RoomKeys(res["code"]).tag)
    return None, []


session.finish_join = fake_finish

answers, boxes = [], []


def answer(box):
    """Plays the user: presses the button whose role matches the next answer."""
    boxes.append(box.text() + "\n" + box.informativeText())
    want = answers.pop(0) if answers else "later"
    role = td.QMessageBox.ButtonRole.AcceptRole if want == "open" else td.QMessageBox.ButtonRole.RejectRole
    for b in box.buttons():
        if box.buttonRole(b) == role:
            b.click()
    return 0


td.run_dialog = answer
td.QMessageBox.exec = answer

plugin = Plugin()
d = td.TeamDock(plugin)
d.attach = lambda node: None          # no real room behind this test
bar = plugin.iface.bar

CODE = session.codes.new_code()
TAG = session.codes.RoomKeys(CODE).tag
ROOMS = tempfile.mkdtemp()


def approved():
    return {"code": CODE, "address": None, "folder": os.path.join(ROOMS, "Survey"), "name": "Survey",
            "hello": {"member": {}, "room": {"name": "Survey"}}, "snap": {}, "drive_folder": "G:/drive",
            "offline_ok": True}


def busy_map():
    prj.clear()
    lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=n:string", "Field work", "memory")
    f = QgsFeature(lyr.fields())
    lyr.dataProvider().addFeatures([f])
    prj.addMapLayer(lyr)
    prj.setDirty(True)
    return lyr


def arrive():
    session.save_pending_join(CODE, ROOMS, drive_folder="G:/drive", room_name="Survey", offline_ok=True)
    session.remove_pending_join(TAG)           # the worker removes it when the welcome arrives
    d._on_pending_join_done(approved(), "", TAG)
    app.processEvents()


def bar_button():
    for item in bar.items:
        for b in item.findChildren(QPushButton):
            return b
    return None


# ---- approved while the user works -----------------------------------------------------------------------------------
busy_map()
arrive()
check(not opened and len(prj.mapLayers()) == 1, "an approval from the timer does not touch the map with work on it")
check([it["tag"] for it in session.pending_joins()] == [TAG], "the invitation is remembered over a restart")
check(bar_button() is not None and not getattr(d, "ready_button", QPushButton()).isHidden(), "it says so, with a button to open the room")

polled = []
real_join = session.join_from_folder
session.join_from_folder = lambda *a, **k: polled.append(1)
d._refresh_pending()
time.sleep(0.2)
check(not polled, "an invitation already accepted by the host is not asked for again while Biruni runs")

# Later
answers[:] = ["later"]
boxes.clear()
d.ready_button.click()
app.processEvents()
check(len(boxes) == 1 and "Temporary layers" in boxes[0] and "Field work" in boxes[0],
      f"the question names what would be lost ({boxes[:1]})")
check(not opened and len(prj.mapLayers()) == 1 and plugin.iface.asked == 0, "'Later' changes nothing")
check(session.pending_joins() and not d.ready_button.isHidden(), "... and the invitation stays")

# Open, then the engine's own save question is cancelled
answers[:] = ["open"]
plugin.iface.leaves = False
d.ready_button.click()
check(plugin.iface.asked == 1 and not opened and len(prj.mapLayers()) == 1 and session.pending_joins(),
      "cancel at the save question: the map and the invitation stay")

# Open
answers[:] = ["open"]
plugin.iface.leaves = True
d.ready_button.click()
check(opened == ["Survey"] and plugin.iface.asked == 2 and not session.pending_joins() and d.ready_button.isHidden(),
      f"'Open the room' asks to save first, then opens it ({opened})")

# ---- a clean map with layers is asked about too -----------------------------------------------------------------------
opened.clear()
prj.clear()
prj.addMapLayer(QgsVectorLayer(__file__.replace("\\", "/"), "x", "delimitedtext"), True)
prj.setDirty(False)
arrive()
check(not opened and prj.mapLayers(), "layers on the map: not replaced without a word")
answers[:] = ["open"]
boxes.clear()
d.ready_button.click()
check(boxes and opened == ["Survey"], "... opened after the answer")

# ---- an empty map: nothing to lose -------------------------------------------------------------------------------------
opened.clear()
prj.clear()
prj.setDirty(False)
boxes.clear()
arrive()
check(opened == ["Survey"] and not boxes, "an empty map: the room opens as before")

# ---- the join window ----------------------------------------------------------------------------------------------------
session.join_from_folder = lambda *a, **k: (time.sleep(5), None)[1]
session.save_pending_join(CODE, ROOMS, drive_folder="G:/drive", room_name="Survey")
for how in ("reject", "_stop"):
    session.save_pending_join(CODE, ROOMS, drive_folder="G:/drive", room_name="Survey")
    j = td.JoinDialog(plugin.iface.mainWindow())
    j.mode_drive.setChecked(True)
    j.code.setText(CODE)
    j.folder.setText(ROOMS)
    j._go()
    getattr(j, how)()
    check(not session.pending_joins() and j._cancel, f"a cancelled join ({how}) does not come back after a restart")
session.save_pending_join(CODE, ROOMS, drive_folder="G:/drive", room_name="Survey")
j = td.JoinDialog(plugin.iface.mainWindow())
j.code.setText(CODE)
j.reject()
check(session.pending_joins(), "closing a window in which nothing was asked keeps an earlier request")

# the dialog path asks at the moment of opening
session.join_from_folder = real_join
opened.clear()
busy_map()


class Done:
    def __init__(self, parent):
        self.result_data = approved()

    def exec(self):
        return td.QDialog.DialogCode.Accepted


td.JoinDialog = Done
answers[:] = ["later"]
boxes.clear()
d.join_room()
check(boxes and not opened and len(prj.mapLayers()) == 1 and session.pending_joins(),
      "join window: approved, but 'Later' keeps the map and the invitation")

QgsSettings().remove(session.PENDING_KEY)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
