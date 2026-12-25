r"""sharing_ui: the plain values, the switches, the fallbacks and the activity listener (R5 WP0).

Run:  engine\bin\python-qgis.bat tests\test_sharing_model.py
"""
import ast
import glob
import os
import re

from sharing_testlib import HERE, WORK, check, finish

from qgis.core import QgsProject, QgsSettings
from qgis.PyQt.QtWidgets import QMenu

import biruni.sharing_ui as su
from biruni.commands import CATALOG
from biruni.sharing_ui import model, registry
from biruni.sharing_ui.ledger import Ledger
from biruni.sharing_ui.sources import base

PKG = os.path.join(HERE, "..", "app", "plugins", "biruni", "sharing_ui")


def imports_of(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    return [(n.module or "") + " " + " ".join(a.name for a in n.names) if isinstance(n, ast.ImportFrom)
            else " ".join(a.name for a in n.names) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]


for name in ("model", "choose", "ledger", "registry", "words"):
    bad = [i for i in imports_of(os.path.join(PKG, name + ".py")) if "QtWidgets" in i or "QtGui" in i or "gui" in i.split()]
    check(not bad, f"{name} imports no widgets {bad}")
for name in ("model", "ledger"):
    head = [i for i in imports_of(os.path.join(PKG, name + ".py")) if i.startswith("qgis ")]
    check(name == "ledger" or not head, f"{name} needs no QGIS")

# ---- words: no route name is ever shown ---------------------------------------------------------------------------
text = open(os.path.join(PKG, "words.py"), encoding="utf-8").read()
said = [n.args[0].value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr"
        and n.args and isinstance(n.args[0], ast.Constant)]
bad = [s for s in said if re.search(r"(?i)\b(relay|tunnel|bridge|mailbox|worker|shard|cloudflare)", s)]
check(said and not bad, f"{len(said)} sentences, none names a route {bad}")

f = model.Facts(fp_mode="own")
check(f.fp_away and not f.fp_near, "an own address works from anywhere")
check(model.Facts().fp_near and model.Facts(fp_mode="local").fp_near, "nothing saved and local are nearby")

# ---- the switches ---------------------------------------------------------------------------------------------------
os.environ.pop("BIRUNI_SKIP_EXTRAS", None)
check(su.enabled() and su.ribbon_mode() == "doors", "the doors are on by default")
su.set_ribbon_mode("classic")
check(su.ribbon_mode() == "classic", "the classic ribbon is kept")
su.set_ribbon_mode("doors")
su.set_enabled(False)
check(not su.enabled(), "switched off")
su.set_enabled(True)
for value in ("sharing_doors", "x, sharing doors"):
    os.environ["BIRUNI_SKIP_EXTRAS"] = value
    check(not su.enabled(), f"BIRUNI_SKIP_EXTRAS={value} switches the doors off")
os.environ.pop("BIRUNI_SKIP_EXTRAS")

calls = []


def boom():
    raise RuntimeError("x")


su.run(lambda: calls.append("new"), lambda: calls.append("old"))
check(calls == ["new"], "a door that works runs alone")
su.run(lambda: False, lambda: calls.append("old"))
check(calls[-1] == "old", "a door that says no falls back")
del calls[:]
for _ in range(su.LIMIT):
    su.run(boom, lambda: calls.append("old"))
check(calls == ["old"] * su.LIMIT, "a door that raises runs the old command")
check(not su.enabled(), "after three failures the doors are off for the session")
su.run(lambda: calls.append("new"), lambda: calls.append("old"))
check(calls[-1] == "old", "and every door button runs its old command")
su.set_enabled(True)
check(su.enabled(), "switching on again forgets the failures")


# ---- the panel is not built yet: the caller is told to fall back ------------------------------------------------
class Plugin:
    ran = []

    class runner:  # noqa: N801
        @staticmethod
        def execute(cmd):
            Plugin.ran.append(cmd.id)


check(su.open(Plugin()) in (True, False), "opening never raises")
su.set_enabled(True)
menu = QMenu()
su.old_menu(Plugin(), "field", menu)
su.set_enabled(True)
shown = menu.actions()
check(len(shown) >= len(registry.commands("field")), f"the arrow menu holds every old command ({len(shown)})")
if len(shown) == len(registry.commands("field")):     # lane C's menu is not there yet: the plain fallback
    shown[0].trigger()
    check(Plugin.ran == ["field_photos"], "an old command of the menu runs by its id")

# ---- the list: a broken source never empties it -----------------------------------------------------------------


class Good(base.Source):
    name = "good"

    def items(self, plugin, ledger):
        return [model.Item("good:1", "good", "k", "Other", here=False), model.Item("good:2", "good", "k", "Mine")]


class Bad(base.Source):
    name = "bad"

    def items(self, plugin, ledger):
        raise OSError("gone")


rows = base.collect(None, None, (Good(), Bad()))
check([r.key for r in rows] == ["good:2", "bad:unreadable", "good:1"], f"this project first, the broken part one line {[r.key for r in rows]}")
check(base.loaded("field_photos.dock") is None, "asking whether a module is loaded does not load it")
check(len(registry.sources()) == len(registry.SOURCE_MODULES), "every source module gives its source")

# ---- the activity listener ----------------------------------------------------------------------------------------
QgsSettings().remove("biruni/sharing/ledger")
QgsProject.instance().setFileName(os.path.join(WORK, "p.qgz"))
path = os.path.join(WORK, "North plots.html")
su.on_activity("share", "web_map", "North plots.html", "", 2, path)
su.on_activity("share", "web_map", "North plots.html", "", 2, path)
su.on_activity("share", "publish_map", "Map", "", 2, "Google Drive")
su.on_activity("share", "field_returned", "back", "", 2, path)
su.on_activity("edit", "web_map", "x", "", 1, path)
lines = Ledger().lines()
check(len(lines) == 1 and lines[0]["kind"] == "web_map" and lines[0]["path"] == path
      and lines[0]["project"] == QgsProject.instance().fileName() and lines[0]["who_can"] == "file",
      f"a file that left is one line; uploads and returns are none ({len(lines)})")
link = "https://map.biruni-gis.com/#k=" + "Ab1" * 15
check(su.note("web_map", link) and "Ab1Ab1" not in str(Ledger().lines()), "note() keeps no link and does not raise")
su.on_activity("share", "site", link, "", 1, os.path.join(WORK, "site"))
last = Ledger().lines()[-1]
check(last["kind"] == "site" and last["title"] == "\u2026", "a masked title still leaves the line of the file")
check(callable(su.install(None)), "install works before activity.LISTENERS exists")
finish()
