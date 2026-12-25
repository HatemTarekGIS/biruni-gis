r"""sharing_ui.ways.team: the room windows, the Diwan copy, the package and the review page (R5 lane C).

The room, join, review and Diwan windows are the engine's real ones, answered by a timer; a real GeoPackage is copied.
Opening a room's server is replaced by a spy from the real signature: no socket is opened and nothing is sent.

Run:  engine\bin\python-qgis.bat tests\test_sharing_ways_team.py
"""
import inspect
import os
from unittest import mock

from sharing_testlib import WORK, check, finish

from osgeo import ogr, osr
from qgis.core import QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMainWindow, QMessageBox, QPushButton

from biruni.commands import CATALOG, CommandRunner
from biruni.sharing_ui import choose, registry
from biruni.sharing_ui.ledger import Ledger
from biruni.sharing_ui.model import Facts, Plan
from biruni.sharing_ui.ways import team as ways


class Activity:
    def log(self, category, action, target="", target_id="", count=1, details=""):
        pass


class Theme:
    name = "light"

    def tokens(self):
        from biruni.theme import TOKENS

        return TOKENS["light"]


class Iface(QObject):
    currentLayerChanged = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)
        self.bar = QgsMessageBar(self.mw)
        self.layer = None

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return self.bar

    def activeLayer(self):
        return self.layer


class Plugin:
    def __init__(self):
        self.theme = Theme()
        self.iface = Iface()
        self.mw = self.iface.mw
        self.toolbox = None
        self.activity = Activity()
        self.runner = CommandRunner(self)
        self.project = None


def run(wid, plugin, who="", blocked=""):
    return ways.run(plugin, plugin.mw, Plan("t_together", wid, blocked=blocked), who)


def answer(press, tries=100):
    """When the next modal window is up, ``press`` it."""
    def look(left=tries):
        box = QApplication.activeModalWidget()
        if box is None:
            if left:
                QTimer.singleShot(50, lambda: look(left - 1))
            return
        press(box)

    QTimer.singleShot(50, look)


def test_old_functions_still_exist():
    from biruni import background, pigeon, project
    from biruni.diwan import dock as diwan_dock
    from biruni.diwan import live, store
    from biruni.share import review_dialog
    from biruni.team import dock, drive_ui, session

    wanted = (
        (dock, "open_dock", ["plugin"]), (dock.TeamDock, "open_room", ["self"]), (dock.TeamDock, "join_room", ["self"]),
        (dock.OpenDialog, "__init__", ["self", "parent"]), (dock.OpenDialog, "layers", ["self"]),
        (session, "room_code", ["node"]), (session, "pending_joins", []), (drive_ui, "show_qr", ["node", "parent"]),
        (diwan_dock, "open_dock", ["plugin"]), (diwan_dock.DiwanDock, "export", ["self"]),
        (diwan_dock.DiwanDock, "layer", ["self"]), (live, "diwan_of", ["layer"]), (background, "busy", []),
        (project.ProjectManager, "package", ["self", "zip_path", "include_field", "confirm"]),
        (review_dialog.SendForReviewDialog, "__init__", ["self", "plugin"]),
    )
    for owner, name, params in wanted:
        fn = getattr(owner, name, None)
        got = list(inspect.signature(fn).parameters) if fn else None
        check(got == params, f"{owner.__name__}.{name}{params} exists (found {got})")
    check(bool(store.SIDE) and pigeon is not None, "the Diwan side file")
    text = inspect.getsource(dock.TeamDock)
    check(all(a in text for a in ("self.node", "self._ready", "OpenDialog(")), "the team panel keeps what we read")
    text = inspect.getsource(dock.OpenDialog)
    check("self.way_drive" in text and "self.way_net" in text, "the room window keeps its two choices")
    check(all(c in CATALOG for c in ("team_room", "team_pigeon", "review_send")), "the commands exist")
    check(set(ways.WAYS) == set(ways._TABLE), "every way of the door has a runner")


test_old_functions_still_exist()


def stuck():
    """A window nobody answered must never leave the test waiting."""
    box = QApplication.activeModalWidget()
    if box is not None and box is stuck.last:
        check(False, f"a window was left open: {type(box).__name__} {box.windowTitle()}")
        box.done(0)
    stuck.last = box
    QTimer.singleShot(15000, stuck)


stuck.last = None
QTimer.singleShot(15000, stuck)

# ---- a saved project with a GeoPackage layer -----------------------------------------------------------------------------
gpkg = os.path.join(WORK, "plots.gpkg")
ds = ogr.GetDriverByName("GPKG").CreateDataSource(gpkg)
srs = osr.SpatialReference()
srs.ImportFromEPSG(4326)
lyr = ds.CreateLayer("plots", srs, ogr.wkbPoint)
lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
for i in range(5):
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("name", f"plot {i}")
    f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({i} {i})"))
    lyr.CreateFeature(f)
ds = None
layer = QgsVectorLayer(f"{gpkg}|layername=plots", "plots", "ogr")
QgsProject.instance().addMapLayer(layer)
QgsProject.instance().write(os.path.join(WORK, "map.qgz"))
plugin = Plugin()
plugin.iface.layer = layer

# ---- rooms: the real room window, a spy instead of the server -------------------------------------------------------------
from biruni import team as team_package  # noqa: E402
from biruni.team import dock as team_dock  # noqa: E402
from biruni.team import session  # noqa: E402

dock = team_dock.open_dock(plugin)
RealOpen = team_dock.OpenDialog


class Node:
    def __init__(self):
        self.store = {}


def attach(node):
    dock.node = node


dock.attach = mock.create_autospec(dock.attach, side_effect=attach)
team_dock.current = mock.create_autospec(team_dock.current, side_effect=lambda: dock.node)   # no real room
opened = mock.create_autospec(session.open_room, side_effect=lambda *a, **k: Node())
code = mock.create_autospec(session.room_code, return_value="TEST-ROOM-CODE")
dock._drive_room = mock.create_autospec(dock._drive_room,
                                        side_effect=lambda: dock.node.store.update(folder_carrier="X:/room"))
seen = []


def ok_open(box):
    seen.append((type(box).__name__, box.way_drive.isChecked(), box.way_net.isChecked()))
    box.accept()


with mock.patch.object(session, "open_room", opened), mock.patch.object(session, "room_code", code):
    answer(ok_open)
    o = run("room_direct", plugin)
    check(o.ok and seen[-1][1:] == (False, True), f"same network: that choice is ticked ({o.reason} {seen})")
    check(o.widget is not None and o.widget.findChild(QLabel, "BiruniSharingText").text() == "TEST-ROOM-CODE"
          and len(o.widget.findChildren(QPushButton)) == 2, "the room code, copy and picture")
    check(team_dock.OpenDialog is RealOpen, "the room window is the old class again")
    check(opened.call_count == 1 and len(opened.call_args.args[0]) == 1, "opened with the ticked layer")
    o = run("room_drive", plugin)
    check(o.ok and opened.call_count == 1, "already in a room: it is shown, no second room")
    dock.node = None
    answer(ok_open)
    o = run("room_drive", plugin)
    check(o.ok and seen[-1][1:] == (True, False) and dock._drive_room.call_count == 1,
          f"Google Drive is ticked and its folder is made ({o.reason})")
    dock.node = None
    dock._drive_room.side_effect = lambda: None
    answer(ok_open)
    o = run("room_drive", plugin)
    check(not o.ok and o.reason == "drive_folder" and o.widget is not None, "no folder: the room is open, not ok")
    dock.node = None
    answer(QDialog.reject)
    o = run("room_direct", plugin)
    check(not o.ok and o.reason == "cancelled" and dock.node is None, "cancelled: not ok")
    opened.side_effect = OSError("port")
    with mock.patch.object(dock, "_bar", autospec=True):
        answer(ok_open)
        o = run("room_direct", plugin)
    check(not o.ok and o.reason == "error", f"the room could not be opened ({o.reason})")

# ---- join -------------------------------------------------------------------------------------------------------------
dock.node = None
dock._ready = {}
answer(QDialog.reject)
o = run("room_join", plugin)
check(not o.ok and o.reason == "cancelled", f"join window closed ({o.reason})")
join = mock.create_autospec(dock.join_room, side_effect=lambda: dock._ready.update(tag={}))
with mock.patch.object(dock, "join_room", join):
    check(run("room_join", plugin).reason == "join_later", "accepted, opens later: not ok")
    join.side_effect = lambda: attach(Node())
    check(run("room_join", plugin).ok, "joined")
    check(run("room_join", plugin).reason == "in_room" and join.call_count == 2, "already in a room: not joined twice")
pending = mock.create_autospec(session.pending_joins, side_effect=[[], [{"tag": "t"}]])
dock.node = None
with mock.patch.object(dock, "join_room", mock.create_autospec(dock.join_room)), \
        mock.patch.object(session, "pending_joins", pending):
    check(run("room_join", plugin).reason == "waiting", "waiting for the host")

# ---- changes as files --------------------------------------------------------------------------------------------------
from biruni.pigeon import ui as pigeon_ui  # noqa: E402

with mock.patch.object(pigeon_ui, "open_ui", autospec=True) as pigeon:
    o = run("room_files", plugin)
    check(o.reason == "need_room" and not pigeon.called, "no room: the room panel first")
    current = mock.create_autospec(team_package.current, return_value=Node())
    with mock.patch.object(team_package, "current", current):
        o = run("room_files", plugin)
        check(o.reason == "opened" and pigeon.call_count == 1, "with a room: the files window")
        dock.node = current.return_value
        dock.attach.reset_mock()
        check(run("room_show", plugin).ok, "the open room is shown")

# ---- a copy to edit and return: the real Diwan panel and a real file -----------------------------------------------------
from biruni.diwan import dock as diwan_dock  # noqa: E402
from biruni.diwan.store import SIDE, Diwan  # noqa: E402

o = run("copy_plain", plugin)
check(not o.ok and o.reason == "no_history", "a layer without history: said, nothing written")
with Diwan(gpkg) as d:
    d.enable(who="test")
target = os.path.join(WORK, "for colleague.gpkg")
with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(target, "")) as asked, \
        mock.patch.object(diwan_dock.QInputDialog, "getText", return_value=("", True)), \
        mock.patch.object(diwan_dock.QMessageBox, "warning") as warned:
    real_chooser = diwan_dock.QFileDialog
    o = run("copy_plain", plugin, who="Sami")
    check(o.ok and os.path.isfile(target) and os.path.isfile(target + SIDE),
          f"the copy and its side file are there ({o.reason} {warned.call_args})")
    check(asked.call_count == 1 and diwan_dock.QFileDialog is real_chooser, "the panel's own export asked once")
    line = Ledger().lines()[-1]
    check(line["kind"] == "copy" and line["who"] == "Sami" and line["path"] == target, "its line")
    asked.return_value = ("", "")
    check(run("copy_ticket", plugin).reason == "cancelled", "no file chosen: not ok")
    bad = os.path.join(target, "copy.gpkg")          # its folder is a file
    asked.return_value = (bad, "")
    o = run("copy_plain", plugin)
    # with the merge engine on, the panel says why itself and the card only says that nothing was sent
    check(not o.ok and not os.path.exists(bad) and o.reason in ("error", "cancelled"),
          f"a copy that could not be written is not ok ({o})")

# ---- the whole project ----------------------------------------------------------------------------------------------------
from biruni.project import ProjectManager  # noqa: E402

plugin.project = manager = mock.Mock()
zipped = os.path.join(WORK, "project.zip")
manager.package = mock.create_autospec(ProjectManager.package.__get__(object()), return_value=zipped)
o = run("package_zip", plugin, who="Nada")
check(o.ok and manager.package.call_args == mock.call() and Ledger().lines()[-1]["kind"] == "zip",
      "packaged by the command's own function")
manager.package.return_value = None
check(run("package_zip", plugin).reason == "cancelled", "no ZIP written: not ok")

# ---- the review page: the real window ------------------------------------------------------------------------------------
from biruni.share import review_dialog  # noqa: E402

page = os.path.join(WORK, "review.html")


def fill(box):
    box.out.edit.setText(page)
    box.ok.click()


with mock.patch.object(review_dialog, "QDesktopServices"), mock.patch.object(QMessageBox, "information"):
    answer(fill)
    o = run("review_page", plugin, who="Ali")
    check(o.ok and os.path.isfile(page) and Ledger().lines()[-1]["who"] == "Ali", f"the review page ({o.reason})")
    answer(QDialog.reject)
    check(run("review_page", plugin).reason == "cancelled", "closed: not ok")

# ---- the plans of choose.py all have a runner here ----------------------------------------------------------------------
for p in registry.purposes("team"):
    plan = choose.plan(p.id, Facts(saved=True, layers=1, drive_desktop=True))
    check(plan.way in ways._TABLE, f"{p.id} -> {plan.way}")
check(run("room_direct", plugin, blocked="unsaved").reason == "unsaved", "a blocked plan runs nothing")
finish()
