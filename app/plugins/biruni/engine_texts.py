"""The engine's own windows in good Arabic: single texts that the engine leaves in English or translates badly
(resources/engine_texts/<lang>.json, compiled by scripts/make_engine_texts.py) come before the engine's catalogue."""
import json
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QCoreApplication, QTranslator
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QAbstractButton, QDockWidget, QGroupBox, QLabel, QMenu, QTabBar, QWidget

FOLDER = os.path.join(os.path.dirname(__file__), "resources", "engine_texts")


def _replacements(lang):
    """{what the engine shows now: what it should show} for what was built before the plugin was loaded."""
    with open(os.path.join(FOLDER, lang + ".json"), encoding="utf-8") as f:
        texts = json.load(f)
    out = {}
    for ctx, rows in texts.items():
        if ctx:
            for src, text in rows.items():
                old = QCoreApplication.translate(ctx, src)
                if old and old != text:
                    out.setdefault(old, text)
    return out


def _rewrite(root, new):
    """Put the new texts on the widgets that exist already (the main window, its menus and panels)."""
    for a in root.findChildren(QAction):
        if a.text() in new:
            tip = a.toolTip()
            a.setText(new[a.text()])
            if tip in new:
                a.setToolTip(new[tip])
        elif a.toolTip() in new:
            a.setToolTip(new[a.toolTip()])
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
        if w.toolTip() in new:
            w.setToolTip(new[w.toolTip()])


def install(plugin):
    """-> undo. The texts of the running language; nothing when there is no file for it."""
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
