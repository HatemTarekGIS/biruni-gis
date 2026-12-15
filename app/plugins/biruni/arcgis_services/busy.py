"""Run a slow network call off the window thread, with a progress box the user can cancel.

``run_in_thread(parent, text, fn)`` starts ``fn(ctl)`` in a thread and keeps the window alive meanwhile (the event
loop runs). A progress box with a Cancel button appears when the call takes longer than a moment. ``ctl.check()``
raises Cancelled once the user cancelled (call it between steps, e.g. in a progress callback); ``ctl.cancelled()``
answers True/False; ``ctl.say(text)`` changes the line shown in the box. A call that cannot be stopped half way
(sending edits to a server) is run with ``cancellable=False``: the box then has no Cancel button.

The result of ``fn`` is returned; an exception of ``fn`` is raised again in the caller. If the user cancels, Cancelled
is raised at once; a request already on its way finishes in the background and its answer is dropped. ``fn`` must not
touch widgets, layers or the project.
"""
import threading
import time

from qgis.PyQt.QtCore import QEventLoop, Qt, QTimer
from qgis.PyQt.QtWidgets import QProgressDialog

from ..i18n import tr


class Cancelled(Exception):
    """The user pressed Cancel."""


class Control:
    def __init__(self):
        self._cancel = threading.Event()
        self.text = ""

    def cancelled(self):
        return self._cancel.is_set()

    def check(self):
        if self._cancel.is_set():
            raise Cancelled()

    def say(self, text):
        self.text = text


def run_in_thread(parent, text, fn, cancellable=True, delay_ms=400, title=None):
    ctl = Control()
    ctl.text = text
    box = {"done": False}

    def work():
        try:
            box["result"] = fn(ctl)
        except BaseException as e:  # noqa: BLE001 - handed to the caller
            box["error"] = e
        finally:
            box["done"] = True

    threading.Thread(target=work, daemon=True).start()
    loop = QEventLoop()
    state = {"dlg": None, "started": time.monotonic(), "shown": ""}

    def cancel():
        ctl._cancel.set()
        loop.quit()

    def tick():
        if box["done"]:
            loop.quit()
            return
        dlg = state["dlg"]
        if dlg is None and (time.monotonic() - state["started"]) * 1000 >= delay_ms:
            dlg = QProgressDialog(ctl.text, tr("Cancel") if cancellable else None, 0, 0, parent)
            dlg.setWindowTitle(title or tr("Please wait"))
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
            if cancellable:
                dlg.canceled.connect(cancel)
            dlg.show()
            state["dlg"] = dlg
        if dlg is not None and ctl.text != state["shown"]:
            dlg.setLabelText(ctl.text)
            state["shown"] = ctl.text

    timer = QTimer()
    timer.setInterval(40)
    timer.timeout.connect(tick)
    timer.start()
    try:
        if not box["done"]:
            loop.exec()
    finally:
        timer.stop()
        dlg = state["dlg"]
        if dlg is not None:
            if cancellable:
                dlg.canceled.disconnect()   # closing the box would otherwise count as a second cancel
            dlg.close()
            dlg.deleteLater()
    if ctl.cancelled() and not box["done"]:
        raise Cancelled()
    if "error" in box:
        raise box["error"]
    return box.get("result")
