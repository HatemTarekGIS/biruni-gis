"""R5 lane A: the panel drawn with made-up data. Checks that nothing is cut or scrolls sideways at the narrowest
dock, in Arabic and English, light and dark; with BIRUNI_SHOTS set it also writes the pictures there.

The rows and runners are stand-ins (lanes B and C); every key, name and link in them is made up. Words not yet in
i18n are read from BIRUNI_R5_STRINGS (a folder of */strings.json) or from _scratch\\r5 beside the worktree."""
import glob
import json
import os
import sys
import types

import sharing_testlib  # noqa: F401 - starts the application with its own profile
from sharing_testlib import check, finish

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from biruni import i18n
from biruni.sharing_ui import facts as factsmod, registry
from biruni.sharing_ui.model import Facts, Item, Outcome, StopResult
from biruni.sharing_ui.sources import base
from biruni.sharing_ui.ui import panel, receipt_card
from biruni.sharing_ui.ui.door_page import LineRow
from biruni.ui_kit import testing

SHOTS = os.environ.get("BIRUNI_SHOTS", "")
HERE = os.path.dirname(os.path.abspath(__file__))
STRINGS = os.environ.get("BIRUNI_R5_STRINGS") or os.path.join(HERE, "..", "..", "..", "r5")


def language(code):
    i18n.init(code)
    if code != "en":
        for path in sorted(glob.glob(os.path.join(STRINGS, "*", "strings.json"))):
            with open(path, encoding="utf-8") as f:
                i18n._strings.update(json.load(f).get(code, {}))
    rtl = Qt.LayoutDirection.RightToLeft if code in ("ar", "fa") else Qt.LayoutDirection.LeftToRight
    QApplication.setLayoutDirection(rtl)


# ---- stand-ins ------------------------------------------------------------------------------------------------------
def fake_items():
    now = "2026-12-20T08:15:00Z"
    return {
        "phones": [Item("phones:photos", "phones", "photos", "Photos from the field", since=now, who_can="code",
                        reach="open", stop="stop", detail="2 phones", more=(("code", "Replace the code"),))],
        "pubmaps": [Item("pubmaps:1", "pubmaps", "pubmap", "North plots", who="Eng. Sami", since=now,
                         who_can="link", reach="online", stop="pause", more=(("remove", "Remove from the internet"),))],
        "rooms": [Item("rooms:1", "rooms", "room", "Survey 12", since=now, who_can="members", reach="open",
                       stop="leave", detail="3 members")],
        "dashboards": [Item("dashboards:1", "dashboards", "card", "<b>Water</b> <img src=x> dashboard", since=now,
                            who_can="link", reach="paused", stop="remove")],
        "files": [Item("files:1", "files", "web_map", "very_long_file_name_of_the_northern_district_web_map_final2.html",
                       who="\u202eevil", since=now, who_can="file", reach="out", stop="forget"),
                  Item("files:2", "files", "kmz", "roads.kmz", since=now, who_can="file", reach="out", stop="forget",
                       here=False, project="C:/x/other.qgz")],
    }


DATA = {}
STOPPED = []


class Fake(base.Source):
    def __init__(self, name):
        self.name = name

    def items(self, plugin, ledger):
        return list(DATA.get(self.name, ()))

    def stop(self, plugin, item, parent=None, action=""):
        STOPPED.append((item.key, action))
        DATA[self.name] = [i for i in DATA[self.name] if i.key != item.key]
        return StopResult(True, "stopped", "")

    def show(self, plugin, item):
        STOPPED.append((item.key, "show"))


registry.sources = lambda: tuple(Fake(n) for n in ("phones", "live", "dashboards", "pubmaps", "rooms", "files"))

FACTS = {"saved": True, "layers": 3, "fp_near": True, "lan": True, "drive_desktop": True, "pub_online": True,
         "has_dashboard": True, "r4": True, "personal_columns": 4, "personal_layers": 2}


def set_facts(**kw):
    values = dict(FACTS, **kw)
    values.pop("fp_near", None)
    factsmod.quick = lambda plugin: Facts(**values)


class Runner:
    def __init__(self):
        self.ran = []

    def execute(self, command):
        self.ran.append(command.id)


OUTCOME = {}


def fake_way_module(door):
    mod = types.ModuleType(f"biruni.sharing_ui.ways.{door}")

    def run(plugin, parent, plan, who=""):
        OUTCOME["ran"] = (plan.way, who)
        return OUTCOME["next"](plan)

    mod.run = run
    mod.WAYS = ()
    sys.modules[mod.__name__] = mod


receipt_card.heard_since = lambda plugin, started: None       # as a phone panel that heard nobody yet

for _door in ("field", "team", "client"):
    fake_way_module(_door)


def qr_widget():
    """A square with a made-up pattern, standing where the runner's own QR block goes."""
    from qgis.PyQt.QtGui import QColor, QPainter, QPixmap

    side = 140
    pm = QPixmap(side, side)
    pm.fill(QColor("white"))
    p = QPainter(pm)
    for x in range(20):
        for y in range(20):
            if (x * 7 + y * 11 + x * y) % 3 == 0 or (x < 5 and y < 5) or (x > 14 and y < 5) or (x < 5 and y > 14):
                p.fillRect(10 + x * 6, 10 + y * 6, 6, 6, QColor("black"))
    p.end()
    label = QLabel()
    label.setPixmap(pm)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


# ---- the window -----------------------------------------------------------------------------------------------------
def plugin(mode):
    p = testing.FakePlugin(mode)
    p.runner = Runner()
    p.mw.resize(1366, 720)
    p.mw.show()
    return p


def settle(ms=60):
    testing.pump(ms)
    testing.gc_storm(1)
    testing.pump(10)


def sized(dock, width=300):
    p = dock.plugin
    p.mw.resizeDocks([dock], [width], Qt.Orientation.Horizontal)
    settle()


def cut(dock):
    """What is cut or too wide: a list of words."""
    bad = []
    body = dock.scroll.widget()
    if body.width() > dock.scroll.viewport().width() + 1:
        bad.append(f"body {body.width()} wider than the view {dock.scroll.viewport().width()}")
    if body.minimumSizeHint().width() > dock.scroll.viewport().width() + 1:
        bad.append(f"body wants {body.minimumSizeHint().width()} of {dock.scroll.viewport().width()}")
    for w in dock.root.findChildren(QWidget):
        if not w.isVisibleTo(dock.root):
            continue
        right = w.mapTo(dock.root, w.rect().topRight()).x()
        left = w.mapTo(dock.root, w.rect().topLeft()).x()
        if left < -1 or right > dock.root.width() + 1:
            bad.append(f"{type(w).__name__} {w.objectName()} outside: {left}..{right}")
        if isinstance(w, QPushButton) and w.width() < w.sizeHint().width() - 1:
            bad.append(f"button cut: {w.text()} {w.width()}<{w.sizeHint().width()}")
        if isinstance(w, QLabel) and w.text() and w.wordWrap() and w.height() < w.heightForWidth(w.width()) - 1:
            bad.append(f"label cut: {w.text()[:40]} {w.height()}<{w.heightForWidth(w.width())}")
        if isinstance(w, LineRow) and w.height() < w.heightForWidth(w.width()) - 1:
            bad.append(f"row cut: {w.title()[:40]}")
    return bad


def shot(dock, name, tag):
    check(not cut(dock), f"{tag} {name}: nothing cut {cut(dock)[:4]}")
    if i18n.is_rtl():
        try:
            testing.assert_rtl(dock.root)
        except AssertionError as e:
            check(False, f"{tag} {name}: right to left: {e}")
    if SHOTS:
        testing.grab(dock, os.path.join(SHOTS, f"{name}_{tag}.png"))


def tall(dock):
    """True when the page needs no scrolling."""
    return dock.scroll.verticalScrollBar().maximum() == 0


def scene(lang, mode):
    language(lang)
    tag = f"{lang}_{mode}"
    DATA.clear()
    DATA.update(fake_items())
    set_facts()
    p = plugin(mode)
    dock = panel.open_dock(p)
    sized(dock)
    settle(200)
    shot(dock, "01_home", tag)
    check(tall(dock), f"{tag} home: three doors and three rows without scrolling "
                      f"({dock.scroll.verticalScrollBar().maximum()} px over)")
    for door in ("field", "team", "client"):
        dock.navigate("door", door)
        settle(200)
        shot(dock, f"02_door_{door}", tag)
    dock.navigate("door", "client")
    settle(100)
    dock.page.toggle.click()
    settle()
    shot(dock, "03_door_client_advanced", tag)

    dock.navigate("plan", "f_receive")
    settle()
    shot(dock, "04_plan_code", tag)
    dock.navigate("plan", "c_link")
    settle()
    shot(dock, "05_plan_link", tag)
    dock.navigate("plan", "f_edit")
    settle()
    shot(dock, "06_plan_every_column", tag)
    dock.page._another("", "") if dock.page.plan.others else None
    dock.navigate("plan", "t_together")
    settle()
    dock.page._another("", "")
    settle()
    shot(dock, "07_plan_another_way", tag)
    set_facts(saved=False, layers=0)
    dock.navigate("home")
    dock.navigate("plan", "c_link", push=True)
    settle()
    shot(dock, "08_plan_blocked", tag)
    set_facts(fp_mode="local", fp_paired=True)
    dock.navigate("home")
    dock.navigate("plan", "f_receive")
    settle()
    dock.page.primary.click()
    settle()
    shot(dock, "09_plan_ask", tag)
    set_facts()
    OUTCOME["next"] = lambda plan: Outcome(False, plan.way, reason="offline",
                                           message=i18n.tr("This did not work. Nothing was sent."))
    dock.navigate("home")
    dock.navigate("plan", "c_link")
    settle()
    dock.page.primary.click()
    settle(150)
    shot(dock, "10_failure_next_way", tag)
    OUTCOME["next"] = lambda plan: Outcome(True, plan.way, widget=qr_widget(), ledger_id="")
    dock.navigate("home")
    dock.navigate("plan", "f_receive")
    settle()
    dock.page.primary.click()
    settle(250)
    shot(dock, "11_receipt", tag)

    dock.navigate("home")
    dock.navigate("shared")
    settle(250)
    shot(dock, "12_shared", tag)
    dock.page.other_toggle.click()
    settle()
    dock.scroll.verticalScrollBar().setValue(dock.scroll.verticalScrollBar().maximum())
    shot(dock, "13_shared_bottom", tag)
    dock.scroll_to_top()
    dock.press_item("pubmaps:1", "")
    settle(250)
    shot(dock, "14_shared_after_stop", tag)
    DATA.clear()
    dock.lister.notices.clear()
    dock.lister.refresh(True)
    settle(250)
    shot(dock, "15_shared_empty", tag)
    dock.navigate("home")
    settle(200)
    shot(dock, "16_home_empty", tag)
    panel.close_dock(p)
    p.mw.close()
    settle()


def other_languages():
    """The longer languages: nothing cut on the pages with buttons (no pictures)."""
    for lang in ("es", "fa", "fr", "pt_BR", "tr"):
        language(lang)
        DATA.clear()
        DATA.update(fake_items())
        set_facts()
        p = plugin("light")
        dock = panel.open_dock(p)
        sized(dock)
        settle(150)
        bad = {}
        for name, arg in (("home", ""), ("door", "field"), ("door", "team"), ("door", "client"), ("plan", "f_edit"),
                          ("plan", "t_together"), ("plan", "c_link"), ("shared", "")):
            dock.navigate(name, arg)
            settle(100)
            if cut(dock):
                bad[f"{name} {arg}"] = cut(dock)[:3]
        dock.navigate("plan", "c_link")
        settle()
        OUTCOME["next"] = lambda plan: Outcome(True, plan.way, ledger_id="x")
        dock.page.primary.click()
        settle(200)
        if cut(dock):
            bad["receipt"] = cut(dock)[:3]
        check(not bad, f"{lang}: nothing cut on any page {bad}")
        panel.close_dock(p)
        p.mw.close()
        settle()


def switching():
    """The theme changes while the panel is open."""
    language("ar")
    DATA.clear()
    DATA.update(fake_items())
    set_facts()
    p = plugin("light")
    dock = panel.open_dock(p, "field", "f_receive")
    sized(dock)
    p.set_theme("dark")
    settle(100)
    shot(dock, "17_switched_plan", "ar_light_to_dark")
    dock.navigate("shared")
    settle(200)
    p.set_theme("light")
    settle(100)
    shot(dock, "17_switched_shared", "ar_dark_to_light")
    panel.close_dock(p)
    p.mw.close()


QApplication.setFont(QFont("Segoe UI", 9))
QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "a", "memory"))
for _lang in ("en", "ar"):
    for _mode in ("light", "dark"):
        scene(_lang, _mode)
other_languages()
switching()
finish()
