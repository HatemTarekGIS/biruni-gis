r"""Tests for Biruni's engine icon substitution and bimodal engine icon theme (phase 6).

Checks:
1. All mapping targets exist on disk and render non-empty; none touch Layers-panel ToolbarLook actions.
2. Every generated engine_theme SVG is valid XML, has no unresolved tokens, matches a built-in QGIS
   theme icon, and uses bimodal colours with >= 3.0 contrast on both light and dark surfaces.
3. Every mapped QAction gets our icon, toggle actions keep a distinct On/Off checked appearance,
   unmapped actions keep their own icon, and undo() restores every stock cacheKey verbatim.
4. Live light/dark theme switch updates every mapped action (both via ThemeManager.on_change and
   explicit refresh()) and detaches cleanly on undo().
5. A deleted QAction (sip.delete) never raises on refresh() or undo().
6. install(plugin) costs under 60 ms.
7. No lambda or closure anywhere in engine_icons.py can hold an engine-made object.
8. install_theme() overrides uncached getThemeIcon() icons in the profile without touching engine/,
   font, palette or stylesheet.
9. Real-program verification in qgis-bin.exe via scripts/dev/hidden_app.py (zero windows on screen).

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 \
          engine/bin/python-qgis.bat tests/test_engine_icons.py
"""
import ast
import os
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "app", "plugins"))
sys.path.insert(0, os.path.join(REPO, "scripts", "dev"))

SETTINGS_DIR = tempfile.mkdtemp(prefix="biruni_test_eng_icons_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
os.environ.pop("BIRUNI_ICONS", None)

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QFile, QSize, Qt  # noqa: E402
from qgis.PyQt.QtGui import QAction, QColor, QIcon, QImage, QPixmap  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from biruni import engine_icons, icons  # noqa: E402
from biruni.commands import CATALOG  # noqa: E402
from biruni.theme import TOKENS, ThemeManager  # noqa: E402
from hidden_app import run_biruni  # noqa: E402

failures = []
passed = 0


def check(cond, msg):
    global passed
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if cond:
        passed += 1
    else:
        failures.append(msg)


def _img_bytes(qimg):
    qimg = qimg.convertToFormat(QImage.Format.Format_ARGB32)
    ptr = qimg.constBits()
    ptr.setsize(qimg.sizeInBytes())
    return bytes(ptr)


def _has_pixels(qimg):
    return any(b > 16 for b in _img_bytes(qimg)[3::4])


def _pixel_matches(qimg, hex_color, tol=36):
    target = QColor(hex_color)
    tr, tg, tb = target.red(), target.green(), target.blue()
    qimg = qimg.convertToFormat(QImage.Format.Format_ARGB32)
    for y in range(qimg.height()):
        for x in range(qimg.width()):
            c = qimg.pixelColor(x, y)
            if c.alpha() >= 140:
                if abs(c.red() - tr) <= tol and abs(c.green() - tg) <= tol and abs(c.blue() - tb) <= tol:
                    return True
    return False


def _rel_lum(hex_c):
    c = QColor(hex_c)
    vals = []
    for ch in (c.red() / 255.0, c.green() / 255.0, c.blue() / 255.0):
        vals.append(ch / 12.92 if ch <= 0.03928 else ((ch + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def _contrast(a, b):
    l1, l2 = _rel_lum(a), _rel_lum(b)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def _stock_icon(seed):
    pm = QPixmap(24, 24)
    pm.fill(QColor((seed * 53) % 200 + 30, (seed * 97) % 200 + 30, (seed * 149) % 200 + 30))
    return QIcon(pm)


class _DummyPlugin:
    def __init__(self, mw, theme):
        self.mw = mw
        self.theme = theme


# ---- 1. Mapping integrity & target existence ------------------------------------------------------
mapping = engine_icons.action_icon_map()
catalog_actions = {c.action for c in CATALOG.values() if c.action}
missing_from_map = sorted((catalog_actions - engine_icons._SKIP_ACTIONS) - set(mapping))
check(len(mapping) >= len(catalog_actions) and not missing_from_map,
      f"action_icon_map covers all {len(catalog_actions)} CATALOG actions + {len(mapping) - len(catalog_actions)} extra (missing: {missing_from_map})")

missing_svgs = sorted({name for name in mapping.values() if not icons.exists(name)})
check(not missing_svgs, f"every mapped icon exists on disk (missing: {missing_svgs})")

touched_skip = sorted(engine_icons._SKIP_ACTIONS & set(mapping))
check(not touched_skip, f"Layers-panel ToolbarLook actions are not touched ({touched_skip})")

non_empty_ok = True
for name in sorted(set(mapping.values())):
    ic = icons.icon(name, TOKENS["light"]["icon"], TOKENS["light"]["icon_disabled"], TOKENS["light"]["accent"])
    if not _has_pixels(ic.pixmap(QSize(24, 24)).toImage()):
        non_empty_ok = False
        break
check(non_empty_ok, f"all {len(set(mapping.values()))} distinct mapped icons render non-empty")

# ---- 2. Generated engine_theme SVGs ---------------------------------------------------------------
theme_dir = engine_icons.ENGINE_THEME_DIR
theme_svgs = sorted(os.path.relpath(os.path.join(r, f), theme_dir).replace(os.sep, "/")
                    for r, _d, fs in os.walk(theme_dir) for f in fs if f.endswith(".svg")) if os.path.isdir(theme_dir) else []
check(len(theme_svgs) >= 900, f"resources/engine_theme/ has {len(theme_svgs)} bimodal SVGs (folders included)")

bad_xml, bad_tokens, missing_default = [], [], []
for fn in theme_svgs:
    raw = open(os.path.join(theme_dir, fn), encoding="utf-8").read()
    try:
        ET.fromstring(raw)
    except Exception as exc:
        bad_xml.append((fn, repr(exc)))
    low = raw.lower()
    if "currentcolor" in low or "#12a594" in low or "__biruni_" in low:
        bad_tokens.append(fn)
    if not QFile.exists(":/images/themes/default/" + fn):
        missing_default.append(fn)
check(not bad_xml and not bad_tokens and not missing_default,
      f"all {len(theme_svgs)} engine_theme SVGs valid XML, resolved colours, and exist in QGIS default "
      f"(xml={bad_xml}, tokens={bad_tokens}, no_default={missing_default})")

# Contrast of bimodal tones on light (#FFFFFF) and dark (#20252B)
sys.path.insert(0, os.path.join(REPO, "scripts"))
import make_engine_theme  # noqa: E402

low_contrast = []
for role, hex_c in make_engine_theme.BIMODAL.items():
    cl = _contrast(hex_c, "#FFFFFF")
    cd = _contrast(hex_c, "#20252B")
    if cl < 3.0 or cd < 3.0:
        low_contrast.append((role, hex_c, round(cl, 2), round(cd, 2)))
check(not low_contrast, f"all bimodal tones pass >= 3.0 contrast on light & dark (bad: {low_contrast})")

# ---- 3. Closures / lambdas audit (AST + runtime) --------------------------------------------------
src_path = os.path.join(REPO, "app", "plugins", "biruni", "engine_icons.py")
tree = ast.parse(open(src_path, encoding="utf-8").read(), filename=src_path)
lambdas = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Lambda)]
nested_defs = []
for node in ast.walk(tree):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for sub in ast.walk(node):
            if sub is not node and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nested_defs.append((node.name, sub.name, sub.lineno))
check(not lambdas and not nested_defs,
      f"no lambdas or nested closures in engine_icons.py (lambdas={lambdas}, nested={nested_defs})")

# ---- 4. Offscreen install / toggle state / live switch / deleted action / undo / timing -----------
mw = QMainWindow()
tm = ThemeManager(mw)
tm.set_mode("light")
plugin = _DummyPlugin(mw, tm)

mapped_actions = {}
orig_keys = {}
for idx, (act_name, icon_name) in enumerate(sorted(mapping.items()), 1):
    act = QAction(act_name, mw)
    act.setObjectName(act_name)
    if act_name in ("mActionPan", "mActionToggleEditing", "mActionIdentify", "EnableSnappingAction"):
        act.setCheckable(True)
    act.setIcon(_stock_icon(idx))
    orig_keys[act_name] = act.icon().cacheKey()
    mapped_actions[act_name] = act

unmapped_act = QAction("Unmapped", mw)
unmapped_act.setObjectName("mActionSomeUnknownQgisTool")
unmapped_act.setIcon(_stock_icon(9999))
unmapped_key = unmapped_act.icon().cacheKey()

# Cold-ish install timing (clear icon cache so _prepare_duotone runs too)
icons._cache.clear()
icons._engines.clear()
t0 = time.perf_counter()
undo = engine_icons.install(plugin)
install_ms = (time.perf_counter() - t0) * 1000.0
check(install_ms < 60.0, f"install(plugin) on all {len(mapped_actions)} actions took {install_ms:.2f} ms (< 60 ms)")

# Closure checks at runtime
check(getattr(undo, "__closure__", None) is None, "returned undo() has no closure")
check(all(getattr(fn, "__closure__", None) is None for fn in tm._listeners),
      "ThemeManager listeners hold no closure")

# Every mapped action got our light icon; unmapped kept its stock icon
t_light = TOKENS["light"]
all_swapped = all(
    act.icon().cacheKey() == icons.icon(mapping[name], t_light["icon"], t_light["icon_disabled"], t_light["accent"]).cacheKey()
    and act.icon().cacheKey() != orig_keys[name]
    for name, act in mapped_actions.items()
)
check(all_swapped, f"all {len(mapped_actions)} mapped actions received our light icon")
check(unmapped_act.icon().cacheKey() == unmapped_key, "unmapped action kept its stock icon")

# Toggle actions keep a visibly distinct checked (State.On) appearance in light mode
toggle_ok_light = True
for name in ("mActionPan", "mActionToggleEditing", "mActionIdentify", "EnableSnappingAction"):
    ic = mapped_actions[name].icon()
    off_img = ic.pixmap(QSize(24, 24), QIcon.Mode.Normal, QIcon.State.Off).toImage()
    on_img = ic.pixmap(QSize(24, 24), QIcon.Mode.Normal, QIcon.State.On).toImage()
    if _img_bytes(off_img) == _img_bytes(on_img) or not _pixel_matches(on_img, t_light["accent"]):
        toggle_ok_light = False
check(toggle_ok_light, "toggle actions show distinct teal checked (State.On) icon in light mode")

# Live theme switch -> dark (automatic via ThemeManager.on_change)
tm.set_mode("dark")
t_dark = TOKENS["dark"]
all_dark = all(
    act.icon().cacheKey() == icons.icon(mapping[name], t_dark["icon"], t_dark["icon_disabled"], t_dark["accent"]).cacheKey()
    for name, act in mapped_actions.items()
)
check(all_dark, "live theme switch to dark updated all mapped actions automatically")

# Verify dark toggle checked state too
pan_dark_on = mapped_actions["mActionPan"].icon().pixmap(QSize(24, 24), QIcon.Mode.Normal, QIcon.State.On).toImage()
pan_dark_off = mapped_actions["mActionPan"].icon().pixmap(QSize(24, 24), QIcon.Mode.Normal, QIcon.State.Off).toImage()
check(_img_bytes(pan_dark_on) != _img_bytes(pan_dark_off) and _pixel_matches(pan_dark_on, t_dark["accent"]),
      "toggle action shows distinct teal checked (State.On) icon in dark mode")

# Explicit refresh() back to light
tm.set_mode("light")
engine_icons.refresh(plugin)
all_light_again = all(
    act.icon().cacheKey() == icons.icon(mapping[name], t_light["icon"], t_light["icon_disabled"], t_light["accent"]).cacheKey()
    for name, act in mapped_actions.items()
)
check(all_light_again, "live switch back to light + explicit refresh() updated all mapped actions")

# Deleted action resilience
victim_name = "mActionZoomIn"
victim = mapped_actions.pop(victim_name)
sip.delete(victim)
check(sip.isdeleted(victim), "victim QAction deleted via sip.delete")
try:
    engine_icons.refresh(plugin)
    tm.set_mode("dark")
    deleted_refresh_ok = True
except Exception as exc:
    deleted_refresh_ok = False
    print("  refresh error after delete:", exc)
check(deleted_refresh_ok, "refresh() and theme switch do not raise when a mapped action is deleted")

# Undo restores every surviving action's stock cacheKey verbatim
try:
    undo()
    undo_no_raise = True
except Exception as exc:
    undo_no_raise = False
    print("  undo error after delete:", exc)
check(undo_no_raise, "undo() does not raise with a deleted action")

all_restored = all(act.icon().cacheKey() == orig_keys[name] for name, act in mapped_actions.items())
check(all_restored, f"undo() restored stock cacheKey on all {len(mapped_actions)} surviving actions")

# Listener detached: further theme switches do NOT re-apply our icons
tm.set_mode("light")
still_stock = all(act.icon().cacheKey() == orig_keys[name] for name, act in mapped_actions.items())
check(still_stock and not tm._listeners, "undo() detached ThemeManager listener and left stock icons untouched")

# Idempotent second undo()
undo()
check(True, "second undo() is a safe no-op")

# ---- 5. install_theme() offscreen verification ----------------------------------------------------
ss_before = app.styleSheet()
font_before = app.font().toString()
undo_theme = engine_icons.install_theme()
check(getattr(undo_theme, "__closure__", None) is None, "install_theme() undo has no closure")
check(QgsApplication.themeName() == "Biruni", f"install_theme() set themeName='Biruni' (got {QgsApplication.themeName()!r})")
check("Biruni" in QgsApplication.iconPath("mIconPointLayer.svg"),
      f"iconPath('mIconPointLayer.svg') points to Biruni ({QgsApplication.iconPath('mIconPointLayer.svg')})")
check(app.styleSheet() == ss_before and app.font().toString() == font_before,
      "install_theme() left app stylesheet and font unchanged")
pt_img = QgsApplication.getThemeIcon("mIconPointLayer.svg").pixmap(QSize(24, 24)).toImage()
check(_pixel_matches(pt_img, make_engine_theme.BIMODAL["teal"]),
      "getThemeIcon('mIconPointLayer.svg') renders Biruni bimodal teal")
undo_theme()
check(QgsApplication.themeName() != "Biruni",
      f"install_theme() undo restored themeName={QgsApplication.themeName()!r}")

# ---- 6. Real-program integration test via hidden_app.run_biruni (NO window on screen) -------------
REAL_INNER = r'''
import json, os, time, traceback
import qgis.utils
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QSize, Qt, QTimer
from qgis.PyQt.QtGui import QAction, QColor, QIcon
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

res = {}

def has_color(icon, hex_c, tol=36):
    if icon is None or icon.isNull():
        return False
    t = QColor(hex_c)
    img = icon.pixmap(QSize(24, 24)).toImage()
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() >= 140:
                if abs(c.red() - t.red()) <= tol and abs(c.green() - t.green()) <= tol and abs(c.blue() - t.blue()) <= tol:
                    return True
    return False

def work():
    try:
        from biruni import engine_icons, icons
        from biruni.theme import TOKENS

        app = QApplication.instance()
        iface = qgis.utils.iface
        mw = iface.mainWindow()
        plugin = qgis.utils.plugins["biruni"]
        plugin.theme.set_mode("light")

        # Biruni puts both in place at start; take them away to see the stock icons and measure again
        res["at_start"] = QgsApplication.themeName() == "Biruni" and engine_icons.stats(plugin)[0] > 100
        engine_icons._ACTIVE[id(plugin)].undo()
        engine_icons._THEME_HANDLE.undo()

        # Measure real-app install_theme()
        font0 = app.font().toString()
        ss0 = app.styleSheet()
        pal0 = app.palette().window().color().name()
        t_th0 = time.perf_counter()
        undo_theme = engine_icons.install_theme()
        res["theme_ms"] = round((time.perf_counter() - t_th0) * 1000.0, 2)
        res["theme_name"] = QgsApplication.themeName()
        res["theme_no_side_effects"] = (
            app.font().toString() == font0
            and app.styleSheet() == ss0
            and app.palette().window().color().name() == pal0
        )

        # Verify live Layers panel memory indicator + table layer pick up bimodal theme!
        prj = QgsProject.instance()
        pt_lyr = QgsVectorLayer("Point?crs=EPSG:4326", "t_pts", "memory")
        pt_lyr.setCustomProperty("skipMemoryLayersCheck", 1)
        tbl_lyr = QgsVectorLayer("None", "t_tbl", "memory")
        tbl_lyr.setCustomProperty("skipMemoryLayersCheck", 1)
        prj.addMapLayer(pt_lyr)
        prj.addMapLayer(tbl_lyr)
        app.processEvents()

        ltv = iface.layerTreeView()
        node = prj.layerTreeRoot().findLayer(pt_lyr.id())
        inds = ltv.indicators(node)
        res["mem_ind_biruni"] = any(has_color(i.icon(), "#B07E1A") or has_color(i.icon(), "#74808B") for i in inds)
        res["point_theme_biruni"] = has_color(QgsApplication.getThemeIcon("mIconPointLayer.svg"), "#109085")
        res["table_theme_biruni"] = has_color(QgsApplication.getThemeIcon("mIconTableLayer.svg"), "#109085")

        # Snapshot original cacheKeys of all real main-window mapped actions
        mapping = engine_icons.action_icon_map()
        real_acts = {}
        for a in mw.findChildren(QAction):
            on = a.objectName()
            if on in mapping and on not in real_acts:
                real_acts[on] = (a, a.icon().cacheKey())

        # Measure real-app install(plugin)
        t0 = time.perf_counter()
        undo = engine_icons.install(plugin)
        res["install_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        mapped_n, unmapped_n = engine_icons.stats(plugin)
        res["mapped_count"] = mapped_n
        res["unmapped_with_icon_count"] = unmapped_n
        res["real_found"] = len(real_acts)

        t_light = TOKENS["light"]
        swapped_light = sum(
            1 for on, (a, orig_k) in real_acts.items()
            if a.icon().cacheKey() == icons.icon(mapping[on], t_light["icon"], t_light["icon_disabled"], t_light["accent"]).cacheKey()
        )
        res["swapped_light"] = swapped_light

        # Live switch to dark
        plugin.theme.set_mode("dark")
        t_dark = TOKENS["dark"]
        swapped_dark = sum(
            1 for on, (a, _k) in real_acts.items()
            if a.icon().cacheKey() == icons.icon(mapping[on], t_dark["icon"], t_dark["icon_disabled"], t_dark["accent"]).cacheKey()
        )
        res["swapped_dark"] = swapped_dark

        # Undo restores every single action's original cacheKey
        undo()
        restored = sum(1 for on, (a, orig_k) in real_acts.items() if a.icon().cacheKey() == orig_k)
        res["restored"] = restored

        undo_theme()
        res["theme_after_undo"] = QgsApplication.themeName()
        prj.setDirty(False)
    except Exception:
        res["error"] = traceback.format_exc()

    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(res, f, default=str)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    qgis.utils.iface.actionExit().trigger()

qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(2500, work))
'''

real_res, shown = run_biruni(REAL_INNER)
check(not shown, f"real-app run showed zero windows on screen (shown={shown})")
check(real_res.get("at_start"), "the icons are in place when the program starts")
check("error" not in real_res, f"real-app run succeeded without error ({real_res.get('error', '')})")
check(real_res.get("exit_code") == 0, f"real-app exited cleanly (exit_code={real_res.get('exit_code')})")
check(real_res.get("install_ms", 999) < 60.0,
      f"real-app install(plugin) took {real_res.get('install_ms')} ms (< 60 ms)")
check(real_res.get("real_found", 0) >= 120
      and real_res.get("swapped_light") == real_res.get("real_found")
      and real_res.get("swapped_dark") == real_res.get("real_found")
      and real_res.get("restored") == real_res.get("real_found"),
      f"real-app mapped={real_res.get('real_found')} light={real_res.get('swapped_light')} "
      f"dark={real_res.get('swapped_dark')} restored={real_res.get('restored')} "
      f"(unmapped_with_icon={real_res.get('unmapped_with_icon_count')})")
check(real_res.get("theme_name") == "Biruni"
      and real_res.get("theme_no_side_effects") is True
      and real_res.get("point_theme_biruni") is True
      and real_res.get("table_theme_biruni") is True
      and real_res.get("mem_ind_biruni") is True
      and real_res.get("theme_after_undo") == "default",
      f"real-app install_theme() active ({real_res.get('theme_ms')} ms), zero side effects, "
      f"overrides point/table/memory-indicator and restores default")

app.exitQgis()
shutil.rmtree(SETTINGS_DIR, ignore_errors=True)

print(f"\nSUMMARY: {passed} passed, {len(failures)} failed", flush=True)
if failures:
    for f in failures:
        print("  FAILED:", f, flush=True)
else:
    print("ALL PASSED", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
