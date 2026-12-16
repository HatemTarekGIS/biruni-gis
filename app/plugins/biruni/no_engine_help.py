"""No "Help" button of the engine anywhere: it opened a page of the QGIS project that says there is no help.

Windows are looked at when they are first opened (they get the focus), as branding.mark_window does: a filter over all
events would make the whole program slower. An address that still asks for the engine's pages is dropped."""
import os
import re

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QCoreApplication, QObject, QUrl, pyqtSlot
from qgis.PyQt.QtGui import QDesktopServices, QKeySequence
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QDialogButtonBox, QDockWidget, QWidget

NAME = re.compile(r"(^|_)(m?help(button|btn)?|btn_?help|pb_?help)$", re.I)
WORDS = {"help", "مساعدة", "المساعدة"}


def _word(text):
    return re.sub(r"[&….]", "", text or "").strip().lower()


def is_help(button):
    box = button.parent()
    if isinstance(box, QDialogButtonBox) and (box.buttonRole(button) == QDialogButtonBox.ButtonRole.HelpRole
                                              or box.standardButton(button) == QDialogButtonBox.StandardButton.Help):
        return True
    return bool(NAME.search(button.objectName() or "")) or _word(button.text()) in WORDS


def sweep(root):
    """Hides the Help buttons of one window or panel -> how many."""
    n = 0
    for b in root.findChildren(QAbstractButton):
        if not type(b).__module__.startswith("biruni") and is_help(b):
            b.hide()
            b.setEnabled(False)
            b.setShortcut(QKeySequence())
            n += 1
    return n


class HelpGuard(QObject):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.main = main_window
        self.docs = os.path.normcase(os.path.normpath(os.path.join(QgsApplication.pkgDataPath(), "doc")))
        self._words()
        for dock in main_window.findChildren(QDockWidget):
            if not type(dock).__module__.startswith("biruni"):
                sweep(dock)
        QApplication.instance().focusWindowChanged.connect(self.on_window)
        for scheme in ("http", "https", "file"):
            QDesktopServices.setUrlHandler(scheme, self, "open_url")

    @staticmethod
    def _words():
        for ctx in ("QDialogButtonBox", "QPlatformTheme", "QObject"):
            WORDS.add(_word(QCoreApplication.translate(ctx, "Help")))

    def on_window(self, win):
        """`win`: the QWindow that got the focus, once per window."""
        if win is None or win.property("biruniNoHelp"):
            return
        win.setProperty("biruniNoHelp", True)
        w = QWidget.find(int(win.winId()))
        if w is not None and w is not self.main and not type(w).__module__.startswith("biruni"):
            sweep(w)

    def is_engine_page(self, url):
        if url.isLocalFile():
            p = os.path.normcase(os.path.normpath(url.toLocalFile()))
            return p.startswith(self.docs + os.sep)
        host = url.host().lower()
        return host == "qgis.org" or host.endswith(".qgis.org")

    @pyqtSlot(QUrl)
    def open_url(self, url):
        if self.is_engine_page(url):
            return
        scheme = url.scheme()
        QDesktopServices.unsetUrlHandler(scheme)     # so that Qt opens it the normal way
        try:
            QDesktopServices.openUrl(url)
        finally:
            QDesktopServices.setUrlHandler(scheme, self, "open_url")

    def remove(self):
        for scheme in ("http", "https", "file"):
            QDesktopServices.unsetUrlHandler(scheme)
        QApplication.instance().focusWindowChanged.disconnect(self.on_window)
        self.deleteLater()


def install(plugin):
    return HelpGuard(plugin.iface.mainWindow()).remove
