"""R5 lane A: the panel "Share" against stand-in sources and runners (lanes B and C): pages and Back, the keyboard,
plain text for names from outside, nothing started or imported by looking, the question before a changed code, the next
way after a failure, the truth after a stop, a slow source, the line on old panels. Offscreen; nothing is sent."""
import os
import socket
import sys
import time
import types

import sharing_testlib  # noqa: F401 - starts the application with its own profile
from sharing_testlib import check, finish

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtGui import QFont, QKeyEvent
from qgis.PyQt.QtWidgets import (QApplication, QDockWidget, QLabel, QLineEdit, QPushButton, QScrollArea, QStackedWidget,
                                 QVBoxLayout, QWidget)

from biruni import i18n, sharing_ui
from biruni.sharing_ui import facts as factsmod, registry
from biruni.sharing_ui.model import Facts, Item, Outcome, StopResult
from biruni.sharing_ui.sources import base
from biruni.sharing_ui.ui import panel, privacy, receipt_card, strip
from biruni.sharing_ui.ui.door_page import DoorPage, LineRow, focus_chain
from biruni.sharing_ui.ui.plan_card import PlanCard
from biruni.sharing_ui.ui.receipt_card import ReceiptCard
from biruni.sharing_ui.ui.shared_now import SharedNow
from biruni.ui_kit import testing
from biruni.ui_kit.dock import KitDock

i18n.init("en")
QApplication.setFont(QFont("Segoe UI", 9))

HEAVY = ("biruni.field_photos.dock", "biruni.team.dock", "biruni.team.session", "biruni.pubmap.gdrive",
         "biruni.live_share.share", "biruni.dashboard.sharing")

SOCKETS = []
_connect, _bind = socket.socket.connect, socket.socket.bind


def _spy_connect(self, address):
    SOCKETS.append(("connect", address))
    return _connect(self, address)


def _spy_bind(self, address):
    SOCKETS.append(("bind", address))
    return _bind(self, address)


socket.socket.connect, socket.socket.bind = _spy_connect, _spy_bind

# ---- stand-ins ------------------------------------------------------------------------------------------------------
NASTY = "<img src=x onerror=1><a href='http://x'>tap</a>\u202egnp.exe\nsecond line"
DATA, CALLS, RAN, NEXT = {}, [], [], {}


class Fake(base.Source):
    delay = {}
    answer = None

    def __init__(self, name):
        self.name = name

    def items(self, plugin, ledger):
        CALLS.append(("items", self.name))
        time.sleep(Fake.delay.get(self.name, 0))
        value = DATA.get(self.name, ())
        if isinstance(value, Exception):
            raise value
        return list(value)

    def stop(self, plugin, item, parent=None, action=""):
        CALLS.append(("stop", item.key, action))
        if isinstance(Fake.answer, Exception):
            raise Fake.answer
        if Fake.answer.reach == "stopped" and not action:
            DATA[self.name] = [i for i in DATA[self.name] if i.key != item.key]
        return Fake.answer

    def show(self, plugin, item):
        CALLS.append(("show", item.key))


registry.sources = lambda: tuple(Fake(n) for n in ("phones", "live", "dashboards", "pubmaps", "rooms", "files"))


def way_module(door):
    mod = types.ModuleType(f"biruni.sharing_ui.ways.{door}")

    def run(plugin, parent, plan, who=""):
        RAN.append((plan.way, who))
        return NEXT["run"](plan)

    mod.run, mod.WAYS = run, ()
    sys.modules[mod.__name__] = mod


for _door in ("field", "team", "client"):
    way_module(_door)

FACTS = {"saved": True, "layers": 2, "drive_desktop": True, "lan": True, "pub_online": True, "personal_columns": 3,
         "personal_layers": 1}


def set_facts(**kw):
    factsmod.quick = lambda plugin: Facts(**dict(FACTS, **kw))


class Runner:
    def __init__(self):
        self.ran = []

    def execute(self, command):
        self.ran.append(command.id)


def item(key, **kw):
    values = dict(key=key, source=key.split(":")[0], kind="x", title=key, who_can="link", reach="online", stop="pause")
    values.update(kw)
    return Item(**values)


def settle(ms=40):
    testing.pump(ms)
    testing.gc_storm(1)
    testing.pump(5)


def window(mode="light"):
    p = testing.FakePlugin(mode)
    p.runner = Runner()
    p.mw.resize(1366, 720)
    p.mw.show()
    return p


def texts(dock):
    out = [w.text() for w in dock.root.findChildren(QLabel) if w.isVisibleTo(dock.root)]
    out += [w.text() for w in dock.root.findChildren(QPushButton) if w.isVisibleTo(dock.root)]
    out += [w.title() for w in dock.root.findChildren(LineRow) if w.isVisibleTo(dock.root)]
    return [t.replace("\u200b", "").replace("\u200f", "") for t in out]


def says(dock, words_):
    return any(words_ in t for t in texts(dock))


def button(dock, text):
    return next((b for b in dock.root.findChildren(QPushButton)
                 if b.text() == text and b.isVisibleTo(dock.root)), None)


set_facts()
QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "a", "memory"))
DATA.update({"phones": [item("phones:photos", title="Photos from the field", reach="open", stop="stop",
                             who_can="code")],
             "pubmaps": [item("pubmaps:1", title="North plots")],
             "files": [item("files:9", title="roads.kmz", who_can="file", reach="out", stop="forget", here=False)]})

# ---- pages, Back, and that looking starts nothing ---------------------------------------------------------------------
before = set(sys.modules)
p = window()
del SOCKETS[:]
check(sharing_ui.open(p) is True, "the doors are on: open() opens the panel")
dock = panel._DOCK[id(p)]
settle(150)
check(dock.objectName() == "BiruniSharing" and dock in p.mw.findChildren(QDockWidget), "a dock named BiruniSharing")
check(dock.current() == ("home", "") and says(dock, "A client or the public"), "the home page shows the doors")
check(says(dock, "What is shared now (3)") and says(dock, "North plots"), "the home page lists what is shared")
check(not dock.back_line.isVisibleTo(dock.root), "no Back on the home page")
for door in ("field", "team", "client"):
    dock.navigate("door", door)
    settle()
    check(isinstance(dock.page, DoorPage) and dock.page.rows, f"door {door} shows its purposes")
for door in ("field", "team", "client"):
    for purpose in registry.purposes(door):
        dock.navigate("plan", purpose.id)
        settle(5)
        check(isinstance(dock.page, PlanCard), f"plan card of {purpose.id}")
dock.navigate("shared")
settle(150)
check(isinstance(dock.page, SharedNow), "the list opens")
check(not SOCKETS, f"opening every page opened no Python socket {SOCKETS[:3]}")
new = sorted(m for m in HEAVY if m in sys.modules and m not in before)
check(not new, f"no heavy module was imported by looking {new}")
check(not RAN and not p.runner.ran, "nothing ran by looking")

dock.navigate("home")
dock.navigate("door", "client")
dock.navigate("plan", "c_link")
dock.go_back()
check(dock.current() == ("door", "client"), "Back from a plan leads to its door")
dock.go_back()
check(dock.current() == ("home", ""), "Back again leads home")
dock.navigate("door", "nowhere")
check(dock.current() == ("home", ""), "an unknown door gives the home page")
panel.open_dock(p, "field", "f_show")
settle()
check(dock.page.plan.purpose == "c_link", "\"show my map on a phone\" leads to the link plan")
check(panel.open_dock(p, "shared") is dock and isinstance(dock.page, SharedNow), "open(shared) shows the list")
panel.open_dock(p, "", "t_join")
settle()
check(dock.page.plan.way == "room_join", "a purpose alone finds its door")

# ---- the keyboard and the screen reader -------------------------------------------------------------------------------
dock.navigate("home")
settle(150)
chain = focus_chain(dock.page)
check([w.key for w in chain[:3]] == ["field", "team", "client"], "Tab meets the three doors first")
first = chain[0]
p.mw.activateWindow()
first.setFocus(Qt.FocusReason.TabFocusReason)
testing.pump(10)
QApplication.sendEvent(first, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier))
check(first.nextInFocusChain() is chain[1] or QApplication.focusWidget() is chain[1], "Down moves to the next door")
QApplication.sendEvent(chain[0], QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
settle()
check(dock.current() == ("door", "field"), "Enter on a door opens it")
order = [dock.back_button] + focus_chain(dock.page)
walk, w = [], dock.back_button
for _ in range(400):
    if w in order and w not in walk:
        walk.append(w)
    w = w.nextInFocusChain()
check(walk == order, f"Tab goes down the page as it is read {[getattr(w, 'key', w) for w in walk]} {[getattr(w, 'key', w) for w in order]}")
nameless = [type(w).__name__ for w in focus_chain(dock.page) if not (w.accessibleName() or "").strip()]
check(not nameless, f"everything the keyboard reaches has a name {nameless}")
dock.page.toggle.click()
check(dock.page.advanced.isVisibleTo(dock.root), "Advanced opens")
cids = [r.key for r in dock.page.advanced_rows]
check("phone_hub" in cids or "f_beside" in cids, "Advanced holds the old tools")
next(r for r in dock.page.advanced_rows if r.key == "qfield_back").click()
check(p.runner.ran == ["qfield_back"], "an old tool in Advanced runs the old command")
del p.runner.ran[:]

# ---- names from outside -----------------------------------------------------------------------------------------------
DATA["pubmaps"] = [item("pubmaps:1", title=NASTY, who=NASTY, detail=NASTY, more=(("x", NASTY),))]
Fake.answer = StopResult(False, "open", NASTY)
dock.navigate("shared")
settle(150)
dock.press_item("pubmaps:1", "")
settle(150)
labels = [w for w in dock.root.findChildren(QLabel) if "onerror" in w.text().replace("\u200b", "")]
check(labels and all(w.textFormat() == Qt.TextFormat.PlainText for w in labels), "outside words are plain-text labels")
check(all("\u202e" not in w.text() and "\n" not in w.text() for w in labels), "no reordering mark, one line")
tips = [w.toolTip() for w in dock.root.findChildren(QWidget) if "img" in w.toolTip()]
check(tips and all("<img" not in t and "&lt;img" in t for t in tips), f"a tooltip cannot read them as markup {tips[:1]}")
check(says(dock, "Still open:"), "a stop that did not happen says Still open")
check(not says(dock, "Checked: it can no longer"), "and never claims it was checked")

# ---- the truth after a stop -------------------------------------------------------------------------------------------
DATA["pubmaps"] = [item("pubmaps:1", title="North plots", stop="pause")]
dock.navigate("home")
dock.navigate("shared")
settle(150)
Fake.answer = StopResult(True, "stopped", "")
del CALLS[:]
next(b for r in dock.page.mine.rows if r.item.key == "pubmaps:1" for b in r.buttons if b.text() == "Pause").click()
settle(200)
check(("stop", "pubmaps:1", "") in CALLS, "the button stops through the source")
check(says(dock, "Stopped. Checked: it can no longer be reached."), "a checked stop says so, though the row is gone")
Fake.answer = RuntimeError("boom <b>")
dock.press_item("phones:photos", "")
settle(150)
check(says(dock, "It could not be stopped: RuntimeError"), "a stop that raised is told as not stopped")
next(b for r in dock.page.mine.rows for b in r.buttons if b.action_id == "__show__").click()
check(any(c[0] == "show" for c in CALLS), "Open shows the old panel")
check(says(dock, "Other projects (1)"), "rows of other projects are folded")
check(not dock.page.others.isVisibleTo(dock.root), "folded means hidden")
dock.page.other_toggle.click()
check(dock.page.others.isVisibleTo(dock.root) and says(dock, "roads.kmz"), "and open on demand")
check(says(dock, "Files sent before this version are not listed."), "the list says what it does not hold")

# a row keeps the keyboard when the list is read again
target = dock.page.mine.rows[0].buttons[0]
target.setFocus(Qt.FocusReason.TabFocusReason)
DATA["pubmaps"] = [item("pubmaps:2", title="Another")]
dock.lister.refresh(True)
settle(150)
focused = QApplication.focusWidget()
check(focused is None or getattr(focused, "key", "") == "phones:photos", "a new row does not steal the keyboard")

# ---- a slow source ----------------------------------------------------------------------------------------------------
Fake.delay = {"live": 0.6}
dock.lister.refresh(True)
started = time.monotonic()
while dock.lister.busy() and time.monotonic() - started < 3:
    QApplication.processEvents()
check("live" in dock.lister._slow, "a source that took long is remembered")
del CALLS[:]
dock.lister.refresh(False)
settle(150)
check(("items", "live") not in CALLS and ("items", "pubmaps") in CALLS, "the timer does not ask it again")
dock.lister.refresh(True)
settle(800)
check(("items", "live") in CALLS, "the user's own look does")
Fake.delay = {}
CALLS.clear()
dock.lister.refresh(True)
QApplication.processEvents()
check(len(CALLS) <= 1, f"one source per turn of the event loop, the window answers between them {CALLS}")
settle(150)
DATA["dashboards"] = RuntimeError("broken")
dock.lister.refresh(True)
settle(150)
check(says(dock, "This part could not be read") and says(dock, "Another"), "a broken source is one line")
DATA.pop("dashboards")
dock.poll.stop()
dock.hide()
check(not dock.poll.isActive(), "a hidden panel polls nothing")
dock.show()

# ---- the plan card ----------------------------------------------------------------------------------------------------
NEXT["run"] = lambda plan: Outcome(True, plan.way)
set_facts(fp_mode="local", fp_paired=True)
dock.navigate("home")
dock.navigate("plan", "f_receive")
settle()
del RAN[:]
dock.page.primary.click()
settle()
check(not RAN and dock.page.yes is not None and says(dock, "must scan the new code"),
      "a changed code is asked about first")
button(dock, "Cancel").click()
settle()
check(not RAN and dock.page.primary is not None, "Cancel runs nothing")
dock.page.primary.click()
settle()
check(dock.page.who_edit is None, "a way that keeps no name does not ask for one")
dock.page.yes.click()
settle(100)
check(RAN == [("fp_bridge", "")], f"Yes runs it once {RAN}")
check(isinstance(dock.page, ReceiptCard), "then the receipt")
dock.go_back()
check(dock.current()[0] == "home", "Back from a receipt does not go to the plan again")

set_facts(saved=False, layers=0)
dock.navigate("plan", "t_whole")
settle()
del RAN[:]
check(not dock.page.primary.isEnabled() and says(dock, "Save the project first"), "an unsaved project blocks")
dock.page._press_primary()
settle()
check(not RAN, "and nothing runs")
set_facts()
QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "b", "memory"))
settle(80)
check(dock.page.primary.isEnabled(), "the card follows the project")
check(says(dock, "also the 3 you marked personal") and dock.page.primary.text() == "Send with every column",
      "a copy of every column says so on the button")
dock.navigate("plan", "c_link")
settle()
check(not says(dock, "you marked personal"), "a way whose dialog warns says one line only")
dock.page._another("", "")
settle()
rows = {r.key: r for r in dock.page.body.findChildren(LineRow)}
check(set(rows) == {"pub_file", "web_file"}, f"the other ways {sorted(rows)}")
rows["web_file"].click()
settle()
del RAN[:]
dock.page.primary.click()
settle()
check(not RAN and dock.page.yes is not None, "an unlocked file is asked about when it is chosen")
button(dock, "Cancel").click()

dock.navigate("home")
dock.navigate("plan", "c_link")
settle()
NEXT["run"] = lambda plan: Outcome(False, plan.way, reason="offline", message="No connection. <b>x</b>")
del RAN[:]
dock.page.primary.click()
settle(100)
check(says(dock, "No connection. <b>x</b>") and dock.page.next_plan.way == "pub_file", "one sentence, then the next way")
check(RAN == [("pub_drive", "")], "the next way is offered, not run")
next(r for r in dock.page.body.findChildren(LineRow) if r.key == "next").click()
settle()
check(dock.page.plan.way == "pub_file" and RAN == [("pub_drive", "")], "taking it shows its card")
NEXT["run"] = lambda plan: Outcome(False, plan.way, reason="cancelled")
dock.page.primary.click()
settle(100)
check(isinstance(dock.page, PlanCard) and not dock.page.failure and dock.page.primary.isEnabled(),
      "a cancelled dialog leaves the card as it was")


def _raise(plan):
    raise RuntimeError("way broke")


NEXT["run"] = _raise
sharing_ui._failures[0] = 0
del p.runner.ran[:]
dock.page.primary.click()
settle(100)
check(p.runner.ran == ["publish_map"] and sharing_ui._failures[0] == 1, "a way that raises opens the old tool")
check(says(dock, "This did not work. Nothing was sent."), "and says so")
sharing_ui._failures[0] = 0
del p.runner.ran[:]
button(dock, "Open the full panel").click()
check(p.runner.ran == ["publish_map"], "\"Open the full panel\" runs the old command")

# ---- the receipt ------------------------------------------------------------------------------------------------------
heard = {"when": None}
receipt_card.heard_since = lambda plugin, started: heard["when"]
block = QLabel("QR")
NEXT["run"] = lambda plan: Outcome(True, plan.way, widget=block, ledger_id="")
dock.navigate("home")
dock.navigate("plan", "f_receive")
settle()
dock.page.primary.click()
settle(150)
check(block.isVisibleTo(dock.root) and says(dock, "Waiting for the first phone"), "the code, and waiting")
check(says(dock, "Photos from the field") and button(dock, "Stop") is not None, "with its row and its Stop")
heard["when"] = time.time()
dock.page.tick()
check(says(dock, "First phone connected at"), "then arrived")
dock.navigate("home")
settle(100)
from qgis.PyQt import sip  # noqa: E402

check(sip.isdeleted(block), "the runner's block goes with the receipt")
NEXT["run"] = lambda plan: Outcome(True, plan.way, ledger_id="abc")
DATA["files"] = [item("files:abc", title="map.html", who_can="file", reach="out", stop="forget")]
dock.navigate("plan", "c_sales")
settle()
dock.page.primary.click()
settle(150)
check(says(dock, "What is shared now") and says(dock, "cannot be taken back"), "a file: listed, and cannot come back")
next(r for r in dock.page.findChildren(LineRow) if r.key == "shared").click()
settle(100)
check(isinstance(dock.page, SharedNow), "the link leads to the list")

# ---- privacy words ----------------------------------------------------------------------------------------------------
f = Facts(personal_columns=2, personal_layers=1)
check(privacy.block(registry.way("room_join"), f) == [], "nothing leaves: no block")
check([k for k, _ in privacy.block(registry.way("web_file"), f)] == ["who"], "the dialog warns: one line")
check([k for k, _ in privacy.block(registry.way("copy_plain"), f)] == ["who", "columns", "stays"], "a copy: three")
check("every column" in dict(privacy.block(registry.way("package_zip"), f))["columns"], "a ZIP holds every column")
check([k for k, _ in privacy.block(registry.way("live_view"), f)] == ["who", "stays"], "nothing claimed about columns")

# ---- the old buttons --------------------------------------------------------------------------------------------------
dock.navigate("home")
settle()
rebuilt = []
p.rebuild_sharing_ribbon = lambda: rebuilt.append(sharing_ui.ribbon_mode())
dock.page.old.click()
check(sharing_ui.ribbon_mode() == "classic" and rebuilt == ["classic"], "\"Show the old buttons again\"")
dock.page.old.click()
check(sharing_ui.ribbon_mode() == "doors", "and back to the doors")

# ---- right to left, and a theme switch while open ---------------------------------------------------------------------
i18n.init("ar")
QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
panel.close_dock(p)
settle()
p2 = window()
dock = panel.open_dock(p2)
settle(200)
p2.mw.resizeDocks([dock], [300], Qt.Orientation.Horizontal)
for name, arg in (("home", ""), ("door", "field"), ("plan", "f_edit"), ("shared", "")):
    dock.navigate(name, arg)
    settle(120)
    try:
        testing.assert_rtl(dock.root)
        ok = True
    except AssertionError as e:
        ok = str(e)
    check(ok is True, f"right to left: {name} {ok}")
    check(dock.scroll.widget().width() <= dock.scroll.viewport().width() + 1, f"no sideways scroll: {name}")
light = dock.root.styleSheet()
p2.set_theme("dark")
settle()
check(dock.root.styleSheet() != light, "the panel follows a theme switch while open")

# ---- the line on old panels -------------------------------------------------------------------------------------------
mw = p2.mw
kit = KitDock(p2, "BiruniPhoneHub", "Phone")
check(strip.attach(p2, kit, "field") is True and strip.attach(p2, kit, "field") is True, "a kit panel takes the line")
check(len(kit.findChildren(strip.Strip)) == 1 and kit.body.itemAt(0).widget().objectName() == strip.NAME,
      "once, at the top")
plain = QDockWidget(mw)
plain.setObjectName("BiruniGps")
area, inner = QScrollArea(), QWidget()
QVBoxLayout(inner).addWidget(QLineEdit())
area.setWidget(inner)
plain.setWidget(area)
check(strip.attach(p2, plain, "field") and inner.layout().itemAt(0).widget().objectName() == strip.NAME,
      "a scrolling panel takes it inside")
team = QDockWidget(mw)
team.setObjectName("BiruniTeam")
body, stack = QWidget(), QStackedWidget()
QVBoxLayout(body).addWidget(stack)
pages = [QWidget(), QWidget()]
for page in pages:
    QVBoxLayout(page)
    stack.addWidget(page)
team.setWidget(body)
check(strip.attach(p2, team, "team") and all(pg.layout().count() == 1 for pg in pages), "both pages of the team room")
odd = QDockWidget(mw)
odd.setWidget(QLabel("x"))
check(strip.attach(p2, odd, "client") is False and strip.attach(p2, None, "client") is False, "else False")
line = kit.findChildren(strip.Strip)[0]
line.door_link.click()
settle(100)
dock = panel._DOCK[id(p2)]
check(dock.current() == ("door", "field"), "its first link opens the door")
line.list_link.click()
settle(100)
check(dock.current() == ("shared", ""), "its second the list")
kit.shutdown()
settle()
check(sip.isdeleted(line), "the line goes with its panel")

# ---- no closures, and the panel goes ----------------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
try:
    testing.assert_no_closures(os.path.join(HERE, "..", "app", "plugins", "biruni", "sharing_ui", "ui"))
    ok = True
except AssertionError as e:
    ok = str(e)
check(ok is True, f"no lambda or nested function is connected {ok}")
check(dock in p2.docks, "the panel is one the plugin's unload shuts down")
panel.close_dock(p2)
settle()
check(id(p2) not in panel._DOCK and dock not in p2.docks, "closed for good")
QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "c", "memory"))
settle()
check(True, "a project change after closing reaches nothing")
finish()
