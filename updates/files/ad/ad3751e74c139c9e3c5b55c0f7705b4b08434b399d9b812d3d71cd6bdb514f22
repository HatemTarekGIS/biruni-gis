"""A window that can have its own taskbar button gets Biruni's identity. The work is branding.mark_window's."""
import sys

from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import QWidget


def native():
    """True on the Windows platform plugin: only there is a window id a real window handle."""
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


def give_identity(window):
    """Window icon plus the taskbar identity (name, icon, start command) for a QWidget or QWindow, as the main
    window has it. Cosmetic: a failure is logged by branding and never raised."""
    if window is None:
        return
    from .. import branding, icons

    if isinstance(window, QWidget):
        if not window.isWindow():     # a child widget must not get a native handle of its own
            return
        window.setWindowIcon(icons.app_icon())
        if not native():
            return
        window.winId()    # makes the native window the taskbar button belongs to
        handle = window.windowHandle()
    elif native():
        handle = window
    else:
        return
    branding.mark_window(handle)
