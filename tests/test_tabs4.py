r"""The four regrouped tabs (Edit, Analysis, Quality, View): fewer buttons in task groups, and nothing lost.

Checks: the groups and the number of buttons of each tab; that every button the tabs had before is still reachable
(on the ribbon, in a menu of a button, or by the search alone); that the menus are real (every member exists and has
a sentence); that Panel Styling, Classic and Light mode are true toggles that follow the panel or the mode; that the
tabs fit at 1366 px without scrolling in English and in Arabic; that every new sentence has a translation; the autosave
menu in Arabic, the free-memory message and the Gi* title isolates.

Run:  engine\bin\python-qgis.bat tests\test_tabs4.py   (offscreen; the fixture of the menu tests, no real app)
"""
import json
import os
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import menu_fixture as fx  # noqa: E402

from qgis.PyQt.QtGui import QFont  # noqa: E402
from qgis.PyQt.QtWidgets import QDockWidget, QMenu  # noqa: E402

from biruni import autosave, command_tips, i18n, performance  # noqa: E402
from biruni.commands import CATALOG  # noqa: E402
from biruni.learn import locator  # noqa: E402
from biruni.menus.specs import app_ribbon  # noqa: E402
from biruni.plugin import BiruniPlugin  # noqa: E402
from biruni.ribbon import Ribbon, RibbonButton, RibbonGroup  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


STRINGS = json.load(open(os.path.join(HERE, "data", "strings", "tabs4.json"), encoding="utf-8"))
FIX_AR = json.load(open(os.path.join(HERE, "data", "strings", "tabs4_fix_ar.json"), encoding="utf-8"))["ar"]

# what the four tabs (and Teamwork) held before the regrouping, by command id
OLD = {
    "edit": "toggle_edit save_edits review_save undo redo create_features modify_features add_feature vertex_tool move "
            "rotate delete cut copy paste geoai_digitise geoai_model split merge reshape offset trim_extend simplify "
            "add_ring add_part snapping topological tracing snapping_options cad_tools vertex_editor field_calc "
            "attribute_rules table_tools multi_edit field_order highlight_table natural_sort data_charter "
            "charter_learn geo_rules charter_fields charter_lists charter_kinds charter_rules charter_links "
            "charter_dictionary cogo subdivide traverse_table field_to_finish deed_parcel deed_survey "
            "parcel_description ground_grid localization parcel_bundle",
    "analysis": "toolbox buffer clip dissolve intersection union difference spatial_join reproject merge_layers "
                "centroids multi_join geometry_attributes number_features las_volume las_profile profile_chart "
                "dem_contours_slope ss_advisor ss_hotspots ss_clusters ss_moran ss_emerging ss_points ss_kde "
                "ss_centre ss_ols ss_gwr office_tools guess_crs quantities setbacks arabic_join seal_files check_seal "
                "closest_facility od_matrix service_area shortest_path raster_calc wbt_watershed wbt_ponding "
                "wbt_floodzone model_designer history session_script",
    "quality": "check_data spatial_spell learned_rules charter_health crs_doctor clean_table arabic_text_doctor "
               "delivery_check fix_text_encoding convert_dates hijri_dates spell_values compare_layers delivery_spec "
               "scrub_file review_draw review_mine review_results overlaps_gaps coverage_doctor check_validity "
               "fix_geometries remove_duplicates remove_null topology_rules validation_panel",
    "view": "panel_layers panel_vault panel_toolbox panel_styling panel_log panel_overview standard_panels "
            "full_screen map_only light_mode autosave free_memory classic options plugins python shortcuts "
            "report_problem check_updates about",
    "team": "team_room team_pigeon team_vault review_send sales_map conflate_match map_service lock_data open_locked "
            "copies_compare copies_certificate verify_file",
}
OLD = {k: v.split() for k, v in OLD.items()}
SEARCH_ONLY = {"check_seal", "office_tools", "panel_toolbox"}   # left the ribbon on purpose; the search still finds them
NEW_BUTTONS = {"edit": 28, "analysis": 21, "quality": 19, "view": 15}
GROUPS = {
    "edit": ["Session", "Features", "Geometry", "Snapping", "Precision", "Attributes", "Data Charter", "Survey"],
    "analysis": ["Geoprocessing", "Measure", "Spatial Statistics", "Networks & Water", "Engineering Office",
                 "Automation"],
    "quality": ["Check", "Clean", "Compare & Deliver", "Geometry", "Coverage", "Topology", "Peer Review"],
    "view": ["Panels", "Display", "Performance", "Interface", "Help"],
}

# ---- the strings: every language has every new sentence --------------------------------------------------------
for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
    check(set(STRINGS.get(lang, {})) == set(STRINGS["ar"]) and all(STRINGS[lang].values()),
          f"tabs4.json: {lang} has all {len(STRINGS['ar'])} sentences, none empty")
check("⁦" in FIX_AR["Hot spots and cold spots (Getis-Ord Gi*)"] and
      FIX_AR["Hot spots and cold spots (Getis-Ord Gi*)"].count("⁦") ==
      FIX_AR["Hot spots and cold spots (Getis-Ord Gi*)"].count("⁩") == 1,
      "the Gi* title keeps its Latin name in an isolate (no bidi glitch)")

# ---- the ribbon (the app's own build_ribbon on the fixture) --------------------------------------------------------
plugin = fx.plugin
fx.app.setFont(QFont("Segoe UI", 9))


def fill_theme_menu(m): pass
def fill_language_menu(m): pass
def fill_help_menu(m): pass
def fill_all_menus(m): pass
def fill_workbench_menu(m): pass
def build_file_menu(): return QMenu()
def on_tab_shown(key): pass
def build_plugins_tab(r=None): pass


for f in (fill_theme_menu, fill_language_menu, fill_help_menu, fill_all_menus, fill_workbench_menu, build_file_menu,
          on_tab_shown, build_plugins_tab):
    setattr(plugin, f.__name__, f)
fx.window.show()


def build(lang, width=1920):
    fx.appearance(lang, "light")
    i18n._strings.update(STRINGS.get(lang, {}))
    if lang == "ar":
        i18n._strings.update(FIX_AR)
    rib = Ribbon(plugin)
    rib.use_workbench("all")
    BiruniPlugin.build_ribbon(plugin, rib)
    rib.keep_shown_tab()
    rib.refresh_theme()
    rib.resize(width, 150)
    rib.show()
    fx.app.processEvents()
    return rib


def settle():
    for _ in range(6):
        fx.app.processEvents()


def buttons_of(rib, tab):
    return rib.pages[tab].findChildren(RibbonButton)


def members(cid, seen=None):
    """The command ids a menu of a button holds, all the way down."""
    seen = set() if seen is None else seen
    menu = CATALOG[cid].menu
    for m in menu if isinstance(menu, (list, tuple)) else ():
        if m not in seen:
            seen.add(m)
            members(m, seen)
    return seen


rib = build("en")
every = {}          # tab -> ids on the ribbon + what their menus hold
for tab in OLD:
    on = {b.cmd.id for b in buttons_of(rib, tab)}
    every[tab] = set(on)
    for cid in on:
        every[tab] |= members(cid)
    if tab in NEW_BUTTONS:
        check(len(buttons_of(rib, tab)) == NEW_BUTTONS[tab],
              f"{tab}: {len(buttons_of(rib, tab))} buttons (was {len(OLD[tab])}), expected {NEW_BUTTONS[tab]}")
        titles = [g.title for g in rib.pages[tab].findChildren(RibbonGroup)]
        check(titles == GROUPS[tab], f"{tab}: the groups are {GROUPS[tab]} (got {titles})")
check(len(buttons_of(rib, "edit")) <= 30, "Edit stays under 30 buttons")

# nothing lost: each old command is on its tab, in a menu of its tab, or at least found by the search
all_on_ribbon = set().union(*every.values())
for tab, ids in OLD.items():
    lost = [c for c in ids if c not in every[tab] and c not in all_on_ribbon and c not in SEARCH_ONLY]
    check(not lost, f"{tab}: every command it had is still on the ribbon or in a menu {lost or ''}")
for cid in SEARCH_ONLY:
    check(cid in CATALOG and cid not in all_on_ribbon, f"{cid} left the ribbon only, it stays in the catalog")
check("seal_files" in every["team"] and "seal_files" not in every["analysis"],
      "seal_files moved to the Teamwork tab (Delivery & Verify)")
seal_group = [g for g in rib.pages["team"].findChildren(RibbonGroup) if g.title == "Delivery & Verify"]
check(seal_group and "seal_files" in {b.cmd.id for b in seal_group[0].findChildren(RibbonButton)},
      "seal_files sits in the Delivery & Verify group")

# every menu is real: its members exist, and each has a sentence that says what it does
broken = [(b.cmd.id, cid) for tab in NEW_BUTTONS for b in buttons_of(rib, tab)
          for cid in (CATALOG[b.cmd.id].menu if isinstance(CATALOG[b.cmd.id].menu, (list, tuple)) else ())
          if cid not in CATALOG]
check(not broken, f"every member of every menu is a command {broken or ''}")
untipped = sorted(c for t in NEW_BUTTONS for c in every[t] if not command_tips.tip_for(CATALOG[c]))
check(not untipped, f"every button and menu entry of the four tabs has a tooltip sentence {untipped or ''}")
# the menu spec gives its rows their sentences too
row_tips = 0
for tab in NEW_BUTTONS:
    for b in buttons_of(rib, tab):
        if isinstance(CATALOG[b.cmd.id].menu, (list, tuple)) and b.cmd.id not in ("select", "measure"):
            spec = app_ribbon.ribbon_spec(plugin, b.cmd.id)
            rows = [r for sec in getattr(spec, "sections", ()) for r in getattr(sec, "rows", ())] or \
                   [r for r in getattr(spec, "rows", ())]
            row_tips += sum(1 for r in rows if getattr(r, "tip", ""))
check(row_tips > 40, f"the menu rows carry their tooltips ({row_tips})")

# the search finds every old command (also the ones that left the ribbon)
missing = []
for tab, ids in OLD.items():
    for cid in ids:
        label = i18n.tr(CATALOG[cid].label).replace("\n", " ")
        if not any(i18n.tr(CATALOG[x[0]].label).replace("\n", " ") == label for x in locator.search_commands(label, 200)):
            missing.append(cid)
check(not missing, f"the search finds every old command by its name {missing or ''}")

# ---- the toggles -----------------------------------------------------------------------------------------------
view_buttons = {b.cmd.id: b for b in buttons_of(rib, "view")}
styling = view_buttons["panel_styling"]
dock = QDockWidget("Styling", fx.window)
dock.setObjectName("BiruniStyle")
fx.window.addDockWidget(fx.Qt.DockWidgetArea.RightDockWidgetArea, dock)
dock.hide()
settle()
styling.sync()
check(styling.isCheckable() and not styling.isChecked(), "Panel Styling is a toggle, off while the panel is closed")
dock.show()
settle()
check(styling.isChecked(), "Panel Styling is pressed while the panel is open")
dock.hide()
settle()
check(not styling.isChecked(), "Panel Styling follows the panel when it is closed from its own button")
check("BiruniStyle" == CATALOG["panel_styling"].watch, "Panel Styling watches the panel BiruniStyle")

classic = view_buttons["classic"]
mode = {"on": False}
plugin.shell = SimpleNamespace(is_classic=lambda: mode["on"], set_classic=lambda v: mode.update(on=bool(v)))
classic.sync()
check(classic.isCheckable() and not classic.isChecked(), "Classic is a toggle, off in the ribbon mode")
CATALOG["classic"].run(plugin)
rib.sync_buttons()
check(mode["on"] and classic.isChecked(), "Classic: the command switches the mode and the button stays pressed")
CATALOG["classic"].run(plugin)
rib.sync_buttons()
check(not mode["on"] and not classic.isChecked(), "Classic: the second press goes back and the button is released")
plugin.shell = None
classic.sync()
check(not classic.isChecked(), "Classic: no window yet, the button is released (no crash)")

light = view_buttons["light_mode"]
real_on = performance.is_on
performance.is_on = lambda: True
light.sync()
check(light.isCheckable() and light.isChecked(), "Light mode is pressed while it is on")
performance.is_on = lambda: False
light.sync()
check(not light.isChecked(), "Light mode is released while it is off")
performance.is_on = real_on

# ---- the free-memory message and the autosave menu ----------------------------------------------------------------
sent = []
iface = SimpleNamespace(messageBar=lambda: SimpleNamespace(pushSuccess=lambda t, m: sent.append(m)))
real_free, real_mem = performance.free_memory, performance.process_memory_mb
performance.free_memory = lambda _i: (900.0, 600.0)
mem = iter([(900.0, 1500.0), (600.0, 1400.0)])
performance.process_memory_mb = lambda: next(mem)
performance.free_memory_command(SimpleNamespace(iface=iface))
performance.free_memory, performance.process_memory_mb = real_free, real_mem
check(sent and "RAM" in sent[0] and "Reserved" in sent[0] and "600" in sent[0] and "900" in sent[0] and
      "1,400" in sent[0] and "1,500" in sent[0],
      "the free-memory message says what it measured (RAM and what Biruni has reserved, each before and after)")

fx.appearance("ar", "light")
i18n._strings.update(STRINGS["ar"])
labels = {n: autosave.interval_label(n) for n in autosave.CHOICES}
check(all(v and v != "Write a recovery copy every {n} minutes" for v in labels.values()),
      "the autosave menu has a sentence for every choice")
check("دقيقتين" in labels.get(2, "") and "5 دقائق" in labels.get(5, "") and "15 دقيقة" in labels.get(15, ""),
      f"the autosave menu in Arabic uses the right plural: {labels}")
fx.appearance("en", "light")

# ---- every new sentence is translated ------------------------------------------------------------------------------
LATIN_OK = {"OD", "CAD", "Biruni", "COGO"}


def untranslated(lang):
    fx.appearance(lang, "light")
    i18n._strings.update(STRINGS.get(lang, {}))
    if lang == "ar":
        i18n._strings.update(FIX_AR)
    bad = set()
    for tab in NEW_BUTTONS:
        for cid in every[tab]:
            cmd = CATALOG[cid]
            for text in (cmd.label, command_tips.tip_for(cmd)):
                if text and i18n.tr(text) == text and not set(text.replace("\n", " ").split()) <= LATIN_OK:
                    bad.add(text)
    return sorted(bad)


for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
    new_only = [t for t in untranslated(lang) if t in STRINGS["ar"]]     # a sentence of this work that did not arrive
    check(not new_only, f"{lang}: the labels and tips added with these tabs are translated {new_only[:3] or ''}")
bad_ar = untranslated("ar")
check(not bad_ar, f"ar: every label and tip on the four tabs and their menus is translated {bad_ar[:4] or ''}")
fx.appearance("en", "light")

# ---- 1366 px: the groups fold and nothing scrolls, in English and in Arabic ---------------------------------------
for lang in ("en", "ar"):
    narrow = build(lang, 1366)
    for tab in NEW_BUTTONS:
        narrow.select_tab(tab)
        settle()
        sc = narrow.scroller(narrow.pages[tab])
        sc.refit()
        settle()
        check(sc.horizontalScrollBar().maximum() == 0, f"{lang} {tab}: fits 1366 px without scrolling "
                                                        f"(folded: {[g.title for g in sc.groups() if g.folded]})")
        for g in sc.groups():
            if g.folded and g.fold_btn is not None:
                check("\u25be" not in g.fold_btn.text() and type(g.fold_btn).__name__ == "_FoldButton",
                      f"{lang} {tab}: the fold button of {g.title} draws its arrow (no character that can be a box)")
    narrow.hide()
    narrow.deleteLater()

# a command that is only a menu, run from the search: its menu opens
from biruni.commands import CommandRunner  # noqa: E402

finder = CommandRunner.__new__(CommandRunner)
finder._menu = None
built = Ribbon(plugin)
finder.plugin = SimpleNamespace(ribbon=built)
for cid in ("join_tools", "water_tools"):
    finder.execute(CATALOG[cid])
    settle()
    check(finder._menu is not None and finder._menu.isVisible(), f"{cid}: running it from the search opens its menu")
    finder._menu.close()

print(f"\n{len(failures)} failed" if failures else "\nall passed", flush=True)
os._exit(1 if failures else 0)
