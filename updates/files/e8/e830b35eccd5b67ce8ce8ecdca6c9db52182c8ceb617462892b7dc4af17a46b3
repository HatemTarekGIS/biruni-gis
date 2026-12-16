"""The engine's own windows in good Arabic: single texts that the engine leaves in English or translates badly
(resources/engine_texts/<lang>.json, compiled by scripts/make_engine_texts.py) come before the engine's catalogue."""
import json
import os
import re

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QCoreApplication, QTranslator
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QAbstractButton, QComboBox, QDockWidget, QGroupBox, QLabel, QLineEdit, QMenu, QTabBar, QWidget

FOLDER = os.path.join(os.path.dirname(__file__), "resources", "engine_texts")
# The parts of the engine that stand before the plugin is loaded: only their old words are looked for on the widgets. A word
# of any other window would also match elsewhere (the Arabic of its "Display" is the word for View).
EARLY = ("MainWindow", "QgisApp", "QDockWidget", "QgsAppLayerTreeViewMenuProvider", "QgsBrowserWidget", "QgsBrowserWidgetBase",
         "QgsLayerStylingWidget", "QgsLayerTreeViewDefaultActions", "QgsMessageBar", "QgsMessageLogViewer", "QgsSnappingWidget",
         "QgsStatisticalSummaryWidgetBase", "QgsStatusBarCoordinatesWidget")


def _replacements(lang):
    """{what the engine shows now: what it should show} for what was built before the plugin was loaded."""
    with open(os.path.join(FOLDER, lang + ".json"), encoding="utf-8") as f:
        texts = json.load(f)
    out = {}
    for src, text in texts.get("", {}).items():      # left in English by the engine's own catalogue
        out[src] = text
        if src.count("\n") == text.count("\n") > 0:    # a tip is shown in paragraphs: each line on its own
            out.update(zip(src.split("\n"), text.split("\n")))
    out.pop("", None)
    for src in [s for s in out if s.endswith("(s)")]:     # the engine takes the (s) for a shortcut and drops it
        out.setdefault(src[:-3], out[src])
    was = {}
    for ctx in EARLY:
        for src, text in texts.get(ctx, {}).items():
            was.setdefault(QCoreApplication.translate(ctx, src), set()).add(text)
    for old, found in was.items():
        if old and len(found) == 1 and old not in found:      # one old word for two things: left as it is
            out.setdefault(old, found.pop())
    return out


def _tip(tip, new):
    """The tip in the new texts; the engine writes it as <b>name</b> (shortcut)<p>line</p><p>line</p>."""
    if tip in new or "<" not in tip:
        return new.get(tip, tip)
    return re.sub(r"(<b>|<p>)([^<]+)(?=</b>|</p>)", lambda m: m[1] + new.get(m[2], m[2]), tip)


def _rewrite(root, new):
    """Put the new texts on the engine's widgets that exist already (the main window, its menus and panels)."""
    for a in root.findChildren(QAction):
        if a.text() in new:
            tip = a.toolTip()          # before the text: an action without a tip of its own shows its text
            a.setText(new[a.text()])
        else:
            tip = a.toolTip()
        if tip and _tip(tip, new) != tip:
            a.setToolTip(_tip(tip, new))
    for w in root.findChildren(QWidget):
        if isinstance(w, (QAbstractButton, QLabel)):
            if w.text() in new:
                w.setText(new[w.text()])
        elif isinstance(w, (QGroupBox, QMenu)):
            if w.title() in new:
                w.setTitle(new[w.title()])
        elif isinstance(w, QTabBar):
            for i in range(w.count()):
                if w.tabText(i) in new:
                    w.setTabText(i, new[w.tabText(i)])
        elif isinstance(w, QDockWidget) and w.windowTitle() in new:
            w.setWindowTitle(new[w.windowTitle()])
        elif isinstance(w, QLineEdit):
            if not w.isEnabled() and w.text() in new:      # the status bar's message
                w.setText(new[w.text()])
        elif isinstance(w, QComboBox):
            for i in range(w.count()):
                if w.itemText(i) in new:
                    w.setItemText(i, new[w.itemText(i)])
        tip = w.toolTip()
        if tip and _tip(tip, new) != tip:
            w.setToolTip(_tip(tip, new))


def install(plugin):
    """-> undo. The texts of the running language; nothing when there is no file for it. Called before Biruni builds any
    widget of its own: the words are looked for on every widget of the main window."""
    lang = QgsApplication.locale().split("_")[0]
    qm = os.path.join(FOLDER, lang + ".qm")
    if not os.path.exists(qm):
        return None
    new = _replacements(lang)
    app = QCoreApplication.instance()
    translator = QTranslator(app)
    if not translator.load(qm):
        raise OSError(qm)
    app.installTranslator(translator)
    _rewrite(plugin.iface.mainWindow(), new)

    def undo():
        app.removeTranslator(translator)
        translator.deleteLater()

    return undo
