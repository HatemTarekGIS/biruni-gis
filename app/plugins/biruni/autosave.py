"""Automatic recovery copies of the project.

Every few minutes (setting, default 5; 0 = off), when the project has unsaved
changes, a *recovery copy* is written - never the project file itself:

* a project folder gets ``<Name>.autosave.qgz`` next to ``<Name>.qgz`` (same
  folder, so relative paths to the data stay valid), hidden on Windows;
* a temporary map (not saved yet) goes to ``%APPDATA%/Biruni GIS/autosave`` as
  ``temporary.<session>.autosave.qgz``: each run of Biruni has a copy of its own, so a second window never
  overwrites it, and a copy is offered only when the run that wrote it is gone (``instances.py``).

Temporary (memory) layers are not stored in a project file, so their features
are copied into ``<Name>.autosave.memory.gpkg`` and put back when the copy is
restored.

The copy is written with the project's signals blocked: no "project saved"
reaction runs, so no history version is made, the activity log and the project
folder settings are untouched, and the project stays marked as unsaved.

Edits that are not committed live in the layers' edit buffers, not in the
project file. They are never committed silently: after a while a message
reminds that edits are waiting, with a button to save them. A copy of those
buffers is kept on disk by the edit journal (``edit_journal.py``), so after a
crash or a power cut one message offers both the project copy and the unsaved
edits.

A normal save, or closing the project the normal way (QGIS asks to save
first), removes the copies written in this session; one that is still there -
and newer than the project - was left by a crash or a power cut, and is
offered back when the project is opened (or at start-up for a temporary map).
Restoring keeps the project file first in ``.biruni/before-restore`` (the last
10) and, when the folder has its ``<Name>.gpkg``, a history version too; when
the file cannot be kept, nothing is restored.

The copies are hidden files inside the project folder; packaging a project can
skip ``*.autosave.*``.
"""
import datetime as dt
import functools
import json
import os
import re
import shutil
import sqlite3

from qgis.core import (Qgis, QgsFeature, QgsMessageLog, QgsProject, QgsSettings, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QPushButton

from .i18n import tr
from .version import APP_NAME
from .safe_text import bar_text

MINUTES_KEY = "biruni/autosave/minutes"
REMINDER_KEY = "biruni/autosave/edit-reminder-minutes"
DEFAULT_MINUTES = 5
DEFAULT_REMINDER = 15
SUFFIX = ".autosave.qgz"
COPY_FID = "biruni_copy_fid"   # the key column of the copied temporary layers
TICK_MS = 30_000
NEWER_BY = 2.0  # seconds: a copy must be newer than the project to be offered
SKIP_MIN_FEATURES = 5000   # a smaller temporary layer goes in again whenever a copy is made anyway: it costs next to nothing
FULL_EVERY = 12            # every 12th copy of a session writes every temporary layer, whatever was seen to change


def minutes():
    return max(0, QgsSettings().value(MINUTES_KEY, DEFAULT_MINUTES, type=int))


def set_minutes(n):
    QgsSettings().setValue(MINUTES_KEY, max(0, int(n)))


def reminder_minutes():
    return max(0, QgsSettings().value(REMINDER_KEY, DEFAULT_REMINDER, type=int))


def set_reminder_minutes(n):
    QgsSettings().setValue(REMINDER_KEY, max(0, int(n)))


CHOICES = [0, 2, 5, 10, 15, 30]


def interval_label(n):
    """The menu text of one choice. Each number has a sentence of its own: a noun after a number takes another form
    in some languages ("every 2 minutes", "every 5 minutes", "every 15 minutes" are three different endings in
    Arabic), so one sentence with a number put into it cannot be right for all."""
    if n == 0:
        return tr("No recovery copies")
    sentences = {2: tr("Write a recovery copy every 2 minutes"), 5: tr("Write a recovery copy every 5 minutes"),
                 10: tr("Write a recovery copy every 10 minutes"), 15: tr("Write a recovery copy every 15 minutes"),
                 30: tr("Write a recovery copy every 30 minutes")}
    return sentences.get(n) or tr("Write a recovery copy every {n} minutes").format(n=n)


def fill_menu(menu):
    """Menu entries to choose how often the recovery copy is written."""
    from qgis.PyQt.QtGui import QActionGroup

    group = QActionGroup(menu)
    current = minutes()
    for n in CHOICES:
        act = menu.addAction(interval_label(n))
        act.setCheckable(True)
        act.setChecked(n == current)
        act.setData(n)
        group.addAction(act)
    group.triggered.connect(_choose_interval)


def _choose_interval(action):
    set_minutes(action.data())


def temporary_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Biruni GIS", "autosave")


def recovery_path(project_file, temp_dir=None):
    """Where the recovery copy of a project goes (a temporary map when ``project_file`` is empty)."""
    if project_file:
        folder = os.path.dirname(project_file)
        base = os.path.splitext(os.path.basename(project_file))[0]
        return os.path.join(folder, base + SUFFIX)
    return os.path.join(temp_dir or temporary_dir(), "temporary." + _session()[:12] + SUFFIX)


def _session():
    from .edit_journal import SESSION

    return SESSION


def _temporary_copies(temp_dir=None, session=None):
    """The recovery copies of temporary maps left by runs that are gone, newest first: ``temporary.<session>.autosave.qgz``
    of a session that is not this one and has no marker held, and the older ``temporary.autosave.qgz`` when no
    other run of Biruni is alive (nobody can be writing it)."""
    import glob

    from . import instances

    base = temp_dir or temporary_dir()
    ours = (session or _session())[:12]
    found = []
    for p in glob.glob(os.path.join(glob.escape(base), "temporary.*" + SUFFIX)):
        mine = os.path.basename(p)[len("temporary."):-len(SUFFIX)]
        if mine and mine != ours and not instances.alive(mine, temp_dir):
            found.append(p)
    legacy = os.path.join(base, "temporary" + SUFFIX)
    if os.path.exists(legacy) and not instances.others_alive(temp_dir):
        found.append(legacy)
    return sorted(found, key=os.path.getmtime, reverse=True)


def _sidecars(path):
    # not "<stem>.gpkg": that name would make the copy look like a project folder of its own
    stem = path[:-len(".qgz")]
    return stem + ".memory.gpkg", stem + ".json"


def check_recovery(project_file, temp_dir=None, session=None):
    """The recovery copy left for this project by a crash, or None.

    For a project file the copy must be newer than the file; for a temporary map (``project_file`` empty) it is the
    newest copy of a run that is no longer alive (never this run's own, never another window's). ``session`` is the
    asking run (this one unless a test says otherwise)."""
    if not project_file:
        left = _temporary_copies(temp_dir, session)
        return left[0] if left else None
    rec = recovery_path(project_file, temp_dir)
    if not os.path.exists(rec):
        return None
    if project_file and os.path.exists(project_file) and \
            os.path.getmtime(rec) <= os.path.getmtime(project_file) + NEWER_BY:
        return None
    return rec


def discard(rec):
    for p in (rec,) + _sidecars(rec):
        try:
            os.remove(p)
        except OSError:
            pass


KEEP_BEFORE_RESTORE = 10   # copies of the project file kept from before a restore


def keep_before_restore(project_file):
    """Copy the project file to ``<folder>/.biruni/before-restore/<Name>-<time>.qgz`` before a restore
    replaces it (the last 10 are kept). Returns the copy's path; raises OSError when it cannot be made."""
    folder = os.path.join(os.path.dirname(project_file), ".biruni", "before-restore")
    os.makedirs(folder, exist_ok=True)
    name, ext = os.path.splitext(os.path.basename(project_file))
    dest = os.path.join(folder, f"{name}-{dt.datetime.now():%Y%m%d-%H%M%S}{ext}")
    shutil.copy2(project_file, dest)
    old = sorted((p for p in os.listdir(folder) if p.startswith(name + "-") and p.endswith(ext)), reverse=True)
    for p in old[KEEP_BEFORE_RESTORE:]:
        try:
            os.remove(os.path.join(folder, p))
        except OSError:
            pass
    return dest


def _unhide(path):
    """A file taken from a recovery copy must not keep its Hidden attribute: the user's project would vanish."""
    try:
        import ctypes

        ctypes.windll.kernel32.SetFileAttributesW(path, 0x80)     # FILE_ATTRIBUTE_NORMAL
    except Exception:
        pass


def _hide(path):
    try:
        import ctypes

        ctypes.windll.kernel32.SetFileAttributesW(path, 0x02)
    except Exception:
        pass


def _memory_layers(prj):
    return [lyr for lyr in prj.mapLayers().values()
            if isinstance(lyr, QgsVectorLayer) and lyr.providerType() == "memory"
            and not lyr.customProperty("biruni/volatile")]   # a panel's live layer is not the user's work


def write_recovery(prj=None, temp_dir=None, changed=None, report=None):
    """Write the recovery copy of ``prj`` without touching the project file, its history or its unsaved state.

    ``changed`` (ids of temporary layers that may differ from the last copy of this session) lets the features of the
    other, big layers stay as they were written; without it every layer is written. ``report``, a dict, is filled
    with ``written`` (ids of layers whose present features are in the copy), ``full`` and ``complete``.

    Returns the path written, or None."""
    prj = prj or QgsProject.instance()
    from .secure.runtime import any_open
    if any_open():
        return None
    original = prj.fileName()
    rec = recovery_path(original, temp_dir)
    os.makedirs(os.path.dirname(rec), exist_ok=True)
    tmp = rec[:-len(".qgz")] + ".writing.qgz"
    was_dirty = prj.isDirty()
    blocked = prj.blockSignals(True)
    try:
        prj.setFileName(tmp)
        ok = prj.write()
    finally:
        prj.setFileName(original)
        prj.blockSignals(blocked)
    # writing cleared the "unsaved" mark and changing the file name may set it: put it back as it was, since
    # the real project file has not been saved
    prj.setDirty(was_dirty)
    if not ok:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None
    gpkg, meta = _sidecars(rec)
    tmp_gpkg, tmp_meta = _sidecars(tmp)
    mapping, reuse, done = _copy_memory_layers(prj, tmp_gpkg, gpkg, meta, changed)
    with open(tmp_meta, "w", encoding="utf-8") as f:
        json.dump({"time": dt.datetime.now().isoformat(timespec="seconds"), "project": original, "session": _session(),
                   "memory_layers": mapping}, f, ensure_ascii=False, indent=1)
    complete = len(done["written"]) == len(_memory_layers(prj))
    for src, dst in ((tmp, rec), (tmp_gpkg, gpkg), (tmp_meta, meta)):
        if reuse and dst == gpkg:
            continue        # the features written before are still right: that file stays as it is
        try:
            if os.path.exists(src):
                os.replace(src, dst)
            elif os.path.exists(dst):
                os.remove(dst)
        except OSError:  # e.g. the previous copy is open somewhere: keep what is there, drop the new one
            if dst == rec:
                raise
            complete = False
            done["written"] = set()
            try:
                os.remove(src)
            except OSError:
                pass
    for p in (rec, gpkg, meta):
        if os.path.exists(p):
            _hide(p)
    if report is not None:
        report.update(written=done["written"], full=done["full"], complete=complete)
    return rec


def _write_table(prj, lyr, gpkg, table):
    """Write the features of one temporary layer as ``table`` of ``gpkg`` (the file is made when it is not there yet,
    otherwise the table is replaced). True when it was written."""
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = table
    opts.fileEncoding = "UTF-8"
    opts.layerOptions = ["FID=" + COPY_FID]   # the layer may have a "fid" field of its own, also with repeats
    opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                                 if os.path.exists(gpkg)
                                 else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
    err, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, gpkg, prj.transformContext(), opts)
    return err == QgsVectorFileWriter.WriterError.NoError


def _earlier_mapping(gpkg, meta):
    """layer id -> table of the copy this session wrote before (its features are in ``gpkg``), or None."""
    try:
        if not os.path.exists(gpkg):
            return None
        with open(meta, encoding="utf-8") as f:
            info = json.load(f)
        mapping = info.get("memory_layers")
        if info.get("session") != _session() or not isinstance(mapping, dict):
            return None     # a copy of another run, or an old one: never the base of this one
        return {str(k): str(v) for k, v in mapping.items()}
    except (OSError, ValueError):
        return None


def _copy_memory_layers(prj, gpkg, old_gpkg=None, old_meta=None, changed=None):
    """Copy the features of temporary layers into ``gpkg``. -> (layer id -> table, True when the copy written before
    is still right and ``gpkg`` was not made, {"written": ids of the layers whose features are in the copy, "full":
    whether every layer was written again}).

    With ``changed`` (ids of the layers that may differ from the copy written before) a big layer that did not change
    is not written again: the old file is copied and only the others are put into it. A layer that was removed, or
    any failure, writes everything again."""
    layers = _memory_layers(prj)
    old = _earlier_mapping(old_gpkg, old_meta) if changed is not None and old_gpkg and old_meta else None
    if old is not None and set(old) <= {lyr.id() for lyr in layers}:
        need = [lyr for lyr in layers if lyr.id() not in old or lyr.id() in changed or lyr.isEditable()]
        if not need:
            return dict(old), True, {"written": set(old), "full": False}
        # a copy is made anyway: the small layers go in again too, so a change nobody told of cannot stay in them
        todo = need + [lyr for lyr in layers if lyr not in need and lyr.featureCount() < SKIP_MIN_FEATURES]
        try:
            if os.path.exists(gpkg):
                os.remove(gpkg)
            shutil.copyfile(old_gpkg, gpkg)
            mapping, written = dict(old), {lid for lid in old}
            nxt = 1 + max([int(m.group(1)) for t in old.values() for m in [re.fullmatch(r"layer_(\d+)", t)] if m] or [0])
            for lyr in todo:
                table = old.get(lyr.id())
                if table is None:
                    table, nxt = f"layer_{nxt}", nxt + 1
                if _write_table(prj, lyr, gpkg, table):
                    mapping[lyr.id()] = table
                    written.add(lyr.id())
                elif lyr.id() in old:
                    raise OSError(f"{table} could not be rewritten")    # its old table may be damaged: start over
                else:
                    written.discard(lyr.id())
            return mapping, False, {"written": {lid for lid in written if lid in mapping}, "full": False}
        except (OSError, RuntimeError):
            pass
    mapping = {}
    if os.path.exists(gpkg):
        os.remove(gpkg)
    for k, lyr in enumerate(layers):
        table = f"layer_{k + 1}"
        if _write_table(prj, lyr, gpkg, table):
            mapping[lyr.id()] = table
    return mapping, False, {"written": set(mapping), "full": True}


def _value_for(field, value):
    """``value`` read from the copy as ``field`` of the temporary layer takes it (the copy keeps lists as text)."""
    if value is None:
        return None
    if isinstance(value, str) and field.type() in (QMetaType.Type.QVariantList, QMetaType.Type.QStringList,
                                                   QMetaType.Type.QVariantMap):
        try:
            return json.loads(value)
        except ValueError:
            return None
    ok = field.convertCompatible(value)   # (worked, value) or the value alone
    if isinstance(ok, tuple):
        return ok[1] if ok[0] else None
    return value


def _refill(lyr, src):
    """Put the features of ``src`` (the copy) into the temporary layer ``lyr``, field by field. The copy has a key
    column the layer does not have, so its features cannot be handed over as they are: the layer refuses them.
    True when every feature is in."""
    fields, have = lyr.fields(), src.fields()
    where = [have.lookupField(f.name()) for f in fields]
    out = []
    for old in src.getFeatures():
        new = QgsFeature(fields)
        new.setAttributes([None if i < 0 else _value_for(f, old.attribute(i)) for f, i in zip(fields, where)])
        if old.hasGeometry() and not old.geometry().isEmpty():
            new.setGeometry(old.geometry())
        out.append(new)
    prov = lyr.dataProvider()
    prov.truncate()
    prov.addFeatures(out)
    return prov.featureCount() == len(out) == src.featureCount()


def restore_memory_layers(rec, prj=None, lost=None):
    """After a recovery copy was opened: point its temporary layers at the features kept beside it.

    Gives the number of layers put back in full; the names of the others are added to ``lost``."""
    prj = prj or QgsProject.instance()
    gpkg, meta = _sidecars(rec)
    if not os.path.exists(meta) or not os.path.exists(gpkg):
        return 0
    with open(meta, encoding="utf-8") as f:
        mapping = json.load(f).get("memory_layers", {})
    n = 0
    lost = [] if lost is None else lost
    for lid, table in mapping.items():
        lyr = prj.mapLayer(lid)
        if not isinstance(lyr, QgsVectorLayer):
            lost.append(table)
            continue
        src = QgsVectorLayer(f"{gpkg}|layername={table}", "recovered", "ogr")
        try:
            whole = src.isValid() and _refill(lyr, src)
        except Exception as e:  # noqa: BLE001 - one layer must not stop the others
            QgsMessageLog.logMessage(f"temporary layer not restored: {e!r}", APP_NAME, Qgis.MessageLevel.Warning)
            whole = False
        lyr.updateExtents()
        lyr.triggerRepaint()
        if whole:
            n += 1
        else:
            lost.append(lyr.name())
    return n


def keep_copy(rec):
    """Set the features beside a recovery copy aside under a name that the next copy does not replace."""
    gpkg = _sidecars(rec)[0]
    dest = gpkg[:-len(".gpkg")] + f".{dt.datetime.now():%Y%m%d-%H%M%S}.gpkg"
    shutil.copy2(gpkg, dest)
    _unhide(dest)            # the user is told this path: they must be able to see the file
    return dest


class AutoSaver(QObject):
    """Timer-driven recovery copies and the reminder for uncommitted edits.

    ``clock`` returns the current ``datetime``; tests pass a fake one and call ``tick``."""

    def __init__(self, plugin=None, clock=None, temp_dir=None):
        super().__init__()
        self.plugin = plugin
        self.iface = getattr(plugin, "iface", None)
        self.clock = clock or dt.datetime.now
        self.temp_dir = temp_dir
        self.last_save = None
        self.last_signature = None
        self._last_error = None  # the last reason a copy could not be written (logged once)
        self.edit_since = {}     # layer id -> when its edits started waiting
        self.reminded = {}       # layer id -> when we last reminded
        self.copies = set()      # recovery copies written in this session
        self._mem_dirty = set()  # ids of temporary layers that signalled a change since their copy was written
        self._mem_written = {}   # layer id -> (features, extent, fields) as of the copy written
        self._mem_hooked = {}    # layer id -> its connections
        self._since_full = 0     # copies written since every temporary layer was last written
        self._restoring = False
        self.journal = None      # the edit journal (unsaved layer edits), started by install()
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self._installed = False

    # ---- lifecycle --------------------------------------------------------
    def install(self):
        prj = QgsProject.instance()
        prj.projectSaved.connect(self._on_saved)
        prj.readProject.connect(self._on_read)
        prj.cleared.connect(self._on_cleared)
        self.timer.start()
        self._installed = True
        prj.layersAdded.connect(self._on_layers_added)
        prj.layerWillBeRemoved.connect(self._on_layer_removed)
        self._on_layers_added(list(prj.mapLayers().values()))
        from . import instances

        instances.claim(self.temp_dir)      # the other windows now know this run is alive
        from .edit_journal import EditJournal

        self.journal = EditJournal(self.temp_dir).install()
        # a temporary map lost in a crash is offered at start-up
        QTimer.singleShot(4000, lambda: self.offer_recovery(""))

    def uninstall(self):
        self.timer.stop()
        if self.journal is not None:
            self.journal.uninstall()
            self.journal = None
        prj = QgsProject.instance()
        for sig, slot in ((prj.projectSaved, self._on_saved), (prj.readProject, self._on_read),
                          (prj.cleared, self._on_cleared), (prj.layersAdded, self._on_layers_added),
                          (prj.layerWillBeRemoved, self._on_layer_removed)):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass
        for lid in list(self._mem_hooked):
            self._unhook(lid)
        self._installed = False
        from . import instances

        instances.release(self.temp_dir)

    # ---- which temporary layers changed --------------------------------------
    # Only a hint, never the whole truth: a tool that writes through a layer's data provider tells nobody. So a layer
    # is also compared with how it looked when its copy was written, small layers are always written again, and every
    # 12th copy writes everything.
    _MEM_SIGNALS = ("dataChanged", "layerModified", "attributeAdded", "attributeDeleted", "editingStopped",
                    "afterCommitChanges", "afterRollBack")

    def _on_layers_added(self, layers):
        for lyr in layers:
            if isinstance(lyr, QgsVectorLayer) and lyr.providerType() == "memory" and lyr.id() not in self._mem_hooked:
                # the slot holds the layer's id, never the layer: a closure over the layer keeps it alive
                slot = functools.partial(self._mem_changed, lyr.id())
                self._mem_hooked[lyr.id()] = [getattr(lyr, name).connect(slot) for name in self._MEM_SIGNALS]

    def _unhook(self, lid):
        # by connection, not by signal: "signal.disconnect(slot)" of a layer that is already gone is a crash in PyQt
        for conn in self._mem_hooked.pop(lid, []):
            QObject.disconnect(conn)

    def _on_layer_removed(self, lid):
        self._unhook(lid)
        self._mem_dirty.discard(lid)
        self._mem_written.pop(lid, None)

    def _mem_changed(self, lid, *_args):
        self._mem_dirty.add(lid)

    @staticmethod
    def _layer_sig(lyr):
        return (lyr.featureCount(), lyr.extent().toString(3), tuple((f.name(), f.typeName()) for f in lyr.fields()))

    def _changed_layers(self, prj):
        """Ids of the temporary layers whose features may differ from the last copy; None when all must be written."""
        if self._since_full >= FULL_EVERY or not self._mem_written:
            return None
        out = set(self._mem_dirty)
        for lyr in _memory_layers(prj):
            if self._mem_written.get(lyr.id()) != self._layer_sig(lyr):
                out.add(lyr.id())
        return out

    def _after_write(self, prj, report):
        """A copy was written: remember how the layers that are in it looked."""
        self._since_full = 0 if report.get("full") else self._since_full + 1
        layers = {lyr.id(): lyr for lyr in _memory_layers(prj)}
        for lid in report.get("written", ()):
            if lid in layers:
                self._mem_written[lid] = self._layer_sig(layers[lid])
        self._mem_dirty -= set(report.get("written", ()))
        for lid in list(self._mem_written):
            if lid not in layers:
                self._mem_written.pop(lid)

    # ---- the clock ----------------------------------------------------------
    def _signature(self, prj):
        """Changes that do not mark the project dirty: features of temporary layers."""
        return tuple((lyr.id(), lyr.featureCount(), lyr.extent().toString(3)) for lyr in _memory_layers(prj))

    def _busy(self):
        hist = getattr(self.plugin, "history", None)
        return bool(getattr(hist, "_restoring", False))

    def tick(self):
        now = self.clock()
        prj = QgsProject.instance()
        written = None
        every = minutes()
        if every and not self._busy():
            sig = self._signature(prj)
            changed = prj.isDirty() or (self.last_signature is not None and sig != self.last_signature)
            due = self.last_save is None or now - self.last_save >= dt.timedelta(minutes=every)
            if self.last_save is None and self.last_signature is None:
                self.last_save = now  # start counting from the first tick
                due = False
            if changed and due and (prj.count() or prj.fileName()):
                report = {}
                try:
                    written = write_recovery(prj, self.temp_dir, changed=self._changed_layers(prj), report=report)
                except Exception as e:  # noqa: BLE001 - e.g. the last copy is locked: try again next time
                    written = None
                    if str(e) != self._last_error:
                        self._last_error = str(e)
                        QgsMessageLog.logMessage(f"automatic copy not written: {e!r}", APP_NAME, Qgis.MessageLevel.Warning)
                else:
                    self._last_error = None
                    if written:
                        self._after_write(prj, report)
                self.last_save = now
                if written:
                    self.copies.add(written)
            self.last_signature = sig
        self._remind_edits(now, prj)
        return written

    def _remind_edits(self, now, prj):
        wait = reminder_minutes()
        editing = {lyr.id(): lyr for lyr in prj.mapLayers().values()
                   if isinstance(lyr, QgsVectorLayer) and lyr.isEditable() and lyr.isModified()}
        for lid in list(self.edit_since):
            if lid not in editing:
                self.edit_since.pop(lid, None)
                self.reminded.pop(lid, None)
        due = []
        for lid, lyr in editing.items():
            since = self.edit_since.setdefault(lid, now)
            last = self.reminded.get(lid, since)
            if wait and now - last >= dt.timedelta(minutes=wait):
                due.append(lyr)
                self.reminded[lid] = now
        if due:
            self.remind(due)
        return due

    def remind(self, layers):
        if self.iface is None:
            return
        bar = self.iface.messageBar()
        names = ", ".join(lyr.name() for lyr in layers[:3]) + ("…" if len(layers) > 3 else "")
        item = bar.createMessage(APP_NAME, bar_text(tr("Edits in {names} have not been saved for {n} minutes.").format(
            names=names, n=reminder_minutes())))
        btn = QPushButton(tr("Save edits"))

        def save():
            for lyr in layers:
                if lyr.isEditable() and lyr.isModified():
                    lyr.commitChanges(stopEditing=False)
            bar.popWidget(item)

        # popping the message deletes the button, so never inside its own clicked signal
        btn.clicked.connect(save, Qt.ConnectionType.QueuedConnection)
        self._remind_refs = (item, btn, save)
        item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)

    # ---- project events -------------------------------------------------------
    def _forget_copies(self):
        """Remove the copies this session wrote (copies left by an earlier crash are kept until answered)."""
        for rec in self.copies:
            discard(rec)
        self.copies.clear()

    def _on_saved(self):
        """A real save: the copies of this session are out of date (that includes the temporary map's copy
        when a temporary map has just been saved as a project folder)."""
        self._forget_copies()
        self.last_save = self.clock()

    def _on_cleared(self):
        """The project was closed the normal way - QGIS asked to save it first - so nothing is left to recover.
        (A crash or a power cut never gets here, and the copy stays.)"""
        if self._restoring:
            return
        self._forget_copies()
        self.last_save = None
        self.last_signature = None
        self._mem_dirty.clear()
        self._mem_written.clear()
        self.edit_since.clear()
        self.reminded.clear()

    def _on_read(self, *args):
        path = QgsProject.instance().fileName()
        if path and not path.endswith(SUFFIX):
            QTimer.singleShot(500, lambda: self.offer_recovery(path))

    # ---- recovery -------------------------------------------------------------
    def offer_recovery(self, project_file):
        """One message for everything a crash or a power cut left: the automatic project copy and/or the
        unsaved layer edits of the edit journal."""
        from . import edit_journal as ej

        rec = check_recovery(project_file, self.temp_dir)
        jpath = ej.check_journal(project_file, self.temp_dir) if ej.enabled() else None
        if (rec is None and jpath is None) or self.iface is None:
            return rec or jpath
        entries = ej.read_journal(jpath) if jpath else []
        n, added, changed, deleted = ej.summary(entries)
        parts = []
        if rec is not None:
            when = dt.datetime.fromtimestamp(os.path.getmtime(rec)).strftime("%Y-%m-%d %H:%M")
            parts.append(tr("Restore the copy that was saved automatically at {t}? The project was not closed "
                            "properly.").format(t=when))
        if entries:
            parts.append(tr("Biruni closed suddenly - edits that were not saved were found on {n} layer(s) "
                            "({a} new, {c} changed, {d} deleted features). Restore them?").format(
                n=n, a=added, c=changed, d=deleted))
        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(" ".join(parts)))
        yes = QPushButton(tr("Restore"))
        more = QPushButton(tr("Show details"))
        no = QPushButton(tr("Discard"))

        def restore_all():
            bar.popWidget(item)
            self.restore_all(rec, jpath, project_file)

        def drop_all():
            bar.popWidget(item)
            if rec is not None:
                discard(rec)
            if jpath is not None:       # only what was listed: an older journal was never shown
                ej.remove_file(jpath)

        def show_details():
            from qgis.PyQt.QtWidgets import QMessageBox

            text = ej.details_text(entries) if entries else ""
            if rec is not None:
                text = tr("Automatic project copy: {p}").format(p=rec) + ("\n\n" + text if text else "")
            QMessageBox.information(self.iface.mainWindow(), APP_NAME, text)

        # popping the message deletes its buttons, so never inside their own clicked signal: a queued connection
        # runs the action from the event loop once the click is over. The handlers and widgets are kept on the
        # saver so nothing they use is collected while the message is up.
        queued = Qt.ConnectionType.QueuedConnection
        yes.clicked.connect(restore_all, queued)
        no.clicked.connect(drop_all, queued)
        more.clicked.connect(show_details, queued)
        self._offer_refs = (item, yes, more, no, restore_all, drop_all, show_details)
        for b in (yes, more, no):
            item.layout().addWidget(b)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)
        return rec or jpath

    def restore_all(self, rec, jpath, project_file):
        """The project copy first (it brings back the layers the edits belong to), then the unsaved edits."""
        from . import edit_journal as ej

        ok = True
        if rec is not None:
            ok = self._nothing_unsaved(QgsProject.instance()) and self.restore(rec, project_file)
        if jpath is None or not ok:
            return ok
        report = ej.restore(jpath, QgsProject.instance())
        if self.journal is not None:   # the restored buffers are journaled again by this session
            for lid in list(QgsProject.instance().mapLayers()):
                lyr = QgsProject.instance().mapLayer(lid)
                if ej.journaled(lyr) and lyr.isEditable():
                    self.journal._touch(lyr, full=True)
            self.journal.flush()        # written again before the old journal is touched
        try:
            ej.settle(jpath, report)
        except (OSError, sqlite3.Error) as e:        # the whole journal stays
            QgsMessageLog.logMessage(f"journal not updated: {e!r}", APP_NAME, Qgis.MessageLevel.Warning)
        if self.iface is not None:
            bar = self.iface.messageBar()
            if not report["kept"]:
                bar.pushSuccess(APP_NAME, bar_text(tr("Unsaved edits restored - check them, then save the layers.") + "\n" +
                                ej.report_text(report)))
            else:
                head = (tr("Some unsaved edits could not be restored.") if report["done"]
                        else tr("No unsaved edits could be restored."))
                bar.pushMessage(APP_NAME, bar_text(head + " " + tr(
                    "They are kept in {path} and offered again when the project is opened.").format(path=jpath) +
                    "\n" + ej.report_text(report)), Qgis.MessageLevel.Warning, 0)
        return report

    def _nothing_unsaved(self, prj):
        """Restoring reads another project over this one: the offer can be answered after the user went on working,
        and unsaved edits and temporary features would go with the map."""
        from .open_project import temporary_with_features
        from .project_doctor import pending_edits

        names = [lyr.name() for lyr in pending_edits(prj)]
        names += [n for n in temporary_with_features(prj) if n not in names]
        if names and self.iface is not None:
            self.iface.messageBar().pushWarning(APP_NAME, bar_text(tr(
                "The automatic copy was not restored: these layers hold work that is not saved: {names}. Save it or "
                "remove the layers, then open the project again.").format(names=", ".join(names[:5]))))
        return not names

    def restore(self, rec, project_file):
        """Put the recovery copy back.

        A project folder first keeps its current state as a history version, then the copy replaces the
        project file and the project is opened from its own path (so everything that follows the project -
        history, activity, folder defaults - sees the right file). A temporary map is opened from the copy and
        becomes an unsaved temporary map again."""
        prj = QgsProject.instance()
        before = None
        if project_file and os.path.exists(project_file):
            # the plain file first: the history version below needs a <Name>.gpkg and may not be made
            try:
                before = keep_before_restore(project_file)
            except OSError as e:
                if self.iface is not None:
                    self.iface.messageBar().pushWarning(
                        APP_NAME, bar_text(tr("The automatic copy was not restored: the project could not be backed up "
                                     "first ({e}).").format(e=e)))
                return False
        if project_file:
            folder = os.path.dirname(project_file)
            gpkg = os.path.join(folder, os.path.splitext(os.path.basename(project_file))[0] + ".gpkg")
            if os.path.exists(gpkg) and os.path.exists(project_file):
                try:
                    from .history import make_version

                    make_version(folder, project_file, gpkg, note=tr("Before restoring the automatic copy"),
                                 manual=True)
                except Exception:
                    pass
        self._restoring = True
        try:
            prj.setDirty(False)
            if project_file:
                _unhide(project_file)        # a hidden file cannot be opened for writing
                shutil.copy2(rec, project_file)
                _unhide(project_file)
                ok = prj.read(project_file)
                if not ok and before:        # the copy cannot be opened: the file goes back as it was
                    shutil.copy2(before, project_file)
                    _unhide(project_file)
                    prj.read(project_file)
                    if self.iface is not None:
                        self.iface.messageBar().pushWarning(APP_NAME, bar_text(tr(
                            "The automatic copy could not be opened. The project file was put back as it was, and the "
                            "copy is kept here: {path}").format(path=rec)))
            else:
                ok = prj.read(rec)
                if ok:
                    prj.setFileName("")
        finally:
            self._restoring = False
        if ok:
            lost, kept = [], ""
            restore_memory_layers(rec, prj, lost)
            prj.setDirty(True)  # temporary layers and edits since the last save are only in memory
            if lost:
                try:
                    kept = keep_copy(rec)
                except OSError as e:
                    QgsMessageLog.logMessage(f"recovery copy not set aside: {e!r}", APP_NAME,
                                             Qgis.MessageLevel.Warning)
                    kept = _sidecars(rec)[0]
            if not lost or kept != _sidecars(rec)[0]:   # never remove the only copy of the features
                discard(rec)
            if self.iface is not None and lost:
                self.iface.messageBar().pushMessage(APP_NAME, bar_text(tr(
                    "Some temporary layers could not be restored in full: {names}. Their features are kept in "
                    "{path}").format(names=", ".join(lost[:5]), path=kept)), Qgis.MessageLevel.Warning, 0)
            elif self.iface is not None:
                self.iface.messageBar().pushSuccess(APP_NAME, tr("The automatic copy was restored. Save the "
                                                                 "project to keep it."))
        return ok
