r"""The doors never leave the user without the tool (R5 lane C): fallback, the arrow menus, the failure sentences and
the rewording table.

Run:  engine\bin\python-qgis.bat tests\test_sharing_fallback.py
"""
import ast
import os
import re
from unittest import mock

from sharing_testlib import HERE, check, finish

from qgis.PyQt.QtWidgets import QMainWindow, QMenu

from biruni import sharing_ui
from biruni.commands import CATALOG
from biruni.i18n import tr
from biruni.sharing_ui import menus, registry, reword
from biruni.sharing_ui.model import Item, Plan, StopResult
from biruni.sharing_ui.sources import base
from biruni.sharing_ui.ways import client, failures, field, team

PLUGIN = os.path.join(HERE, "..", "app", "plugins", "biruni")


def source_of(name):
    with open(os.path.join(PLUGIN, name), encoding="utf-8") as f:
        return f.read()


def constants(name):
    return [n.value for n in ast.walk(ast.parse(source_of(name))) if isinstance(n, ast.Constant)
            and isinstance(n.value, str)]


class Theme:
    def tokens(self):
        from biruni.theme import TOKENS

        return TOKENS["light"]


class Plugin:
    def __init__(self):
        self.theme = Theme()
        self.mw = QMainWindow()
        self.iface = mock.Mock()
        self.iface.mainWindow.return_value = self.mw
        self.runner = mock.Mock()
        self.activity = None


plugin = Plugin()

# ---- every old command of a door stays reachable from its arrow ----------------------------------------------------------
for door, n in (("field", 10), ("team", 18), ("client", 27)):
    menu = QMenu()
    sharing_ui.old_menu(plugin, door, menu)
    cids = [a.data() for a in menu.actions() if a.data()]
    check(cids == list(registry.commands(door)) and len(cids) == n, f"{door}: all {n} old commands ({len(cids)})")
    check(all(a.text().replace("&&", "&") == " ".join(tr(CATALOG[a.data()].label).split())
              for a in menu.actions() if a.data()), f"{door}: under their old labels")
    check(all(not a.icon().isNull() for a in menu.actions() if a.data()), f"{door}: with their icons")
    titles = [a.text() for a in menu.actions() if not a.data() and not a.isSeparator()]
    check(titles == [p.title for p in registry.purposes(door) if not p.advanced], f"{door}: the purposes first")
menu = QMenu()
menus.fill(plugin, "field", menu)
plugin.runner.execute.reset_mock()
next(a for a in menu.actions() if a.data() == "qfield_back").trigger()
check(plugin.runner.execute.call_args == mock.call(CATALOG["qfield_back"]), "a line runs the old command")
with mock.patch.object(sharing_ui, "open", autospec=True, return_value=True) as opened, \
        mock.patch.object(menus, "open_doors", opened):
    menu.actions()[0].trigger()
    check(opened.call_args.args[1:] == ("field", registry.purposes("field")[0].id), "a purpose opens the panel")
plugin.runner.execute.reset_mock()
with mock.patch.object(menus, "open_doors", mock.create_autospec(sharing_ui.open, return_value=False)):
    menu.actions()[0].trigger()
    check(plugin.runner.execute.call_args == mock.call(CATALOG["field_photos"]), "no panel: the old command runs")


# ---- what is running, with its stop -------------------------------------------------------------------------------------
class Phones(base.Source):
    name = "phones"
    stopped = []

    def items(self, plugin, ledger):
        return [Item("phones:1", "phones", "photos", "R&D <photos>", reach="open", stop="stop"),
                Item("phones:2", "phones", "code", "old", reach="stopped", stop="revoke")]

    def stop(self, plugin, item, parent=None, action=""):
        Phones.stopped.append(item.key)
        return StopResult(False, "open", "Still <open>")


class Broken(base.Source):
    name = "rooms"

    def items(self, plugin, ledger):
        raise RuntimeError("unreadable")


with mock.patch.object(registry, "sources", autospec=True, return_value=(Phones(), Broken())):
    menu = QMenu()
    menus.fill(plugin, "field", menu)
    first = menu.actions()[0]
    check(first.text() == tr("Stop: {name}").format(name="R&&D <photos>") and menu.actions()[1].isSeparator(),
          f"the running item first, its name as it is ({first.text()})")
    first.trigger()
    bar = plugin.iface.messageBar()
    check(Phones.stopped == ["phones:1"] and bar.pushWarning.call_args.args[1] == "Still &lt;open&gt;",
          "stopped by its source; a failure is a warning, shown as plain text")
    menu = QMenu()
    menus.fill(plugin, "team", menu)
    check([a.data() for a in menu.actions() if a.data()] == list(registry.commands("team")),
          "a source that fails leaves the menu whole")
with mock.patch.object(registry, "sources", autospec=True, side_effect=ImportError("lane")):
    menu = QMenu()
    menus.fill(plugin, "client", menu)
    check(len([a for a in menu.actions() if a.data()]) == 27, "no sources at all: the commands are there")
with mock.patch.object(menus, "fill", autospec=True, side_effect=RuntimeError("boom")):
    menu = QMenu()
    sharing_ui.old_menu(plugin, "team", menu)
    check(len(menu.actions()) == 18, "a broken menu still lists the old commands")
sharing_ui.set_enabled(True)

# ---- a door that raises runs the old command; three failures switch the doors off ----------------------------------------
old = []


def bad():
    raise RuntimeError("boom")


for _i in range(3):
    sharing_ui.run(bad, lambda: old.append(1))
check(len(old) == 3 and not sharing_ui.enabled(), "three failures: off, and the old command ran each time")
new = mock.Mock()
sharing_ui.run(new, lambda: old.append(1))
check(not new.called and len(old) == 4 and sharing_ui.open(plugin, "field") is False, "off: straight to the old")
sharing_ui.set_enabled(True)
os.environ["BIRUNI_SKIP_EXTRAS"] = "sharing_doors"
check(not sharing_ui.enabled() and sharing_ui.open(plugin, "team") is False, "BIRUNI_SKIP_EXTRAS=sharing_doors")
del os.environ["BIRUNI_SKIP_EXTRAS"]

# ---- a way that raises: said, counted, and the old panel opens --------------------------------------------------------------
for runner, way, cid in ((field, "qfield", "qfield_send"), (team, "review_page", "review_send"),
                         (client, "web_file", "web_map")):
    sharing_ui.set_enabled(True)
    plugin.runner.execute.reset_mock()
    plugin.runner.execute.side_effect = [RuntimeError("boom"), None]
    o = runner.run(plugin, None, Plan("x", way))
    check(not o.ok and o.reason == "error" and plugin.runner.execute.call_args == mock.call(CATALOG[cid])
          and plugin.runner.execute.call_count == 2, f"{way}: the old panel after an error")
plugin.runner.execute.side_effect = None
sharing_ui.set_enabled(True)

# ---- the sentences --------------------------------------------------------------------------------------------------------
TECHNICAL = re.compile(r"\b(relays?|tunnels?|bridge|mailbox|worker|shards?|server|p2p|mqtt|cloudflare|webrtc|"
                       r"exception|timeout|http)\b", re.I)
table = failures._sentences()
check(set(table) == set(failures.REASONS), "every reason has a sentence")
check(not [t for t in table.values() if TECHNICAL.search(t)], "no technical words or names of our parts")
check(failures.sentence("no such") == table["unknown"], "an unknown reason has a truthful general sentence")
check(set(failures.PENDING) <= set(table), "the pending reasons are reasons")
check({r for _s, r in failures.SIGNALS} | set(failures._CODES.values()) <= set(table), "signals map to reasons")
for english, reason in failures.SIGNALS:
    if failures.reason_of(tr(english)) != reason:
        check(False, f"reason of {english!r}")
# the sentences listened for are the owners' own (or their new wording)
owners = {s for f in ("field_photos/dock.py", "live_share/dock.py", "pubmap/dialog.py", "pubmap/build.py",
                      "dashboard/pub_dialog.py", "dashboard/pub_build.py", "share/webmap_dialog.py")
          for s in constants(f)}
new_words = {word for _f, old, new in reword.TABLE for word in (old, new)}       # the table is applied: both count
lost = [s for s, _r in failures.SIGNALS if s not in owners and s not in new_words]
check(not lost, f"each signal is a sentence of its owner {lost}")
check(failures.reason_of({"type": "p2pfail"}) == "p2pfail" and failures.reason_of("p2pfail") == "p2pfail", "events")
from biruni.pubmap.gdrive import DriveError  # noqa: E402

for code in re.findall(r"[a-z]+", DriveError.__doc__.split(":", 1)[1]):
    reason = failures.reason_of(DriveError(code))
    if reason == "unknown" or reason not in table:
        check(False, f"Drive code {code}")
check(failures.reason_of(PermissionError()) == "file_open" and failures.reason_of(ValueError()) == "error"
      and failures.reason_of("something else") == "unknown" and failures.reason_of(None) == "unknown", "other signals")
check(failures.reason_of(tr("The map is larger than {n} MB. Choose fewer layers or columns.").format(n=25))
      == "too_large", "a sentence with a number")

# ---- the rewording table --------------------------------------------------------------------------------------------------
check(0 < len(reword.TABLE) <= 25, f"at most 25 sentences ({len(reword.TABLE)})")
for name, old_text, new_text in reword.TABLE:
    seen = constants(name).count(new_text)                       # applied by the integrator: the new one stands
    if seen != 1 or constants(name).count(old_text) or old_text == new_text or set(re.findall(r"{\w+}", old_text)) != set(re.findall(r"{\w+}", new_text)):
        check(False, f"{name}: {old_text[:40]!r} stands {seen} times")
check(True, "each new sentence stands once in its file, with the same blanks")

# ---- every new sentence has its six languages --------------------------------------------------------------------------------
import json  # noqa: E402

strings = os.path.join(HERE, "..", "..", "..", "r5", "C", "strings.json")
if os.path.exists(strings):          # the lane's own scratch; after the merge the sentences are in i18n
    with open(strings, encoding="utf-8") as f:
        doc = json.load(f)
    used = {new for _f, _o, new in reword.TABLE}
    for name in ("sharing_ui/ways/__init__.py", "sharing_ui/ways/field.py", "sharing_ui/ways/team.py",
                 "sharing_ui/ways/client.py", "sharing_ui/ways/failures.py", "sharing_ui/menus.py"):
        for node in ast.walk(ast.parse(source_of(name))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" \
                    and isinstance(node.args[0], ast.Constant):
                used.add(node.args[0].value)
    have = set()
    for folder in (os.path.join(PLUGIN, "i18n"),):
        with open(os.path.join(folder, "ar.json"), encoding="utf-8") as f:
            have = set(json.load(f))
    with open(os.path.join(HERE, "..", "..", "..", "r5", "0", "strings.json"), encoding="utf-8") as f:
        have |= set(json.load(f)["ar"])
    repaired = os.path.join(HERE, "..", "..", "..", "r5", "F", "strings.json")      # the review's repairs
    if os.path.exists(repaired):
        with open(repaired, encoding="utf-8") as f:
            have |= set(json.load(f)["ar"])
    check(set(doc) == {"ar", "es", "fa", "fr", "pt_BR", "tr"}, "six languages")
    for language, words in doc.items():
        missing = used - have - set(words)
        check(not missing, f"{language}: every new sentence {sorted(missing)[:3]}")
        wrong = [k for k, v in words.items() if set(re.findall(r"{\w+}", k)) != set(re.findall(r"{\w+}", v)) or not v]
        check(not wrong, f"{language}: the blanks are kept {wrong[:3]}")
finish()
