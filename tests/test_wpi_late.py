r"""R5 WP-I: a failure that comes after a way started reaches the sharing window (item 9), and an answer that is only
pending is never treated as a failure (item 8).

The panels of See My Map and Field Photos are the real ones and write their own sentences; only the relay connection
under them is a stand-in on this computer. Nothing goes online.

Run:  engine\bin\python-qgis.bat tests\test_wpi_late.py
"""
import queue
import time
import types
from unittest import mock

from sharing_testlib import check, finish

from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtCore import QObject, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QLabel, QMainWindow

from biruni import i18n
from biruni.commands import CommandRunner
from biruni.sharing_ui import registry, ways
from biruni.sharing_ui.model import Facts, Outcome, Plan
from biruni.sharing_ui.ui import panel
from biruni.sharing_ui.ui.door_page import LineRow
from biruni.sharing_ui.ui.plan_card import PlanCard
from biruni.sharing_ui.ways import client, failures

i18n.init("en")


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
        self.activity = mock.Mock()
        self.runner = CommandRunner(self)


def spin(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()


def texts(widget):
    return " | ".join(x.text() for x in widget.findChildren(QLabel))


plugin = Plugin()
FACTS = Facts(saved=True, layers=1, lan=True)

# ---- the watcher itself: it puts the panel's label back as it was ----------------------------------------------------
label, running, told = QLabel(), [True], []
stop = ways.follow(label, lambda: running[0])(told.append)
label.setText(i18n.tr("This computer is not connected to the internet now. Phones keep what they take and send it "
                      "later."))
spin()
check(told[-1:] == ["no_relay"] and label.text().startswith("This computer"), "told: no relay; the panel wrote it")
label.setText("Ready.")
spin()
check(told[-1] == "", "told: it works again")
running[0] = False
label.setText("Stopped.")
spin()
check(told[-1] == "", "nothing is told about what was stopped")
stop()
spin()
count = len(told)
label.setText("This computer is not connected to the internet now. Phones keep what they take and send it later.")
spin()
check(len(told) == count and "setText" not in label.__dict__, "after stop() the label is its own again")

# ---- See My Map: the real panel, a stand-in connection ----------------------------------------------------------------
from biruni.live_share import dock as live  # noqa: E402

owner = live.open_dock(plugin)


class Share:
    def __init__(self):
        self.events, self.relays_up, self.project_closed, self.viewers = [], 1, False, 0
        self.gate, self.started = owner_gate, False

    def expired(self):
        return False

    def poll(self):
        events, self.events = self.events, []
        return events

    def stop(self):
        pass


owner_gate = types.SimpleNamespace(version=0, entry="approve")
owner.share = Share()
owner._seen = 0
owner._since = time.monotonic()
window = panel.SharingDock(plugin)
plugin.mw.addDockWidget(window.allowedAreas() and __import__("qgis").PyQt.QtCore.Qt.DockWidgetArea.RightDockWidgetArea, window)
plugin.mw.resize(1200, 800)
plugin.mw.show()
window.show()
spin()
plan = Plan("c_live", "live_view")
outcome = client._live(plugin, plugin.mw, plan, "")
check(outcome.ok and callable(outcome.watch), "the real runner says it can fail later")
with mock.patch("biruni.sharing_ui.facts.quick", return_value=FACTS):
    window.follow(plan, outcome.watch)
    spin()
    check(window.late is None, "nothing is wrong at first")
    owner.share.events = [("event", {"type": "p2pfail"})]
    owner._read_events()                       # the panel's own code writes its own sentence
    spin()
    check(window.late is not None and window.late[1] == "p2pfail", "the window hears the viewer that could not connect")
    check(failures.sentence("p2pfail") in texts(window.late_box) and window.late_box.isVisible(),
          "the sentence is on the page")
    rows = window.late_box.findChildren(LineRow)
    check(len(rows) == 1 and registry.way(window.late[3].way).title in rows[0].accessibleName() + texts(rows[0]),
          "the next way is offered: %s" % (window.late[3] and window.late[3].way))
    owner.share.events = [("event", {"type": "viewer"})]
    owner._read_events()
    spin()
    check(window.late is not None, "the next viewer does not hide that one could not connect")
    owner.share.events = []
    owner.share.relays_up, owner._since = 0, time.monotonic() - 40
    owner._read_events()
    spin()
    check(window.late is not None and window.late[1] == "offline", "no relay reachable is heard: %s"
          % (window.late and window.late[1]))
    check(failures.sentence("offline") in texts(window.late_box), "and its sentence is shown")
    window.hide()
    spin()
    owner.share.events = [("event", {"type": "relays", "up": 1})]
    owner.share.relays_up = 1
    owner._read_events()
    spin()
    window.way_failed(plan, "p2pfail")
    check(plugin.iface.bar.currentItem() is not None, "with the window closed it is said above the map")
    window.show()
    spin()
    check(window.late is not None and window.late[3] is not None and window.late[3].purpose == "c_link",
          "after a failed live view the next way is a map link")
    window.late_box.findChildren(LineRow)[0].click()
    spin()
    check(isinstance(window.page, PlanCard) and window.page.override is not None
          and window.page.override.purpose == "c_link", "taking it opens that card")
    check(window.late is None and "setText" not in owner.state.__dict__, "and the old way is no longer followed")
    window.follow(plan, outcome.watch)
    owner.stop()
    spin()
    check(window.late is None, "stopping the share clears the warning")

# ---- Field Photos: the real panel, a stand-in bridge -------------------------------------------------------------------
from biruni.field_photos import dock as field  # noqa: E402

photos = field.FieldPhotosDock(plugin)
photos.server = types.SimpleNamespace(tunnel_host="", port=0)
photos.bridge = types.SimpleNamespace(events=queue.Queue(), running=lambda: True, log=[])
photos._relays_up, photos._bridge_since, photos._tracks_copied = 0, time.monotonic() - 40, time.monotonic()
told = []
stop = ways.follow(photos.state, lambda: photos.server is not None)(told.append)
with mock.patch.object(photos, "_take_events", return_value=False), mock.patch.object(photos, "_check_disk"), \
        mock.patch.object(photos, "_keep_last_sealed"):
    photos._read_events()
    spin()
check(told[-1:] == ["no_relay"], "Field Photos: no relay reachable is heard: %s" % told[-1:])
photos._on_bridge({"type": "relays", "up": 2})
spin()
check(told[-1] == "", "Field Photos: relays back, the warning goes")
photos._status(i18n.tr("The connection stopped ({e}). Press Stop, then «Start receiving photos».").format(e="x"))
spin()
check(told[-1] == "connect", "Field Photos: a stopped connection is heard")
stop()
photos.server = photos.bridge = None

# ---- the receipt is in front, also when the way opened the old panel over the window -----------------------------------
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget  # noqa: E402

from biruni.sharing_ui.ui.receipt_card import ReceiptCard  # noqa: E402
from biruni.sharing_ui.ways import done  # noqa: E402

other = QDockWidget("the old panel", plugin.mw)
plugin.mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, other)
window.show()
plugin.mw.tabifyDockWidget(window, other)


def opens_over(*_a):
    other.show()
    other.raise_()
    return done("live_view")


with mock.patch("biruni.sharing_ui.facts.quick", return_value=FACTS), mock.patch.object(client, "run", opens_over):
    window.navigate("home")
    window.navigate("door", "client")
    window.navigate("plan", "c_live")
    spin()
    window.page.run()
    spin(0.5)
    check(isinstance(window.page, ReceiptCard) and not window.visibleRegion().isEmpty(),
          "the receipt is what the user sees")

# ---- pending is not a failure -----------------------------------------------------------------------------------------
for reason in ("join_later", "waiting", "drive_folder"):
    with mock.patch("biruni.sharing_ui.facts.quick", return_value=FACTS), \
            mock.patch("biruni.sharing_ui.choose.after_failure") as after:
        window.navigate("home")
        window.navigate("door", "team")
        window.navigate("plan", "t_together")
        page = window.page
        page._did_not_work(Plan("t_together", "room_drive"), FACTS, reason, failures.sentence(reason))
        spin()
        check(not after.called and page.next_plan is None and page.failure_kind != "danger",
              "%s is shown as a state, with no other way offered (%s)" % (reason, page.failure_kind))
        code = QLabel("ABCD")
        page.extra = code
        page.render()
        page.render()
        spin()
        check(code.isVisibleTo(window), "%s: what the way gave stays on the card" % reason)

from biruni.sharing_ui import choose  # noqa: E402

for way, reason in (("fp_keep", "no_relay"), ("fp_bridge", "offline")):
    nxt = choose.after_failure(Plan("f_receive", way), way, reason, FACTS)
    check(nxt is None or nxt.way == "fp_local", "%s/%s does not offer the same relay again: %s"
          % (way, reason, nxt and nxt.way))
finish()
