"""ui_kit.dialogs.run_dialog: the caller can read a dialog's values after any later event loop, and the dialog is
deleted once the caller lets go of it.

The 0.5.6 fault: Home > New project asked "save the current project?" (its own event loop) after run_dialog had
called deleteLater(), so the dialog was gone when its location was read ("wrapped C/C++ object of type QLineEdit has
been deleted")."""
import gc
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QEvent, QEventLoop, QTimer  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QDialog, QLineEdit, QMainWindow, QVBoxLayout  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)

from biruni.ui_kit.dialogs import run_dialog  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


class Dlg(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.edit = QLineEdit("D:/Projects", self)
        QVBoxLayout(self).addWidget(self.edit)

    def exec(self):          # no window: accepted at once
        return QDialog.DialogCode.Accepted

    def location(self):
        return self.edit.text()


def other_event_loop():
    """What the "save the current project?" question does: an event loop of its own, with posted deletes flushed."""
    loop = QEventLoop()
    QTimer.singleShot(50, loop.quit)
    loop.exec()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    QApplication.processEvents()


win = QMainWindow()
dlg = Dlg(win)
check(run_dialog(dlg) == QDialog.DialogCode.Accepted, "run_dialog returns what exec() returned")
other_event_loop()
alive = not sip.isdeleted(dlg) and not sip.isdeleted(dlg.edit)
check(alive and dlg.location() == "D:/Projects", "after another event loop the caller still reads the dialog's values")
check(dlg.parent() is None and dlg not in win.findChildren(QDialog), "the main window no longer holds the dialog")

edit = dlg.edit
del dlg
gc.collect()
QApplication.processEvents()
check(sip.isdeleted(edit), "the dialog and its children are deleted once the caller lets go of it")

class Gone(Dlg):
    def exec(self):
        r = QDialog.DialogCode.Rejected
        sip.delete(self)            # something deleted the dialog while it was open
        return r


try:
    res = run_dialog(Gone(win))
    ok = res == QDialog.DialogCode.Rejected
except Exception as e:   # noqa: BLE001
    ok = False
    print("  raised", e)
check(ok, "a dialog deleted while it was open does not make run_dialog raise")

# many dialogs made and let go of: the main window keeps none of them
for _ in range(50):
    run_dialog(Dlg(win))
gc.collect()
QApplication.processEvents()
check(len([d for d in win.findChildren(QDialog) if not sip.isdeleted(d)]) == 0, "fifty dialogs later the main window holds none of them")

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED", flush=True)
sys.exit(1 if FAILS else 0)
