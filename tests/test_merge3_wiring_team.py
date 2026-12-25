r"""The team panel with the merge engine (WP-I): a member's value replaced through the host's stream is recorded, and
the "newest save wins" record is shown as a card with its own sentence, "Join both" when the two shapes can be
joined, and a plain line when they cannot.

Run:  engine\bin\python-qgis.bat tests\test_merge3_wiring_team.py
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, section  # noqa

from qgis.core import (QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni.secure import crypto  # noqa: E402
from biruni.team import code as codes, dock as td, features, peer, rules  # noqa: E402
from biruni.team.node import Node  # noqa: E402
from biruni.team.store import Store  # noqa: E402

# the people, layers and computers of the record's own test (its part between these two headings)
HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "test_merge3_lww_record.py"), encoding="utf-8") as fh:
    _src = fh.read()
exec(_src[_src.index("def hexwkb"):_src.index("# ---- 1. simulation")])
exec(_src[_src.index("# ---- people and real computers"):_src.index("# ---- 2. two members")])


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until is not None else True


class Bar:
    said = []

    def pushMessage(self, _title, text, *_a, **_k):  # noqa: N802
        Bar.said.append(text)


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)

    def mainWindow(self):  # noqa: N802
        return self.mw

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def messageBar(self):  # noqa: N802
        return Bar()

    def activeLayer(self):  # noqa: N802
        return None


class Plugin:
    def __init__(self):
        from biruni.theme import ThemeManager

        self.iface, self.toolbox = Iface(), None
        self.theme = ThemeManager(self.iface.mw)
        self.theme.set_mode("light")


plugin = Plugin()
panel = td.open_dock(plugin)
kept = []
NORTH = "POLYGON((0 0,10 0,10 12,0 12,0 0))"
SOUTH = "POLYGON((0 -2,10 -2,10 10,0 10,0 -2))"


def replaced(tag, mine, theirs):
    """Ali (a room member) edits, then the boss's newer save of the same feature arrives in the host's stream.
    -> Ali's node, layer."""
    a, al = make_node(ali, tag + "a")
    b, bl = make_node(boss, tag + "b")
    b.role = "member"
    QgsProject.instance().addMapLayer(al)
    edit(b, bl, **theirs)
    op = b.store.outbox(10)[-1]
    edit(a, al, **mine)
    op["hlc"] = [op["hlc"][0] + 10_000, 0]
    entry = {"seq": 1, "uid": op["uid"], "epoch": 1, "author": boss["id"], "name": "Boss", "ts": op["ts"],
             "layer": "L1", "fid": op["fid"], "kind": "put", "state": op["state"], "prev": op["base"], "ver": 1,
             "sig": op["sig"], "note": None, "lww": {"hlc": op["hlc"], "set": op["set"]}}
    a.apply_entries([entry])
    kept.append((a, al, b, bl))
    return a, al


def card_of(node, lyr):
    panel.attach(node)
    check(pump(10, lambda: panel.cards.cards()), "the conflicts tab shows a card")
    return panel.cards.cards()[0]


def texts(card):
    from qgis.PyQt.QtWidgets import QLabel

    return " | ".join(w.text() for w in card.findChildren(QLabel))


def press(card, choice):
    next(b for b in card.buttons if b.choice == choice).click()


def stream_value():
    a, al = replaced("field", {"owner": "Ali's"}, {"owner": "Boss's"})
    cs = a.store.open_conflicts()
    check(state_of(al)["a"]["owner"] == "Boss's" and len(cs) == 1 and cs[0]["mode"] == "lww"
          and cs[0]["items"][0]["mine"] == "Ali's", f"a value replaced through the stream is recorded ({cs})")
    card = card_of(a, al)
    check("newer change" in texts(card) and "Ali" in texts(card) and "vertices" not in texts(card),
          f"the card says what happened ({texts(card)})")
    check([b.choice for b in card.buttons] == ["mine", "keep"], "two choices for a value")
    press(card, "mine")
    check(pump(10, lambda: state_of(al)["a"]["owner"] == "Ali's" and not a.store.open_conflicts()),
          "Put mine back writes it and closes the record")


def joinable():
    a, al = replaced("join", {"wkt": NORTH}, {"wkt": SOUTH})
    card = card_of(a, al)
    check([b.choice for b in card.buttons] == ["mine", "keep", "join"], f"Join both is offered ({texts(card)})")
    check("vertices" not in texts(card), "it does not say the same points were moved")
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest

    QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    check(pump(5, lambda: panel.legend.isVisibleTo(panel.cards_scroll.parentWidget())),
          "the shapes are drawn on the map, with their legend")
    if os.environ.get("SHOTS"):        # a picture of the card, for a person to look at
        panel.resize(380, 800)
        panel.tabs.setCurrentWidget(panel.cards_scroll.parentWidget())
        pump(1)
        panel.grab().save(os.path.join(os.environ["SHOTS"], "team_card.png"))
    press(card, "join")
    check(pump(10, lambda: not a.store.open_conflicts()), "the record is closed")
    check({(0.0, 12.0), (10.0, 12.0), (0.0, -2.0), (10.0, -2.0)} <= ring(al), f"both edits are in ({ring(al)})")


def not_joinable():
    a, al = replaced("apart", {"wkt": "POLYGON((0 0,10 0,15 15,0 10,0 0))"},
                     {"wkt": "POLYGON((0 0,10 0,7 7,0 10,0 0))"})
    card = card_of(a, al)
    check([b.choice for b in card.buttons] == ["mine", "keep"] and "cannot be joined" in texts(card),
          f"the two shapes cannot be joined, said plainly ({texts(card)})")
    press(card, "keep")
    check(pump(10, lambda: not a.store.open_conflicts()) and (7.0, 7.0) in ring(al), "keeping what is there closes it")


def previous_way():
    from biruni import merge3

    a, al = replaced("old", {"owner": "Ali's"}, {"owner": "Boss's"})
    merge3.set_enabled("room", False)
    try:
        panel.attach(a)
        check(pump(10, lambda: panel.conflicts.count() == 1) and panel.cards_scroll.isHidden()
              and not panel.conflicts.isHidden(), "the previous way shows the list")
    finally:
        merge3.set_enabled("room", True)


section(stream_value)
section(joinable)
section(not_joinable)
section(previous_way)
done()
