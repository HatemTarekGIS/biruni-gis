r"""sharing_ui.ways.field: each way presses the existing function and says only what it saw (R5 lane C).

The panels are the real ones the engine builds; only what would open a server or ask the outside is replaced, by spies
made from the real signatures. No socket is opened.

Run:  engine\bin\python-qgis.bat tests\test_sharing_ways_field.py
"""
import inspect
import os
from unittest import mock

from sharing_testlib import WORK, check, finish


from qgis.gui import QgsMapCanvas, QgsMessageBar

from qgis.PyQt.QtWidgets import QLabel, QMainWindow, QPushButton

from biruni.commands import CATALOG, CommandRunner
from biruni.i18n import tr
from biruni.sharing_ui import choose, registry, ways
from biruni.sharing_ui.model import Facts, Outcome, Plan
from biruni.sharing_ui.ways import failures, field


class Activity:
    def __init__(self):
        self.lines = []

    def log(self, category, action, target="", target_id="", count=1, details=""):
        self.lines.append((category, action, details))


class Iface:
    def __init__(self):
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


class Theme:
    name = "light"

    def tokens(self):
        from biruni.theme import TOKENS

        return TOKENS["light"]


class Plugin:
    def __init__(self):
        self.theme = Theme()
        self.iface = Iface()
        self.mw = self.iface.mw
        self.toolbox = None
        self.tracking = None
        self.activity = Activity()
        self.runner = CommandRunner(self)


def spy(obj, name, side_effect=None):
    """A spy with the real signature of obj.name; the call then does ``side_effect``."""
    fake = mock.create_autospec(getattr(obj, name), side_effect=side_effect, return_value=None)
    setattr(obj, name, fake)
    return fake


def run(wid, plugin, ask="", who="", blocked=""):
    return field.run(plugin, plugin.mw, Plan("f_receive", wid, ask, (), blocked), who)


# ---- the old functions are there, with the arguments we give them ------------------------------------------------------
def test_old_functions_still_exist():
    from biruni import tracking
    from biruni.field_photos import dock as fp
    from biruni.fleet import dock as fleet_dock
    from biruni.fleet import start
    from biruni.phone_hub import features

    wanted = (
        (fp, "open_dock", ["plugin"]), (fp.FieldPhotosDock, "toggle", ["self"]),
        (fp.FieldPhotosDock, "show_tab", ["self", "name"]), (fp.FieldPhotosDock, "_qr_copy", ["self", "quiet"]),
        (fp.FieldPhotosDock, "_qr_whatsapp", ["self"]),
        (fp.FieldPhotosDock, "_qr_save", ["self", "_checked", "vehicles"]),
        (fp.FieldPhotosDock, "_surveyor_qr_dialog", ["self"]), (fp.FieldPhotosDock, "_open_org_relay", ["self"]),
        (fleet_dock, "open_dock", ["plugin"]), (fleet_dock.FleetDock, "start_tracking", ["self"]),
        (fleet_dock.FleetDock, "_open_fp", ["self"]), (fleet_dock.FleetDock, "_ask", ["self", "text"]),
        (start, "other_phones", ["fp"]), (features.PhoneGps, "start", ["self", "plugin"]),
        (features.PhoneGps, "show", ["self", "plugin"]), (features.PhoneGps, "available", ["self", "plugin"]),
        (tracking.TrackingDock, "toggle_connection", ["self"]),
    )
    for owner, name, params in wanted:
        fn = getattr(owner, name, None)
        got = list(inspect.signature(fn).parameters) if fn else None
        check(got == params, f"{owner.__name__}.{name}{params} exists (found {got})")
    source = inspect.getsource(fp.FieldPhotosDock)
    for attr in ("self.mode", "self.server", "self._downloading", "self._qr_url", "self._qr_who", "self.state",
                 "self.qr"):
        check(attr in source, f"the field photos panel keeps {attr}")
    check(all(c in CATALOG for c in ("qfield_send", "phone_hub")), "the commands exist")
    check(set(field.WAYS) == set(field._TABLE), "every way of the door has a runner")


test_old_functions_still_exist()

# ---- Field Photos: the panel is the real one, its Start/Stop is a spy --------------------------------------------------
from biruni.field_photos import dock as fp_dock  # noqa: E402

plugin = Plugin()
dock = fp_dock.open_dock(plugin)
asked = []
ways_confirm = field.confirm
answer = [True]
field.confirm = mock.create_autospec(ways_confirm, side_effect=lambda parent, text: (asked.append(text), answer[0])[1])
qr = [True]


def toggle():
    if dock.server is None:
        dock.server = object()
        if qr[0]:
            dock._show_qr("https://example.invalid/page#test")
    else:
        dock.server = None
        dock._clear_qr()


toggled = spy(dock, "toggle", toggle)


def setup(mode, running=False, phones=0, state=""):
    toggled.reset_mock()
    del asked[:]
    answer[0], qr[0] = True, True
    dock.server = object() if running else None
    dock._downloading = None
    dock._clear_qr()
    dock.state.setText(state)
    dock.mode.setCurrentIndex(dock.mode.findData(mode))
    presence = mock.Mock()
    presence.rows.return_value = [{}] * phones
    dock._get_presence = lambda: presence


setup("local")
o = run("fp_bridge", plugin)
check(o.ok and o.way == "fp_bridge" and toggled.call_count == 1 and dock.mode.currentData() == "bridge" and not asked,
      f"nothing linked: switched to anywhere and started ({o.reason})")
check(o.widget is not None and len(o.widget.findChildren(QPushButton)) == 3
      and o.widget.findChild(QLabel, "BiruniSharingPicture") is not None, "the receipt has the code and three buttons")
check(not any("example.invalid" in label.text() for label in o.widget.findChildren(QLabel)), "no link is written")
copied = spy(dock, "_qr_copy")
del o.widget
o = run("fp_bridge", plugin)          # already running: nothing is pressed, the code is shown
check(o.ok and toggled.call_count == 1, "already receiving: nothing pressed again")
o.widget.findChildren(QPushButton)[0].click()
check(copied.call_count == 1, "the button presses the panel's own copy")

setup("local", phones=2)
answer[0] = False
o = run("fp_bridge", plugin)
check(not o.ok and o.reason == "cancelled" and len(asked) == 1 and not toggled.called
      and dock.mode.currentData() == "local", "phones linked and no plan.ask: asked; No changes nothing")
setup("local", running=True)
o = run("fp_bridge", plugin, ask="already asked")
check(o.ok and not asked and toggled.call_count == 2 and dock.mode.currentData() == "bridge",
      "asked by the plan: stopped, switched, started, not asked twice")

setup("own")
o = run("fp_bridge", plugin)
check(not o.ok and o.reason == "own_kept" and not toggled.called and dock.mode.currentData() == "own",
      "the office's own address is never switched to ours")
setup("own")
o = run("fp_keep", plugin)
check(o.ok and dock.mode.currentData() == "own" and toggled.call_count == 1, "keep: the saved way as it is")
setup("bridge", running=True)
o = run("fp_local", plugin)
check(len(asked) == 1 and dock.mode.currentData() == "local", "back to the same Wi-Fi while running: asked first")

setup("bridge")
qr[0] = False
dock.state.setText(tr("The phone page could not be trusted: no link was shown."))
toggled.side_effect = lambda: setattr(dock, "server", object())
o = run("fp_keep", plugin)
check(not o.ok and o.reason == "door" and o.widget is None, f"no code shown is not ok ({o.reason})")
setup("bridge")
toggled.side_effect = lambda: dock.state.setText(tr("Port {p} is busy ({e}).").format(p=8443, e="x"))
o = run("fp_keep", plugin)
check(not o.ok and o.reason == "port", f"the panel's own reason is read ({o.reason})")
setup("local")
toggled.side_effect = lambda: None
o = run("fp_local", plugin)
check(not o.ok and o.reason == "connect", "nothing started and nothing said: not ok")
setup("local")
toggled.side_effect = RuntimeError("boom")
shown = []
real_show = dock.show
o = run("fp_local", plugin)
check(not o.ok and o.reason == "error" and o.message == failures.sentence("error"), "an error is said, not raised")
toggled.side_effect = toggle
setup("local")
o = run("fp_bridge", plugin, blocked="unsaved")
check(not o.ok and o.reason == "unsaved" and not toggled.called, "a blocked plan runs nothing")

# ---- surveyor codes and the advanced rows ------------------------------------------------------------------------------
setup("bridge")


def one_code():
    dock._show_qr("https://example.invalid/page#sk=test")
    dock._qr_who = "Field member"


codes = spy(dock, "_surveyor_qr_dialog", one_code)
o = run("surveyor_codes", plugin)
check(o.ok and codes.call_count == 1 and o.widget is not None, "a code for one surveyor")
codes.side_effect = lambda: None
check(run("surveyor_codes", plugin).reason == "cancelled", "the name window closed: not ok")
org = spy(dock, "_open_org_relay")
o = run("fp_org_server", plugin)
check(org.call_count == 1 and not o.ok and o.reason == "opened", "the organisation's server: its own window")
o = run("fp_own_address", plugin)
check(o.reason == "opened" and not toggled.called, "my own address: the panel, nothing changed")

# ---- vehicles: the fleet panel's own press ------------------------------------------------------------------------------
from biruni.fleet import dock as fleet_dock  # noqa: E402


fleet = fleet_dock.open_dock(plugin)
fleet._open_fp = mock.create_autospec(fleet._open_fp, return_value=dock)
said = []


def fleet_press(real_ask_answers):
    def press():
        for _text in real_ask_answers:
            said.append(fleet._ask("?"))
        if all(said):
            toggle()
        return all(said)

    return press


setup("bridge")
started = spy(fleet, "start_tracking", fleet_press([]))
o = run("fleet_start", plugin)
check(o.ok and started.call_count == 1 and o.widget is not None, "vehicles: started by the panel's own press")
setup("bridge")
del said[:]
fleet._ask = lambda text: False
started.side_effect = fleet_press(["x"])
o = run("fleet_start", plugin)
check(not o.ok and o.reason == "cancelled", f"the user said no: not ok ({o.reason})")
check("_ask" in fleet.__dict__, "the panel's own question is put back")
del fleet._ask
check("_ask" not in fleet.__dict__, "and it is the class's again")
setup("local", phones=1)
answer[0] = False
started.reset_mock()
o = run("fleet_start", plugin)
check(o.reason == "cancelled" and not started.called and len(asked) == 1,
      "stopped on the Wi-Fi way with phones linked: asked before the code changes")
del said[:]

# ---- phone GPS ------------------------------------------------------------------------------------------------------------
from biruni.tracking import TrackingDock  # noqa: E402

check(run("gps_bridge", plugin).reason == "unavailable", "no GPS panel: said")
plugin.tracking = tracking = TrackingDock(plugin)
active = [False]
tracking.source.is_active = lambda: active[0]


def connect():
    active[0] = True
    tracking.source.bridge = object()
    tracking.qr_url.setToolTip("https://example.invalid/p#test")


pressed = spy(tracking, "toggle_connection", connect)
o = run("gps_bridge", plugin)
check(o.ok and pressed.call_count == 1 and tracking.mode.currentData() == "bridge", f"phone GPS connected ({o.reason})")
check(run("gps_bridge", plugin).ok and pressed.call_count == 1, "already connected: not pressed again")
tracking.source.bridge = None
check(run("gps_bridge", plugin).reason == "gps_other", "connected another way: left alone")
active[0] = False
pressed.side_effect = lambda: None
check(run("gps_bridge", plugin).reason == "connect", "did not connect: not ok")

# ---- QField and the phone page -----------------------------------------------------------------------------------------
from biruni.share import qfield_dialog  # noqa: E402

path = os.path.join(WORK, "field copy")


class Sends:
    """The dialog of the command: closed, or finished the way _run finishes (one log line with the path)."""
    finish = True

    def __init__(self, plugin):
        self.plugin = plugin

    def exec(self):
        if Sends.finish:
            self.plugin.activity.log("share", "field_sent", "field copy", "", 1, path)
        return 0

    def setParent(self, _p):   # noqa: N802
        pass


check(list(inspect.signature(qfield_dialog.SendToFieldDialog.__init__).parameters) == ["self", "plugin"],
      "SendToFieldDialog(plugin)")
with mock.patch.object(qfield_dialog, "SendToFieldDialog", Sends):
    o = run("qfield", plugin, who="Sami")
    check(o.ok and o.ledger_id, "QField package made: ok with its line")
    from biruni.sharing_ui.ledger import Ledger

    line = Ledger().lines()[-1]
    check(line["kind"] == "qfield" and line["who"] == "Sami" and line["path"] == path, "the line says for whom")
    check("log" not in plugin.activity.__dict__, "the activity log is as before")
    Sends.finish = False
    o = run("qfield", plugin)
    check(not o.ok and o.reason == "cancelled" and not o.ledger_id, "closed: not ok, no line")

from biruni.phone_hub import dock as hub  # noqa: E402

with mock.patch.object(hub, "open_dock", autospec=True) as opened:
    o = run("phone_beside", plugin)
    check(opened.call_count == 1 and not o.ok and o.reason == "opened", "a phone beside me: the hub opens")

# ---- the plans of choose.py all have a runner here ----------------------------------------------------------------------
for p in registry.purposes("field"):
    plan = choose.plan(p.id, Facts(saved=True, layers=1))
    if registry.door_of_way(plan.way) == "field":
        check(plan.way in field._TABLE, f"{p.id} -> {plan.way}")
check(isinstance(run("qfield", plugin, blocked="no_layers"), Outcome), "an Outcome")
check(ways.no("x", "cancelled").message and not ways.no("x", "cancelled").ok, "a failure carries its sentence")
finish()
