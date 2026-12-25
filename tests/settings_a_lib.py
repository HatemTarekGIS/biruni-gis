"""Runs a piece of test code inside the whole application on a hidden desktop, for lane A of the Settings window.
Not a test. The engine is the one the test itself runs on; every run has its own profile and folders."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/dev"))
from hidden_app import HiddenApp, on_screen  # noqa: E402

# the frame of the inner code: the plugin, the Settings window installed as the integrator will, results as JSON.
HEAD = r"""
import json, os, traceback
import qgis.utils
from qgis.PyQt.QtCore import Qt, QTimer, QEvent
from qgis.PyQt.QtGui import QAction, QKeySequence
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDialog, QMenu, QToolBar, QWidget
from qgis.core import Qgis, QgsProject, QgsSettings

R = {}
extra = os.environ.get("BIRUNI_EXTRA_STRINGS", "")


def mark(*what):
    "Progress, so that a run that hangs says where."
    with open(os.environ["BG_OUT"] + ".log", "a", encoding="utf-8") as f:
        f.write(" ".join(str(x) for x in what) + "\n")
        if R:
            f.write("    so far: " + json.dumps(R, default=str)[-1500:] + "\n")


def while_modal(open_it, inspect=None, delay=1200, wanted=None):
    # ``open_it`` may block in a modal window; ``inspect(window)`` runs inside it, then every modal window it made
    # is closed. -> what inspect gave, or [class, name, title] of the window that opened
    seen = {"tries": 0}
    mark("modal", wanted)
    before = [w for w in QApplication.topLevelWidgets() if w.isVisible()]

    def look():
        if seen.get("over"):                       # a chain left behind would close the next window of the test
            return
        w = QApplication.activeModalWidget()
        if w is None or (wanted and wanted not in (w.metaObject().className(), w.objectName())) or w in before:
            seen["tries"] += 1
            if seen["tries"] < 25:
                QTimer.singleShot(200, look)
            return
        try:
            seen["got"] = inspect(w) if inspect else [w.metaObject().className(), w.objectName(), w.windowTitle()]
        except Exception:
            seen["got"] = {"error": traceback.format_exc()}
        for _ in range(4):
            m = QApplication.activeModalWidget()
            if m is not None and m not in before:
                m.reject()

    QTimer.singleShot(delay, look)
    open_it()
    QTest.qWait(150)
    seen["over"] = True
    return seen.get("got")


def add_strings():
    "Lane strings that the integrator has not merged yet."
    from biruni import i18n
    from biruni.settings_ui import model
    ar = i18n.load_strings("ar") if i18n.lang() != "ar" else dict(i18n._strings)
    for path in filter(None, extra.split(";")):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        i18n._strings.update(data.get(i18n.current_code()) or data.get(i18n.lang()) or {})
        ar.update(data.get("ar") or {})
    model._cache["ar"] = ar


def check():
    try:
        add_strings()
        p = qgis.utils.plugins["biruni"]
        iface, mw = p.iface, p.iface.mainWindow()
        import biruni.settings_ui as settings_ui
        from biruni.settings_ui import registry
        registry.reload()
        undo = settings_ui.install(p)
        body(p, iface, mw, settings_ui, registry)
        undo()
    except Exception:
        R["error"] = traceback.format_exc()
    with open(os.environ["BG_OUT"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(R, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    QgsProject.instance().clear()
    QgsProject.instance().setDirty(False)
    QApplication.instance().quit()


def ready():
    QTimer.singleShot(3500, check)
"""
TAIL = "\n\nqgis.utils.iface.initializationCompleted.connect(ready)\n"


def extra_strings():
    """The strings files of the lanes, when they are given or lie beside the worktree."""
    given = os.environ.get("BIRUNI_EXTRA_STRINGS")
    if given:
        return given
    base = ROOT.parents[1] / "r3"
    found = [base / lane / "strings.json" for lane in ("0", "B", "C", "A")]
    return ";".join(str(p) for p in found if p.exists())


def run_app(body, lang="en", theme="light", env=None, timeout=240, ini_extra=""):
    """``body``: Python text that defines ``body(p, iface, mw, settings_ui, registry)`` and fills R. -> R"""
    eng = os.environ.get("OSGEO4W_ROOT") or str(ROOT / "engine")
    tmp = tempfile.mkdtemp(prefix="biruni_a_hidden_")
    code, out, shown = os.path.join(tmp, "inner.py"), os.path.join(tmp, "out.json"), []
    try:
        with open(code, "w", encoding="utf-8") as f:
            f.write(HEAD + body + TAIL)
        e = {k: v for k, v in os.environ.items() if k not in ("BIRUNI_LAUNCHER", "QT_QPA_PLATFORM")}
        for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "QGIS_CUSTOM_CONFIG_PATH"):
            e[name] = os.path.join(tmp, name.lower())
            os.makedirs(e[name])
        # the profile of the run, with its language and theme chosen before the start
        ini = os.path.join(e["QGIS_CUSTOM_CONFIG_PATH"], "profiles", "default", "QGIS")
        os.makedirs(ini)
        with open(os.path.join(ini, "QGIS4.ini"), "w", encoding="utf-8") as f:
            f.write(f"[biruni]\ntheme={theme}\n\n[locale]\nuserLocale={lang}\noverrideFlag=true\n" + ini_extra)
        bins = [os.path.join(eng, *p) for p in (("apps", "qgis", "bin"), ("apps", "qt6", "bin"), ("apps", "Python312"),
                                                ("bin",))]
        e.update(OSGEO4W_ROOT=eng, QGIS_PREFIX_PATH=eng.replace("\\", "/") + "/apps/qgis",
                 PYTHONHOME=os.path.join(eng, "apps", "Python312"),
                 PYTHONPATH=os.path.join(eng, "apps", "qgis", "python"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                 BIRUNI_NO_LIVE="1", BIRUNI_NO_UPDATES="1", BIRUNI_NO_SPLASH="1",
                 QGIS_PLUGINPATH=str(ROOT / "app" / "plugins"), BIRUNI_HOME=str(ROOT / "app"), BIRUNI_ROOT=str(ROOT),
                 BIRUNI_EXTRA_STRINGS=extra_strings(), BG_OUT=out, BG_CODE=code,
                 PROJ_LIB=os.path.join(eng, "share", "proj"),
                 QT_PLUGIN_PATH=os.path.join(eng, "apps", "qgis", "qtplugins") + ";"
                 + os.path.join(eng, "apps", "qt6", "plugins"),
                 PATH=";".join(bins + [r"C:\Windows\System32", r"C:\Windows"]))
        e.update(env or {})
        cmd = [os.path.join(eng, "bin", "qgis-bin.exe"), "--profiles-path", e["QGIS_CUSTOM_CONFIG_PATH"],
               "--globalsettingsfile", str(ROOT / "app" / "config" / "qgis_global_settings.ini"), "--nologo",
               "--noversioncheck", "--code", code]
        with HiddenApp(cmd, env=e) as app:
            end = time.time() + timeout
            while time.time() < end and app.poll() is None and not os.path.exists(out):
                shown += on_screen(app.pid)
                time.sleep(0.2)
            if os.path.exists(out):
                app.wait(20)
            result = {"error": f"no result (windows {app.windows()})"}
            if os.path.exists(out):
                with open(out, encoding="utf-8") as f:
                    result = json.load(f)
            result["exit_code"] = app.poll()
            if result.get("error") and os.path.exists(out + ".log"):
                with open(out + ".log", encoding="utf-8") as f:
                    result["progress"] = f.read()[-5000:]
        assert not shown, f"windows reached the screen: {shown}"
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
