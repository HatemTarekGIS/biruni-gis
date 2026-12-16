"""Product identity: window title, application/taskbar icon and the About dialog."""
import ctypes
import os
import sys

from qgis.core import Qgis, QgsMessageLog
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from . import icons
from .i18n import tr
from .version import APP_NAME, HOMEPAGE, VERSION


def taskbar_identity(hwnd):
    """Windows shows a window's taskbar button with the icon of the *process* (qgis-bin.exe). Give the window Biruni's
    own identity, icon and start command: the button shows Biruni GIS, is grouped with the main window's, and pinning it
    pins the Biruni launcher."""
    launcher = os.environ.get("BIRUNI_LAUNCHER", "")
    ico = os.path.join(icons.BRANDING_DIR, "biruni.ico")
    from win32com.propsys import propsys, pscon

    store = propsys.SHGetPropertyStoreForWindow(int(hwnd), propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_NAME))
    store.SetValue(pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, propsys.PROPVARIANTType(APP_NAME))
    store.SetValue(pscon.PKEY_AppUserModel_RelaunchIconResource, propsys.PROPVARIANTType(ico + ",0"))
    if launcher:
        store.SetValue(pscon.PKEY_AppUserModel_RelaunchCommand, propsys.PROPVARIANTType(f'"{launcher}"'))
    store.Commit()


def mark_window(win):
    """Every other window that can have its own taskbar button (a floating attribute table, the layout designer, a
    tool's dialog) gets the same identity when it is first opened. Called with the QWindow that got the focus, which
    happens once per opened window - a filter over all events would make the whole program slower."""
    if win is None or win.type() not in (Qt.WindowType.Window, Qt.WindowType.Dialog):
        return
    try:
        hwnd = int(win.winId())
        if win.property("biruniTaskbar") != hwnd:   # a window docked and floated again has another handle
            # the engine names the process "QGIS" for Windows after the plugins are loaded: put our name back
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
            win.setProperty("biruniTaskbar", hwnd)
            taskbar_identity(hwnd)
    except Exception as e:  # cosmetic only - never stop a window from opening
        QgsMessageLog.logMessage(f"taskbar identity not set: {e}", APP_NAME, Qgis.MessageLevel.Info)


class Branding:
    def __init__(self, plugin):
        self.plugin = plugin
        self.mw = plugin.iface.mainWindow()
        self._busy = False

    def install(self):
        ic = icons.app_icon()
        QApplication.setWindowIcon(ic)
        self.mw.setWindowIcon(ic)
        self.mw.windowTitleChanged.connect(self._retitle)
        self._retitle(self.mw.windowTitle())
        self._taskbar_identity()

    def _taskbar_identity(self):
        if sys.platform != "win32":
            return
        try:
            # windows without an identity of their own take the process's: the same one, so they join one button
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
            taskbar_identity(self.mw.winId())
            QApplication.instance().focusWindowChanged.connect(mark_window)
        except Exception as e:  # cosmetic only - never block startup
            QgsMessageLog.logMessage(f"taskbar identity not set: {e}", APP_NAME, Qgis.MessageLevel.Info)

    def unload(self):
        try:
            QApplication.instance().focusWindowChanged.disconnect(mark_window)
        except TypeError:
            pass
        try:
            self.mw.windowTitleChanged.disconnect(self._retitle)
        except TypeError:
            pass

    def _retitle(self, title):
        # QGIS titles look like "Project — QGIS"; keep the project part.
        if self._busy or not title.rstrip().endswith("QGIS"):
            return
        self._busy = True
        try:
            self.mw.setWindowTitle(title.rstrip()[:-4] + APP_NAME)
        finally:
            self._busy = False

    def show_about(self):
        AboutDialog(self.plugin, self.mw).exec()


class AboutDialog(QDialog):
    def __init__(self, plugin, parent):
        super().__init__(parent)
        self.plugin = plugin
        self.setWindowTitle(tr("About {app}").format(app=APP_NAME))
        self.setMinimumWidth(460)
        t = plugin.theme.tokens()
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 20)
        v.setSpacing(10)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(72))
        head.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        tv = QVBoxLayout()
        name = QLabel(APP_NAME)
        f = name.font()
        f.setPointSizeF(f.pointSizeF() + 8)
        f.setBold(True)
        name.setFont(f)
        tv.addWidget(name)
        tv.addWidget(QLabel(tr("Version {v}").format(v=VERSION)))
        head.addSpacing(10)
        head.addLayout(tv, 1)
        v.addLayout(head)
        sight = QFrame()
        sight.setFixedHeight(1)
        sight.setStyleSheet(f"background: {t['brass']}; border: none;")
        v.addWidget(sight)

        engine = Qgis.version()
        body = QLabel(
            "<p>" + tr("Biruni GIS is a free and open-source desktop GIS for surveyors, engineers and everyone "
                       "who works with maps.") + "</p>"
            "<p>" + tr("Built on the QGIS engine {q}. QGIS is a project of QGIS.org; Biruni GIS is an independent "
                       "derivative and is not endorsed by the QGIS project.").format(q=engine) + "</p>"
            "<p>" + tr("Licence: GNU General Public License v2 or later.") + "<br>"
            + tr("Icons: Tabler Icons (MIT). Map data © OpenStreetMap contributors.") + "</p>"
        )
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setStyleSheet(f"color: {t['text_dim']};")
        v.addWidget(body)

        row = QHBoxLayout()
        if HOMEPAGE:
            web = QPushButton(tr("Website"))
            web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(HOMEPAGE)))
            row.addWidget(web)
        qgis_about = QPushButton(tr("About QGIS"))
        qgis_about.clicked.connect(self._qgis_about)
        row.addWidget(qgis_about)
        row.addStretch(1)
        ok = QPushButton(tr("Close"))
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        v.addLayout(row)

    def _qgis_about(self):
        a = self.plugin.runner.qaction("mActionAbout")
        if a is not None:
            a.trigger()
