"""The Diwan panel: turn a GeoPackage into a Diwan, see the history of the selected feature (and put an old version
back as an ordinary, undoable edit), the layer as it was at any moment, and the round trip through other formats
(export with the identities, bring the edited copy back)."""
import base64
import datetime as dt
import json
import logging
import os

from qgis.core import QgsFeature, QgsFeedback, QgsGeometry, QgsProject, QgsSettings, QgsVectorLayer, QgsWkbTypes
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import QByteArray, QDateTime, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QDateTimeEdit, QDockWidget, QFileDialog, QHBoxLayout,
                                 QFrame, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox, QProgressDialog,
                                 QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import background, merge3, theme, widgets
from ..i18n import is_rtl, tr
from ..merge3 import doors, ticket
from ..merge3.ui import mapview, words
from ..merge3.ui.cards import QuestionList, said
from ..merge3.ui.record import OutCopies
from ..project_ui.base import iso
from ..share.columns import marked, marks, set_marks
from ..ui_kit import fmt
from ..version import APP_NAME
from . import branch, live
from .store import Diwan, DiwanError, wkb_of
from ..safe_text import bar_text
from ..safe_text import shown as safe_shown

_DOCK = {}
ROLE = Qt.ItemDataRole.UserRole
FORMATS = [("Shapefile (*.shp)", ".shp"), ("GeoJSON (*.geojson)", ".geojson"), ("GeoPackage (*.gpkg)", ".gpkg"),
           ("KML (*.kml)", ".kml"), ("CSV (*.csv)", ".csv"),
           ("File geodatabase (*.gdb)", ".gdb"), ("FlatGeobuf (*.fgb)", ".fgb")]
EXCEL = ("Excel (*.xlsx)", ".xlsx")          # written and read by the merge engine only
_log = logging.getLogger("biruni.merge3")


def how_words(how):
    if how == "initial":
        return tr("first version")
    if how == "biruni":
        return tr("saved in Biruni")
    if how == "external":
        return tr("changed in another program")
    if how == "restore":
        return tr("an older version put back")
    if how == "import:undo":
        return tr("a return taken back")
    if how.startswith("import:"):
        return tr("brought back from {f}").format(f=how.split(":", 1)[1])
    return how


def plain_value(v):
    """A value of a stored version as a layer takes it (binary values are kept as base64)."""
    if isinstance(v, dict) and "base64" in v:
        return QByteArray(base64.b64decode(v["base64"]))
    return v


def error_words(e):
    if isinstance(e, DiwanError):
        return tr(e.text).format(**e.values) if e.values else tr(e.text)
    return str(e)


def op_words(op):
    return {"add": tr("added"), "change": tr("changed"), "delete": tr("deleted")}.get(op, op)


def local_time(at):
    try:
        t = dt.datetime.strptime(at[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone()
        return t.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return at


class _Scroll(QScrollArea):
    """Scrolls down only: the panel is never narrower than its content, as it was before it scrolled."""

    def __init__(self):
        super().__init__()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def minimumSizeHint(self):  # noqa: N802
        size = super().minimumSizeHint()
        if self.widget() is not None:
            size.setWidth(self.widget().minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width())
        return size


class DiwanDock(QDockWidget):
    def __init__(self, plugin):
        super().__init__(tr("Diwan"))
        self.plugin = plugin
        self.iface = plugin.iface
        self.setObjectName("BiruniDiwan")
        w = QWidget()
        v = QVBoxLayout(w)
        self.state = QLabel()
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self.enable_btn = QPushButton(tr("Turn on the Diwan for this file"))
        self.enable_btn.setToolTip(tr("Every feature gets a permanent identity and its history is kept inside the "
                                      "file. The file stays a GeoPackage that every program opens and edits."))
        self.enable_btn.clicked.connect(self.enable)
        v.addWidget(self.enable_btn)

        v.addWidget(QLabel("<b>" + tr("History of the selected feature") + "</b>"))
        self.versions = QListWidget()
        self.versions.currentItemChanged.connect(self._show_version)
        v.addWidget(self.versions, 1)
        self.restore_btn = QPushButton(tr("Put this version back"))
        self.restore_btn.setToolTip(tr("As an ordinary edit of the layer: undo it with Ctrl+Z, save it to keep it."))
        self.restore_btn.clicked.connect(self.restore)
        v.addWidget(self.restore_btn)

        v.addWidget(QLabel("<b>" + tr("Deleted features") + "</b>"))
        self.deleted_list = QListWidget()
        self.deleted_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.deleted_list.setMaximumHeight(130)
        self.deleted_list.itemSelectionChanged.connect(self._on_deleted_selection)
        v.addWidget(self.deleted_list)
        self.undelete_btn = QPushButton(tr("Restore deleted feature(s)"))
        self.undelete_btn.setToolTip(tr("Brings the chosen deleted features back as an ordinary undoable edit: "
                                        "undo with Ctrl+Z, save to keep them."))
        self.undelete_btn.setEnabled(False)
        self.undelete_btn.clicked.connect(lambda: self.restore_deleted())
        v.addWidget(self.undelete_btn)

        v.addWidget(QLabel("<b>" + tr("The layer as it was") + "</b>"))
        row = QHBoxLayout()
        self.when = QDateTimeEdit(QDateTime.currentDateTime())
        self.when.setCalendarPopup(True)
        self.when.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # before the format: Qt reverses sections if RTL
        self.when.setDisplayFormat("yyyy-MM-dd HH:mm")
        row.addWidget(self.when, 1)
        past = QPushButton(tr("Show the layer at this time"))
        past.clicked.connect(self.show_past)
        row.addWidget(past)
        v.addLayout(row)

        v.addWidget(QLabel("<b>" + tr("Branches") + "</b>"))
        self.branch_state = QLabel()
        self.branch_state.setWordWrap(True)
        v.addWidget(self.branch_state)
        row = QHBoxLayout()
        self.branch_btn = QPushButton(tr("Make a branch…"))
        self.branch_btn.setToolTip(tr("A copy for a field laptop or a colleague. Both sides go on working; one sync "
                                      "brings each side the other's work."))
        self.branch_btn.clicked.connect(self.make_branch)
        self.sync_btn = QPushButton(tr("Sync with a branch…"))
        self.sync_btn.clicked.connect(self.sync)
        row.addWidget(self.branch_btn)
        row.addWidget(self.sync_btn)
        v.addLayout(row)
        self.conflict_list = QListWidget()
        self.conflict_list.setMaximumHeight(110)
        v.addWidget(self.conflict_list)
        self.branch_hint = QLabel()
        self.branch_hint.setObjectName("BranchHint")
        self.branch_hint.setWordWrap(True)
        v.addWidget(self.branch_hint)
        self.branch_cards = QuestionList()         # the engine's questions, in place of the list and two buttons
        self.branch_cards.decided.connect(self._branch_decided)
        self.branch_cards.picked.connect(self._branch_picked)
        v.addWidget(self.branch_cards)
        self.branch_cards.hide()
        self.branch_hint.hide()
        row = QHBoxLayout()
        self.take_other = QPushButton(tr("Use the branch's value"))
        self.take_other.clicked.connect(lambda: self.resolve(True))
        self.keep_mine = QPushButton(tr("Keep this file's value"))
        self.keep_mine.clicked.connect(lambda: self.resolve(False))
        row.addWidget(self.take_other)
        row.addWidget(self.keep_mine)
        v.addLayout(row)

        v.addWidget(QLabel("<b>" + tr("Other formats") + "</b>"))
        row = QHBoxLayout()
        exp = QPushButton(tr("Export with identities…"))
        exp.setToolTip(tr("Any format; each feature carries its identity, so the edited copy can come back."))
        exp.clicked.connect(self.export)
        back = QPushButton(tr("Bring back an edited copy…"))
        back.clicked.connect(self.bring_back)
        row.addWidget(exp)
        row.addWidget(back)
        v.addLayout(row)
        returns = QPushButton(tr("What came back"))
        returns.setToolTip(tr("The copies that were brought back: who, when, what is still open, and Undo."))
        returns.clicked.connect(self.open_returns)
        v.addWidget(returns)
        self.waiting_button = QPushButton()
        self.waiting_button.clicked.connect(self.open_returns)
        self.waiting_button.hide()
        v.addWidget(self.waiting_button)
        self.out_copies = OutCopies()
        self.out_copies.forget.connect(self.forget_copy)
        self.out_copies.hide()
        v.addWidget(self.out_copies)
        self._columns_found = None      # (main file, branch file, what is on one side only) of the last sync
        self.merge_window = self.record_window = None
        self._conflicts = {}
        self._shapes = None
        scroll = _Scroll()
        scroll.setObjectName("DiwanScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(w)
        scroll.viewport().setAutoFillBackground(False)
        w.setAutoFillBackground(False)
        self.setWidget(scroll)

        self.band = QgsRubberBand(self.iface.mapCanvas()) if self.iface is not None else None
        if self.band is not None:
            self.band.setStrokeColor(QColor(200, 120, 0))
            self.band.setFillColor(QColor(200, 120, 0, 50))
            self.band.setWidth(3)
        self._layer = None
        if self.iface is not None:
            self.iface.currentLayerChanged.connect(self.refresh)
        self.refresh_theme()
        self.refresh()

    def refresh_theme(self):
        tm = getattr(self.plugin, "theme", None) if self.plugin is not None else None
        if tm is not None and hasattr(tm, "tokens"):
            tok = tm.tokens()
        else:
            mode = QgsSettings().value(theme.SETTING, "system")
            tok = theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]
        self.setStyleSheet(widgets.panel_qss(tok, "BiruniDiwan"))
        widgets.rtl_labels(self)

    # -- what is selected --
    def layer(self):
        lyr = self.iface.activeLayer() if self.iface is not None else None
        return lyr if isinstance(lyr, QgsVectorLayer) else None

    def refresh(self, *_):
        lyr = self.layer()
        if self._layer is not None and self._layer is not lyr:
            try:
                self._layer.selectionChanged.disconnect(self._fill_versions)
            except (TypeError, RuntimeError):
                pass
        if lyr is not None and lyr is not self._layer:
            lyr.selectionChanged.connect(self._fill_versions)
            lyr.willBeDeleted.connect(self._forget)   # never touch a deleted layer (closing the project)
        self._layer = lyr
        path, table = live.source_of(lyr) if lyr is not None else (None, None)
        found = live.diwan_of(lyr) if lyr is not None else None
        if lyr is None:
            self.state.setText(tr("Choose a layer in the Layers panel."))
        elif path is None:
            self.state.setText(safe_shown(tr("The Diwan keeps GeoPackage layers. Save “{l}” to a GeoPackage first.").format(
                l=iso(lyr.name()))))
        elif found is None:
            self.state.setText(tr("“{f}” is an ordinary GeoPackage.").format(f=iso(os.path.basename(path))))
        else:
            with Diwan(path) as d:
                n = len(d.ids(found[1]))
                last = d.changes(found[1], limit=1)
            text = tr("“{l}” is kept in a Diwan: {n} features with their history.").format(
                l=iso(lyr.name()), n=n)
            if last:
                text += " " + tr("Last change: {t}, {how}.").format(t=local_time(last[0]["at"]),
                                                                    how=how_words(last[0]["how"]))
            self.state.setText(safe_shown(text))
            live.watch(lyr)
        self.enable_btn.setVisible(path is not None and found is None)
        self._fill_branches(found)
        self._fill_out(found)
        self._fill_waiting(found)
        self._fill_versions()
        self._fill_deleted(found)

    def _forget(self):
        if self._layer is not None:
            try:
                self._layer.selectionChanged.disconnect(self._fill_versions)
            except (TypeError, RuntimeError):
                pass
        self._layer = None

    def _fill_versions(self, *_):
        self.versions.clear()
        self.restore_btn.setEnabled(False)
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None or lyr.selectedFeatureCount() != 1:
            if found is not None:
                self.versions.addItem(tr("Select one feature to see its history."))
            return
        fid = lyr.selectedFeatureIds()[0]
        with Diwan(found[0]) as d:
            uid = d.uid_of(found[1], fid)
            hist = d.history(found[1], uid) if uid else []
        if not hist:
            self.versions.addItem(tr("This feature is not saved yet."))
            return
        for h in reversed(hist):
            text = f"{local_time(h['at'])} · {op_words(h['op'])} · {how_words(h['how'])}"
            if h["who"]:
                text += f" · {h['who']}"
            it = QListWidgetItem(text)
            it.setData(ROLE, h)
            self.versions.addItem(it)

    def _show_version(self, item, _prev=None):
        h = item.data(ROLE) if item is not None else None
        self.restore_btn.setEnabled(bool(h) and h["op"] != "delete" and item is not self.versions.item(0))
        if self.band is None:
            return
        self.band.reset()
        if not h or not h.get("geom"):
            return
        g = QgsGeometry()
        g.fromWkb(wkb_of(h["geom"]))
        self.band.setToGeometry(g, self.layer())

    # -- actions --
    def enable(self):
        lyr = self.layer()
        path, _table = live.source_of(lyr)
        if not path:
            return
        r = QMessageBox.question(self, tr("Diwan"), tr("Turn on the Diwan for “{f}”? Every layer of the file gets "
                                                       "its features' identities and keeps their history from "
                                                       "now on.").format(f=os.path.basename(path)))
        if r != QMessageBox.StandardButton.Yes:
            return
        try:
            with Diwan(path) as d:
                n = d.enable(who=live.who())
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.iface.messageBar().pushSuccess(APP_NAME, tr("The Diwan is on: {n} features registered.").format(n=n))
        self.refresh()

    def _fill_deleted(self, found):
        self.deleted_list.clear()
        self.undelete_btn.setEnabled(False)
        if found is None:
            return
        with Diwan(found[0]) as d:
            deleted = d.deleted_features(found[1])
        if not deleted:
            self.deleted_list.addItem(tr("No deleted features."))
            return
        for item in deleted:
            label = f"{local_time(item['deleted_at'])}"
            if item["summary"]:
                label += f" · {item['summary']}"
            if item["deleted_who"]:
                label += f" · {item['deleted_who']}"
            it = QListWidgetItem(label)
            it.setData(ROLE, item)
            self.deleted_list.addItem(it)

    def _on_deleted_selection(self):
        chosen = [it.data(ROLE) for it in self.deleted_list.selectedItems() if it.data(ROLE)]
        self.undelete_btn.setEnabled(bool(chosen))
        if self.band is None:
            return
        self.band.reset()
        if not chosen or self.layer() is None:
            return
        geom = None
        for item in chosen:
            if not item.get("geom"):
                continue
            g = QgsGeometry()
            g.fromWkb(wkb_of(item["geom"]))
            if not g.isNull():
                geom = g if geom is None else geom.combine(g)
        if geom is not None and not geom.isNull():
            self.band.setToGeometry(geom, self.layer())

    def restore_deleted(self, items=None, layer=None):
        """Restore the chosen deleted features as an ordinary undoable edit on the layer."""
        lyr = layer if layer is not None else self.layer()
        chosen = list(items) if items is not None else [
            it.data(ROLE) for it in self.deleted_list.selectedItems() if it.data(ROLE)]
        if not chosen or lyr is None:
            return 0
        if not lyr.isEditable() and not lyr.startEditing():
            QMessageBox.warning(self, APP_NAME, tr("The layer cannot be edited."))
            return 0
        fields = lyr.fields()
        pk = set(lyr.primaryKeyAttributes())
        lyr.beginEditCommand(tr("Restore {n} deleted feature(s)").format(n=len(chosen)))
        added = 0
        for item in chosen:
            f = QgsFeature(fields)
            if lyr.isSpatial() and item.get("geom"):
                g = QgsGeometry()
                g.fromWkb(wkb_of(item["geom"]))
                if not g.isNull():
                    f.setGeometry(g)
            for name, value in (item.get("attrs") or {}).items():
                idx = fields.indexOf(name)
                if idx < 0 or idx in pk:
                    continue
                f.setAttribute(idx, plain_value(value))
            if lyr.addFeature(f):
                added += 1
        if added:
            lyr.endEditCommand()
            lyr.triggerRepaint()
            if self.band is not None:
                self.band.reset()
            if self.iface is not None:
                self.iface.messageBar().pushInfo(
                    APP_NAME, tr("{n} deleted feature(s) restored as an edit: save the layer to keep them, or undo "
                                 "with Ctrl+Z.").format(n=added))
        else:
            lyr.destroyEditCommand()
            if self.iface is not None:
                self.iface.messageBar().pushWarning(APP_NAME, tr("The deleted features could not be restored."))
        return added

    def restore(self):
        """The chosen version becomes an edit of the layer (undoable, not saved yet)."""
        item = self.versions.currentItem()
        h = item.data(ROLE) if item is not None else None
        lyr = self.layer()
        if not h or lyr is None or lyr.selectedFeatureCount() != 1:
            return
        fid = lyr.selectedFeatureIds()[0]
        if not lyr.isEditable() and not lyr.startEditing():
            QMessageBox.warning(self, APP_NAME, tr("The layer cannot be edited."))
            return
        g = QgsGeometry()
        g.fromWkb(wkb_of(h["geom"]))
        lyr.beginEditCommand(tr("Put back the version of {t}").format(t=local_time(h["at"])))
        lyr.changeGeometry(fid, g)
        fields = lyr.fields()
        for name, value in (h["attrs"] or {}).items():
            i = fields.indexOf(name)
            value = plain_value(value)
            if i >= 0 and lyr.getFeature(fid).attribute(i) != value:
                lyr.changeAttributeValue(fid, i, value)
        lyr.endEditCommand()
        lyr.triggerRepaint()
        self.iface.messageBar().pushInfo(APP_NAME, tr("The old version is back as an edit: save the layer to keep "
                                                      "it, or undo it."))

    def show_past(self):
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None:
            return
        when = self.when.dateTime().toUTC().toString("yyyy-MM-ddTHH:mm:ss.zzzZ")
        with Diwan(found[0]) as d:
            past = d.state_at(found[1], when)
        label = self.when.dateTime().toString("yyyy-MM-dd HH:mm")
        mem = QgsVectorLayer(QgsWkbTypes.displayString(lyr.wkbType()),
                             tr("{l} as it was on {t}").format(l=lyr.name(), t=label), "memory")
        mem.setCrs(lyr.crs())           # a custom system has no code to write in the address
        mem.dataProvider().addAttributes(list(lyr.fields()))
        mem.updateFields()
        feats = []
        for state in past.values():
            f = QgsFeature(mem.fields())
            g = QgsGeometry()
            g.fromWkb(wkb_of(state["geom"]))
            f.setGeometry(g)
            for name, value in state["attrs"].items():
                i = mem.fields().indexOf(name)
                if i >= 0:
                    f.setAttribute(i, plain_value(value))
            feats.append(f)
        mem.dataProvider().addFeatures(feats)
        set_marks(mem, marks(lyr))      # the past of a layer keeps its personal marks
        mem.setReadOnly(True)
        QgsProject.instance().addMapLayer(mem)
        self.iface.messageBar().pushInfo(APP_NAME, bar_text(tr("{n} features as they were on {t} (a read-only layer).").format(
            n=len(feats), t=label)))

    def export(self):
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None:
            return
        engine = merge3.enabled("diwan")
        formats = FORMATS + [EXCEL] if engine else FORMATS
        path, _f = QFileDialog.getSaveFileName(self, tr("Export with identities"), lyr.name(),
                                               ";;".join(tr(f) for f, _e in formats))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".shp"
        private = marked(lyr)
        files = [c for c in Diwan.no_room(lyr, path) if c not in private]
        leave = set(private) | set(files)

        def previous():
            with Diwan(found[0]) as d:
                return d.export(found[1], path, leave_out=leave)

        def told(n, error):
            if error is not None:
                QMessageBox.warning(self, APP_NAME, safe_shown(error_words(error)))
                return
            text = tr("{n} features exported with their identities to {f}.").format(
                n=n, f=fmt.isolate(os.path.basename(path)))
            if private:
                text += " " + tr("Left out, marked personal: {c}.").format(
                    c=", ".join(fmt.isolate(c) for c in sorted(private)))
            if files:
                text += " " + tr("Left out, this format holds no files or pictures: {c}.").format(
                    c=", ".join(iso(c) for c in sorted(files)))
            self.iface.messageBar().pushSuccess(APP_NAME, bar_text(text))
            self.refresh()

        if not engine:
            try:
                n = previous()
            except (DiwanError, RuntimeError) as e:
                told(0, e)
                return
            told(n, None)
            return
        to, ok = QInputDialog.getText(self, tr("Export with identities"), tr("Who is this copy for? (optional)"))
        if not ok:
            return
        who, feedback = live.who(), QgsFeedback()
        waiting = QProgressDialog(tr("Writing the copy…"), tr("Cancel"), 0, 0, self.iface.mainWindow())
        waiting.setWindowModality(Qt.WindowModality.ApplicationModal)
        waiting.setMinimumDuration(400)
        waiting.canceled.connect(feedback.cancel)

        def work():
            from ..merge3.roads import diwan_road

            return diwan_road.export(found[0], found[1], path, leave_out=leave, to=to.strip(), by=who,
                                     feedback=feedback)

        def done(n, error):
            stopped = feedback.isCanceled()
            waiting.canceled.disconnect()
            waiting.close()
            waiting.deleteLater()
            if error is None or stopped or isinstance(error, (DiwanError, merge3.Refused)):
                told(n, error)
                return
            _log.error("merge3: the export failed: %r", error)
            merge3.planning_failed("diwan")
            background.run(previous, told)

        background.run(work, done)

    def bring_back(self):
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None:
            return
        if lyr.isEditable() and lyr.isModified():
            QMessageBox.information(self, APP_NAME, safe_shown(tr("Save or discard the edits of “{l}” first.").format(l=lyr.name())))
            return
        engine = merge3.enabled("diwan")
        formats = FORMATS + [EXCEL] if engine else FORMATS
        patterns = ";;".join(tr(f) for f, _e in formats)
        if not engine:          # the engine opens only the kinds it can check
            patterns += ";;" + tr("All files (*)")
        path, _f = QFileDialog.getOpenFileName(self, tr("Bring back an edited copy"), "", patterns)
        if not path:
            return
        if engine:
            self._bring_engine(lyr, found, path)
        else:
            self._bring_here(lyr, found, path)

    def _bring_engine(self, lyr, found, path):
        """The merge window: what will be applied, what needs a decision, then one button."""
        layer_id, name = lyr.id(), lyr.name()

        def unsaved():
            for other in QgsProject.instance().mapLayers().values():
                if live.source_of(other)[0] == found[0] and other.isEditable() and other.isModified():
                    return tr("Save or discard the edits of “{l}” first.").format(l=other.name())
            return ""

        def old():
            layer = QgsProject.instance().mapLayer(layer_id)
            if layer is not None:
                self._bring_here(layer, found, path)

        def applied(_result):
            self._reload(found[0])
            self.refresh()          # what still waits, and the copies that are out

        try:
            self.merge_window = doors.diwan_return(self.plugin, found[0], found[1], path, layer_id, name, live.who(),
                                                   old, applied, unsaved)
        except Exception:  # noqa: BLE001 - a slot: the previous way still works
            _log.exception("merge3: the merge window could not be opened")
            merge3.planning_failed("diwan")
            old()

    def _reload(self, *paths):
        for layer in list(QgsProject.instance().mapLayers().values()):
            if live.source_of(layer)[0] in paths:
                layer.reload()
                layer.updateFields()
                layer.triggerRepaint()
        self.refresh()

    def _bring_here(self, lyr, found, path):
        """The previous way: one question with counts."""
        name = live.who()

        def work():
            with Diwan(found[0]) as d:
                return d.plan_bring_back(found[1], path)

        def planned(plan, error):
            if error is not None:
                QMessageBox.warning(self, APP_NAME, error_words(error))
                return
            if not (plan.sets or plan.adds or plan.dels):
                QMessageBox.information(self, APP_NAME, tr("The copy has no changes. Nothing was changed."))
                return
            delete = self.confirm_return(plan)
            if delete is None:
                return
            if lyr.isEditable() and lyr.isModified():
                QMessageBox.information(self, APP_NAME, safe_shown(tr("Save or discard the edits of “{l}” first.").format(
                    l=lyr.name())))
                return

            def write():
                with Diwan(found[0]) as d:
                    return d.apply_bring_back(plan, name, delete)

            background.run(write, done)

        def done(counts, error):
            if error is not None:
                QMessageBox.warning(self, APP_NAME, error_words(error))
                return
            lyr.reload()
            lyr.triggerRepaint()
            text = tr("The copy is back: {c} changed, {a} added, {d} deleted, {s} unchanged - each recorded in the "
                      "history.").format(c=counts["change"], a=counts["add"], d=counts["delete"], s=counts["same"])
            if counts.get("backup"):
                text += " " + tr("The file as it was is kept beside it: {f}.").format(
                    f=fmt.isolate(os.path.basename(counts["backup"])))
            self.iface.messageBar().pushSuccess(APP_NAME, bar_text(text))
            self.refresh()

        background.run(work, planned)

    # -- what went out and what came back --
    def open_returns(self):
        try:
            self.record_window = doors.open_returns(self.plugin)
            if self.record_window is not None:
                then = self.record_window.facts.get("applied")

                def applied(result):
                    if callable(then):
                        then(result)
                    self.refresh()      # the count of waiting questions follows the answers

                self.record_window.facts["applied"] = applied
        except Exception:  # noqa: BLE001 - a slot
            _log.exception("merge3: the record could not be opened")
            QMessageBox.warning(self, APP_NAME, tr("The record could not be read."))

    def _fill_waiting(self, found):
        """How many questions of returned copies still wait, where the panel is read."""
        try:
            from ..merge3 import record

            n = record.waiting_count(found[0]) if found is not None else 0
        except Exception:  # noqa: BLE001 - a damaged record never breaks the panel
            _log.warning("merge3: the waiting questions could not be counted", exc_info=True)
            n = 0
        self.waiting_button.setVisible(bool(n))
        if n:
            self.waiting_button.setText(tr("Waiting for your answer: {n}").format(n=fmt.count(n)))

    def _fill_out(self, found):
        try:
            self.out_copies.set_copies(ticket.list_out(found[0]) if found is not None else [])
        except Exception:  # noqa: BLE001 - a damaged ticket folder never breaks the panel
            _log.warning("merge3: the copies that are out could not be listed", exc_info=True)
            self.out_copies.set_copies([])

    def forget_copy(self, ident):
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None:
            return
        answer = QMessageBox.question(self, APP_NAME, tr(
            "Forget this copy? If it comes back afterwards, it is not known which side changed each value, so every "
            "difference is asked about."))
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not ticket.forget(found[0], ident):
            QMessageBox.information(self, APP_NAME, tr("This copy is open in the window beside the map. Close that "
                                                       "window first."))
        self._fill_out(found)

    def return_question(self, plan):
        """(the question shown before anything is written, its tick box for deletions or None)."""
        c = plan.counts
        box = QMessageBox(self)
        box.setWindowTitle(tr("Bring back an edited copy"))
        box.setLayoutDirection(Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight)
        box.setText(tr("The copy would change {c} features, add {a} and leave {s} unchanged. {d} features are not "
                       "in the copy.").format(c=c["change"], a=c["add"], s=c["same"], d=c["delete"]))
        notes = []
        if plan.main_changed:
            notes.append(tr("The main file changed since this copy was made. Where both changed the same feature, "
                            "the copy's version replaces the newer one."))
        if plan.partial:
            notes.append(tr("The copy looks like a part of the data, so nothing is deleted unless you tick the box."))
        box.setInformativeText("\n\n".join(notes))
        tick = None
        if plan.dels:
            tick = QCheckBox(tr("Delete the {d} features that are not in the copy").format(d=c["delete"]))
            tick.setChecked(not plan.partial)
            box.setCheckBox(tick)
        go = box.addButton(tr("Bring back"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(go)
        box.go = go
        return box, tick

    def confirm_return(self, plan):
        """None when the user stops; else whether to delete."""
        box, tick = self.return_question(plan)
        box.exec()
        if box.clickedButton() is not box.go:
            return None
        return tick is not None and tick.isChecked()

    # -- branches --
    def _fill_branches(self, found):
        self.conflict_list.clear()
        engine = merge3.enabled("branch")
        on = found is not None
        for w in (self.branch_btn, self.sync_btn):
            w.setEnabled(on)
        if not on:
            self.branch_state.setText("")
            for w in (self.conflict_list, self.take_other, self.keep_mine, self.branch_cards, self.branch_hint):
                w.setVisible(False)
            return
        with Diwan(found[0]) as d:
            role, name, main_path = d.meta("role"), d.meta("branch_name"), d.meta("main_path")
        if role == "branch":
            self.branch_state.setText(tr("This file is the branch “{b}” of {m}.").format(
                b=name, m=os.path.basename(main_path or "?")))
            self.branch_btn.setEnabled(False)
            conf = []
        else:
            names = [b["name"] for b in branch.branches(found[0])]
            self.branch_state.setText(tr("Branches: {b}.").format(b=", ".join(names)) if names else
                                      tr("No branches yet."))
            conf = branch.conflicts(found[0])
        for c in conf:
            if c["what"] == "deleted":
                text = tr("{b}: deleted there, changed here - kept").format(b=c["branch"])
            elif c["what"] == "geometry":
                text = tr("{b}: the shape changed on both sides - this file's shape kept").format(b=c["branch"])
            else:
                text = tr("{b}: {f} is {k} here, {o} there").format(b=c["branch"], f=c["field"],
                                                                     k=json.loads(c["kept"]), o=json.loads(c["other"]))
            it = QListWidgetItem(text)
            it.setData(ROLE, c)
            self.conflict_list.addItem(it)
        for w in (self.conflict_list, self.take_other, self.keep_mine):
            w.setVisible(bool(conf) and not engine)
        self._fill_cards(found, conf if engine else [], engine)

    def _fill_cards(self, found, conflicts, engine):
        """The open conflicts of a sync, and the columns and layers only one of the two files has."""
        self._conflicts = {str(c["id"]): c for c in conflicts}
        lines, columns = [], []
        if self._columns_found and found[0] in self._columns_found[:2]:
            columns = self._columns_found[2]
        groups = []
        if conflicts:
            with Diwan(found[0]) as d:
                fids = {c["id"]: d.fid_of(c["table"], c["uid"]) for c in conflicts}
            rows = [self._conflict_card(c, fids[c["id"]]) for c in conflicts]
            groups.append(("conflicts", tr("Changed on both sides"), len(rows), _page(rows)))
            if any(c["what"] == "geometry" for c in conflicts):
                lines.append(tr("On the map: the solid line is this file, the dashed line is the branch."))
        if columns and engine:
            rows = [self._column_card(i, c) for i, c in enumerate(columns)]
            groups.append(("columns", tr("Only on one side"), len(rows), _page(rows)))
        self.branch_cards.set_said(groups)
        self.branch_cards.setVisible(bool(groups))
        self.branch_hint.setText("\n".join(lines))
        self.branch_hint.setVisible(bool(lines))

    def _conflict_card(self, c, fid):
        feature = words.name(f"#{fid}" if fid is not None else c["uid"][:8])
        branch_name = words.name(c["branch"])
        choices = [("theirs", tr("Use the branch's value")), ("ours", tr("Keep this file's value"))]
        if c["what"] == "deleted":
            title = tr("{feature}: deleted on one side and changed on the other (branch “{b}”). The change was "
                       "kept.").format(feature=feature, b=branch_name)
            return said(str(c["id"]), title, (), [("theirs", tr("Delete it here")), ("ours", tr("Keep it here"))])
        if c["what"] == "geometry":
            title = tr("{feature}: the shape was changed here and in the branch “{b}”.").format(
                feature=feature, b=branch_name)
            return said(str(c["id"]), title, (tr("This file's shape is there now."),), choices)
        title = tr("{feature}: {field} was changed here and in the branch “{b}”.").format(
            feature=feature, field=words.column(c["field"]), b=branch_name)
        return said(str(c["id"]), title, (
            tr("{field}: {value}").format(field=tr("This file"), value=words.value(json.loads(c["kept"] or "null"))),
            tr("{field}: {value}").format(field=tr("The branch"), value=words.value(json.loads(c["other"] or "null")))),
            choices)

    def _column_card(self, i, c):
        side = tr("Only the branch has it.") if c["in"] == "branch" else tr("Only the main file has it.")
        if not c["name"]:
            title = tr("The layer {layer} is not synced: it is in one file only.").format(layer=words.name(c["table"]))
            return said(f"col:{i}", title, (side,))
        title = tr("The column {field} of {layer} is in one file only (features with a value: {n}).").format(
            field=words.column(c["name"]), layer=words.name(c["table"]), n=words.count(c["values"]))
        return said(f"col:{i}", title, (side, tr("If it is left, the column is not added.")),
                    [("theirs", tr("Add the column")), ("ours", tr("Leave it out"))])

    def _branch_picked(self, row):
        """Draw the two shapes of a shape conflict."""
        try:
            c = self._conflicts.get(row.qid)
            found = live.diwan_of(self.layer()) if self.layer() is not None else None
            if c is None or c["what"] != "geometry" or found is None or self.iface is None:
                return
            if self._shapes is None:
                self._shapes = mapview.Shapes(self.iface.mapCanvas(), self)
            layer_id = next((lyr.id() for lyr in QgsProject.instance().mapLayers().values()
                             if live.source_of(lyr) == (found[0], c["table"])), "")
            ours, theirs = (bytes.fromhex(json.loads(c[k]) or "") if c[k] else None for k in ("kept", "other"))
            self._shapes.show(None, ours, theirs, layer_id)
        except Exception:  # noqa: BLE001 - a slot
            _log.warning("merge3: the shapes could not be shown", exc_info=True)

    def _branch_decided(self, qids, choice, _like, _min_move):
        try:
            if self._shapes is not None:
                self._shapes.clear()
            for qid in qids:
                if qid.startswith("col:"):
                    self._take_column(int(qid[4:]), choice == "theirs")
                    return
                self._resolve_one(int(qid), choice == "theirs")
            self.refresh()
        except Exception as e:  # noqa: BLE001 - a slot
            _log.exception("merge3: a decision about a branch failed")
            QMessageBox.warning(self, APP_NAME, safe_shown(error_words(e)))

    def _take_column(self, i, add):
        main, br, columns = self._columns_found
        c = columns[i]
        rest = columns[:i] + columns[i + 1:]

        def done(_written, error):
            if error is not None:
                QMessageBox.warning(self, APP_NAME, safe_shown(error_words(error)))
                return
            self._columns_found = (main, br, rest)
            self._reload(main, br)

        if not add:
            done(0, None)
            return
        from ..merge3.roads import branch_road

        into, who = ("main" if c["in"] == "branch" else "branch"), live.who()
        background.run(lambda: branch_road.bring_column(main, br, c["table"], c["name"], into, who), done)

    def make_branch(self):
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None:
            return
        name, ok = QInputDialog.getText(self, tr("Make a branch"), tr("Name of the branch (who takes it, or where):"))
        if not ok or not name.strip():
            return
        base = os.path.splitext(found[0])[0]
        path, _f = QFileDialog.getSaveFileName(self, tr("Make a branch"), f"{base} - {name.strip()}.gpkg",
                                               tr("GeoPackage (*.gpkg)"))
        if not path:
            return
        try:
            branch.make_branch(found[0], path, name.strip())
        except (DiwanError, OSError) as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("The branch “{b}” is ready: {f}. Give it to whoever works "
                                                         "on it; sync it when it comes back.").format(
            b=name.strip(), f=os.path.basename(path))))
        self.refresh()

    def sync(self):
        lyr = self.layer()
        found = live.diwan_of(lyr) if lyr is not None else None
        if found is None:
            return
        if lyr.isEditable() and lyr.isModified():
            QMessageBox.information(self, APP_NAME, safe_shown(tr("Save or discard the edits of “{l}” first.").format(l=lyr.name())))
            return
        with Diwan(found[0]) as d:
            is_branch, main_path = d.meta("role") == "branch", d.meta("main_path")
        if is_branch:
            other = main_path if main_path and os.path.exists(main_path) else QFileDialog.getOpenFileName(
                self, tr("The main file of this branch"), "", tr("GeoPackage (*.gpkg)"))[0]
            main, br = other, found[0]
        else:
            other = QFileDialog.getOpenFileName(self, tr("Choose the branch to sync"), os.path.dirname(found[0]),
                                                tr("GeoPackage (*.gpkg)"))[0]
            main, br = found[0], other
        if not other:
            return
        name = live.who()

        def done(r, error):
            if error is not None:
                QMessageBox.warning(self, APP_NAME, str(error))
                return
            self._columns_found = (main, br, list(r.get("columns") or []))
            for layer in QgsProject.instance().mapLayers().values():
                if live.source_of(layer)[0] in (main, br):
                    layer.reload()
                    layer.triggerRepaint()
            text = tr("Synced: {m} changes came to the main file, {b} went to the branch, {j} features changed on "
                      "both sides were joined.").format(m=r["to_main"], b=r["to_branch"], j=r["joined"])
            if r["conflicts"]:
                text += " " + tr("{n} conflicts kept the main file's value: see the list in the Diwan panel.").format(
                    n=len(r["conflicts"]))
            self.iface.messageBar().pushSuccess(APP_NAME, bar_text(text))
            self.refresh()

        background.run(lambda: branch.sync(main, br, who=name), done)

    def resolve(self, use_other):
        item = self.conflict_list.currentItem()
        if item is None or live.diwan_of(self.layer()) is None:
            return
        try:
            self._resolve_one(item.data(ROLE)["id"], use_other)
        except DiwanError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.refresh()

    def _resolve_one(self, ident, use_other):
        found = live.diwan_of(self.layer())
        if found is None:
            return
        branch.resolve(found[0], ident, use_other, who=live.who())
        lyr = self.layer()
        lyr.reload()
        lyr.triggerRepaint()

    def shutdown(self):
        if self._shapes is not None:
            self._shapes.teardown()
        if self.band is not None:
            self.band.reset()
        if self.iface is not None:
            try:
                self.iface.currentLayerChanged.disconnect(self.refresh)
            except TypeError:
                pass


def _page(rows):
    return lambda offset, limit: rows[offset:offset + limit]


def open_dock(plugin):
    d = _DOCK.get(id(plugin))
    if d is None:
        d = DiwanDock(plugin)
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
        _DOCK[id(plugin)] = d
    d.show()
    d.raise_()
    d.refresh()
    return d


def close_dock(plugin):
    d = _DOCK.pop(id(plugin), None)
    if d is not None:
        d.shutdown()
        plugin.iface.mainWindow().removeDockWidget(d)
        d.deleteLater()
