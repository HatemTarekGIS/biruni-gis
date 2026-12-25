"""The office settings file: nothing secret or personal leaves (every ``biruni/`` key of the source holds a marker),
a round trip between two profiles, the office defaults, undo, the two windows and the two engines.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_office_file.py
"""
import getpass
import json
import os
import platform
import re
import sys

import settings_c_testlib as lib

PHASE = sys.argv[1] if len(sys.argv) > 1 else "main"
base = lib.boot()                                  # each process: its own empty profile
shared = sys.argv[2] if len(sys.argv) > 2 else base

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsSettings  # noqa: E402

from biruni.crs import favourites  # noqa: E402
from biruni.settings_ui import model, office_file, office_ui, registry, store  # noqa: E402

plug = lib.plugin()
check, done = lib.checker()
OFFICE_FILE = os.path.join(shared, "office.json")
NEWER_ONLY = "EPSG:11266"                          # in PROJ 9.9.1 (engine 0.7.0), not in 9.8.1


def portable():
    return [r for r in registry.rows() if r.portable and r.scope == model.PC and r.is_available()]


def values():
    return {r.id: r.store.read().value for r in portable()}


def app_profile():
    """The profile without the two records of R3."""
    return {k: v for k, v in lib.profile().items()
            if k not in (office_file.RESTORE_KEY, office_file.OFFICE_KEY)}


if PHASE == "import":
    with open(os.path.join(shared, "expected.json"), encoding="utf-8") as f:
        expected = json.load(f)
    QgsSettings().setValue("biruni/dashboard/key", "KEEP-ME")
    mine = next(r for r in portable() if r.id == "files.autosave")
    mine.store.write(3)                            # a choice of this computer before the import
    before = app_profile()
    offer = office_file.read(OFFICE_FILE)
    table = office_file.preview(offer)
    check(app_profile() == before and not office_file.can_undo(), "reading and previewing write nothing")
    check(offer.name == "Canary Office" and offer.unknown == 0 and not offer.skipped,
          f"the offer: {offer.name!r}, skipped {offer.skipped}, unknown {offer.unknown}")
    check({r.id for r, _b, _a in table} == set(expected), "every row of the file is offered")
    applied = office_file.apply(offer, [i for i, _v in offer.items])
    check(not applied.failed, f"nothing failed: {applied.failed}")
    got = values()
    for row_id, value in expected.items():
        check(store.same(got[row_id], value), f"{row_id}: {got[row_id]!r} == {value!r}")
    rows = {r.id: r for r in portable()}
    check(all(store.same(rows[i].store.default(), v) and not rows[i].store.changed() for i, v in expected.items()),
          "the file's values are the defaults and nothing counts as changed")
    check(office_file.office_info()[0] == "Canary Office", "the office's name is kept")
    check(QgsSettings().value("biruni/dashboard/key") == "KEEP-ME", "a key that is no row is untouched")
    # the user changes a row, reset returns to the office value
    row = rows["files.autosave"]
    row.store.write(11)
    check(row.store.changed(), "a change after the import counts")
    row.store.reset()
    check(row.store.read().value == expected["files.autosave"], "reset returns to the office value")
    # the same import again, then undo: exactly as before
    check(office_file.undo_last() >= 0, "undo of the first restore point")
    office_file.apply(office_file.read(OFFICE_FILE), list(expected))
    n = office_file.undo_last()
    check(n > 0, f"undo put back {n} rows")
    sys.exit(done())

if PHASE == "undo":
    QgsSettings().setValue("biruni/dashboard/key", "KEEP-ME")
    rows = {r.id: r for r in portable()}
    rows["files.autosave"].store.write(3)
    rows["look.null_word"].store.write("nothing")
    rows["files.history"].store.write(False)
    rows["files.history"].store.write(True)        # own, and equal to the default
    before, was = app_profile(), values()
    memory = (QgsApplication.nullRepresentation(),)
    office_file.apply(office_file.read(OFFICE_FILE), list(rows))
    check(values() != was, "the import changed things")
    office_file.undo_last()
    after = app_profile()
    check(after == before, f"undo restores the profile exactly: {set(after.items()) ^ set(before.items())}")
    check(values() == was and QgsApplication.nullRepresentation() == memory[0], "the values and the memory copy")
    check(office_file.office_info() is None and not office_file.can_undo(), "no office record, one level of undo")
    check(office_file.undo_last() == 0, "a second undo does nothing")
    sys.exit(done())

if PHASE == "engines":
    known = QgsCoordinateReferenceSystem(NEWER_ONLY).isValid()
    offer = office_file.read(os.path.join(shared, "newer.json"))
    row_ids = [i for i, _v in offer.items]
    office_file.apply(offer, row_ids)
    if known:
        check(NEWER_ONLY in favourites.load() and not offer.skipped, "the newer engine applies the newer code")
    else:
        check(NEWER_ONLY not in favourites.load() and offer.skipped and NEWER_ONLY in offer.skipped[0][1],
              f"the older engine skips it and says so: {offer.skipped}")
    check("EPSG:32636" in favourites.load() and QgsSettings().value("biruni/autosave/minutes", type=int) == 9,
          "and applies the rest")
    sys.exit(done())

# ---- the canary -----------------------------------------------------------------------------------------------------
PACKAGE = os.path.join(lib.HERE, "..", "app", "plugins", "biruni")
keys = set()
for folder, _dirs, files in os.walk(PACKAGE):
    for name in files:
        if name.endswith(".py"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                for key in re.findall(r"""["'](biruni/[A-Za-z0-9_\-./]*)""", f.read()):
                    keys.add(key + "canary" if key.endswith("/") else key)
keys |= {"biruni/dashboard/key", "biruni/portal/key", "biruni/mailbox/secret", "biruni/team/identity",
         "biruni/team_vault/kit_seed", "biruni/field-photos/bridge-key", "biruni/gps/bridge-key",
         "biruni/dashboard/paper-lan-token", "biruni/seal/key", "biruni/allowed-commands", "biruni/arcpy-trusted",
         "biruni/places/allowed", "biruni/team_compute/trust/canary", "biruni/settings/canary",
         "proxy/proxy-user", "proxy/proxy-password", "proxy/proxy-host", "proxy/auth-cfg", "proxy/authcfg",
         "qgis/authcfg", "UI/lastProjectDir"}
check(len(keys) > 150, f"{len(keys)} keys of the source hold a marker")
s = QgsSettings()
for n, key in enumerate(sorted(keys)):
    s.setValue(key, f"MARKER{n}-SECRET-C:\\Users\\{getpass.getuser()}\\x")
s.remove(office_file.RESTORE_KEY), s.remove(office_file.OFFICE_KEY)

expected = {}
for row in portable():
    if row.id == "office.favourites":
        value = ["EPSG:22992", "EPSG:32636"]
    elif row.id == "office.name":
        value = "Canary Office"
    elif row.id == "look.null_word":
        value = "no value"
    else:
        row.store.reset() if row.store.changed() else None
        value = lib.other_value(row)
    row.store.write(value)
    check(store.same(row.store.read().value, value), f"set {row.id} = {value!r} (got {row.store.read().value!r})")
    expected[row.id] = value

summary = office_file.write(OFFICE_FILE, "Canary Office")
with open(OFFICE_FILE, "rb") as f:
    data = f.read()
text = data.decode("utf-8")
check(data == summary.data, "what was shown is what was written")
check(not summary.left_out, f"nothing was left out: {summary.left_out}")
content = json.loads(text)
check(set(content) == {"format", "version", "biruni", "office", "made", "rows"}, f"the file's parts {set(content)}")
check(set(content["rows"]) == set(expected), f"the rows: {set(content['rows']) ^ set(expected)}")
check(set(content["rows"]) <= {r.id for r in registry.rows() if r.portable}, "only ids of portable rows")
check(office_file.collect() == content["rows"], "collect() is the rows of the file")
folded = text.casefold()
for what, marker in (("a marker", "marker"), ("a secret", "secret"), ("a drive path", ":\\"),
                     ("the user", getpass.getuser().casefold()), ("the computer", platform.node().casefold()),
                     ("the home folder", os.path.basename(os.path.expanduser("~")).casefold()), ("an address", "://"),
                     ("a key of the profile", "biruni/")):
    check(marker not in folded, f"the file holds no {what}")
check(re.fullmatch(r"\d{4}-\d{2}-\d{2}", content["made"]) is not None, "no time finer than the day")

# hostile values in rows that travel are left out and named
name_row, word_row = registry.row("office.name"), registry.row("look.null_word")
for bad in ("C:\\Users\\x", "\\\\server\\share", "https://x.example",
            "a@b.example", os.path.expanduser("~")):
    name_row.store.write(bad[:80])
    made = office_file.render("Canary Office")          # the name as typed now; the row holds the bad one
    check("office.name" not in json.loads(made.data)["rows"] and any(n == name_row.name for n, _w in made.left_out),
          f"left out and named: {bad[:30]!r}")
# the office's own name is typed to be read by others: a Windows user called "office" does not refuse it
mine = f"Survey office {getpass.getuser()}"
name_row.store.write(mine)
content2 = json.loads(office_file.render(mine).data)
check(content2["office"] == mine and content2["rows"]["office.name"] == mine, "the office's own name is the user's choice")
word_before = word_row.store.read().value
word_row.store.write(getpass.getuser()[:80])
check("look.null_word" not in json.loads(office_file.render("x").data)["rows"], "in any other text it stays out")
word_row.store.write(word_before)
name_row.store.write("Canary Office")
for bad in ("C:\\x", "bad\u202eword"):
    try:
        office_file.render(bad)
        check(False, f"a bad office name was taken: {bad!r}")
    except ValueError:
        check(True, "a bad office name is refused")
favourites_row = registry.row("office.favourites")
QgsSettings().setValue(favourites.KEY, "USER:100000;EPSG:32636;BOGUS:1")
made = office_file.render("x")
check(json.loads(made.data)["rows"]["office.favourites"] == ["EPSG:32636"], "user-defined and unknown systems stay")
check(made.left_out and "1" in made.left_out[0][1], f"and it is said: {made.left_out}")
QgsSettings().setValue(favourites.KEY, "EPSG:22992;EPSG:32636")

# an import keeps the user-defined systems of this computer
QgsSettings().setValue(favourites.KEY, "USER:100000;EPSG:4326")
offer = office_file.read(OFFICE_FILE)
check(dict(offer.items)["office.favourites"] == ["EPSG:22992", "EPSG:32636", "USER:100000"],
      f"favourites of the import: {dict(offer.items)['office.favourites']}")

# a portable row with a denied key is caught
page = registry._state["pages"][0]
kept = page.rows
for kind, st, scope in ((model.TEXT, store.plain("biruni/dashboard/key", model.TEXT, ""), model.PC),
                        (model.FOLDER, store.plain("biruni/x/y", model.FOLDER, ""), model.PC),
                        (model.TEXT, store.plain("test/plain", model.TEXT, ""), model.PROJECT)):
    page.rows = kept + (model.Row("office.added", page.id, "g", scope, kind, "n", "h", store=st, portable=True),)
    check(registry.check() != [], f"registry.check refuses a portable {kind} row of scope {scope} ({st.key})")
page.rows = kept
check(registry.check() == [], "and is clean again")

for folder, _dirs, files in os.walk(os.path.join(PACKAGE, "settings_ui")):
    for name in files:
        if name.endswith(".py"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                source = f.read()
            check(not re.search(r"allKeys|childKeys|childGroups", source), f"{name}: lists no settings keys")

# ---- the round trip and the undo, each in a new profile --------------------------------------------------------------
with open(os.path.join(shared, "expected.json"), "w", encoding="utf-8") as f:
    json.dump(expected, f)
office_file.write(OFFICE_FILE, "Canary Office")          # without the change of the favourites above
with open(OFFICE_FILE, encoding="utf-8") as f:
    content = json.load(f)
content["rows"]["office.favourites"] = expected["office.favourites"]
with open(OFFICE_FILE, "w", encoding="utf-8") as f:
    json.dump(content, f)
with open(os.path.join(shared, "newer.json"), "w", encoding="utf-8") as f:
    json.dump(dict(content, rows={"office.favourites": [NEWER_ONLY, "EPSG:32636"], "files.autosave": 9}), f)
for phase in ("import", "undo", "engines"):
    code = lib.child(os.path.abspath(__file__), phase, shared)
    check(code == 0, f"phase {phase} (exit {code})")

# ---- the two windows --------------------------------------------------------------------------------------------------
from biruni.project_ui import ask  # noqa: E402

target = os.path.join(shared, "from_window")
dialog = office_ui.ExportDialog(None, plug)
dialog._ask_path = lambda: target
check(dialog.table.topLevelItemCount() == 2 + dialog.summary.count, "the export shows every row of the file")
check(dialog.raw.toPlainText() == dialog.summary.data.decode("utf-8"), "and the file itself")
dialog.name_edit.setText("C:\\nope")
check(not dialog.save_button.isEnabled() and dialog.summary is None, "a path as office name cannot be saved")
dialog.name_edit.setText("From the window <b>")
check(dialog.save_button.isEnabled(), "a plain name can")
dialog._save()
with open(target + ".json", encoding="utf-8") as f:
    check(json.load(f)["office"] == "From the window <b>" and dialog.saved == target + ".json", "saved with .json")

registry.row("files.autosave").store.write(123)
office_ui._ask_open = lambda parent: target + ".json"
shown = {}


def _run(d):
    shown["rows"] = d.table.topLevelItemCount()
    item = next(d.table.topLevelItem(i) for i in range(d.table.topLevelItemCount())
                if d.table.topLevelItem(i).data(0, 0x100) == "files.autosave")
    first = d.ticked()
    item.setCheckState(0, office_ui.Qt.CheckState.Unchecked)
    shown["before"], shown["same"] = first, len(d.same)
    shown["ticked"], shown["enabled"] = d.ticked(), d.apply_button.isEnabled()
    d._apply()


office_ui.dialogs.run_dialog = _run
check(office_ui.import_dialog(None, plug) is True, "the import window applies")
check(shown["before"] == ["files.autosave"] and shown["same"] == shown["rows"] - 1,
      f"only the row that would change has a tick: {shown['before']}")
check(shown["ticked"] == [] and not shown["enabled"], "with it taken off there is nothing to apply")
check(registry.row("files.autosave").store.read().value == 123, "the unticked row is left alone")
check(ask.sent and ask.sent[-1][0] == "success", f"and says so: {ask.sent[-1:]}")
whole = next(r for r in registry.rows() if r.kind == model.FLOAT)
check("12" in office_ui.value_text(whole, 12.0) and "12.0" not in office_ui.value_text(whole, 12.0)
      and "12.5" in office_ui.value_text(whole, 12.5), "a whole number is shown as 12, not 12.0")
office_ui._ask_open = lambda parent: ""
check(office_ui.import_dialog(None, plug) is False, "no file chosen: nothing")
office_ui._ask_open = lambda parent: os.path.join(shared, "expected.json")
check(office_ui.import_dialog(None, plug) is False and ask.sent[-1][0] == "danger", "a wrong file is refused")

# the coordinate window's own list
path = os.path.join(shared, "fav.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump({"format": favourites.FORMAT, "codes": ["EPSG:4326", "EPSG:999999", 5]}, f)
QgsSettings().setValue(favourites.KEY, "EPSG:32636")
offer = office_file.read(path)
check(offer.kind == "favourites" and dict(offer.items)["office.favourites"] == ["EPSG:32636", "EPSG:4326"],
      f"a favourites file is taken: {offer.items} {offer.skipped}")
check(office_file.apply(offer, ["office.favourites"]).done == ["office.favourites"]
      and favourites.load() == ["EPSG:32636", "EPSG:4326"], "and added to the list")
office_file.undo_last()
check(favourites.load() == ["EPSG:32636"], "undo of it")
sys.exit(done())
