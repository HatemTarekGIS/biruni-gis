"""Who Is Using This File?  A window that stays open beside the map, so the advice it gives (remove the layer, close the
file in the other program) can be followed while it waits; it looks again by itself when a layer leaves the map."""
import os

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QSizePolicy,
                                 QVBoxLayout, QWidget)

from .. import file_locks as fl
from ..i18n import tr
from ..ui_kit import fmt, safe
from ..ui_kit.banner import Banner
from ..ui_kit.jobs import JobRunner
from ..ui_kit.states import StateStack
from ..version import APP_NAME
from .base import Finding, KitDialog, button, iso, label, path_text


def _check_work(args, feedback):
    """Worker: who holds the file. The Restart Manager and the disk scans run here, never in the window."""
    return fl.who_is_using(args[0])


def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class LocksWindow(KitDialog):
    """``LocksWindow(plugin, path)``; ``check()`` looks, ``rows()`` are what it found, ``summary`` says it in one line."""

    def __init__(self, plugin, path=None, parent=None):
        super().__init__(plugin, "BiruniLocks", tr("Who is using this file?"), "lock-search", "", parent, width=600)
        self.resize(660, 520)
        self._report = None
        self.hint(tr("Choose a file or a layer. Biruni shows which programs hold it open and what to do about each. "
                     "Biruni never closes other programs for you: close the file there, then press Check."))
        row = QHBoxLayout()
        self.path = QLineEdit(path or self._active_layer_path())
        self.path.setPlaceholderText(tr("A file, a layer or a .gdb folder"))
        self.path.returnPressed.connect(self.check)
        row.addWidget(self.path, 1)
        row.addWidget(button(tr("Browse…"), "Secondary", self._browse))
        self.body.addLayout(row)
        row = QHBoxLayout()
        self.layers = QComboBox()
        self.layers.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layers.setMinimumContentsLength(16)
        self.layers.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.layers.activated.connect(self._layer_chosen)
        row.addWidget(self.layers, 1)
        self.go = button(tr("Check"), "Primary", self.check)
        row.addWidget(self.go)
        self.body.addLayout(row)

        self.stack = StateStack()
        self.stack.cancel.connect(self._cancel)
        self.stack.retry.connect(self.check)
        self.out = QWidget()
        self.out.setObjectName("PlainBody")
        self.out_lay = QVBoxLayout(self.out)
        self.out_lay.setContentsMargins(0, 0, 0, 0)
        self.out_lay.setSpacing(8)
        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.out)
        self.stack.set_content(scroll)
        self.body.addWidget(self.stack, 1)
        self.summary = None
        self.found = []

        self.foot(end=[button(tr("Close"), "Secondary", self.close)])
        self._jobs = JobRunner(self, 0)
        self._jobs.done.connect(self._checked)
        self._jobs.failed.connect(self._failed)
        self._later = safe.Deferred(self)
        prj = QgsProject.instance()
        self._conns.connect(prj.layersRemoved, self._layers_changed)
        self._conns.connect(prj.layersAdded, self._layers_changed)
        self._fill_layers()
        self.finish()
        self.check()

    def stopped(self):
        self._later.teardown()

    def forget(self, _result=0):
        """The window was closed: the plugin makes a new one next time."""
        if getattr(self.plugin, "_locks_window", None) is self:
            self.plugin._locks_window = None

    # ---- what to look at -----------------------------------------------------------------------------------------
    def _active_layer_path(self):
        try:
            lyr = self.plugin.iface.activeLayer()
        except Exception:  # noqa: BLE001
            return ""
        return (fl.layer_path(lyr) or "") if lyr else ""

    def _fill_layers(self):
        """The layers of the map that sit in a file or a folder: their names, and their paths as the data."""
        self.layers.clear()
        self.layers.addItem(tr("Choose a layer of the map…"), "")
        for lyr in QgsProject.instance().mapLayers().values():
            p = fl.layer_path(lyr)
            if p:
                self.layers.addItem(lyr.name(), p)
                self.layers.setItemData(self.layers.count() - 1, p, Qt.ItemDataRole.ToolTipRole)
        self.layers.setEnabled(self.layers.count() > 1)

    def _layer_chosen(self, index):
        p = self.layers.itemData(index)
        if p:
            self.path.setText(p)
            self.check()

    def _browse(self, _checked=False):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose the file"), self.path.text())
        if path:
            self.path.setText(path)
            self.check()

    def _layers_changed(self, *_):
        """A layer came or left. The list is made again; a layer that left may be what held the file."""
        self._fill_layers()
        if self.path.text().strip() and self._report is not None:
            self._later.call("check", delay_ms=500)

    # ---- looking ---------------------------------------------------------------------------------------------------
    def check(self, _checked=False):
        path = self.path.text().strip()
        if not path:
            self._report = None
            self.stack.show_empty("lock-search", tr("Which file?"),
                                  tr("Choose a file, or a layer of the map, to see who is using it."))
            return
        self.stack.show_loading(tr("Checking…"))
        self._jobs.submit(_check_work, (path,))

    def _cancel(self):
        self._jobs.cancel()
        self.stack.show_content()

    def _failed(self, _gen, text):
        self.stack.show_error(tr("Windows could not tell which programs use the file.") + " " + text)

    def _layers_using(self, files):
        """Ids of the layers of the map whose data is one of ``files``."""
        files = {os.path.normcase(os.path.abspath(f)) for f in files}
        out = []
        for lid, lyr in QgsProject.instance().mapLayers().items():
            p = fl.layer_path(lyr)
            if p and os.path.normcase(os.path.abspath(p)) in files:
                out.append(lid)
        return out

    def _checked(self, _gen, rep):
        self._report = rep
        while self.out_lay.count():
            w = self.out_lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.found = []
        if not rep["files"] and not rep["lock_files"]:
            self.stack.show_empty("file-search", tr("The file was not found."), "")
            return
        procs = list(rep["processes"] or [])
        procs.sort(key=_mine_first)
        held = len(procs) + len(rep["lock_files"])
        ids = self._layers_using(rep["files"])
        if rep["processes"] is None and not rep["lock_files"]:
            self.summary = Banner("info", tr("Windows could not tell which programs use the file."))
        elif not held:
            self.summary = Banner("success", tr("No program has the file open now. If it still fails, the folder may "
                                                "be read-only or a sync program may be busy."))
        else:
            self.summary = Banner("warning", tr("Programs holding this file: {n}").format(n=fmt.count(held)))
        self.out_lay.addWidget(self.summary)
        for p in procs:
            name = iso(p["app"] or p["name"] or "?")
            if p["is_self"]:
                name = f"{iso(APP_NAME)} ({tr('this window')})"
            caption = f"{fl.kind_label(p['kind'])}, " + tr("Process number: {pid}").format(pid=fmt.isolate(str(p["pid"])))
            act = tr("Select the layer in the map") if p["is_self"] and ids else ""
            row = Finding(f"layer:{ids[0]}" if act else "", "warn", name, fl.advice_for(p), act, caption,
                          tip=tr("Attention"))
            row.setToolTip(p["exe"])
            row.activated.connect(self._act)
            self.found.append(row)
            self.out_lay.addWidget(row)
        for lk in rep["lock_files"]:
            who = (" " + tr("by {who}").format(who=iso(lk["who"]))) if lk["who"] else ""
            row = Finding("", "warn", iso(lk["program"] or tr("Database")), fl.lock_advice(lk),
                          caption=tr("lock file") + ": " + iso(os.path.basename(lk["path"])) + who,
                          tip=tr("Attention"))
            row.setToolTip(path_text(lk["path"]))
            self.found.append(row)
            self.out_lay.addWidget(row)
        self.out_lay.addStretch(1)
        self.stack.show_content()
        self.refresh_theme()

    def _act(self, key):
        if key.startswith("layer:"):
            lyr = safe.layer(key[6:])
            if lyr is not None:
                try:
                    self.plugin.iface.setActiveLayer(lyr)
                except Exception:  # noqa: BLE001 - a plugin without a map window (tests)
                    pass
            del lyr

    def rows(self):
        """The rows of the answer, in the order they are shown."""
        return list(self.found)


def _mine_first(p):
    return 0 if p["is_self"] else 1


def open_window(plugin, path=None):
    """The one window of a plugin: made once, brought forward the next times. It does not block."""
    win = getattr(plugin, "_locks_window", None)
    if win is not None and safe.alive(win):
        if path:
            win.path.setText(path)
            win.check()
        win.refresh_theme()
        win.show()
        win.raise_()
        win.activateWindow()
        return win
    win = LocksWindow(plugin, path)
    win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    try:
        plugin._locks_window = win
    except AttributeError:
        pass
    win.finished.connect(win.forget)
    win.show()
    return win
