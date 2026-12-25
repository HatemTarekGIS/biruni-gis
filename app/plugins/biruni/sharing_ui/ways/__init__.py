"""The runners of the doors (lane C): ways/<door>.py has WAYS and run(plugin, parent, plan, who="") -> Outcome.

A runner opens or presses what Biruni already has, and says only what it saw happen: ``ok`` when the old function
finished its work (a file written, a code on the screen, a room open). This module holds what the three share."""
import contextlib
import logging
import os

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEventLoop, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ...i18n import tr
from .. import failed as doors_failed
from .. import note, registry, run_command
from ..model import Outcome
from . import failures

_log = logging.getLogger("biruni.sharing")


# ---- outcomes -------------------------------------------------------------------------------------------------------
def done(way, widget=None, message="", ledger_id=""):
    return Outcome(True, way, message=message, ledger_id=ledger_id, widget=widget)


def no(way, reason, widget=None):
    return Outcome(False, way, message=failures.sentence(reason), reason=reason, widget=widget)


def open_old(plugin, way_id):
    """The old panel of a way whose run raised. Not for a command that acts at once (packaging)."""
    cid = registry.way(way_id).old_cid
    if cid == "package":
        return
    from ...commands import CATALOG

    cmd = CATALOG[cid]
    if cmd.dock:                       # running the command again would hide a panel that is showing
        dock = plugin.runner.dock(cmd.dock)
        if dock is not None:
            dock.show()
            dock.raise_()
    else:
        run_command(plugin, cid)


def run_way(table, plugin, parent, plan, who):
    """``table[plan.way](plugin, parent, plan, who)``; a blocked plan runs nothing, an error opens the old panel."""
    if plan.blocked:
        return no(plan.way, plan.blocked)
    try:
        return table[plan.way](plugin, parent, plan, who)
    except Exception:  # noqa: BLE001 - the user is never left without the tool
        doors_failed(f"the way {plan.way}")
        try:
            open_old(plugin, plan.way)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the old panel of %s did not open either", plan.way)
        return no(plan.way, "error")


def confirm(parent, text):
    """A yes/no question before a step that changes a code people hold. The default is No."""
    box = QMessageBox(QMessageBox.Icon.Question, tr("Share"), "", parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    try:
        return box.exec() == QMessageBox.StandardButton.Yes
    finally:
        box.setParent(None)


def window(plugin, parent):
    return parent if parent is not None else plugin.iface.mainWindow()


# ---- what the old tools say -------------------------------------------------------------------------------------------
@contextlib.contextmanager
def heard(plugin):
    """The "share" lines the old dialogs write to the activity log while inside: [(action, target, details)]. They write
    one only after the file was made or the upload finished. Heard also when recording is switched off."""
    got = []
    act = getattr(plugin, "activity", None)
    if act is None:
        yield got
        return
    had = act.__dict__.get("log")
    real = act.log

    def spy(category, action, target="", target_id="", count=1, details=""):
        if category == "share":
            got.append((action, str(target or ""), str(details or "")))
        return real(category, action, target, target_id, count, details)

    act.log = spy
    try:
        yield got
    finally:
        if had is None:
            del act.log
        else:
            act.log = had


@contextlib.contextmanager
def watched(owner, name, seen):
    """``owner.name`` also puts its first argument into ``seen`` while inside."""
    real = getattr(owner, name)

    def spy(*args, **kwargs):
        if args:
            seen.append(args[0])
        return real(*args, **kwargs)

    with _replaced(owner, name, spy):
        yield seen


@contextlib.contextmanager
def answers(owner, name, said):
    """``owner.name`` also puts what it answered into ``said`` while inside."""
    real = getattr(owner, name)

    def spy(*args, **kwargs):
        said.append(real(*args, **kwargs))
        return said[-1]

    with _replaced(owner, name, spy):
        yield said


@contextlib.contextmanager
def _replaced(owner, name, value):
    """``owner.name`` is ``value`` while inside; what was there before comes back."""
    had = owner.__dict__.get(name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        if had is None:
            delattr(owner, name)
        else:
            setattr(owner, name, had)


def remember(kind, path, who, title=""):
    """The line of "What is shared now" for a file that left. -> its id. (The activity listener notes the same file
    too; the ledger keeps one line, and this one adds "for whom".)"""
    return note(kind, title or os.path.basename(path), who=who, path=path)


def wait_closed(dialog):
    """An old window that stays beside the map: wait until it is closed, so that what it did is known."""
    if dialog is None or sip.isdeleted(dialog) or not dialog.isVisible():
        return
    loop = QEventLoop()
    dialog.finished.connect(loop.quit)
    dialog.destroyed.connect(loop.quit)
    loop.exec()


# ---- what goes wrong later ----------------------------------------------------------------------------------------------
LATE = ("no_relay", "offline", "p2pfail", "door", "connect")


class Late(QObject):
    """Listens to the status line of an old panel after its way started: a relay that cannot be reached, or a viewer
    who could not connect, is said there long after the runner returned. ``tell(reason)``; ``tell("")`` when it works
    again or was stopped."""

    def __init__(self, label, running, tell):
        super().__init__(label)
        self.label, self.running, self.tell = label, running, tell
        self.viewer_failed = False           # one viewer's failure is not undone by the next viewer's arrival
        self.soon = QTimer(self)             # one look after the panel has finished writing
        self.soon.setSingleShot(True)
        self.soon.setInterval(0)
        self.soon.timeout.connect(self.look)
        self.real = label.setText
        self.had = label.__dict__.get("setText")
        label.setText = self.heard
        self.soon.start()

    def heard(self, text):
        self.real(text)
        try:
            if failures.reason_of(text) == "p2pfail":
                self.viewer_failed = True
            self.soon.start()
        except Exception:  # noqa: BLE001 - the panel's own line is never broken
            _log.exception("sharing: the panel's line could not be read")

    def look(self):
        try:
            if not self.running():
                self.viewer_failed = False
                self.tell("")
                return
            reason = failures.reason_of(self.label.text())
            if reason not in LATE:
                reason = "p2pfail" if self.viewer_failed else ""
            self.tell(reason)
        except Exception:  # noqa: BLE001 - a slot called by Qt
            _log.exception("sharing: a later failure was not told")

    def stop(self):
        if sip.isdeleted(self):
            return
        self.soon.stop()
        if not sip.isdeleted(self.label):
            if self.had is None:
                self.label.__dict__.pop("setText", None)
            else:
                self.label.setText = self.had
        self.deleteLater()


def follow(label, running):
    """-> Outcome.watch of a way whose failures show on ``label`` while ``running()``."""
    def watch(tell):
        return Late(label, running, tell).stop

    return watch


# ---- the blocks of the receipt ------------------------------------------------------------------------------------------
class CodeBlock(QWidget):
    """The code of a running tool: its picture, and buttons that press the tool's own actions. The link itself is not
    written here."""

    def __init__(self, picture, actions=(), text="", parent=None):
        """actions: ((label, owner, method name), ...); ``owner`` is the old panel. text: a short code shown as plain
        text, left to right."""
        super().__init__(parent)
        self.over = None            # -> "" while the code is the one on offer, else the sentence that replaces it
        self.setObjectName("BiruniSharingCode")
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        if picture is not None and not picture.isNull():
            image = QLabel()
            image.setObjectName("BiruniSharingPicture")
            image.setPixmap(picture)
            image.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(image)
        if text:
            label = QLabel()
            label.setObjectName("BiruniSharingText")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(text)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            column.addWidget(label)
        row = QHBoxLayout()
        for label, owner, method in actions:
            button = PressButton(label, owner, method)
            row.addWidget(button)
        column.addLayout(row)


class PressButton(QPushButton):
    """A button that calls ``owner.method()`` if the owner is still there."""

    def __init__(self, label, owner, method, args=(), parent=None):
        super().__init__(label, parent)
        self._owner, self._method, self._args = owner, method, args
        self.clicked.connect(self.press)

    def press(self, _checked=False):
        try:
            owner = self._owner
            if hasattr(owner, "metaObject") and sip.isdeleted(owner):
                return
            getattr(owner, self._method)(*self._args)
        except Exception:  # noqa: BLE001 - a slot called by Qt
            _log.exception("sharing: %s failed", self._method)


class Commands:
    """Runs an old command of one plugin (the owner of a PressButton)."""

    def __init__(self, plugin):
        self.plugin = plugin

    def press(self, cid):
        run_command(self.plugin, cid)


def code_is_over(dock, url, who=""):
    """The code of Field Photos shown when it was made (url, and the surveyor's name for a personal one)."""
    if dock.server is None:
        return tr("Stopped. This code does not work now.")
    if who:
        mine = [s for s in dock.server.store.list_surveyor_keys() if s.get("name") == who]
        if mine and all(s.get("revoked") for s in mine):
            return tr("This personal code is cancelled.")
    if dock._qr_url != url:
        return tr("The code has changed. The one now on offer is in the full panel.")
    return ""


def copy_text(text):
    QApplication.clipboard().setText(text)
