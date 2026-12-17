"""Verify title deeds are completely removed from Biruni's user-visible UI, tools and presets,
while saved settings/toolbars/archives with old IDs continue working safely.

Run:  engine\\bin\\python-qgis.bat tests\\test_no_deeds.py
"""
import ast
import json
import os
import re
import sys
import tempfile

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_nodeed_")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
PLUGIN = os.path.join(ROOT, "app", "plugins", "biruni")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, HERE)

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRectangle,  # noqa: E402
                       QgsSettings, QgsVectorLayer)
from qgis.PyQt.QtWidgets import QMenu  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()

from biruni import boundary_languages, command_tips, commands, from_pro, regional_crs, sheet_presets, toolbox, workbench  # noqa: E402
from biruni.algorithms import BiruniProvider  # noqa: E402
from biruni.field_photos import archive_xlsx  # noqa: E402
from biruni.learn import dictionary, tasks  # noqa: E402
from biruni.map_studio import auto_layout, intents  # noqa: E402
from biruni.menus.specs import shell as shell_menus  # noqa: E402
from biruni.plugin import BiruniPlugin  # noqa: E402
from biruni.ribbon import Ribbon, USES_KEY  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


BAD = re.compile(r"\bdeeds?\b|صك", re.IGNORECASE)


def _const(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _all_str_literals(node):
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


# ---- 1. No user-visible string in app\plugins\biruni contains "deed" as a word or "صك" -----------------------
bad_strings = []
for dirpath, dirs, files in os.walk(PLUGIN):
    dirs[:] = [d for d in dirs if d not in ("resources", "i18n", "__pycache__")]
    for fn in files:
        if not fn.endswith(".py"):
            continue
        path = os.path.join(dirpath, fn)
        rel = os.path.relpath(path, PLUGIN)
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fname = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                if fname == "tr" and node.args:
                    s = _const(node.args[0])
                    if s and BAD.search(s):
                        bad_strings.append((rel, "tr", s[:80]))
                elif fname == "_c" and len(node.args) >= 2:
                    s = _const(node.args[1])
                    if s and BAD.search(s):
                        bad_strings.append((rel, "_c label", s[:80]))
                    for kw in node.keywords:
                        if kw.arg == "tip":
                            t = _const(kw.value)
                            if t and BAD.search(t):
                                bad_strings.append((rel, "_c tip", t[:80]))
                elif fname in ("add_tab", "group") and len(node.args) >= 2:
                    s = _const(node.args[1])
                    if s and BAD.search(s):
                        bad_strings.append((rel, fname, s[:80]))
                elif fname == "Intent" and len(node.args) >= 4:
                    for idx in (1, 3):
                        s = _const(node.args[idx])
                        if s and BAD.search(s):
                            bad_strings.append((rel, "Intent", s[:80]))
                elif fname == "Workbench" and len(node.args) >= 3:
                    for idx in (0, 2):
                        s = _const(node.args[idx])
                        if s and BAD.search(s):
                            bad_strings.append((rel, "Workbench", s[:80]))
            elif isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if len(targets) == 1 and isinstance(targets[0], ast.Name):
                    name = targets[0].id
                    if name in ("NAME", "GROUP", "HELP"):
                        s = _const(node.value)
                        if s and BAD.search(s):
                            bad_strings.append((rel, name, s[:80]))
                    elif name in ("TIPS", "COMMANDS", "TERMS", "LESSONS"):
                        for s in _all_str_literals(node.value):
                            if BAD.search(s):
                                bad_strings.append((rel, name, s[:80]))

# Runtime tables: commands, tips, sheet presets, boundary languages, regional CRS notes, learn tables, from_pro
for cid, cmd in commands.CATALOG.items():
    for label, text in (("cmd.label", cmd.label), ("cmd.tip", cmd.tip or ""), ("tip_for", command_tips.tip_for(cmd))):
        if BAD.search(text):
            bad_strings.append(("commands", f"{cid}:{label}", text[:80]))

for k, langs in sheet_presets.FIELDS.items():
    if BAD.search(k):
        bad_strings.append(("sheet_presets.FIELDS", k, k))
    for l, v in langs.items():
        if BAD.search(v):
            bad_strings.append(("sheet_presets.FIELDS", f"{k}.{l}", v))
for pid, p in sheet_presets.PRESETS.items():
    for text in (p.name, p.note, *p.fields):
        if BAD.search(text):
            bad_strings.append(("sheet_presets.PRESETS", pid, text))

for code, label in boundary_languages.LANGUAGES.items():
    if BAD.search(label):
        bad_strings.append(("boundary_languages.LANGUAGES", code, label))

for entry in regional_crs.CATALOG:
    if BAD.search(entry.get("note", "")):
        bad_strings.append(("regional_crs.CATALOG", entry.get("id", ""), entry.get("note", "")[:80]))

for term, _target, note in dictionary.TERMS:
    if BAD.search(term) or BAD.search(note):
        bad_strings.append(("learn.dictionary", term, note[:80]))

for target, en_phrases, ar_phrases in tasks.TASKS:
    for p in (*en_phrases, *ar_phrases):
        if BAD.search(p):
            bad_strings.append(("learn.tasks", target, p))

for _cid, title, desc in getattr(from_pro, "ONLY_IN_BIRUNI", ()):
    if BAD.search(title) or BAD.search(desc):
        bad_strings.append(("from_pro", title, desc[:80]))

for wb_id, wb in workbench.WORKBENCHES.items():
    if BAD.search(wb.title) or BAD.search(wb.tip):
        bad_strings.append(("workbench", wb_id, wb.tip[:80]))

check(not bad_strings, f"no user-visible string contains 'deed' or 'صك' ({bad_strings[:5]})")


# ---- 2. Removed algorithms and commands are gone; kept ones stay ---------------------------------------------
reg = QgsApplication.processingRegistry()
check(reg.algorithmById("biruni:deedtoparcel") is None, "biruni:deedtoparcel is not registered")
check(reg.algorithmById("biruni:deedvssurvey") is None, "biruni:deedvssurvey is not registered")
check(reg.algorithmById("biruni:parceldescription") is not None, "biruni:parceldescription stays registered")
bundle_alg = reg.algorithmById("biruni:parcelbundle")
check(bundle_alg is not None, "biruni:parcelbundle stays registered")
param_names = {p.name() for p in bundle_alg.parameterDefinitions()} if bundle_alg else set()
check("DEED" not in param_names and "DEED_AREA" not in param_names and "AREA_TOL" not in param_names,
      f"parcelbundle has no DEED/DEED_AREA/AREA_TOL parameters ({sorted(param_names)})")

check("deed_parcel" not in commands.CATALOG and "deed_survey" not in commands.CATALOG
      and "deed_tools" not in commands.CATALOG, "deed_parcel, deed_survey, deed_tools are not in CATALOG")
pt = commands.CATALOG.get("parcel_tools")
check(pt is not None and pt.label == "Parcels" and pt.menu == ["parcel_description", "parcel_bundle"],
      f"parcel_tools menu is Parcels with parcel_description and parcel_bundle ({pt})")


# ---- 3. Map Studio 'deed' intent removed and saved 'deed' falls back safely ----------------------------------
check("deed" not in intents.INTENTS and "deed" not in intents.ORDER, "Map Studio has no 'deed' intent")
fallback = intents.get("deed")
check(fallback.id == "report", f"intents.get('deed') falls back to 'report' (got {fallback.id})")

prj = QgsProject.instance()
prj.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
world = os.path.join(PLUGIN, "resources", "data", "world.gpkg")
countries = QgsVectorLayer(world + "|layername=countries", "countries", "ogr")
prj.addMapLayer(countries)
lay = auto_layout.build(prj, "deed", [countries], QgsRectangle(2700000, 2400000, 4100000, 3700000),
                        "Test", "en", "EG", add_to_manager=False)
check(lay is not None and lay.customProperty(auto_layout.PROP + "purpose") == "report",
      "auto_layout.build(..., 'deed') falls back to 'report' without error")


# ---- 4. Old command/tool IDs in saved ribbon, favourites and recent lists do no harm -------------------------
s = QgsSettings()
s.setValue(shell_menus.HIDDEN, ["deed_tools", "deed_parcel", "deed_survey"])
s.setValue(USES_KEY, json.dumps({"deed_tools": 5, "deed_parcel": 3, "deed_survey": 2}))
s.setValue(toolbox.FAV_KEY, ["biruni:deedtoparcel", "biruni:deedvssurvey", "biruni:parceldescription"])
s.setValue(toolbox.RECENT_KEY, ["biruni:deedtoparcel", "biruni:parcelbundle"])


class _Theme:
    def tokens(self):
        class _All(dict):
            def __missing__(self, _k):
                return "#808080"
        return _All()


class _Runner:
    def available(self, _c):
        return True

    def qaction(self, _n):
        return None

    def dock(self, _n):
        return None

    def execute(self, _c):
        pass


class _Iface:
    def mainWindow(self):  # noqa: N802
        return None


class _Plugin:
    theme = _Theme()
    runner = _Runner()
    iface = _Iface()
    shell = None

    def build_file_menu(self):
        return QMenu()

    def fill_theme_menu(self, m): pass
    def fill_language_menu(self, m): pass
    def fill_help_menu(self, m): pass
    def fill_all_menus(self, m): pass
    def fill_workbench_menu(self, m): pass
    def on_tab_shown(self, key): pass
    def build_plugins_tab(self, r=None): pass

    build_ribbon = BiruniPlugin.build_ribbon


plug = _Plugin()
rib = Ribbon(plug)
plug.build_ribbon(rib)
# Explicitly passing removed ids to RibbonGroup must silently ignore them
grp = rib.group(rib.pages["edit"], "LegacyCheck")
check(grp.large("deed_tools") is None, "RibbonGroup.large('deed_tools') ignores unknown id silently")
grp.smalls("deed_parcel", "deed_survey")
check(grp.is_empty(), "RibbonGroup.smalls('deed_parcel', 'deed_survey') ignores unknown ids silently")

tb = toolbox.ToolboxDock(plug)
tb.load()
check(tb._favorites() == ["biruni:parceldescription"], f"toolbox favorites ignore removed ids ({tb._favorites()})")
check(tb._recent() == ["biruni:parcelbundle"], f"toolbox recent ignores removed ids ({tb._recent()})")


# ---- 5. Old archive jobs with legacy deed_no key still read into ref_no --------------------------------------
legacy_info = archive_xlsx._extract_job_fields(
    {"id": "JOLD1", "title": "Old job", "data": {"job_no": "OLD-1", "client": "ACME", "deed_no": "123456"}},
    {"job_id": "JOLD1", "job_questions": []},
)
check(legacy_info["ref_no"] == "123456" and "deed_no" not in legacy_info,
      f"legacy job with deed_no reads into ref_no ({legacy_info['ref_no']})")

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
prj.clear()
os._exit(1 if failures else 0)
