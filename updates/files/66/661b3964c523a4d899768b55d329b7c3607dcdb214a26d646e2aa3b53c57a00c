"""Two people on one shapefile: the engine lets both edit, and the second save lands on other features.

A shapefile row has no number of its own, only its place. When someone else deletes rows, or a sync program puts
another copy of the file in place, while a layer is being edited, the save writes to whatever is in that place now,
deletes features nobody chose, or leaves shapes without geometry - and says it went well (qgis/QGIS #31251, #41964,
#45372, all seen on our engine). Three things stop that:

* a mark on the .dbf while a layer is edited: one locked byte far beyond its end. It holds nobody up; another Biruni
  that starts editing the same file sees it and says so at once. It goes away with the program that holds it.
* the size and time of the .shp, .shx and .dbf when editing starts are compared just before the save. Changed: the
  save does not happen, the edits stay, and the person decides.
* "Save anyway" copies the file as it is on the disk to the profile first.

Only size and time are read, so big files and network folders cost nothing more.
"""
import ctypes
import os
import shutil
import tempfile
import time
from ctypes import wintypes

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsProject, QgsProviderRegistry, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QPushButton

from . import held_edits
from .i18n import tr
from .ui_kit import safe
from .version import APP_NAME
from .safe_text import bar_text

PARTS = (".shp", ".shx", ".dbf")
COPIES = 5                         # copies kept in the profile
COPY_LIMIT = 500 * 1024 * 1024     # a bigger shapefile is not copied
_MARK_HIGH = 0x7FFF0000            # the marked byte is at 0x7FFF000000000000: no file reaches it
_FAIL_NOW, _EXCLUSIVE = 1, 2
_BUSY = (32, 33)                   # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION


class _Overlapped(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p), ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                             ctypes.c_void_p]
    return k


def shapefile_of(layer):
    """The .shp of a layer, or "" when it is not a plain shapefile on a disk."""
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() != "ogr":
        return ""
    path = QgsProviderRegistry.instance().decodeUri("ogr", layer.source()).get("path") or ""
    return path if path.lower().endswith(".shp") and not path.startswith("/vsi") else ""


def take_mark(shp):
    """(handle, "") when this layer now holds the mark, (None, "busy") when another one does, (None, "") when the
    file system has no such locks: then there is simply no early warning."""
    try:
        k = _kernel()
        h = k.CreateFileW(os.path.splitext(shp)[0] + ".dbf", 0x80000000, 7, None, 3, 0x80, None)   # read, share all
        if h in (None, ctypes.c_void_p(-1).value):
            return None, ""
        ov = _Overlapped()
        ov.OffsetHigh = _MARK_HIGH
        if k.LockFileEx(h, _EXCLUSIVE | _FAIL_NOW, 0, 1, 0, ctypes.byref(ov)):
            return h, ""
        busy = ctypes.get_last_error() in _BUSY
        k.CloseHandle(h)
        return None, "busy" if busy else ""
    except (OSError, AttributeError):
        return None, ""


def drop_mark(handle):
    if handle:
        try:
            _kernel().CloseHandle(handle)
        except (OSError, AttributeError):
            pass


def file_state(shp):
    """{part: (size, time)}; None for a part that is missing or cannot be reached."""
    base = os.path.splitext(shp)[0]
    out = {}
    for ext in PARTS:
        try:
            st = os.stat(base + ext)
            out[ext] = (st.st_size, st.st_mtime_ns)
        except OSError:
            out[ext] = None
    return out


def copies_dir():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", "shapefile_copies")


def keep_copy(shp, folder=None):
    """Copy the shapefile as it is on the disk now. The copy's .shp, or "" when there is none."""
    folder = folder or copies_dir()
    base = os.path.splitext(shp)[0]
    try:
        if sum(os.path.getsize(base + e) for e in PARTS if os.path.exists(base + e)) > COPY_LIMIT:
            return ""
        os.makedirs(folder, exist_ok=True)
        into = tempfile.mkdtemp(prefix=f"{time.time_ns():020d}-", dir=folder)      # sorts by time, never twice
        name = os.path.basename(base)
        for ext in PARTS + (".prj", ".cpg"):
            if os.path.exists(base + ext):
                shutil.copy2(base + ext, os.path.join(into, name + ext))
        old = sorted(d for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d)))
        for d in old[:-COPIES]:
            shutil.rmtree(os.path.join(folder, d), ignore_errors=True)
        return os.path.join(into, name + ".shp")
    except OSError:
        return ""


class _Session:
    """One layer being edited."""

    def __init__(self, shp):
        self.shp = shp
        self.mark = None
        self.state = file_state(shp)
        self.changed = False       # the file is not the one the edits were made on
        self.kept = None           # edits set aside for one turn of the event loop
        self.allow = False         # "Save anyway" was chosen


class _Relay(QObject):
    """One layer's signals: holds the layer's id, never the layer, and lives and dies with it (its parent)."""

    def __init__(self, guard, lid, parent):
        super().__init__(parent)
        self.guard, self.lid = guard, lid

    def started(self):
        self.guard.call("_started", self.lid)

    def stopped(self):
        self.guard.call("_stopped", self.lid)

    def before(self, *_stop_editing):
        self.guard.call("_before", self.lid)

    def after(self, *_):
        self.guard.call("_after", self.lid)

    def put_back(self):
        self.guard.call("_put_back", self.lid)

    def anyway(self, *_checked):
        self.guard.call("save_anyway", self.lid)

    def stop_editing(self, *_checked):
        self.guard.call("stop_editing", self.lid)


class ShapefileGuard(QObject):
    def __init__(self, iface=None, project=None):
        super().__init__()
        self.iface = iface
        self.project = project or QgsProject.instance()
        self.relays = {}           # layer id -> _Relay
        self.sessions = {}         # layer id -> _Session
        self.said = []             # (kind, layer id): what was shown, for the tests

    def install(self):
        self.project.layersAdded.connect(self._added)
        self.project.layersRemoved.connect(self._gone)
        self._added(list(self.project.mapLayers().values()))

    def uninstall(self):
        for sig, slot in ((self.project.layersAdded, self._added), (self.project.layersRemoved, self._gone)):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass
        for lid in list(self.relays):
            relay = self.relays.pop(lid)
            if safe.alive(relay):
                relay.deleteLater()
        for s in self.sessions.values():
            drop_mark(s.mark)
        self.sessions.clear()

    def call(self, name, lid):
        """Never lets an error out: a slot that raises takes the whole program down (PyQt aborts)."""
        try:
            lyr = self.project.mapLayer(lid)
            if lyr is not None:
                getattr(self, name)(lyr)
        except Exception:  # noqa: BLE001
            import traceback

            QgsMessageLog.logMessage(traceback.format_exc(), APP_NAME, Qgis.MessageLevel.Critical)

    def _added(self, layers):
        for lyr in layers:
            if isinstance(lyr, QgsVectorLayer) and lyr.providerType() == "ogr" and lyr.id() not in self.relays:
                relay = self.relays[lyr.id()] = _Relay(self, lyr.id(), lyr)
                lyr.editingStarted.connect(relay.started)
                lyr.editingStopped.connect(relay.stopped)
                lyr.beforeCommitChanges.connect(relay.before)
                lyr.afterCommitChanges.connect(relay.after)
                if lyr.isEditable():
                    relay.started()

    def _gone(self, ids):
        for lid in ids:
            self.relays.pop(lid, None)
            s = self.sessions.pop(lid, None)
            if s is not None:
                drop_mark(s.mark)

    # ---- one edit session --------------------------------------------------------------------------------------
    def _started(self, lyr):
        old = self.sessions.get(lyr.id())
        if old is not None:            # the session goes on: its edits are being put back after a save held back
            return
        shp = shapefile_of(lyr)
        if not shp:
            return
        ours = self._others(shp)
        s = self.sessions[lyr.id()] = _Session(shp)
        s.mark, why = take_mark(shp)
        if why == "busy":
            self._say_busy(lyr, ours=any(o.mark for o in ours))

    def _others(self, shp):
        """The sessions of this program on the same file (the same shapefile added as two layers)."""
        key = os.path.normcase(os.path.abspath(shp))
        return [o for o in self.sessions.values() if os.path.normcase(os.path.abspath(o.shp)) == key]

    def _stopped(self, lyr):
        s = self.sessions.get(lyr.id())
        if s is None or s.kept is not None:
            return
        self.sessions.pop(lyr.id())
        drop_mark(s.mark)
        if s.mark:          # another layer of this file is still being edited: the mark stays on it
            for other in self._others(s.shp)[:1]:
                other.mark = other.mark or take_mark(s.shp)[0]
        if s.changed:
            lyr.reload()               # the edits were dropped: show the file as it is now

    def _before(self, lyr):
        s = self.sessions.get(lyr.id())
        buf = lyr.editBuffer()
        if s is None or buf is None or not buf.isModified():
            return
        s.changed = s.changed or file_state(s.shp) != s.state
        if not s.changed:
            return
        if s.allow:
            return
        s.kept = held_edits.set_aside(lyr, tr("Edits kept back: the file changed"))
        if s.kept is None:             # they cannot be held back: at least what the other person saved is kept
            self._say_saved(lyr, keep_copy(s.shp))
            return
        relay = self.relays.get(lyr.id())
        QTimer.singleShot(0, relay.put_back)
        self._say_held(lyr)

    def _put_back(self, lyr):
        s = self.sessions.get(lyr.id())
        if s is None or s.kept is None:
            return
        kept, s.kept = s.kept, None
        if not held_edits.put_back(lyr, kept, tr("Edits kept back: the file changed")):
            self.sessions.pop(lyr.id(), None)
            drop_mark(s.mark)
            return
        lyr.triggerRepaint()

    def _after(self, lyr):
        s = self.sessions.get(lyr.id())
        if s is None or s.kept is not None:
            return
        s.state = file_state(s.shp)
        s.changed = s.allow = False

    # ---- what the person decides -------------------------------------------------------------------------------
    def save_anyway(self, lyr):
        s = self.sessions.get(lyr.id())
        if s is None:
            return False
        copy = keep_copy(s.shp)
        s.allow = True
        ok = lyr.commitChanges(False)
        s.allow = False
        if ok:
            self._say_saved(lyr, copy)
        return ok

    def stop_editing(self, lyr):
        if lyr.isEditable() and not lyr.isModified():
            lyr.rollBack()

    # ---- messages ----------------------------------------------------------------------------------------------
    def _show(self, lyr, kind, text, buttons, level, seconds=0):
        self.said.append((kind, lyr.id()))
        if self.iface is None:
            return
        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(text))
        for label, slot in buttons:
            b = QPushButton(label)
            b.clicked.connect(slot)
            b.clicked.connect(item.dismiss)
            item.layout().addWidget(b)
        bar.pushWidget(item, level, seconds)

    def _say_busy(self, lyr, ours=False):
        relay = self.relays[lyr.id()]
        text = (tr("«{l}» reads a shapefile that you are already editing through another layer. Save or cancel there "
                   "first: a shapefile takes one edit at a time.") if ours else
                tr("«{l}» is being edited by someone else now. A shapefile takes one editor at a time: "
                   "wait until they finish, or work on a GeoPackage copy."))
        self._show(lyr, "busy", text.format(l=lyr.name()),
                   [(tr("Stop editing"), relay.stop_editing)], Qgis.MessageLevel.Warning)

    def _say_held(self, lyr):
        relay = self.relays[lyr.id()]
        self._show(lyr, "held", tr("«{l}» was not saved: its file was changed by someone else, or by a sync program, "
                                   "after you started editing. Your edits could land on other features. They are still "
                                   "here: cancel them and edit the new file, or save anyway.").format(l=lyr.name()),
                   [(tr("Save anyway"), relay.anyway)], Qgis.MessageLevel.Critical)

    def _say_saved(self, lyr, copy):
        text = tr("«{l}» was saved over a file that had changed. Check the features you edited.").format(l=lyr.name())
        if copy:
            text += " " + tr("The file as it was before the save: {p}").format(p=os.path.normpath(copy))
        self._show(lyr, "saved", text, [], Qgis.MessageLevel.Warning)


_instance = None


def install(plugin):
    global _instance
    if _instance is None:
        _instance = ShapefileGuard(plugin.iface)
        _instance.install()


def uninstall():
    global _instance
    if _instance is not None:
        _instance.uninstall()
        _instance = None
