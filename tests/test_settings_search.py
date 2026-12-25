"""The search of the Settings window, offscreen: hamza and diacritics, English and Arabic at once, the engine-only
subjects, every row by its own name in the six languages, and the window's result list.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_search.py
"""
import json
import os
import sys

from settings_a_kit import ROOT, boot, extra_strings

plugin, settings_ui = boot("ar")

from biruni import i18n, search_text  # noqa: E402
from biruni.settings_ui import model, registry, search  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
index = search.Index()


def ids(query):
    return [row.id for row, _page in index.find(query)[0]]


def engine(query):
    return [(window, name) for _l, window, name in index.find(query)[1]]


check(ids("الاحداثيات") == ids("الإحداثيات") and "project.crs" in ids("الاحداثيات"), "hamza is forgiven")
check(ids("الإِحْدَاثِيَّات") == ids("الإحداثيات"), "diacritics are forgiven")
units, arabic = set(ids("units")), set(ids("وحدات"))
must = {"project.distance_unit", "project.area_unit", "new.distance_unit", "new.area_unit"}
check(must <= units and must <= arabic, f"«units» and «وحدات» find the unit rows: {sorted(must - arabic)}")
print("only units:", sorted(units - arabic), "only وحدات:", sorted(arabic - units))
check("office.country" in ids("feddan") and "office.country" in ids("فدان"), "feddan finds the country")
check(("options", "mOptionsPageNetwork") in engine("بروكسي") and ("options", "mOptionsPageNetwork") in engine("proxy"),
      "the proxy is answered with the engine's page")
check(ids("measure.decimals") == ["measure.decimals"], "a row by its id")
check(ids("zzqqxx") == [] and engine("zzqqxx") == [], "nothing for nonsense")

# every row is found by its own name, in all six languages
languages = {code: i18n.load_strings(code) for code in ("ar", "es", "fa", "fr", "pt_BR", "tr")}
for path in filter(None, extra_strings().split(";")):
    with open(path, encoding="utf-8") as f:
        for code, table in json.load(f).items():
            languages.setdefault(code, {}).update(table)
english = {row.id: model.texts(row.name)[1] for row in registry.rows()}
missing = {}
for code, table in languages.items():
    for row in registry.rows():
        shown = table.get(english[row.id])
        if shown is None:
            missing.setdefault(code, []).append(english[row.id])
            continue
        words = search_text.fold(shown).split()
        if not all(any(v in search_text.fold(shown) for v in search.variants(w)) for w in words):
            missing.setdefault(code, []).append("not found: " + shown)
check(not missing, f"every row's name in the six languages: {dict((c, m[:5]) for c, m in missing.items())}")

# in the window
w = settings_ui.create(plugin)
w.show()
w.show_page("files")
w.search_field.setText("الالتقاط")
testing.pump(300)
check(w.current == "search" and any(x.row_data.id == "project.snap" for x in w.row_widgets), "live rows as results")
w.row_widget("new.snap").control.box.toggle()
testing.pump(60)
check(registry.row("new.snap").store.read().own, "a result is the live row")
registry.row("new.snap").store.reset()
w.search_field.setText("بروكسي")
testing.pump(300)
opened = []
w.open_engine = lambda window, name="": opened.append((window, name))
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

buttons = [b for b in w.scroll.widget().findChildren(QPushButton) if b.property("enginePage")]
check(bool(buttons), "a button for the engine-only subject")
if buttons:
    buttons[-1].click()
    check(opened and opened[0][0] == "options", f"it opens the engine page: {opened}")
w.search_field.setText("zzqqxx")
testing.pump(300)
check(not w.row_widgets, "an empty result")
w.search_field.clear()
testing.pump(300)
check(w.current == "files", "clearing returns to the page before")
w.done(0)
code = done()
sys.stdout.flush()
os._exit(code)
