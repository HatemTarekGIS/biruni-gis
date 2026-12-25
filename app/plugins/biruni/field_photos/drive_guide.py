"""Work through Google Drive first: the small guide in the Field Photos panel.

It shows one step at a time (what is missing next, with the button that does it) until photos can come through Google
Drive, then one quiet line. "Not now" folds it to a line with a "Set up" button. Nothing here talks to Google and
nothing is blocked: the direct link keeps working as it is. The phone page guides to the same thing (drive_page.py).
"""
import os

from qgis.core import QgsProject, QgsSettings
from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..i18n import is_rtl, tr
from . import drive

LATER = "biruni/field-photos/drive-guide-later"
SHARED = "biruni/field-photos/drive-guide-shared"   # the rooms (their folder tags) whose folder the office says it shared


def project_on():
    """Whether the open project takes photos through Google Drive (the same entry as dock.P_DRIVE)."""
    return bool(QgsProject.instance().readBoolEntry("Biruni", "/field-photos/drive", False)[0])


def _rtl(text):
    """A sentence that starts with a Latin name is laid out from the left: the mark keeps it right to left."""
    return "\u200f" + text if is_rtl() else text


def open_download():
    QDesktopServices.openUrl(QUrl(drive.DESKTOP_URL))


def steps(st):
    """[(id, done)] in the order they are asked for. st: desktop, on, roots, office, shared, bridge (all bool)."""
    return [(k, bool(st.get(k))) for k in ("desktop", "on", "roots", "office", "shared", "bridge")]


def next_step(st):
    """(number, how many, id) of the first step still to do, or None when Google Drive is ready."""
    ss = steps(st)
    for i, (k, done) in enumerate(ss, 1):
        if not done:
            return i, len(ss), k
    return None


def shared_tags():
    v = QgsSettings().value(SHARED, []) or []
    return [str(x) for x in (v if isinstance(v, (list, tuple)) else [v]) if x]


def is_shared(office, tag):
    """The office said the folder is shared, or a phone already wrote into it (its own p-<phone> folder)."""
    if tag and tag in shared_tags():
        return True
    try:
        with os.scandir(office) as it:
            return any(e.name.startswith("p-") and e.is_dir() for e in it)
    except (OSError, TypeError):
        return False


def set_shared(tag):
    if tag and tag not in shared_tags():
        QgsSettings().setValue(SHARED, (shared_tags() + [tag])[-50:])


class DriveGuide(QFrame):
    """state(): the dict ``steps`` takes; actions: {step id: callable}; shared(): the office says it shared it."""

    def __init__(self, state, actions, shared, parent=None):
        super().__init__(parent)
        self.setObjectName("DriveGuide")
        self._state, self._actions, self._shared = state, actions, shared
        self._step = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 0, 4)
        v.setSpacing(4)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("GpsValue")
        self.title.setWordWrap(True)
        self.count = QLabel()
        self.count.setObjectName("GpsHint")
        head.addWidget(self.title, 1)
        head.addWidget(self.count, 0, Qt.AlignmentFlag.AlignTop)
        v.addLayout(head)
        self.text = QLabel()
        self.text.setObjectName("GpsHint")
        self.text.setWordWrap(True)
        v.addWidget(self.text)
        row = QHBoxLayout()
        self.go = QPushButton()
        self.go.clicked.connect(self._go)
        self.done = QPushButton(tr("It is shared"))
        self.done.clicked.connect(self._mark_shared)
        self.later = QPushButton(tr("Not now"))
        self.later.clicked.connect(self._not_now)
        row.addWidget(self.go, 1)
        row.addWidget(self.done)
        row.addWidget(self.later)
        v.addLayout(row)
        # Google Drive for desktop is being installed: look again now and then, only while that is the open step
        self._look = QTimer(self)
        self._look.setInterval(5000)
        self._look.timeout.connect(self.refresh)
        self.refresh()

    def _texts(self, step):
        return {
            "desktop": (tr("Install Google Drive for desktop on this computer and sign in with the office's account."),
                        tr("Get Google Drive for desktop")),
            "on": (tr("Turn on Google Drive for this project."), tr("Turn on")),
            "roots": (tr("Choose the folder Google Drive syncs on this computer."), tr("Choose a Folder…")),
            "office": (tr("Create the office folder the photos arrive in."), tr("Create the office folder in Google Drive")),
            "shared": (tr("Share the office folder with each field member's Google account as Editor: right-click it, "
                          "then Google Drive, then Share."), tr("Show folder")),
            "bridge": (tr("Phones can send through Google Drive only with «Phone anywhere (recommended)»."),
                       tr("Use «Phone anywhere»")),
        }[step]

    def later_set(self):
        return QgsSettings().value(LATER, False, type=bool)

    def refresh(self):
        nxt = next_step(self._state())
        self._step = nxt[2] if nxt else None
        folded = bool(nxt) and self.later_set()
        full = bool(nxt) and not folded
        for w in (self.later, self.count):
            w.setVisible(full)
        self.text.setVisible(bool(nxt))
        self.title.setVisible(not folded)
        self.go.setVisible(bool(nxt))
        self.done.setVisible(full and self._step == "shared")
        if not nxt:
            self.title.setText(_rtl(tr("Google Drive is ready for this project.")))
            self.setToolTip(tr("Phones that already scanned the code get Google Drive the next time they reach this "
                               "computer. No new scan is needed."))
        elif folded:
            self.text.setText(tr("Photos can reach the office through Google Drive even when this computer is off."))
            self.setToolTip("")
            self.go.setText(tr("Set up"))
        else:
            text, button = self._texts(self._step)
            self.title.setText(tr("Recommended: work through Google Drive"))
            self.count.setText(tr("Step {i} of {n}").format(i=nxt[0], n=nxt[1]))
            why = tr("Photos reach the office even when this computer is off. The direct link stays as a fallback.")
            self.text.setText(text + ("\n" + why if self._step in ("desktop", "on") else ""))
            self.setToolTip("")
            self.go.setText(button)
        if full and self._step == "desktop" and self.isVisible():
            self._look.start()
        else:
            self._look.stop()

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self.refresh()

    def hideEvent(self, e):  # noqa: N802
        super().hideEvent(e)
        self._look.stop()

    def _go(self):
        if self.later_set():
            QgsSettings().remove(LATER)
            self.refresh()
            return
        act = self._actions.get(self._step)
        if act is not None:
            act()
        self.refresh()

    def _mark_shared(self):
        self._shared()
        self.refresh()

    def _not_now(self):
        QgsSettings().setValue(LATER, True)
        self.refresh()
