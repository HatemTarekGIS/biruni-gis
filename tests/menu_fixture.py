"""Offscreen QGIS fixture with an isolated profile and a populated native menu bar."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/plugins"))
profile = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = profile.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import QgsApplication, QgsProject, QgsSettings

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QAction, QKeySequence, QFont
from qgis.PyQt.QtWidgets import QMainWindow, QMenu
from biruni import i18n, theme
from biruni.commands import CATALOG, CommandRunner
from biruni.menus.built import BuiltMenu
from biruni.menus.host import host_for

shots = Path(os.getenv("BIRUNI_MENU_SHOTS", profile.name))
shots.mkdir(exist_ok=True, parents=True)
app.setFont(QFont("Segoe UI", 10))
project = QgsProject.instance()
window = QMainWindow()


class Runner(CommandRunner):
    calls = []

    def execute(self, cmd):
        self.calls.append(cmd.id)

    def available(self, cmd):
        return True


class Switch:
    def enabled(self):
        return True

    def auto_enabled(self):
        return True


class Interface:
    def mainWindow(self):
        return window

    def activeLayer(self):
        return next(iter(project.mapLayers().values()), None)


plugin = SimpleNamespace(iface=Interface(), mw=window, theme=theme.ThemeManager(window), activity=Switch(),
                         shell=None, support=Switch())
plugin.runner = Runner(plugin)
for key in ("mProjectFromTemplateMenu", "mRecentProjectsMenu", "menuImport_Export", "mLayoutsMenu"):
    sub = window.menuBar().addMenu("Original " + key)
    sub.setObjectName(key)
    sub.addAction("Example")
shortcuts = {"BiruniNew": "Ctrl+N", "BiruniSave": "Ctrl+S", "mActionOpenProject": "Ctrl+O",
             "mActionExit": "Ctrl+Q", "mActionMeasure": "Ctrl+M", "mActionSelectFeatures": "Ctrl+R"}
for key in set(shortcuts) | {"mActionHelpContents", "mActionConfigureShortcuts"} | {c.action for c in CATALOG.values() if c.action}:
    action = QAction(key, window)
    action.setObjectName(key)
    if key in shortcuts:
        action.setShortcut(QKeySequence(shortcuts[key]))
    if key.startswith(("mActionMeasure", "mActionSelect")):
        action.setCheckable(True)
        action.setChecked(key in ("mActionSelectFeatures", "mActionMeasureArea"))
    if key == "mActionSelectRadius":
        action.setEnabled(False)
    window.addAction(action)
host = host_for(plugin)


def appearance(lang="en", mode="light"):
    i18n.init(lang)
    QgsSettings().setValue(theme.SETTING, mode)
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if i18n.is_rtl() else Qt.LayoutDirection.LeftToRight)
    t = plugin.theme.tokens()
    app.setPalette(theme.build_palette(t))
    app.setStyleSheet(theme.app_qss(t))
    host.invalidate()


def capture(menu, name):
    menu.prepare()
    assert not menu.failures, name
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    assert menu.grab().save(str(shots / (name + ".png")))
    print(name, menu.width(), menu.height(), flush=True)
    assert menu.height() <= 768


appearance()
