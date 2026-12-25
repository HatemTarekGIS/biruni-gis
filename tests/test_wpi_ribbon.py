r"""R5: the ribbon with the three sharing doors, the ribbon of before, and nothing lost between them.

Run:  engine\bin\python-qgis.bat tests\test_wpi_ribbon.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtWidgets import QMenu, QToolButton  # noqa: E402

from biruni import sharing_ui  # noqa: E402
from biruni.commands import CATALOG  # noqa: E402
from biruni.plugin import BiruniPlugin  # noqa: E402
from biruni.ribbon import Ribbon  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class _Theme:
    def tokens(self):
        class _All(dict):
            def __missing__(self, _k):
                return "#808080"
        return _All()


class _Runner:
    ran = []

    def available(self, _c):
        return True

    def qaction(self, _n):
        return None

    def dock(self, _n):
        return None

    def execute(self, c):
        self.ran.append(c.id)


class _Plugin:
    theme = _Theme()
    runner = _Runner()
    iface = None
    shell = None

    def build_file_menu(self):
        return QMenu()

    def fill_theme_menu(self, m): pass
    def fill_language_menu(self, m): pass
    def fill_help_menu(self, m): pass
    def fill_all_menus(self, m): pass
    def on_tab_shown(self, key): pass
    def build_plugins_tab(self, r=None): pass

    fill_workbench_menu = BiruniPlugin.fill_workbench_menu
    build_ribbon = BiruniPlugin.build_ribbon


DOORS = ("share_field", "share_team", "share_client", "shared_now")


def build(mode):
    sharing_ui.set_ribbon_mode(mode)
    plugin = _Plugin()
    rib = Ribbon(plugin)
    rib.use_workbench("all")
    plugin.build_ribbon(rib)
    out = []
    for tab, page in rib.pages.items():
        for group in rib.scroller(page).groups():
            for button in group.findChildren(QToolButton):
                if hasattr(button, "cmd"):
                    out.append((tab, group.title, button.cmd.id))
    return plugin, rib, out


def actions(menu):
    for a in menu.actions():
        if a.menu() is not None:
            yield from actions(a.menu())
        elif not a.isSeparator():
            yield a


plugin, _rib, doors = build("doors")
_p, _r, classic = build("classic")
ids = [c for _t, _g, c in doors]
check([c for t, g, c in doors if t == "share" and g == "Share with"] == list(DOORS),
      "Share tab: the three doors and the list")
check(("data", "Field work", "share_field") in doors, "Data tab: the field door")
check(("team", "Team Room", "share_team") in doors and ("team", "Team Room", "shared_now") in doors,
      "Team tab: the colleagues door and the list")
check(not [c for _t, _g, c in classic if c in DOORS], "the old buttons: no door anywhere")
for cid in ("field_photos", "vehicles", "phone_gps", "phone_hub", "publish_map", "live_share", "web_map", "dashboard",
            "team_room", "map_service", "qfield_send", "qfield_back"):
    check(any(c == cid for _t, _g, c in classic), "the old buttons hold %s" % cid)

gone = sorted({c for _t, _g, c in classic} - set(ids))
everything = set()
for door in ("field", "team", "client"):
    menu = QMenu()
    sharing_ui.old_menu(plugin, door, menu)
    found = {a.text().replace("&&", "&") for a in actions(menu)}
    check(found, "the %s door has an arrow menu (%d lines)" % (door, len(found)))
    everything |= found
for cid in gone:
    label = CATALOG[cid].label.replace("\n", " ")
    check(label in everything, "%s left the ribbon and is in a door's arrow (%s)" % (cid, label))
check(sharing_ui._failures[0] == 0, "the doors' own menus were used, not the fallback")

sharing_ui.set_ribbon_mode("doors")
print("\n" + ("FAILED: %d" % len(failures) if failures else "ALL PASSED"), flush=True)
os._exit(1 if failures else 0)
