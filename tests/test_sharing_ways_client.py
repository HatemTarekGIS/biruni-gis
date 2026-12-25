r"""sharing_ui.ways.client: the published map, the live map, dashboards and the delivery tools (R5 lane C).

The windows are the engine's real ones, answered by a timer, and their files are really written. Nothing goes online:
a published upload is said to the window by the window's own methods, and the live map's server is a spy.

Run:  engine\bin\python-qgis.bat tests\test_sharing_ways_client.py
"""
import inspect
import os
from unittest import mock

from sharing_testlib import WORK, check, finish

import pubdash_lib as lib

from qgis.core import QgsProject, QgsSettings
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QInputDialog, QMainWindow, QMessageBox, QPushButton

from biruni.commands import CATALOG, CommandRunner
from biruni.sharing_ui import choose, registry
from biruni.sharing_ui.ledger import Ledger
from biruni.sharing_ui.model import Facts, Plan
from biruni.sharing_ui.ways import client as ways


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

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return self.bar

    def activeLayer(self):
        return None

    def addDockWidget(self, area, dock):   # noqa: N802
        self.mw.addDockWidget(area, dock)

    def layerTreeView(self):
        view = mock.Mock()
        view.selectedLayers.return_value = []
        return view


class Plugin:
    def __init__(self):
        self.theme = Theme()
        self.iface = Iface()
        self.mw = self.iface.mw
        self.toolbox = None
        self.activity = Activity()
        self.runner = CommandRunner(self)


def run(wid, plugin, who="", purpose="c_link"):
    return ways.run(plugin, plugin.mw, Plan(purpose, wid), who)


def later(find, press, tries=200):
    """When ``find()`` gives a window, ``press`` it."""
    def look(left=tries):
        box = find()
        if box is None:
            if left:
                QTimer.singleShot(50, lambda: look(left - 1))
            return
        press(box)

    QTimer.singleShot(50, look)


modal = QApplication.activeModalWidget


def stuck():
    box = modal()
    if box is not None and box is stuck.last:
        check(False, f"a window was left open: {type(box).__name__} {box.windowTitle()}")
        box.done(0)
    stuck.last = box
    QTimer.singleShot(20000, stuck)


stuck.last = None
QTimer.singleShot(20000, stuck)


def test_old_functions_still_exist():
    from biruni.dashboard import dock as dashboards
    from biruni.dashboard import model, pub_dialog
    from biruni.live_share import dock as live
    from biruni.pubmap import dialog as pubmap
    from biruni.share import sales_map_dialog, webmap_dialog

    wanted = (
        (pubmap, "open_dialog", ["plugin"]), (pubmap, "_why", ["e"]),
        (pubmap.PublishMapDialog, "_tell", ["self", "text", "quiet"]),
        (pubmap.PublishMapDialog, "run", ["self", "path", "quiet"]),
        (pubmap.PublishMapDialog, "_log", ["self", "layers", "where"]),
        (live, "open_dock", ["plugin"]), (live.LiveShareDock, "start", ["self"]),
        (live.LiveShareDock, "_copy", ["self"]), (pub_dialog, "open_page", ["plugin", "dash_id", "parent"]),
        (pub_dialog, "_why", ["e"]), (pub_dialog.PublishPage, "_tell", ["self", "text", "quiet"]),
        (model, "load_all", ["project"]), (dashboards.DashboardDock, "share", ["self"]),
        (dashboards.DashboardDock, "refresh", ["self", "select"]), (dashboards, "open_ui", ["plugin"]),
        (dashboards, "builder_ui", ["plugin"]),
        (webmap_dialog.WebMapDialog, "__init__", ["self", "plugin"]),
        (sales_map_dialog.SalesMapDialog, "__init__", ["self", "plugin"]),
    )
    for owner, name, params in wanted:
        fn = getattr(owner, name, None)
        got = list(inspect.signature(fn).parameters) if fn else None
        check(got == params, f"{owner.__name__}.{name}{params} exists (found {got})")
    text = inspect.getsource(live.LiveShareDock)
    check(all(a in text for a in ("self.share", "self.entry", "self.time", "self.state", "self.qr")) and live.DAY,
          "the live map panel keeps what we use")
    check('"Google Drive"' in inspect.getsource(pubmap) and '"Google Drive"' in inspect.getsource(pub_dialog),
          "the publishing windows still log uploads as Google Drive")
    text = inspect.getsource(dashboards.DashboardDock)
    check(all(a in text for a in ("self.on_lan", "self.sharing", "self._card_dlg")), "the dashboard panel too")
    check(all(c in CATALOG for c in ("publish_map", "web_map", "sales_map", "dashboard", "dashboard_builder",
                                     "live_share") + ways.DELIVERY), "the commands exist")
    check(set(ways.WAYS) == set(ways._TABLE), "every way of the door has a runner")


test_old_functions_still_exist()

prj = QgsProject.instance()
zones, parcels = lib.make_layers(prj, n=40)
plugin = Plugin()

# ---- the published map: the real window --------------------------------------------------------------------------------
from biruni.pubmap import dialog as pubmap  # noqa: E402
from biruni.pubmap.gdrive import DriveError  # noqa: E402

window = lambda: getattr(plugin, "_publish_map_dialog", None)   # noqa: E731


def shown():
    d = window()
    return d if d is not None and d.isVisible() else None


later(shown, lambda d: d.reject())
o = run("pub_drive", plugin)
check(not o.ok and o.reason == "cancelled", f"closed without publishing: not ok ({o.reason})")

target = os.path.join(WORK, "plan.bmap")
later(shown, lambda d: (d.run(target, quiet=True), d.reject()))
o = run("pub_file", plugin, who="Huda")
check(o.ok and o.way == "pub_file" and os.path.isfile(target), f"the locked map file was really written ({o.reason})")
line = Ledger().lines()[-1]
check(line["kind"] == "pubmap_file" and line["who"] == "Huda" and line["path"] == target, "its line")


def published(d):
    d.map.update(state="live")
    d._log(1, "Google Drive")
    d.reject()


later(shown, published)
o = run("pub_drive", plugin, who="Huda")
line = Ledger().lines()[-1]
check(o.ok and o.way == "pub_drive" and line["kind"] == "pubmap" and line["ref"] and not line["path"],
      f"uploaded: ok, the line points at the record ({o.reason})")
check("http" not in str(line), "no link in the list")


def refused(d):
    d._tell(pubmap._why(DriveError("forbidden")))
    d.reject()


with mock.patch.object(QMessageBox, "warning") as warned:
    later(shown, refused)
    o = run("pub_drive", plugin)
    check(not o.ok and o.reason == "forbidden" and warned.called, f"upload refused: said why ({o.reason})")
    plan = choose.after_failure(Plan("c_link", "pub_drive"), "pub_drive", o.reason, Facts(saved=True, layers=1))
    check(plan is not None and plan.way == "pub_file", "and the file is offered")
    later(shown, lambda d: (d.publish(), d.reject()))
    o = run("pub_drive", plugin)
    check(not o.ok and o.reason == "unsaved", f"the window's own refusal is read ({o.reason})")
check("_tell" not in window().__dict__ and pubmap._why.__name__ == "_why", "the window's methods are as before")

# ---- one page file and the sales page: the old windows -----------------------------------------------------------------
from biruni.share import sales_map_dialog, webmap_dialog  # noqa: E402

page = os.path.join(WORK, "map.html")


def fill(box):
    box.out.edit.setText(page)
    box.ok.click()


with mock.patch.object(webmap_dialog, "QDesktopServices"), mock.patch.object(QMessageBox, "information"), \
        mock.patch.object(QMessageBox, "warning") as warned:
    later(modal, fill)
    o = run("web_file", plugin, who="Omar")
    check(o.ok and os.path.isfile(page) and Ledger().lines()[-1]["kind"] == "web_map", f"one page file ({o.reason})")
    later(modal, lambda box: box.reject())
    check(run("web_file", plugin).reason == "cancelled", "closed: not ok")


class Sales:
    """The sales window: finished the way _run finishes (one log line with the path)."""
    finish = True

    def __init__(self, plugin):
        self.plugin = plugin

    def exec(self):
        if Sales.finish:
            self.plugin.activity.log("share", "sales_map", "sales.html", "", 3, os.path.join(WORK, "sales.html"))
        return 0

    def setParent(self, _p):   # noqa: N802
        pass


with mock.patch.object(sales_map_dialog, "SalesMapDialog", Sales):
    check(run("sales_page", plugin).ok and Ledger().lines()[-1]["kind"] == "sales_page", "the sales page")
    Sales.finish = False
    check(not run("sales_page", plugin).ok, "closed: not ok")

# ---- live: the real panel, a spy instead of its server -------------------------------------------------------------------
from biruni.live_share import dock as live  # noqa: E402
from biruni.live_share.gate import APPROVE, OPEN  # noqa: E402

QgsSettings().setValue(live.KEY + "entry", OPEN)
QgsSettings().setValue(live.KEY + "seconds", 0)
panel = live.open_dock(plugin)
chosen = []


def start():
    chosen.append((panel.entry.currentData(), panel.time.currentData()))
    panel.share = object()


panel.start = started = mock.create_autospec(panel.start, side_effect=start)
o = run("live_view", plugin, purpose="c_live")
check(o.ok and chosen == [(APPROVE, live.DAY)] and o.widget is not None,
      f"only the people I let in, one day ({chosen} {o.reason})")
check(QgsSettings().value(live.KEY + "entry") == OPEN and int(QgsSettings().value(live.KEY + "seconds")) == 0,
      "the panel's saved choice is not changed")
o = run("live_view", plugin, purpose="c_live")
check(o.ok and started.call_count == 1, "already live: shown, not started again")
panel.share = None
started.side_effect = lambda: panel.state.setText("Sharing could not start: busy")
o = run("live_view", plugin, purpose="c_live")
check(not o.ok and o.reason == "connect" and o.widget is None, f"not started: not ok ({o.reason})")

# ---- dashboards ---------------------------------------------------------------------------------------------------------
from biruni.dashboard import dock as dashboards  # noqa: E402
from biruni.dashboard import model, pub_dialog  # noqa: E402

o = run("dash_publish", plugin, purpose="c_numbers")
check(not o.ok and o.reason == "no_dashboard", "no dashboard: said")
with mock.patch.object(dashboards, "builder_ui", autospec=True) as builder:
    o = run("dash_make", plugin, purpose="c_numbers")
    check(builder.call_count == 1 and not o.ok and o.reason == "cancelled", "the designer closed with nothing made")
    builder.side_effect = lambda p: model.save(prj, lib.make_dashboard(model, zones, parcels))
    check(run("dash_make", plugin, purpose="c_numbers").ok, "a dashboard was made")

find_page = lambda: modal() if modal() is not None and modal().findChild(pub_dialog.PublishPage) else None  # noqa: E731
later(find_page, lambda box: box.reject())
o = run("dash_publish", plugin, purpose="c_numbers")
check(not o.ok and o.reason == "cancelled", f"the publish page closed: not ok ({o.reason})")
bdash = os.path.join(WORK, "numbers.bdash")
with mock.patch.object(QMessageBox, "warning"):
    later(find_page, lambda box: (box.findChild(pub_dialog.PublishPage).save_file(bdash, quiet=True), box.reject()))
    o = run("dash_publish", plugin, who="Lina", purpose="c_numbers")
    check(o.ok and os.path.isfile(bdash) and Ledger().lines()[-1]["kind"] == "pubdash_file",
          f"the dashboard file was really written ({o.reason})")

board = dashboards.open_ui(plugin)


class Sharing:
    anywhere = None

    def __init__(self):
        self.on = False

    def start(self):
        self.on = True

    def stop(self):
        self.on = False

    def running(self):
        return self.on

    def viewers(self):
        return []

    def links(self, card):
        return {}


board._sharing_factory = lambda service: Sharing()
result = [None]


def card_window():
    board.on_lan.setChecked(True)
    return result[0]


board.share = shared = mock.create_autospec(board.share, side_effect=card_window)
o = run("dash_live", plugin, purpose="c_numbers")
check(not o.ok and o.reason == "cancelled" and board.sharing is None and not board.on_lan.isChecked(),
      "no card made: sharing that the door's press turned on is off again")
result[0] = {"id": "c1"}
o = run("dash_live", plugin, purpose="c_numbers")
check(o.ok and board.sharing is not None and board.current()["id"] == "d_pub", f"a card ({o.reason})")
result[0] = None
o = run("dash_live", plugin, purpose="c_numbers")
check(board.sharing is not None and board.sharing.running(), "sharing that was already on stays on")
board.on_lan.setChecked(False)

second = lib.make_dashboard(model, zones, parcels)
second.update(id="d_two", title="Second")
model.save(prj, second)
with mock.patch.object(QInputDialog, "getItem", return_value=("", False)) as asked:
    o = run("dash_live", plugin, purpose="c_numbers")
    check(asked.call_count == 1 and o.reason == "cancelled" and shared.call_count == 3, "two dashboards: asked which")

# ---- delivery --------------------------------------------------------------------------------------------------------------
o = run("delivery_list", plugin, purpose="c_deliver")
buttons = o.widget.findChildren(QPushButton)
check(o.ok and len(buttons) == len(ways.DELIVERY), f"the delivery tools, {len(buttons)}")
with mock.patch.object(plugin.runner, "execute", autospec=True) as executed:
    buttons[0].click()
    check(executed.call_args.args[0] is CATALOG[ways.DELIVERY[0]], "a button runs the old command")

# ---- the plans of choose.py all have a runner here ----------------------------------------------------------------------
for p in registry.purposes("client"):
    plan = choose.plan(p.id, Facts(saved=True, layers=1, pub_online=True, has_dashboard=True))
    if registry.door_of_way(plan.way) == "client":
        check(plan.way in ways._TABLE, f"{p.id} -> {plan.way}")
finish()
