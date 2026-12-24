"""Lane C's pages of the Settings window: every row through its store (written, read by a fresh process, reset, a
refused value writes nothing), reading writes nothing, the doors, the notes and the engine page names.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_pages_c.py
"""
import ast
import json
import os
import sys

import settings_c_testlib as lib

PHASE = sys.argv[1] if len(sys.argv) > 1 else "main"
base = lib.boot(sys.argv[2] if len(sys.argv) > 2 else None)

from qgis.core import QgsApplication, QgsNetworkAccessManager, QgsProject, QgsSettings  # noqa: E402

from biruni import autosave, i18n  # noqa: E402
from biruni.settings_ui import engine_index, model, page_common, registry, store  # noqa: E402

check, done = lib.checker()
LANE = ("office", "look", "files", "tools", "net", "speed", "advanced")
ENGINE_PAGES = set("""mOptionsPageGeneral mOptionsPageSystem mOptionsPageCRS mOptionsPageTransformations
QgsCustomProjectionOptionsWidget mOptionsPageDataSources mOptionsPageGDAL QgsRenderingOptionsWidgetBase
QgsVectorRenderingOptionsWidgetBase QgsRasterRenderingOptionsWidgetBase mOptionsPageMapCanvas mOptionsPageMapTools
mOptionsPageDigitizing QgsElevationOptionsWidgetBase Qgs3DOptionsBase mOptionsPageColors QgsFontOptionsWidgetBase
mOptionsPageComposer mOptionsPageVariables mOptionsPageAuth mOptionsPageNetwork mGpsOptions QgsGpsDeviceWidgetBase
mOptionsLocatorSettings mOptionsPageAcceleration processingOptions QgsCodeEditorSettingsBase consoleOptions
mProjOptsGeneral mMetadataPage mViewSettingsPage mProjOptsCRS mProjTransformations mProjOptsSymbols mTabColors
mTab_DataSources mTabRelations mTab_Variables mProjOptsMacros mTemporalOptions Elevation Sensors""".split())


def lane_rows():
    return [r for p in registry.pages() if p.id in LANE for r in p.rows]


if PHASE == "read":                                  # the fresh process
    with open(os.path.join(base, "written.json"), encoding="utf-8") as f:
        written = json.load(f)
    for row_id, value in written.items():
        row = registry.row(row_id)
        got = row.store.read()
        check(got.ok and store.same(got.value, value), f"fresh process: {row_id} = {value!r} (got {got.value!r})")
    check(QgsNetworkAccessManager.timeout() == written["net.timeout"] * 1000, "fresh process: the timeout itself")
    sys.exit(done())

plug = lib.plugin()
check(registry.check() == [], f"registry.check: {registry.check()}")
check([p.id for p in registry.pages() if p.id in LANE] == list(LANE), "the seven pages of lane C, in order")

# ---- the constants the pages repeat -------------------------------------------------------------------------------
from biruni import activity, history, project, script_labels, scrub, support, theme, workbench  # noqa: E402
from biruni.regions import detect  # noqa: E402
from biruni.seal import core as seal_core  # noqa: E402
from biruni.team import session  # noqa: E402
from biruni.settings_ui import pages_files, pages_look, pages_net, pages_office, pages_speed  # noqa: E402
from biruni import performance  # noqa: E402

for mine, theirs, what in (
        (pages_office.COUNTRY_KEY, detect.SETTING, "country"), (pages_office.TEAM_NAME_KEY, session.NAME_KEY, "team"),
        (pages_office.SEAL_OFFICE_KEY, seal_core.KEY + "office", "office name"),
        (pages_office.PROJECTS_KEY, project.LOCATION_KEY, "projects"), (pages_files.HISTORY_KEY, history.ENABLED_KEY, "history"),
        (pages_files.ACTIVITY_KEY, activity.ENABLED_KEY, "activity"), (pages_look.LABELS_KEY, script_labels.AUTO_KEY, "labels"),
        (pages_look.THEME_KEY, theme.SETTING, "theme"), (pages_net.UPDATES_KEY, support.CHECK_KEY, "updates"),
        (pages_speed.LIGHT_KEY, performance.ON_KEY, "light mode")):
    check(mine == theirs, f"the key of {what} is the module's: {mine}")

# ---- reading writes nothing ---------------------------------------------------------------------------------------
before, project_before = lib.profile(), QgsProject.instance().isDirty()
for page in registry.pages():
    for row in page.rows:
        row.is_available()
        if row.kind == model.CHOICE:
            row.choice_list()
        if row.store is not None:
            row.store.read(), row.store.default(), row.store.changed()
    if page.notes:
        page.notes(QgsProject.instance())
check(lib.profile() == before, f"reading every row and note writes nothing: {set(lib.profile().items()) ^ set(before.items())}")
check(QgsProject.instance().isDirty() == project_before, "and leaves the project as it was")

unavailable = [r.id for r in lane_rows() if r.kind != model.DOOR and not r.is_available()]
check(unavailable == ["tools.engine_window"] or unavailable == [], f"only the tool-window row may be missing: {unavailable}")
for row in lane_rows():
    if row.kind != model.DOOR and row.is_available():
        check(row.store.read().ok, f"{row.id}: read {row.store.read().value!r}")

# ---- write, read back, reset --------------------------------------------------------------------------------------
BAD = {model.BOOL: ("yes", 1, None), model.INT: ("5", 2.5, True), model.CHOICE: ("no such choice", None),
       model.TEXT: (7, "x" * 81, "a\u202eb", "a\nb"), model.CRS_LIST: ("EPSG:4326", ["EPSG:999999"]),
       model.SCALES: (["1:0"], ["abc"], []), model.FONT: ("No Such Font 123", 5), model.COLOUR: ("red", "#12"),
       model.FOLDER: ("Q:\\no\\such", "")}
written = {}
for row in lane_rows():
    if row.kind == model.DOOR or not row.is_available() or row.id == "speed.light":
        continue
    st = row.store
    old = st.read().value
    default = st.default()
    check(default is not None, f"{row.id}: has a default ({default!r})")
    for bad in BAD[row.kind]:
        state = lib.profile()
        check(st.write(bad) is False and lib.profile() == state and store.same(st.read().value, old),
              f"{row.id}: {bad!r} writes nothing")
    if row.kind == model.FOLDER:
        new = base
    else:
        new = lib.other_value(row)
    check(st.write(new) is True, f"{row.id}: write {new!r}")
    check(store.same(st.read().value, new), f"{row.id}: reads back {st.read().value!r}")
    check(st.write(new) is False, f"{row.id}: writing the same again is nothing")
    if row.id != "look.language":
        st.reset()
        check(store.same(st.read().value, default) and not st.changed(), f"{row.id}: reset gives {st.read().value!r}")
        st.write(new)
    if row.scope == model.PC:
        written[row.id] = new

# things that live in memory too
check(QgsApplication.nullRepresentation() == written["look.null_word"], "the empty word is in memory")
check(QgsNetworkAccessManager.timeout() == written["net.timeout"] * 1000, "the timeout is in memory")
check(QgsApplication.maxThreads() == written["speed.cores"],
      f"the cores are in memory: {QgsApplication.maxThreads()} / {written['speed.cores']}")
check(int(QgsSettings().value("qgis/max_threads", -1)) == written["speed.cores"], "and in the file")
check(("language", written["look.language"]) in lib.calls, "the language goes through the plugin")
check(("workbench", written["office.workspace"]) in lib.calls, "the workspace goes through the plugin")
check(("set_auto", written["net.updates"]) in lib.calls, "updates go through support.set_auto")
check(plug.theme.mode() == written["look.theme"], "the theme manager has the theme")
canvas = plug.iface.mapCanvas()
check(canvas.canvasColor().name() == registry.row("look.background").store.read().value, "the canvas colour follows")
check(autosave.minutes() == written["files.autosave"], "autosave has the minutes")

# light mode locks the other two rows; its own restore is not touched here
light = registry.row("speed.light")
registry.row("speed.cores").store.reset()
written.pop("speed.cores")
check(light.store.write(True) and light.store.read().value is True, "light mode on")
check(not registry.row("speed.antialias").is_available() and not registry.row("speed.cores").is_available(),
      "the two drawing rows are locked while light mode is on")
check(bool(registry.row("speed.cores").locked_reason), "and say why")
check(light.store.write(False) and light.store.read().value is False, "light mode off")
check(registry.row("speed.cores").is_available(), "unlocked")
written.pop("speed.antialias", None)

# the twin of the project's paths
new_paths, here = registry.row("files.new_paths"), registry.row("files.project_paths")
check(here.twin == "files.new_paths", "the project row names its twin")
new_paths.store.write("full")
check(here.store.default() == "full", "a project row resets to the program row's value")
written["files.new_paths"] = "full"

# a read-only project locks the project rows
path = os.path.join(base, "locked.qgz")
QgsProject.instance().write(path)
os.chmod(path, 0o444)
check(not registry.row("look.background").is_available() and not here.is_available(), "read-only project: locked")
os.chmod(path, 0o666)
check(here.is_available(), "writable again")

# ---- doors --------------------------------------------------------------------------------------------------------
fired, opened = [], []


class Action:
    def __init__(self, name):
        self.name = name

    def trigger(self):
        fired.append(self.name)


class Runner:
    qaction = staticmethod(Action)


plug.runner = Runner()
import biruni.settings_ui as settings_ui  # noqa: E402
from biruni import health  # noqa: E402
from biruni.backup import dialog as backup_dialog  # noqa: E402
from biruni.field_photos import brand_dialog  # noqa: E402
from biruni.settings_ui import office_ui  # noqa: E402

settings_ui.engine_options = lambda parent=None, page="": opened.append(page)
health.open_dialog = lambda p: fired.append("health")
backup_dialog.open_dialog = lambda p: fired.append("backup")
office_ui.export_dialog = lambda parent, p: fired.append("export")
office_ui.import_dialog = lambda parent, p: fired.append("import") or False


class Brand:
    def __init__(self, **kw):
        pass

    def exec(self):
        fired.append("brand")


brand_dialog.BrandDialog = Brand
from qgis.PyQt.QtWidgets import QApplication, QDialog  # noqa: E402

EXPECT = {"office.identity": "brand", "office.backup": "backup", "office.safety": "health", "office.export": "export",
          "office.import": "import", "files.backup": "backup", "look.styles": "mActionStyleManager",
          "advanced.shortcuts": "mActionConfigureShortcuts", "advanced.plugins": "mActionManagePlugins",
          "advanced.python": "mActionShowPythonDialog"}
doors = [r for r in lane_rows() if r.kind == model.DOOR]
check({r.id for r in doors} == set(EXPECT) | {"advanced.custom_crs"}, f"the doors: {[r.id for r in doors]}")
for row in doors:
    del fired[:], opened[:]
    window = QDialog()
    window.show()
    row.run(plug, window)
    QApplication.processEvents()
    if row.id == "advanced.custom_crs":
        check(opened == ["QgsCustomProjectionOptionsWidget"], f"{row.id}: the engine page {opened}")
    else:
        check(fired == [EXPECT[row.id]], f"{row.id}: opens {fired}")
    if row.id in ("office.backup", "office.safety", "files.backup", "advanced.python"):
        check(not window.isVisible(), f"{row.id}: the modal window closes first (the target stays open beside)")

# ---- notes and engine pages ---------------------------------------------------------------------------------------
s = QgsSettings()
s.setValue("proxy/proxy-enabled", True)
s.setValue("proxy/proxy-host", "http://bob:SECRETPASS@proxy.local:8080/x")
s.setValue("proxy/proxy-password", "SECRETPASS2")
s.setValue("proxy/proxy-user", "SECRETUSER")
text = pages_net.proxy_text()
check("proxy.local:8080" in text and "SECRET" not in text and "bob" not in text, f"proxy note: {text!r}")
notes = registry.pages()[[p.id for p in registry.pages()].index("net")].notes(QgsProject.instance())
check(len(notes) == 3 and all(n.text and n.label and n.run for n in notes), "three notes with a button each")
del opened[:]
notes[0].run(plug, None), notes[1].run(plug, None)
check(opened == ["mOptionsPageNetwork", "mOptionsPageGeneral"], f"the notes' pages {opened}")

doors_named = [page for p in registry.pages() if p.id in LANE for _l, _w, page in p.engine]
check(set(doors_named) <= ENGINE_PAGES, f"unknown engine pages: {set(doors_named) - ENGINE_PAGES}")
advanced = next(p for p in registry.pages() if p.id == "advanced")
check({page for _l, _w, page in advanced.engine} == ENGINE_PAGES, "«advanced» has every engine page")
check(40 <= len(engine_index.ENTRIES) <= 60, f"{len(engine_index.ENTRIES)} engine-only subjects")
check(all(len(e) == 4 and all(e) and e[2] in ("options", "project") and e[3] in ENGINE_PAGES
          for e in engine_index.ENTRIES), "every subject names an engine page")
check(any("proxy" in e[1] for e in engine_index.ENTRIES), "«proxy» is answered")

# ---- source rules -------------------------------------------------------------------------------------------------
from biruni.ui_kit import testing  # noqa: E402

folder = os.path.join(lib.HERE, "..", "app", "plugins", "biruni", "settings_ui")
mine = [f for f in os.listdir(folder) if f.startswith(("pages_", "office_", "engine_index", "page_common"))
        and f not in ("pages_coords.py", "pages_editing.py")]
for name in mine:
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        source = f.read()
    tree = ast.parse(source)
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    arabic = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
              and id(n) not in docs and any("\u0600" <= c <= "\u06ff" for c in n.value)]
    check(not arabic, f"{name}: no Arabic text in the code {arabic}")
    check(not testing.closures_in(os.path.join(folder, name)), f"{name}: no closures on signals")

with open(os.path.join(base, "written.json"), "w", encoding="utf-8") as f:
    json.dump(written, f)
QgsSettings().sync()
code = lib.child(os.path.abspath(__file__), "read", base)
check(code == 0, f"the fresh process reads what was written (exit {code})")
sys.exit(done())
