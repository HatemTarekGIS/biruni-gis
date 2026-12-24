"""Deleted Fields: the copies of the values of deleted fields, kept for a month; bring a field back, open its values
as a table, or delete the copy. Opened from Table tools, for the layer being worked on."""
import time

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QApplication, QCheckBox, QFrame, QScrollArea, QVBoxLayout, QWidget

from .. import column_keep as ck
from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit.banner import Banner
from . import ask
from .base import Finding, KitDialog, button, iso, label, names_text, path_text

BACK, TABLE, DELETE = "back", "table", "delete"


class ColumnCopiesDialog(KitDialog):
    """``ColumnCopiesDialog(plugin, layer=None)``: the copies of ``layer`` (all copies without one). ``rows`` are
    the Finding rows shown; ``copies`` what they stand for."""

    def __init__(self, plugin, layer=None, parent=None):
        super().__init__(plugin, "BiruniColumnCopies", tr("Deleted fields"), "arrow-back-up", "", parent, width=640)
        self.layer = layer
        self.copies, self.rows = [], []
        self.resize(720, 480)
        self.hint(tr("Values of fields deleted in the last {d} days. They stay on this computer only and are never "
                     "sent or backed up. Delete a copy if the field held private data.").format(d=ck.KEEP_DAYS))
        self.keep_box = QCheckBox(tr("Keep a copy when a field is deleted"))
        self.keep_box.setChecked(ck.enabled())
        self.keep_box.toggled.connect(self._keep_toggled)
        self.body.addWidget(self.keep_box)
        self.note = Banner("info", "")
        self.note.setVisible(False)
        self.body.addWidget(self.note)
        self.empty = label(tr("No deleted field is kept on this computer."), "Hint")
        self.body.addWidget(self.empty)
        self.out = QWidget()
        self.out.setObjectName("PlainBody")
        self.out_lay = QVBoxLayout(self.out)
        self.out_lay.setContentsMargins(0, 0, 0, 0)
        self.out_lay.setSpacing(0)
        self.out_lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.out)
        self.scroll = scroll
        self.body.addWidget(scroll, 1)
        self.delete_all_btn = button(tr("Delete all"), "Secondary", self._delete_all)
        self.foot(start=[self.delete_all_btn], end=[button(tr("Close"), "Secondary", self.close)])
        self.finish()
        self.refresh()

    # ---- the list ------------------------------------------------------------------------------------------------
    def refresh(self):
        while self.out_lay.count() > 1:
            w = self.out_lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        mine = ck.ident(self.layer) if self.layer is not None else None
        self.copies = [c for c in ck.list_copies() if mine is None or c.source == mine]
        self.rows = []
        for c in self.copies:
            when = fmt.date(time.strftime("%Y-%m-%d", time.localtime(c.time)))
            caption = tr("{n} rows").format(n=fmt.count(c.rows)) + "  |  " + when
            row = Finding(c.path, "info", names_text(c.names, 4), iso(c.layer), tr("Bring it back"), caption)
            row.activated.connect(self._back)
            for text, act in ((tr("Open as a table"), TABLE), (tr("Delete"), DELETE)):
                b = button(text, "Secondary", self._extra)
                b.setProperty("copy", c.path)
                b.setProperty("act", act)
                row.layout().addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
            self.rows.append(row)
            self.out_lay.insertWidget(self.out_lay.count() - 1, row)
        self.empty.setVisible(not self.copies)
        self.delete_all_btn.setEnabled(bool(self.copies))
        self.scroll.setVisible(bool(self.copies))
        self.scroll.setMinimumHeight(min(3, len(self.copies)) * 78)     # up to three rows are seen whole
        self.fit()

    def _find(self, path):
        return next((c for c in self.copies if c.path == path), None)

    def _say(self, kind, text):
        self.note.set_kind(kind)
        self.note.set_text(text)
        self.note.setVisible(True)

    def _keep_toggled(self, on):
        ck.set_enabled(on)

    # ---- the actions ---------------------------------------------------------------------------------------------
    def _back(self, path):
        copy = self._find(path)
        if copy is None:
            return
        layer = self.layer if self.layer is not None and ck.ident(self.layer) == copy.source else ck.layer_of(copy)
        if layer is None:
            self._say("warning", tr("The layer of this copy is not in the project: {p}").format(
                p=path_text(copy.source.split("|")[0])))
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            report = ck.restore(copy, layer)
        except RuntimeError as e:
            self._say("warning", str(e))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()
        self._say("success", ck.message_back(report, layer.name()) + " "
                  + tr("Only the values and the type come back, not the alias or the form settings."))

    def _extra(self, _checked=False):
        b = self.sender()
        copy = self._find(b.property("copy")) if b is not None else None
        if copy is None:
            return
        if b.property("act") == DELETE:
            if not ask.confirm(self, tr("Delete this copy of deleted fields?"),
                               tr("The values of these fields cannot be brought back afterwards."), tr("Delete"),
                               kind="warning", plugin=self.plugin):
                return
            ck.delete_copy(copy)
            self.refresh()
            return
        try:
            lyr = ck.table_layer(copy)
        except Exception as e:  # noqa: BLE001
            self._say("warning", tr("It could not be done: {e}").format(e=e))
            return
        QgsProject.instance().addMapLayer(lyr)
        try:
            self.plugin.iface.showAttributeTable(lyr)
        except AttributeError:
            pass

    def _delete_all(self, _checked=False):
        if not self.copies:
            return
        if not ask.confirm(self, tr("Delete all the copies of deleted fields?"),
                           tr("The values of these fields cannot be brought back afterwards."), tr("Delete all"),
                           kind="warning", plugin=self.plugin):
            return
        for c in self.copies:
            ck.delete_copy(c)
        self.refresh()


def open_copies(plugin, layer=None):
    from ..ui_kit.dialogs import run_dialog

    run_dialog(ColumnCopiesDialog(plugin, layer))
