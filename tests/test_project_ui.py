r"""The windows of the Project group of the Home tab: New Project, history, Project Doctor with Rename, System Health and
"Who is using this file?". Behaviour, safety, language, themes and the rules of the kit.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_project_ui.py
"""
import ast
import datetime as dt
import json
import os
import re
import sys

import project_ui_testlib as lib  # noqa: E402  (runs next to this file)

from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
PLUGIN_DIR = os.path.join(lib.HERE, "..", "app", "plugins", "biruni")
UI_DIR = os.path.join(PLUGIN_DIR, "project_ui")
EDITED = [os.path.join(PLUGIN_DIR, n) for n in ("project.py", "history.py", "file_locks.py", "project_doctor.py",
                                                 "project_doctor_dialog.py")] + [os.path.join(PLUGIN_DIR, "health", "dialog.py")]


# ---- source rules ---------------------------------------------------------------------------------------------------
def literals(path):
    """Every text given to tr() or N() in a file."""
    out = set()
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
            if name in ("tr", "N"):
                out.add(n.args[0].value)
    return out


sources = [os.path.join(UI_DIR, f) for f in sorted(os.listdir(UI_DIR)) if f.endswith(".py")]
check(not testing.closures_in(UI_DIR), f"no lambda, partial or nested function on a signal or timer in project_ui ({testing.closures_in(UI_DIR)[:2]})")
check(all(not testing.closures_in(p) for p in EDITED[:3] + [EDITED[3], EDITED[4], EDITED[5]]),
      "... nor in the modules that were edited")
texts = set()
for p in sources + EDITED:
    texts |= literals(p)
emoji = re.compile("[\u2600-\u27bf\U0001F300-\U0001FAFF\u2b50\u2b06\u2705]")
check(not [t for t in texts if emoji.search(t)], "no emoji or glyph marks in the texts")
check(not [t for t in texts if "\u2014" in t or "\u2013" in t], "no long dash in the texts")
check(not [t for t in texts if "qgis" in t.lower()], "the engine's name is not in the texts")
glyphs = []
for p in sources:
    with open(p, encoding="utf-8") as f:
        glyphs += [(os.path.basename(p), ch) for ch in f.read() if ch in "\u2714\u2716\u26a0\u2139\u2705\u274c"]
check(not glyphs, f"no check or warning glyphs in the code ({glyphs[:3]})")
check("QApplication.instance().installEventFilter" not in "".join(open(p, encoding="utf-8").read() for p in sources)
      and "installEventFilter" not in "".join(open(p, encoding="utf-8").read() for p in sources),
      "no event filter is installed")

with open(lib.STRINGS, encoding="utf-8") as f:
    STRINGS = json.load(f)
check(sorted(STRINGS) == ["ar", "es", "fa", "fr", "pt_BR", "tr"], "the strings file has the six languages")
keys = {lang: set(v) for lang, v in STRINGS.items()}
check(len({frozenset(k) for k in keys.values()}) == 1, "the six languages have the same keys")
ph = lambda s: sorted(re.findall(r"\{\w+\}", s))  # noqa: E731
check(all(ph(k) == ph(v) for lang in STRINGS for k, v in STRINGS[lang].items()), "placeholders are kept in every translation")
with open(os.path.join(PLUGIN_DIR, "i18n", "ar.json"), encoding="utf-8") as f:
    ar_old = json.load(f)
untranslated = sorted(t for t in texts if t not in ar_old and t not in STRINGS["ar"])
check(not untranslated, f"every text has an Arabic translation ({untranslated[:3]})")
check(not [v for v in STRINGS["ar"].values() if emoji.search(v) or "\u2014" in v or "QGIS" in v], "Arabic texts follow the rules")

# ---- the windows ----------------------------------------------------------------------------------------------------
from qgis.core import QgsFeature, QgsProject  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni import file_locks, history, project as bp, project_doctor as doc, project_package as pkg  # noqa: E402
from biruni.health import Ctx  # noqa: E402
from biruni.i18n import tr  # noqa: E402
from biruni.project_ui import ask, doctor, health_ui, history_ui, locks, new_project, package, rename  # noqa: E402


def variant(lang, mode, base):
    lib.boot(lang)
    plugin = lib.Plugin(mode)
    return plugin, os.path.join(lib.WORK, base)


# ---- New project ----------------------------------------------------------------------------------------------------
plugin, base = variant("en", "light", "en1")
os.makedirs(base)
d = new_project.ProjectDialog(plugin.iface.mainWindow(), plugin=plugin)
d.name_edit.setText("")
d.show()
testing.pump(20)
check(not d.ok.isEnabled() and "name" in d.note.text().lower(), "New project: nothing is allowed before a name is typed")
d.loc_edit.setText(base)
d.name_edit.setText('Roads: "north"?')
check(d.name() == bp.safe_name('Roads: "north"?') and d.name() and d.ok.isEnabled(),
      f"a name with forbidden characters is made safe ({d.name()})")
check(d.saved_as.isVisible() and d.name() in d.saved_as.text(), "... and the window says how it will be saved")
check(os.path.join(base, d.name()) in d.target.text().replace("\u2066", "").replace("\u2069", "").replace("\u200b", ""),
      "the folder that will be made is shown")
os.makedirs(os.path.join(base, "Taken", "data"))
with open(os.path.join(base, "Taken", "data", "x.txt"), "w") as f:
    f.write("x")
d.name_edit.setText("Taken")
check(not d.ok.isEnabled() and d.note.isVisible(), "a folder that already has things in it is refused, nothing is overwritten")
d.name_edit.setText("Fresh")
check(d.ok.isEnabled() and not d.note.isVisible() and d.template() == "blank", "a free name enables the one primary button")
d.seg.set_current("world")
check(d.template() == "world", "the world basemap can be chosen")
check(len(d.findChildren(__import__("qgis.PyQt.QtWidgets", fromlist=["x"]).QPushButton, "Primary")) == 1, "one primary button in the window")
d.release()
d.close()
d2 = new_project.ProjectDialog(None, save_mode=True, plugin=plugin)
check(not d2.seg.isVisible() or d2.template() == "blank", "Save as a project does not offer a template")
d2.release()

# ---- Package --------------------------------------------------------------------------------------------------------
root, qgz, gpkg = lib.make_project("Alpha", base)
sc = pkg.scan(root, os.path.join(base, "Alpha.zip"))
layers = list(QgsProject.instance().mapLayers().values())
p = package.PackageDialog(None, sc, layers, root, dirty=True, editing=1, plugin=plugin)
lines = p.lines()
check(lines and any("roads" in l for l in lines) and any("parcels" in l for l in lines),
      "Package: lists the missing layer and the temporary layer")
check(p.items() and p.save_first() is True, "Package: choices are readable and saving first is offered when there are unsaved edits")
p.release()
pg = package.ProgressWindow(None, plugin)
pg.update(10, 100, os.path.join(root, "data", "x.gpkg"))
check(pg.cancelled() is False, "Package: the progress window starts not cancelled")
pg.close()

# ---- History --------------------------------------------------------------------------------------------------------
hist = history.ProjectHistory(plugin)
h = history_ui.HistoryDialog(hist)
check(h.settle(), "History: reading ends")
days = [h.tree.topLevelItem(i) for i in range(h.tree.topLevelItemCount())]
check(len(days) == 5, f"the copies are grouped by day (5 days, got {len(days)})")
check(days[0].childCount() == 3, "the newest day holds its three copies")
check(not h.restore_btn.isEnabled() and not h.delete_btn.isEnabled(), "nothing is restored or deleted before a copy is chosen")
before = {v["path"] for v in history.list_versions(root)}
h.tree.setCurrentItem(days[0].child(1))
check(h.restore_btn.isEnabled() and h.delete_btn.isEnabled() and "Layers" in h.facts.text(), "choosing a copy shows what it holds")
ask.sent.clear()
ask.answers[:] = [False]
h._delete()
check(ask.sent and ask.sent[-1][1] == tr("Delete this copy?") and {v["path"] for v in history.list_versions(root)} == before,
      "History: deleting asks first and 'no' deletes nothing")
ask.answers[:] = [True]
h._delete()
check(h.settle() and len({v["path"] for v in history.list_versions(root)}) == len(before) - 1,
      "History: deleting, once confirmed, removes only that copy")
ask.sent.clear()
ask.answers[:] = [False]
h.tree.setCurrentItem(h.tree.topLevelItem(0).child(0))
h._restore()
check(ask.sent and "{when}" not in ask.sent[-1][1] and "new copy" in ask.sent[-1][2],
      "History: going back explains what happens to the current state, and 'no' changes nothing")
check(os.path.normpath(QgsProject.instance().fileName()) == os.path.normpath(qgz), "... the project is still the one that was open")
testing.gc_storm()
check(sum(1 for b in h.findChildren(__import__("qgis.PyQt.QtWidgets", fromlist=["x"]).QPushButton, "Primary") if b.isVisibleTo(h)) == 1,
      "History: one primary button")
h.release()
h.close()
hist2 = history.ProjectHistory(plugin)
lyr = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == "parcels")
lyr.startEditing()
lyr.addFeature(QgsFeature(lyr.fields()))
old_path = history.list_versions(root)[0]["path"]
ask.sent.clear()
check(hist2.restore(old_path) is False and ask.sent and "parcels" in ask.sent[-1][1],
      "History: a layer with unsaved edits stops the restore and is named")
lyr.rollBack()
del lyr

# ---- Rename ---------------------------------------------------------------------------------------------------------
r = rename.RenameDialog(plugin)
check("Alpha" in r.panel.cur_name.text(), "Rename: shows the current name")
check(not r.panel.button.isEnabled(), "Rename: the same name changes nothing")
r.panel.new_name.setText("Bad:name")
check(not r.panel.button.isEnabled() and r.panel.note.text(), "Rename: a name Windows would refuse is explained")
os.makedirs(os.path.join(os.path.dirname(root), "Beta"))
r.panel.new_name.setText("Beta")
check(not r.panel.button.isEnabled(), "Rename: a name that is taken is refused")
r.panel.new_name.setText("Gamma")
check(r.panel.button.isEnabled() and r.panel.card.isVisibleTo(r.panel), "Rename: a free name enables the button and shows before and after")
r.release()
r.close()

# ---- Project Doctor -------------------------------------------------------------------------------------------------
dd = doctor.ProjectDoctorDialog(plugin, "overview")
text = dd.overview_text()
check("roads" in text and "parcels" in text, "Doctor: the overview names the missing and temporary layers")
check(dd.tabs.count() == 4, "Doctor: four pages")
dd.go("broken")
dd.br_folders.list.clear()
dd.br_folders.list.addItem(base)
dd.search_broken()
check(dd.settle() and dd.fixes and dd.fixes[0].get("best"), "Doctor: the search finds the moved file")
before_src = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == "roads").source()
dd._fix_all()
after = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == "roads")
check(after.source() != before_src and after.isValid(), "Doctor: fixing reconnects the layer")
dd.go("used")
dd.used_folders.list.clear()
dd.used_folders.list.addItem(base)
dd.used_target.setText(os.path.join(base, "old place", "roads.shp"))
dd.used_history.setChecked(True)
dd.search_used()
check(dd.settle() and dd.used_tree.topLevelItemCount() >= 1 and dd.used_tree.topLevelItem(0).childCount() >= 1,
      "Doctor: the 'where is it used' search finds the project and the layer without blocking")
dd.release()
dd.close()
health = doc.travel_health(project_folder=root)
ph_dlg = doctor.PackageHealthDialog(plugin, folder=root, parent=None, health=health)
check(ph_dlg.tree.topLevelItemCount() >= 1, "Package health: groups are listed")
ph_dlg.release()

# ---- Who is using this file -----------------------------------------------------------------------------------------
held = os.path.join(base, "held.csv")
with open(held, "w", encoding="utf-8") as f:
    f.write("a,b\n")
keep = open(held, "rb")
w = locks.open_window(plugin, held)
check(w.settle(), "Locks: the check ends")
check(not w.isModal(), "Locks: the window does not block the program")
check(w.rows(), "Locks: it lists what holds the file, this program included")
w2 = locks.open_window(plugin, held)
check(w2 is w, "Locks: asking again brings the same window forward")
w.path.setText(os.path.join(base, "nothing.shp"))
w.check()
check(w.settle() and w.summary is not None, "Locks: a missing file is answered, not an error")
keep.close()
lw = locks.LocksWindow(plugin, "")
check(lw.stack is not None and not lw.rows(), "Locks: an empty window says how to start")
lw.release()
w.close()
testing.pump(50)
check(getattr(plugin, "_locks_window", None) is None, "Locks: a closed window is forgotten")

# ---- System health --------------------------------------------------------------------------------------------------
office = os.path.join(base, "office")
photos = os.path.join(office, "photos")
os.makedirs(photos)
open(os.path.join(photos, "photos.jsonl"), "a", encoding="utf-8").close()
ctx = Ctx(get_setting={}.get, cert_folder=os.path.join(office, "cert"), photos_folder=photos)
hd = health_ui.HealthDialog(plugin, ctx_factory=lambda: ctx)
check(hd.settle() and hd.rows and len(hd.found) == len(hd.rows), "Health: every check has a row, found off the main thread")
check(not hd.isModal(), "Health: the window does not block the program")
check(all(("fix" in r) for r in hd.rows), "Health: every row says whether it can be fixed")
hd.release()
hd.close()

# ---- messages -------------------------------------------------------------------------------------------------------
ask.sent.clear()
ask.answers[:] = []
check(ask.confirm(None, "Delete?", "", "Delete", plugin=plugin) is False and ask.sent, "ask: offscreen a question is answered 'no'")
ask.answers[:] = [True]
check(ask.confirm(None, "Delete?", "", "Delete", plugin=plugin) is True, "ask: a test can answer 'yes'")

# ---- language, themes, right to left --------------------------------------------------------------------------------
for lang, mode in (("ar", "light"), ("ar", "dark")):
    plugin, b = variant(lang, mode, f"{lang}_{mode}")
    os.makedirs(b, exist_ok=True)
    root, qgz, gpkg = lib.make_project("Alpha", b)
    wins = [new_project.ProjectDialog(None, plugin=plugin), history_ui.HistoryDialog(history.ProjectHistory(plugin)),
            doctor.ProjectDoctorDialog(plugin, "overview"), locks.LocksWindow(plugin, ""), rename.RenameDialog(plugin)]
    for win in wins:
        win.show()
        win.settle() if hasattr(win, "settle") else None
        try:
            testing.assert_rtl(win)
            ok = True
        except AssertionError as e:
            ok = str(e)
        check(ok is True, f"{type(win).__name__} runs right to left in Arabic {mode} ({ok})")
    before = [win.styleSheet() for win in wins]
    plugin.set_theme("dark" if mode == "light" else "light")
    after = [win.styleSheet() for win in wins]
    check(all(b and a and a != b for a, b in zip(after, before)), f"a live theme switch restyles every window ({mode} to the other)")
    for win in wins:
        win.release()
        win.close()
    plugin.set_theme(mode)
    check(all(win.styleSheet() == a for win, a in zip(wins, after)), "a released window no longer follows the theme")
    testing.gc_storm()

lib.cleanup()
sys.exit(done())
