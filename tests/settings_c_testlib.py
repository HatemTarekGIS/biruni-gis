"""Fixtures of lane C's settings tests: an empty profile, a plugin with what the rows ask of it, Processing loaded."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("BIRUNI_NO_LIVE", "1")
os.environ.setdefault("BIRUNI_NO_UPDATES", "1")

from qgis.core import QgsApplication, QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, QSettings  # noqa: E402

_app = None
calls = []       # what the fake plugin was asked to do


def boot(base=None, lang="en", processing=True):
    """One QgsApplication on the profile under ``base``. -> base"""
    global _app
    base = base or tempfile.mkdtemp(prefix="settings_c_")
    os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(base, "profile")
    _app = QgsApplication([], True)
    QCoreApplication.setApplicationName("biruni_settings_c")     # one settings file for every process of a test
    _app.initQgis()
    from qgis.PyQt.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "offscreen":
        raise RuntimeError("offscreen only")
    from biruni import i18n

    i18n.init(lang)
    if processing:
        sys.path.append(os.path.join(os.environ["QGIS_PREFIX_PATH"], "python", "plugins"))
        from processing.core.Processing import Processing

        Processing.initialize()
    return base


class _Support:
    def set_auto(self, on):
        calls.append(("set_auto", on))
        QgsSettings().setValue("biruni/check-updates", bool(on))


def plugin(mode="light"):
    """The kit's fake plugin as ``qgis.utils.plugins["biruni"]``."""
    import qgis.utils
    from biruni.ui_kit import testing

    class Plugin(testing.FakePlugin):
        support = _Support()

        def change_language(self, code):
            from biruni import i18n

            calls.append(("language", code))
            i18n.set_language(code)

        def choose_workbench(self, name):
            from biruni import workbench

            calls.append(("workbench", name))
            workbench.set_current(name)

    p = Plugin(mode)
    qgis.utils.plugins["biruni"] = p
    qgis.utils.iface = p.iface
    return p


def profile():
    """Every key of the profile's own file, with its value."""
    QgsSettings().sync()
    q = QSettings(QgsSettings().fileName(), QSettings.Format.IniFormat)
    return {k: repr(q.value(k)) for k in q.allKeys()}


def child(script, *args):
    """The same test file as a new process (a fresh read of the profile). -> exit code"""
    env = dict(os.environ)
    return subprocess.run([sys.executable if os.path.basename(sys.executable).lower().startswith("python")
                           else "python3", script, *args], env=env).returncode


def other_value(row):
    """A legal value of the row that differs from the one in force, or None."""
    from qgis.PyQt.QtGui import QFontDatabase
    from biruni.settings_ui import model, store

    now = row.store.read().value
    if row.kind == model.BOOL:
        return not now
    if row.kind in (model.INT, model.FLOAT):
        step = 7 if row.kind == model.INT else 7.5
        return now + step if row.high is None or now + step <= row.high else now - step
    if row.kind == model.CHOICE:
        return next((v for v, _label in row.choice_list() if not store.same(v, now)), None)
    pick = {model.TEXT: ("Office Alpha", "Office Beta"), model.CRS: ("EPSG:32636", "EPSG:22992"),
            model.CRS_LIST: (["EPSG:22992", "EPSG:32636"], ["EPSG:4326"]),
            model.SCALES: (["1:500", "1:2500"], ["1:1000"]), model.COLOUR: ("#102030", "#405060"),
            model.FONT: tuple(f for f in ("Arial", "Tahoma", "Verdana") if f in QFontDatabase.families())}[row.kind]
    return next((v for v in pick if v != now), None)


def checker():
    from biruni.ui_kit import testing

    return testing.checker()
