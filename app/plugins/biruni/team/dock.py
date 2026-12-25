"""The Team Room panel: open a room or join one; then the team, the host's control panel, conflicts and
the activity of the room."""
import datetime as dt
import json
import logging
import os
import threading
import time

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsHeatmapRenderer,
                       QgsMessageLog, QgsPointXY, QgsMapLayer, QgsProject, QgsRectangle, QgsStyle, QgsVectorLayer)
from qgis.gui import QgsRubberBand, QgsVertexMarker
from qgis.PyQt.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                 QDockWidget, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                                 QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                                 QMessageBox, QPushButton, QRadioButton, QScrollArea, QShortcut,
                                 QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import merge3
from ..i18n import tr
from ..merge3.ui import mapview, words
from ..merge3.ui.cards import QuestionList, said
from ..merge3.ui.window import Legend
from ..open_project import leave_current, temporary_with_features
from ..statusbar import feed
from ..ui_kit.dialogs import run_dialog
from . import area, current, drive_ui, features, provenance, rules, rules_ui, session, wire
from .overlay import Overlay, color_of
from ..safe_text import bar_text
from ..safe_text import shown as safe_shown

ROOMS_KEY = "biruni/team/rooms-folder"


def _fmt_bytes(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def _fmt_age(seconds):
    s = int(seconds)
    if s < 60:
        return tr("{n} s").format(n=s)
    if s < 3600:
        return tr("{n} min").format(n=s // 60)
    if s < 86400:
        return tr("{h} h {m} min").format(h=s // 3600, m=(s % 3600) // 60)
    return tr("{n} days").format(n=s // 86400)


def _when(ts):
    return dt.datetime.fromtimestamp(ts or 0).strftime("%H:%M:%S")


def _dot(color, size=10):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(0, 0, size, size)
    p.end()
    return pm


# ---- small charts ---------------------------------------------------------------------------------------
def _conflict_lines(c):
    """One line per thing a conflict is about."""
    other = c.get("other") or "?"
    lww = c.get("mode") == "lww"
    parts = []
    for item in c.get("items", []):
        if item.get("gone"):
            parts.append(tr("the column {f} was deleted: yours «{a}»").format(f=item["field"], a=item["mine"]))
        elif item["what"] == "field":
            parts.append(tr("{f}: yours «{a}», {o}'s «{b}»").format(f=item["field"], a=item["mine"],
                                                                  b=item["theirs"], o=other))
        elif item["what"] == "geometry":
            if item.get("nodes"):
                parts.append(tr("the shape: common corner moved two ways ({n} node)").format(n=len(item["nodes"]))
                             if len(item["nodes"]) == 1 else
                             tr("the shape: {n} common corners moved two ways").format(n=len(item["nodes"])))
            elif lww:        # the newest save won: nothing says the two moved the same points
                parts.append(tr("the shape: {o}'s newer save replaced yours").format(o=other))
            else:
                parts.append(tr("the shape: you and {o} moved the same vertices").format(o=other))
        elif item["what"] == "deleted":
            parts.append(tr("{o} deleted it while you edited it").format(o=other))
        elif item["what"] == "delete":
            parts.append(tr("you deleted it while {o} edited it").format(o=other))
    return parts


def _shown(v):
    """A value of a room state as words.value takes it (dates, binaries and lists are kept there as small
    objects, edit_journal.encode)."""
    if isinstance(v, dict) and v.get("$") in ("datetime", "date", "time"):
        return str(v.get("v", "")).replace("T", " ")
    if isinstance(v, dict) and "v" in v:
        return str(v["v"])
    return v


class _CardPage:
    """``fetch(offset, limit)`` of one layer's cards: built only for the page that is shown."""

    def __init__(self, dock, conflicts):
        self.dock, self.conflicts = dock, conflicts

    def __call__(self, offset, limit):
        return [self.dock._card(c) for c in self.conflicts[offset:offset + limit]]


class Spark(QWidget):
    """Changes per minute over the last half hour."""

    def __init__(self):
        super().__init__()
        self.values = [0] * 30
        self.setMinimumHeight(58)

    def set_values(self, v):
        self.values = list(v)
        self.update()

    def paintEvent(self, _):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 6, -2, -14)
        top = max(self.values + [1])
        accent = self.palette().highlight().color()
        n = len(self.values)
        path = QPainterPath(QPointF(r.left(), r.bottom()))
        for i, v in enumerate(self.values):
            path.lineTo(r.left() + r.width() * i / (n - 1), r.bottom() - r.height() * v / top)
        line = QPainterPath(path)
        path.lineTo(r.right(), r.bottom())
        path.closeSubpath()
        fill = QColor(accent)
        fill.setAlpha(50)
        p.fillPath(path, fill)
        p.setPen(QPen(accent, 1.8))
        p.drawPath(line)
        p.setPen(self.palette().mid().color())
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        p.drawText(QRectF(r.left(), r.bottom() + 1, r.width(), 12), Qt.AlignmentFlag.AlignLeft, tr("30 min ago"))
        p.drawText(QRectF(r.left(), r.bottom() + 1, r.width(), 12), Qt.AlignmentFlag.AlignRight, tr("now"))
        p.drawText(QRectF(r.left(), 0, r.width(), 12), Qt.AlignmentFlag.AlignRight, str(top))


class Bars(QWidget):
    """Changes per member."""

    def __init__(self):
        super().__init__()
        self.rows = []

    def set_rows(self, rows):
        self.rows = rows[:12]
        self.setMinimumHeight(18 * len(self.rows) + 4)
        self.update()

    def paintEvent(self, _):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        top = max([n for _, n, _ in self.rows] + [1])
        w = self.width()
        for i, (name, n, mid) in enumerate(self.rows):
            y = 2 + i * 18
            p.setPen(self.palette().text().color())
            p.drawText(QRectF(0, y, w * 0.32, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       name)
            bw = (w * 0.55) * n / top
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color_of(mid))
            p.drawRoundedRect(QRectF(w * 0.33, y + 3, max(bw, 2), 10), 4, 4)
            p.setPen(self.palette().text().color())
            p.drawText(QRectF(w * 0.33 + bw + 6, y, 60, 16), Qt.AlignmentFlag.AlignVCenter, str(n))


class Tile(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("GpsCard")
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(0)
        self.value = QLabel("–")
        self.value.setObjectName("GpsValue")
        cap = QLabel(title)
        cap.setObjectName("GpsHint")
        cap.setWordWrap(True)
        v.addWidget(self.value)
        v.addWidget(cap)

    def set(self, text, tip=""):
        self.value.setText(str(text))
        self.setToolTip(tip)


# ---- dialogs --------------------------------------------------------------------------------------------
class OpenDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Open a team room"))
        v = QVBoxLayout(self)
        intro = drive_ui.named(QLabel(tr("The layers you tick are edited by the whole team at once. Layers in another "
                                         "format are copied into a GeoPackage first.")), "Hint")
        intro.setWordWrap(True)
        v.addWidget(intro)
        v.addWidget(drive_ui.named(QLabel(tr("How does the team work together?")), "Section"))
        self.way_drive = QRadioButton(tr("Through Google Drive (recommended): everyone works at any time, even when "
                                         "your computer is off"))
        self.way_net = QRadioButton(tr("Directly with this computer: instant, and it must stay on"))
        here = drive_ui.drive_here()
        (self.way_drive if here else self.way_net).setChecked(True)
        v.addWidget(self.way_drive)
        v.addWidget(self.way_net)
        self.no_drive = drive_ui.named(QLabel(tr("Google Drive for desktop is not running on this computer.")), "Hint")
        self.no_drive.setWordWrap(True)
        self.no_drive.setVisible(not here)
        v.addWidget(self.no_drive)
        v.addWidget(drive_ui.named(QLabel(tr("Layers of the room")), "Section"))
        self.list = QListWidget()
        for lyr in QgsProject.instance().mapLayers().values():
            if lyr.type() != QgsMapLayer.VectorLayer:
                continue
            why = session.shareable(lyr)
            if why not in ("", "convert"):
                continue
            it = QListWidgetItem(lyr.name() + (("  · " + tr("will be copied into a GeoPackage")) if why else ""))
            it.setData(Qt.ItemDataRole.UserRole, lyr.id())
            it.setCheckState(Qt.CheckState.Checked if lyr.isEditable() or not why else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        v.addWidget(self.list, 1)
        form = QFormLayout()
        stem = os.path.splitext(os.path.basename(QgsProject.instance().fileName()))[0]
        self.name = QLineEdit(QgsProject.instance().title() or stem)
        form.addRow(tr("Room name"), self.name)
        self.me = QLineEdit(session.my_name())
        form.addRow(tr("Your name"), self.me)
        self.rights = QComboBox()
        self.rights.addItem(tr("Full editing: add, change, delete"), "edit")
        self.rights.addItem(tr("Add and change, but not delete"), "nodelete")
        self.rights.addItem(tr("Change attribute values only"), "data")
        self.rights.addItem(tr("Can only view"), "view")
        self.rights.setItemData(2, tr("Cannot add or delete features and cannot change their shapes: only the values in the attribute table."), Qt.ItemDataRole.ToolTipRole)
        form.addRow(tr("Rights of new members"), self.rights)
        self.rights.setToolTip(tr("What a member may do in the shared layers when he joins. You can change it later for each member and layer: right-click the member in the Team tab."))
        v.addLayout(form)
        self.approve = QCheckBox(tr("I approve each new member"))
        self.approve.setChecked(True)
        v.addWidget(self.approve)
        self.office_only = drive_ui.named(QLabel(tr("For members in the same office network. For members anywhere "
                                                    "else, choose Google Drive.")), "Hint")
        self.office_only.setWordWrap(True)
        v.addWidget(self.office_only)
        self.way_net.toggled.connect(self.office_only.setVisible)
        self.office_only.setVisible(self.way_net.isChecked())
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Open the room"))
        drive_ui.named(bb.button(QDialogButtonBox.StandardButton.Ok), "Primary")
        drive_ui.named(bb.button(QDialogButtonBox.StandardButton.Cancel), "Secondary")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        drive_ui.dress(self, "BiruniOpenRoom")
        self.resize(540, 580)

    def layers(self):
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(QgsProject.instance().mapLayer(it.data(Qt.ItemDataRole.UserRole)))
        return [lyr for lyr in out if lyr is not None]


class _Bridge(QObject):
    step = pyqtSignal(str, int, int)
    done = pyqtSignal(object, str)


class JoinDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Join a team room"))
        self.result_data = None
        self._cancel = False
        self._asked_tag = ""      # the Drive request this window made: cancelling takes it back
        v = QVBoxLayout(self)
        self.mode_drive = QRadioButton(tr("Through Google Drive - the host need not be online"))
        self.mode_net = QRadioButton(tr("On this network or direct link (host is online)"))
        self.mode_net.setChecked(True)
        self.mode_net.toggled.connect(self._mode_changed)
        v.addWidget(self.mode_drive)
        v.addWidget(self.mode_net)
        form = QFormLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText("XXXX-XXXX-XXXX-XXXX")
        f = self.code.font()
        f.setPointSizeF(f.pointSizeF() * 1.4)
        f.setFamily("Consolas")
        self.code.setFont(f)
        self.code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        form.addRow(tr("Room code"), self.code)
        self.me = QLineEdit(session.my_name())
        form.addRow(tr("Your name"), self.me)
        from qgis.core import QgsSettings
        self.folder = QLineEdit(QgsSettings().value(ROOMS_KEY, os.path.join(os.path.expanduser("~"), "Documents",
                                                                           "Biruni Rooms")))
        pick = QPushButton("…")
        pick.clicked.connect(self._pick)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(pick)
        form.addRow(tr("Folder for the room's map on this computer"), row)
        v.addLayout(form)
        self.drive_box = QFrame()
        dv = QVBoxLayout(self.drive_box)
        dv.setContentsMargins(0, 0, 0, 0)
        self.drive_steps = QLabel(drive_ui.member_steps_text())
        self.drive_steps.setWordWrap(True)
        dv.addWidget(self.drive_steps)
        self.offline_cb = QCheckBox(tr("I made the folder available offline"))
        dv.addWidget(self.offline_cb)
        drow = QHBoxLayout()
        self.drive_folder = QLineEdit()
        self.drive_folder.setPlaceholderText(tr("Found automatically in Google Drive (optional)"))
        dpick = QPushButton("…")
        dpick.clicked.connect(self._pick_drive)
        drow.addWidget(self.drive_folder, 1)
        drow.addWidget(dpick)
        dv.addLayout(drow)
        self.drive_box.setVisible(False)
        v.addWidget(self.drive_box)
        self.state = QLabel(tr("Type the code the room's host gave you. The room is found on this network by "
                               "itself."))
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Join"))
        drive_ui.named(self.bb.button(QDialogButtonBox.StandardButton.Ok), "Primary")
        drive_ui.named(self.bb.button(QDialogButtonBox.StandardButton.Cancel), "Secondary")
        self.bb.accepted.connect(self._go)
        self.bb.rejected.connect(self._stop)
        v.addWidget(self.bb)
        self.bridge = _Bridge()
        self.bridge.step.connect(self._step)
        self.bridge.done.connect(self._done)
        drive_ui.dress(self, "BiruniJoinRoom")
        if drive_ui.drive_here():         # the room is most likely in the shared folder
            self.mode_drive.setChecked(True)
        self.resize(540, 200)
        drive_ui.fit(self)

    def _mode_changed(self):
        drive_mode = self.mode_drive.isChecked()
        self.drive_box.setVisible(drive_mode)
        if self.layout().count() > 4:        # not while the window is still being built
            drive_ui.fit(self)
        if drive_mode:
            self.state.setText(tr("Type the code the room's host gave you. Biruni looks for the shared folder in "
                                  "Google Drive."))
        else:
            self.state.setText(tr("Type the code the room's host gave you. The room is found on this network by "
                                  "itself."))

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, tr("Folder for the room's map on this computer"), self.folder.text())
        if d:
            self.folder.setText(d)

    def _pick_drive(self):
        d = QFileDialog.getExistingDirectory(self, tr("Choose a Folder…"), self.drive_folder.text())
        if d:
            self.drive_folder.setText(d)

    def _go(self):
        if not session.codes.normalize(self.code.text()):
            self.state.setText(tr("That is not a room code: it has 16 letters and digits, like K7QM-2D9X-HR4P-8WZT."))
            return
        session.set_my_name(self.me.text())
        from qgis.core import QgsSettings
        QgsSettings().setValue(ROOMS_KEY, self.folder.text())
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        code, folder = self.code.text(), self.folder.text()
        use_drive = self.mode_drive.isChecked()
        drive_folder = self.drive_folder.text().strip() or None
        offline_ok = self.offline_cb.isChecked()
        self._cancel = False
        self._asked_tag = asked = session.codes.RoomKeys(code).tag if use_drive else ""

        def run():
            try:
                if use_drive:
                    res = session.join_from_folder(
                        code, folder, drive_folder=drive_folder,
                        report=lambda s, a, b: self.bridge.step.emit(s, a, b),
                        cancelled=lambda: self._cancel, offline_ok=offline_ok,
                    )
                else:
                    res = session.join_steps(code, folder, lambda s, a, b: self.bridge.step.emit(s, a, b),
                                             lambda: self._cancel)
                self.bridge.done.emit(res, "")
            except Exception as e:  # noqa: BLE001
                if asked and self._cancel:
                    session.remove_pending_join(asked)     # saved after Cancel was pressed
                self.bridge.done.emit(None, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _step(self, step, a, b):
        if step == "finding":
            self.state.setText(tr("Looking for the room on this network and outside…"))
        elif step == "asked":
            self.state.setText(tr("Request placed in Google Drive. Waiting for the host to let you in…"))
        elif step == "waiting":
            self.state.setText(tr("Found. Waiting for the host to let you in…"))
        elif step == "downloading":
            if self.mode_drive.isChecked():
                self.state.setText(tr("Opening the room's copy: part {a} of {b}").format(a=a, b=b))
            else:
                self.state.setText(tr("Copying the room's map to this computer: {a} of {b}").format(
                    a=_fmt_bytes(a), b=_fmt_bytes(b)))

    def _done(self, res, err):
        if res is None:
            self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
            if "no-folder" in err:
                self.state.setText(tr("The room folder was not found in Google Drive. Add a shortcut to My Drive "
                                      "and make it available offline first."))
            elif "not-found" in err:
                self.state.setText(tr("The room was not found. Check the code, and that the host's computer is on "
                                      "and in the same network. For a room in another place, ask the host to share "
                                      "its Google Drive folder, then choose Google Drive here."))
            elif "refused" in err:
                self.state.setText(tr("The host did not let you in."))
            elif wire.CLOCK_TEXT in err:
                self.state.setText(tr("The clock of this computer is wrong. Set the date and time of Windows "
                                      "correctly (with automatic time on), then join again."))
            elif "cancelled" in err:
                self.reject()
            else:
                self.state.setText(tr("Joining failed: {e}").format(e=err))
            return
        self.result_data = res
        self.accept()

    def _stop(self):
        self.reject()

    def reject(self):
        """Cancel, Escape and the window's close button alike: the request is taken back."""
        if self.result_data is None:
            self._cancel = True
            if self._asked_tag:
                session.remove_pending_join(self._asked_tag)
        super().reject()


class HistoryDialog(QDialog):
    def __init__(self, parent, node, key, fid, canvas):
        super().__init__(parent)
        self.node, self.key, self.fid, self.canvas = node, key, fid, canvas
        self.setWindowTitle(tr("History of feature {fid}").format(fid=fid))
        v = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Time"), tr("Who"), tr("What"), tr("Drawn on")])
        self.entries = node.store.feature_history(key, fid)
        for e in reversed(self.entries):
            what = {"put": tr("changed"), "del": tr("deleted")}.get(e["kind"], e["kind"])
            if e["prev"] is None and e["kind"] == "put":
                what = tr("added")
            if e.get("note") == "merged":
                what += " · " + tr("joined with another edit")
            imgs, scale = provenance.source_text(e)
            drawn = " · ".join(x for x in (imgs, f"1:{scale:,}" if scale else "") if x)
            it = QTreeWidgetItem([dt.datetime.fromtimestamp(e["ts"]).strftime("%Y-%m-%d %H:%M:%S"), e["name"], what,
                                  drawn])
            it.setData(0, Qt.ItemDataRole.UserRole, e)
            self.tree.addTopLevelItem(it)
        self.tree.currentItemChanged.connect(self._preview)
        v.addWidget(self.tree, 1)
        self.markers = []
        self._origin(v)
        row = QHBoxLayout()
        restore = QPushButton(tr("Bring back this version"))
        restore.clicked.connect(self._restore)
        row.addStretch(1)
        row.addWidget(restore)
        v.addLayout(row)
        self.band = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
        self.band.setStrokeColor(QColor("#E8590C"))
        self.band.setFillColor(QColor(232, 89, 12, 50))
        self.band.setWidth(2)
        self.resize(520, 420)

    def _preview(self, it, _=None):
        e = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        self.band.reset(Qgis.GeometryType.Polygon)
        st = (e or {}).get("state") or {}
        lyr = self.node.layers.get(self.key)
        if st.get("g") and lyr is not None:
            g = QgsGeometry()
            g.fromWkb(bytes.fromhex(st["g"]))
            self.band.setToGeometry(g, lyr)

    def _restore(self):
        it = self.tree.currentItem()
        if it is None:
            return
        e = it.data(0, Qt.ItemDataRole.UserRole)
        self.node.submit(self.key, self.fid, e["state"], note="restore")
        self.accept()

    def _origin(self, v):
        """Where it came from: the points of the shape by who placed them (on the map in their colour), who gave
        each value, and the field photos taken near it before."""
        lyr = self.node.layers.get(self.key)
        pts = provenance.vertices(self.entries)
        who = provenance.authors(self.entries)
        self.origin = QLabel("")
        self.origin.setWordWrap(True)
        parts = []
        if who:
            parts.append(tr("Points of the shape: {w}.").format(w=", ".join(
                f"{n or tr('from before the room')} {c}" for n, c in who)))
        vals = provenance.fields(self.entries)
        if vals:
            by = {}
            for k, e in vals.items():
                by.setdefault(e.get("name") or "?", []).append(k)
            parts.append(tr("Values: {w}.").format(w="; ".join(f"{n}: {', '.join(ks)}" for n, ks in by.items())))
        self.origin.setText(" ".join(parts))
        v.addWidget(self.origin)
        if lyr is not None:
            for _p, _r, i, (x, y), e in pts:
                if e is None:          # from before the room: no marker
                    continue
                m = QgsVertexMarker(self.canvas)
                pt = QgsPointXY(x, y)
                if lyr.crs() != self.canvas.mapSettings().destinationCrs():
                    pt = QgsCoordinateTransform(lyr.crs(), self.canvas.mapSettings().destinationCrs(),
                                                QgsProject.instance()).transform(pt)
                m.setCenter(pt)
                m.setColor(color_of(e.get("author")))
                m.setFillColor(color_of(e.get("author")))
                m.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
                m.setIconSize(9)
                m.setPenWidth(2)
                when = dt.datetime.fromtimestamp(e["ts"]).strftime("%Y-%m-%d %H:%M")
                m.setToolTip(safe_shown(f"{e.get('name', '')} · {when}"))
                self.markers.append(m)
        self.photos = QListWidget()
        last = self.entries[-1] if self.entries else None
        g = None
        if last and (last.get("state") or {}).get("g"):
            g = QgsGeometry()
            g.fromWkb(bytes.fromhex(last["state"]["g"]))
        found = provenance.photos_near(g, lyr.crs(), last["ts"] if last else None) if lyr is not None else []
        for taken, path, _pl, _fid in found[:20]:
            it = QListWidgetItem(tr("Photo of {t}").format(t=str(taken).replace("T", " ")[:16]))
            it.setData(Qt.ItemDataRole.UserRole, path)
            self.photos.addItem(it)
        if found:
            v.addWidget(QLabel(tr("Field photos near it, taken before the change (double-click to open):")))
            self.photos.setMaximumHeight(90)
            self.photos.itemDoubleClicked.connect(self._open_photo)
            v.addWidget(self.photos)

    def _open_photo(self, it):
        path = it.data(Qt.ItemDataRole.UserRole)
        if path and os.path.isfile(str(path)):
            from qgis.PyQt.QtCore import QUrl
            from qgis.PyQt.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def done(self, r):
        self.canvas.scene().removeItem(self.band)
        for m in self.markers:
            self.canvas.scene().removeItem(m)
        self.markers = []
        super().done(r)


# ---- the panel ------------------------------------------------------------------------------------------
class TeamDock(QDockWidget):
    _pending_done = pyqtSignal(object, str, str)

    def __init__(self, plugin):
        super().__init__(tr("Team Room"), plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.canvas = plugin.iface.mapCanvas()
        self.setObjectName("BiruniTeam")
        self.node = None
        self.overlay = Overlay(self.canvas)
        self.activity = []
        self._bands = []
        self._area_bands = []
        self._areas_key = None
        self._pending_busy = False
        self._ready = {}      # tag -> a join the host accepted that waits for the user's word
        self._opening = False
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(400)
        self._refresh.timeout.connect(self.refresh)
        self._live = QTimer(self)
        self._live.setInterval(1000)
        self._live.timeout.connect(self._tick)
        self._pending_timer = QTimer(self)
        self._pending_timer.setInterval(15000)
        self._pending_timer.timeout.connect(self._poll_pending_joins)
        self._pending_done.connect(self._on_pending_join_done)
        self._backup_at = time.time()
        self._build()
        self.canvas.xyCoordinates.connect(self._cursor)
        self.undo_key = QShortcut(QKeySequence("Ctrl+Alt+Z"), self.iface.mainWindow())
        self.undo_key.activated.connect(self.undo)
        self.attach(current())
        self._refresh_pending()

    # ---- building -------------------------------------------------------------------------------------
    def _build(self):
        self.pages = QStackedWidget()
        self.pages.setObjectName("BiruniGps")
        # start
        start = QWidget()
        sv = QVBoxLayout(start)
        sv.setContentsMargins(10, 8, 10, 8)
        card = QFrame()
        card.setObjectName("GpsCard")
        cv = QVBoxLayout(card)
        intro = QLabel(tr("Work on the same data with your team at the same time. One of your computers is the "
                          "server - no server to buy, no account, no settings. Everyone sees the others' edits "
                          "within seconds and where they are working; two edits of the same feature are joined "
                          "vertex by vertex; if the host's computer stops, another member takes over."))
        intro.setObjectName("GpsHint")
        intro.setWordWrap(True)
        cv.addWidget(intro)
        b1 = QPushButton(tr("Open a room for this map"))
        b1.setObjectName("GpsPrimary")
        b1.clicked.connect(self.open_room)
        b2 = QPushButton(tr("Join a room with a code"))
        b2.clicked.connect(self.join_room)
        cv.addWidget(b1)
        cv.addWidget(b2)
        self.pending_label = QLabel()
        self.pending_label.setWordWrap(True)
        self.pending_label.setTextFormat(Qt.TextFormat.PlainText)      # room names come from other people
        self.pending_label.setVisible(False)
        cv.addWidget(self.pending_label)
        self.ready_button = QPushButton(tr("Open the Room"))
        self.ready_button.setVisible(False)
        self.ready_button.clicked.connect(lambda: self.open_ready(next(iter(self._ready), "")))
        cv.addWidget(self.ready_button)
        sv.addWidget(card)
        sv.addStretch(1)
        self.pages.addWidget(start)
        # room
        room = QWidget()
        rv = QVBoxLayout(room)
        rv.setContentsMargins(10, 8, 10, 8)
        rv.setSpacing(6)
        head = QFrame()
        head.setObjectName("GpsCard")
        hv = QVBoxLayout(head)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("GpsValue")
        self.badge = QLabel()
        top.addWidget(self.title, 1)
        top.addWidget(self.badge)
        hv.addLayout(top)
        self.state = QLabel()
        self.state.setObjectName("GpsHint")
        self.state.setWordWrap(True)
        hv.addWidget(self.state)
        coderow = QHBoxLayout()
        self.code = QLabel()
        f = self.code.font()
        f.setFamily("Consolas")
        f.setPointSizeF(f.pointSizeF() * 1.35)
        f.setBold(True)
        self.code.setFont(f)
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        copy = QPushButton(tr("Copy code"))
        copy.clicked.connect(lambda: QApplication.clipboard().setText(session.room_code(self.node)))
        qr = QPushButton(tr("QR"))
        qr.clicked.connect(self._show_qr)
        coderow.addWidget(self.code, 1)
        coderow.addWidget(copy)
        coderow.addWidget(qr)
        hv.addLayout(coderow)
        rv.addWidget(head)
        self.tabs = QTabWidget()
        rv.addWidget(self.tabs, 1)
        # team
        team = QWidget()
        tv = QVBoxLayout(team)
        self.members = QTreeWidget()
        self.members.setHeaderLabels([tr("Member"), tr("Status"), tr("Edits"), tr("May become the room's host")])
        self.members.setRootIsDecorated(False)
        self.members.setColumnHidden(3, True)
        self.members.itemDoubleClicked.connect(self._go_to_member)
        self.members.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.members.customContextMenuRequested.connect(self._member_menu)
        tv.addWidget(self.members, 1)
        hint = QLabel(tr("Double-click a member to go to where they are. Right-click for rights."))
        hint.setObjectName("GpsHint")
        hint.setWordWrap(True)
        tv.addWidget(hint)
        self.tabs.addTab(team, tr("Team"))
        # control panel (host)
        self.panel = self._build_panel()
        self.panel_scroll = QScrollArea()
        self.panel_scroll.setWidgetResizable(True)
        self.panel_scroll.setWidget(self.panel)
        self.tabs.addTab(self.panel_scroll, tr("Control panel"))
        # conflicts
        conf = QWidget()
        cfv = QVBoxLayout(conf)
        self.conflicts = QListWidget()
        self.conflicts.setWordWrap(True)
        cfv.addWidget(self.conflicts, 1)
        # the merge engine's cards, in place of the list and its buttons (which stay for the previous way)
        self.lost_note = QLabel()
        self.lost_note.setObjectName("GpsHint")
        self.lost_note.setWordWrap(True)
        self.lost_note.hide()
        cfv.addWidget(self.lost_note)
        self.cards = QuestionList()
        self.cards.decided.connect(self._card_decided)
        self.cards.picked.connect(self._card_picked)
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # the cards wrap
        self.cards_scroll.setWidget(self.cards)
        self.cards_scroll.viewport().setAutoFillBackground(False)
        self.cards.setAutoFillBackground(False)
        cfv.addWidget(self.cards_scroll, 1)
        self.legend = Legend(labels=(tr("There now"), tr("Yours"), tr("Before")))
        self.legend.hide()
        cfv.addWidget(self.legend)
        self._cards_for = None
        self._cards_by = {}
        self._shapes = None
        crow = QHBoxLayout()
        show = QPushButton(tr("Show"))
        show.clicked.connect(self._show_conflict)
        mine = QPushButton(tr("Keep mine"))
        mine.clicked.connect(lambda: self._resolve(True))
        theirs = QPushButton(tr("Keep theirs"))
        theirs.clicked.connect(lambda: self._resolve(False))
        for b in (show, mine, theirs):
            crow.addWidget(b)
        self.conflict_buttons = (show, mine, theirs)
        cfv.addLayout(crow)
        self.tabs.addTab(conf, tr("Conflicts"))
        # activity
        act = QWidget()
        av = QVBoxLayout(act)
        self.feed = QListWidget()
        self.feed.itemDoubleClicked.connect(self._go_to_entry)
        av.addWidget(self.feed, 1)
        self.tabs.addTab(act, tr("Activity"))
        # actions
        row = QHBoxLayout()
        undo = QPushButton(tr("Undo my last change"))
        undo.setToolTip(tr("Ctrl+Alt+Z - also when the change was saved and sent"))
        undo.clicked.connect(self.undo)
        hist = QPushButton(tr("History of the selected feature"))
        hist.clicked.connect(self.history)
        row.addWidget(undo)
        row.addWidget(hist)
        rv.addLayout(row)
        tm = QPushButton(tr("Time Machine"))
        tm.setToolTip(tr("The shared layers as they were at any moment since the room opened: played forward, "
                         "and what was there brought back."))
        tm.clicked.connect(self.time_machine)
        rv.addWidget(tm)
        # [I06] the room's merge rules, number ranges and locked fields (team/rules.py, rules_ui.py)
        rrow = QHBoxLayout()
        mr = QPushButton(tr("Merge Rules…"))
        mr.setToolTip(tr("What happens when two people change the same field at the same time, signed by the "
                         "room's admin."))
        mr.clicked.connect(lambda: rules_ui.open_rules(self.node, self))
        nr = QPushButton(tr("Number Ranges…"))
        nr.setToolTip(tr("Parcel or point numbers granted to each member, so numbers never repeat, even offline."))
        nr.clicked.connect(lambda: rules_ui.open_numbers(self.node, self))
        lf = QPushButton(tr("Locked fields…"))
        lf.setToolTip(tr("Fields locked by the room's owner so only the owner can edit them."))
        lf.clicked.connect(lambda: rules_ui.open_locks(self.node, self))
        rrow.addWidget(mr)
        rrow.addWidget(nr)
        rrow.addWidget(lf)
        rv.addLayout(rrow)
        # [room folder] the room's changes through Google Drive or another shared folder (team/folder.py)
        sh_row = QHBoxLayout()
        gd = QPushButton(tr("Team over Google Drive…"))
        gd.setToolTip(tr("Share the room through Google Drive so the host and the members never need to be "
                         "online at the same time."))
        gd.clicked.connect(self.drive_wizard)
        shf = QPushButton(tr("Another Shared Folder…"))
        shf.setToolTip(tr("A OneDrive, Google Drive or Dropbox folder, a network share or a USB stick: the room's "
                          "changes travel through it, sealed and signed, so the host and the members never need to be "
                          "online at the same time."))
        shf.clicked.connect(self.shared_folder)
        sh_row.addWidget(gd)
        sh_row.addWidget(shf)
        rv.addLayout(sh_row)
        self.folder_state = QLabel()
        self.folder_state.setWordWrap(True)
        rv.addWidget(self.folder_state)
        from ..theme import TOKENS

        self.folder_warning = QLabel(drive_ui.offline_warning_text())
        self.folder_warning.setWordWrap(True)
        warn = self.plugin.theme.tokens().get("warning", TOKENS["light"]["warning"])
        self.folder_warning.setStyleSheet(f"color: {warn}; font-weight: bold;")
        self.folder_warning.setVisible(False)
        rv.addWidget(self.folder_warning)
        self.folder_table = QTreeWidget()
        self.folder_table.setHeaderLabels([tr("Member"), tr("Progress"), tr("Last heard")])
        self.folder_table.setRootIsDecorated(False)
        self.folder_table.setMaximumHeight(120)
        self.folder_table.setVisible(False)
        rv.addWidget(self.folder_table)
        self.folder_waiting = QLabel()
        self.folder_waiting.setWordWrap(True)
        self.folder_waiting.setVisible(False)
        rv.addWidget(self.folder_waiting)
        self.make_host_btn = QPushButton(tr("Make This Computer the Host…"))
        self.make_host_btn.clicked.connect(self._make_me_host)
        self.make_host_btn.setVisible(False)
        rv.addWidget(self.make_host_btn)
        self.enter_new_code_btn = QPushButton(tr("Enter the Room's New Code…"))
        self.enter_new_code_btn.clicked.connect(self._enter_new_code)
        self.enter_new_code_btn.setVisible(False)
        rv.addWidget(self.enter_new_code_btn)
        leave = QPushButton(tr("Leave the room"))
        leave.clicked.connect(self.leave)
        rv.addWidget(leave)
        self.pages.addWidget(room)
        self.setWidget(self.pages)

    def _build_panel(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 4, 2, 4)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.tiles = {}
        specs = (("online", tr("online now")), ("per_min", tr("changes this minute")),
                 ("today", tr("changes today")), ("merged", tr("edits joined automatically")),
                 ("conflicts", tr("need a decision")), ("apply", tr("average write time")),
                 ("queue", tr("waiting to be written")), ("traffic", tr("traffic in / out")),
                 ("uptime", tr("server running for")), ("size", tr("shared data")),
                 ("epoch", tr("times the host changed")), ("next", tr("next host if this computer stops")))
        for i, (k, title) in enumerate(specs):
            t = Tile(title)
            self.tiles[k] = t
            grid.addWidget(t, i // 3, i % 3)
        v.addLayout(grid)
        lab = QLabel(tr("Changes per minute"))
        lab.setObjectName("GpsHint")
        v.addWidget(lab)
        self.spark = Spark()
        v.addWidget(self.spark)
        lab = QLabel(tr("Changes by member"))
        lab.setObjectName("GpsHint")
        v.addWidget(lab)
        self.bars = Bars()
        v.addWidget(self.bars)
        # waiting members
        self.waiting = QListWidget()
        self.waiting.setMaximumHeight(80)
        wrow = QHBoxLayout()
        let_in = QPushButton(tr("Let in"))
        let_in.clicked.connect(lambda: self._decide(True))
        refuse = QPushButton(tr("Refuse"))
        refuse.clicked.connect(lambda: self._decide(False))
        wrow.addWidget(let_in)
        wrow.addWidget(refuse)
        self.waiting_box = QFrame()
        self.waiting_box.setObjectName("GpsCard")
        wb = QVBoxLayout(self.waiting_box)
        wl = QLabel(tr("Asking to join (check the fingerprint with the person)"))
        wl.setObjectName("GpsHint")
        wb.addWidget(wl)
        wb.addWidget(self.waiting)
        wb.addLayout(wrow)
        v.addWidget(self.waiting_box)
        # room errors
        self.errors_list = QListWidget()
        self.errors_list.setMaximumHeight(80)
        self.errors_box = QFrame()
        self.errors_box.setObjectName("GpsCard")
        eb = QVBoxLayout(self.errors_box)
        el = QLabel(tr("Room errors"))
        el.setObjectName("GpsHint")
        eb.addWidget(el)
        eb.addWidget(self.errors_list)
        v.addWidget(self.errors_box)
        # server controls
        box = QFrame()
        box.setObjectName("GpsCard")
        bv = QVBoxLayout(box)
        self.addresses = QLabel()
        self.addresses.setObjectName("GpsHint")
        self.addresses.setWordWrap(True)
        self.addresses.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bv.addWidget(self.addresses)
        self.door = QCheckBox(tr("New members can join"))
        self.door.toggled.connect(lambda on: self.node and self.node.hub and setattr(self.node.hub, "open_door", on))
        self.approve = QCheckBox(tr("I approve each new member"))
        self.approve.toggled.connect(self._approve_toggled)
        self.freeze = QCheckBox(tr("Freeze editing (maintenance): only this computer edits"))
        self.freeze.toggled.connect(self._freeze_toggled)
        self.peer_apply = QCheckBox(tr("Teammates' edits appear at once; on conflict the newest save wins"))
        self.peer_apply.toggled.connect(self._peer_apply_toggled)
        self.autobackup = QCheckBox(tr("Back up the shared data every hour"))
        self.autobackup.setChecked(True)
        for c in (self.door, self.approve, self.freeze, self.peer_apply, self.autobackup):
            bv.addWidget(c)
        # a room made before with "members outside this network": it goes on, and says what to do
        self.outside_box = QFrame()
        ob = QVBoxLayout(self.outside_box)
        ob.setContentsMargins(0, 0, 0, 0)
        self.outside_note = QLabel()
        self.outside_note.setWordWrap(True)
        ob.addWidget(self.outside_note)
        self.outside_drive = QPushButton(tr("Set Up Google Drive…"))
        self.outside_drive.clicked.connect(self.drive_wizard)
        ob.addWidget(self.outside_drive)
        self.outside_stop = QPushButton(tr("Stop the Outside Link"))
        self.outside_stop.clicked.connect(self._stop_outside)
        ob.addWidget(self.outside_stop)
        self.outside_box.setVisible(False)
        bv.addWidget(self.outside_box)
        msg = QHBoxLayout()
        self.notice = QLineEdit()
        self.notice.setPlaceholderText(tr("A message to everyone in the room"))
        send = QPushButton(tr("Send"))
        send.clicked.connect(self._send_notice)
        msg.addWidget(self.notice, 1)
        msg.addWidget(send)
        bv.addLayout(msg)
        tools = QGridLayout()
        for i, (text, fn) in enumerate(((tr("Back up now"), self._backup), (tr("Export the change log"), self._export),
                                        (tr("Map of today's work"), self._heat), (tr("Check that members can find the room"), self._probe),
                                        (tr("Change the room code"), self._change_code),
                                        (tr("Save the Owner Key…"), self._save_owner_key),
                                        (tr("Load the Owner Key…"), self._load_owner_key))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            tools.addWidget(b, i // 2, i % 2)
        bv.addLayout(tools)
        self.no_box_label = QLabel()
        self.no_box_label.setWordWrap(True)
        self.no_box_label.setVisible(False)
        bv.addWidget(self.no_box_label)
        v.addWidget(box)
        v.addStretch(1)
        return w

    def refresh_theme(self):
        from ..widgets import rtl_labels

        rtl_labels(self)
        from ..tracking import panel_qss

        from ..theme import TOKENS

        t = self.plugin.theme.tokens()
        self.widget().setStyleSheet(panel_qss(t))
        if hasattr(self, "folder_warning"):
            warn = t.get("warning", TOKENS["light"]["warning"])
            self.folder_warning.setStyleSheet(f"color: {warn}; font-weight: bold;")

    # ---- following a room -------------------------------------------------------------------------------
    def attach(self, node):
        if node is not None and node is self.node:   # followed already: connected once, asked once
            self.pages.setCurrentIndex(1)
            self.refresh()
            return
        if self.node is not None:
            for sig, slot in ((self.node.changed, self._refresh.start), (self.node.status, self._status),
                              (self.node.entry, self._entry), (self.node.joinRequested, self._join_request),
                              (self.node.deletesHeld, self._held_deletes)):
                try:
                    sig.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        self.node = node
        self.overlay.clear()
        if node is not None:
            node.source_of_change = self._screen_source
        if node is None:
            self._live.stop()
            feed.clear("team")
            self.pages.setCurrentIndex(0)
            self._refresh_pending()
            return
        node.changed.connect(self._refresh.start)
        node.status.connect(self._status)
        node.entry.connect(self._entry)
        node.joinRequested.connect(self._join_request)
        node.deletesHeld.connect(self._held_deletes)
        self.activity = []
        for e in node.store.last(60):
            self._entry(e, quiet=True)
        self.pages.setCurrentIndex(1)
        self._live.start()
        self.refresh()
        if getattr(node, "foreign_owner", False):
            node.foreign_owner = False
            self._bar(tr("Another computer or Windows user opened this room, so its members will not follow this one. "
                         "Load the owner key saved there (Control panel), or open a new room."), 1, 20)

    def refresh(self):
        n = self.node
        if n is None:
            return
        host = n.role == "host"
        self.title.setText(safe_shown(n.store.get("room_name", "") or tr("Team room")))
        self.badge.setText(tr("Host (server)") if host else tr("Member"))
        states = {"host": tr("This computer is the room's server. Keep it on while the team works."),
                  "connected": tr("Connected - edits are shared as you work."),
                  "reconnecting": tr("The host cannot be reached. Keep working: your edits wait and are sent "
                                     "later. If the host does not come back, a member takes over."),
                  "rejoining": tr("Joining the room's new host…"), "idle": ""}
        if n.state == "reconnecting" and not n.takes_over():
            states["reconnecting"] = tr("The host cannot be reached. Keep working: your edits wait and are sent when "
                                        "the host is back.")
            if n.store.get("external") and not n.store.get("folder_carrier"):
                states["reconnecting"] += " " + tr("If you are in another place, ask the host to share the room's "
                                                   "Google Drive folder, then press Google Drive here.")
        self.state.setText(states.get(n.state, ""))
        self.refresh_folder()
        self.code.setText(session.room_code(n))
        self.tabs.setTabVisible(1, host)
        # members
        self.members.clear()
        counts = n.store.counts()
        pres = n.presence
        is_owner = host and n.my_rank() == 0
        feed.publish("team", {"members": 1 + sum(1 for m in n.roster if m.get("state") != "out" and m["id"] != n.me_id
                                                 and (m["id"] in pres or (m.get("host") and n.state == "connected")))})
        self.members.setColumnHidden(3, not is_owner)
        for m in n.roster:
            if m.get("state") == "out":
                continue
            if m["id"] == n.me_id:
                status = tr("you")
            elif m.get("host") and not host:
                status = tr("host") + (" · " + tr("online") if n.state == "connected" else "")
            elif m["id"] in pres:
                ed = pres[m["id"]].get("edit") or []
                status = tr("editing") if ed else tr("online")
            else:
                status = tr("away")
            it = QTreeWidgetItem([m.get("name", ""), status, str(counts.get(m["id"], 0)), ""])
            it.setIcon(0, QIcon(_dot(color_of(m["id"]))))
            it.setData(0, Qt.ItemDataRole.UserRole, m)
            self.members.addTopLevelItem(it)
            if is_owner and m["id"] != n.me_id:
                cb = QCheckBox()
                cb.setToolTip(tr("May become the room's host"))
                cb.blockSignals(True)
                cb.setChecked(rules.may_host(n.store, n.lookup_member, m["id"]))
                cb.blockSignals(False)
                cb.toggled.connect(lambda on, mid=m["id"]: self._set_host_right(mid, on))
                self.members.setItemWidget(it, 3, cb)
        for i in range(4 if is_owner else 3):
            self.members.resizeColumnToContents(i)
        self.make_host_btn.setVisible(n.can_make_host())
        self.enter_new_code_btn.setVisible(not host and bool(n.store.get("folder_carrier")))
        self._refresh_no_box_label()
        # conflicts
        picked = self._current_conflict()
        picked = picked.get("id") if picked else None
        self.conflicts.clear()
        cs = n.store.open_conflicts()
        for c in cs:
            lyr = n.layers.get(c["layer"])
            parts = _conflict_lines(c)
            it = QListWidgetItem(f"{lyr.name() if lyr else c['layer']} · #{c['fid']}\n" + "\n".join(parts))
            it.setData(Qt.ItemDataRole.UserRole, c)
            self.conflicts.addItem(it)
            if c.get("id") == picked:
                self.conflicts.blockSignals(True)     # the same choice as before: the map stays where it is
                self.conflicts.setCurrentItem(it)
                self.conflicts.blockSignals(False)
        self._fill_cards(cs)
        self.tabs.setTabText(2, tr("Conflicts") + (f" ({len(cs)})" if cs else ""))
        if host and n.hub is not None:
            self.door.blockSignals(True)
            self.door.setChecked(n.hub.open_door)
            self.door.blockSignals(False)
            self.approve.blockSignals(True)
            self.approve.setChecked(not n.hub.auto_accept)
            self.approve.blockSignals(False)
            external = bool(n.store.get("external"))
            drive_on = bool(n.store.get("folder_carrier"))
            self.outside_note.setText(
                tr("This room lets members outside this network in over a direct link. From mobile networks that link "
                   "often cannot be made.") + " " + (
                    tr("Members in other places use the room's Google Drive folder.") if drive_on else
                    tr("Set up Google Drive, share the folder with those members, and they choose it on their "
                       "computers.")))
            self.outside_drive.setVisible(not drive_on)
            self.outside_box.setVisible(external)
            self.freeze.blockSignals(True)
            self.freeze.setChecked(n.hub.frozen)
            self.freeze.blockSignals(False)
            self.peer_apply.blockSignals(True)
            self.peer_apply.setChecked(rules.peer_apply(n.store, n.lookup_member))
            self.peer_apply.setEnabled(n.my_rank() == 0)
            self.peer_apply.blockSignals(False)
            self._tick()

    def _tick(self):
        n = self.node
        if n is None:
            return
        presence = n.presence if n.role != "host" or n.hub is None else {
            k: v for k, v in n.hub.presence.items() if k != n.me_id and time.time() - v["ts"] < 20}
        self.overlay.update(presence, n.zones(), n.me_id)
        self._show_areas()
        if n.role == "host" and n.hub is not None and self.tabs.currentIndex() == 1:
            self._panel_numbers()
        if n.role == "host" and n.hub is not None and self.autobackup.isChecked() and time.time() - self._backup_at > 3600:
            self._backup(quiet=True)

    def _panel_numbers(self):
        n = self.node
        x = n.hub.numbers()
        members = [m for m in n.roster if m.get("state") != "out"]
        self.tiles["online"].set(f"{len(x['online'])} / {max(len(members) - 1, 0)}")
        self.tiles["per_min"].set(x["last_min"])
        self.tiles["today"].set(x["today"])
        total = max(x["today"], 1)
        self.tiles["merged"].set(x["merged"], tr("{p}% of today's changes").format(p=round(100 * x["merged"] / total)))
        self.tiles["conflicts"].set(x["conflicts"])
        self.tiles["apply"].set(tr("{ms} ms").format(ms=round(x["apply_ms"], 1)),
                                tr("slowest: {ms} ms").format(ms=round(x["apply_max"], 1)))
        self.tiles["queue"].set(x["queue"])
        self.tiles["traffic"].set(f"{_fmt_bytes(x['bytes_in'])} / {_fmt_bytes(x['bytes_out'])}",
                                  tr("{n} requests").format(n=x["requests"]))
        self.tiles["uptime"].set(_fmt_age(x["uptime"]))
        self.tiles["size"].set(_fmt_bytes(x["size"]))
        self.tiles["epoch"].set(max(x["epoch"] - 1, 0))
        nxt = sorted([m for m in members if not m.get("host")], key=lambda m: m.get("rank", 99))
        self.tiles["next"].set(nxt[0]["name"] if nxt else "–")
        self.spark.set_values(x["per_min"])
        names = {m["id"]: m.get("name", "") for m in n.roster}
        self.bars.set_rows(sorted(((names.get(k, k[:6]), v, k) for k, v in x["by"].items()), key=lambda r: -r[1]))
        # rebuilt only when who waits changes, and the selection stays on the same person
        shown = [self.waiting.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.waiting.count())]
        if shown != [r["id"] for r in x["waiting"]]:
            picked = self.waiting.currentItem()
            picked = picked.data(Qt.ItemDataRole.UserRole) if picked else None
            self.waiting.clear()
            for r in x["waiting"]:
                it = QListWidgetItem(f"{r['name']}   ·   {r['fingerprint']}")
                it.setData(Qt.ItemDataRole.UserRole, r["id"])
                self.waiting.addItem(it)
                if r["id"] == picked:
                    self.waiting.setCurrentItem(it)
        self.waiting_box.setVisible(bool(x["waiting"]))
        self.errors_list.clear()
        errors = x.get("errors") or []
        for err in reversed(errors):
            from datetime import datetime
            dt_str = datetime.fromtimestamp(err["ts"]).strftime("%H:%M:%S")
            self.errors_list.addItem(f"{dt_str}: {err['text']}")
        self.errors_box.setVisible(bool(errors))
        lines = [f"http://{a}:{n.hub.port}" for a in wire.local_addresses()]
        if n.external_url == "link:":
            lines.append(tr("Outside this network: a direct encrypted link ({n} connected through it)").format(
                n=n.link.members() if n.link is not None else 0))
        elif n.external_url:
            lines.append(n.external_url + "  (" + tr("outside") + ")")
        self.addresses.setText(tr("The room's addresses (the code finds them by itself):") + "\n" + "\n".join(lines))
        self._refresh_no_box_label()

    # ---- events ---------------------------------------------------------------------------------------
    def _cursor(self, pt):
        if self.node is not None:
            self.node.set_cursor(pt)

    def _bar(self, text, level=0, secs=6):
        from qgis.core import Qgis
        lv = {0: Qgis.MessageLevel.Info, 1: Qgis.MessageLevel.Warning, 2: Qgis.MessageLevel.Success}[level]
        # plain text: names and notices come from other members, and the message bar reads HTML (links)
        self.iface.messageBar().pushMessage(tr("Team room"), bar_text(text), lv, secs)

    def _status(self, level, text):
        msgs = {"lost": tr("The room's host cannot be reached. Keep working - your edits will be sent later."),
                "back": tr("Connected to the room again."),
                "new-code": tr("The room's code changed; this computer switched to the new one."),
                "deletes-held": tr("You are deleting many features at once: the host is asked to agree first."),
                "deletes-refused": tr("The host did not agree to your deletions: the features are back."),
                "undo-changed": tr("Someone changed this feature after you: bring back the version you want from "
                                   "its history."),
                "took-over": tr("The host stopped. This computer is now the room's server."),
                "rejoined": tr("Joined the room's new host. Your copy is up to date."),
                "handover": tr("Another computer holds the room. Joining it…"),
                "locked": tr("A layer's file is held by another program or cannot be written, so some changes are not "
                             "in it yet. Close that program: they are written by themselves."),
                "column-gone": tr("That column was deleted. Add it again under the same name, then keep your value."),
                "fields": tr("Only the host can add columns to a shared layer."),
                "data-only": tr(
                    "You only have data-entry rights on this layer: shapes cannot be added, moved or deleted."),
                "frozen": tr("The host froze editing for maintenance. You can look, not edit."),
                "unfrozen": tr("Editing is open again."),
                "base-too-large": tr("The room's files are over 2 GB and cannot be sent through the folder."),
                "clock-ahead": tr("This computer's clock is ahead. Fix the date and time; your edits wait until then."),
                "clock-wrong": tr("The clock of this computer is wrong, so the room's host refuses its messages. Set the "
                                  "date and time of Windows correctly. Your edits wait until then."),
                "external-download": tr("Downloading the tunnel program from Cloudflare (once, about 60 MB)…")}
        if level == "zone":
            self._bar(tr("{name} is working in this area right now.").format(name=text), 1, 5)
        elif level == "conflict":
            self._bar(tr("You and {name} changed the same thing. See Conflicts in the Team Room.").format(
                name=text or "?"), 1, 8)
            self._refresh.start()
        elif level == "notice":
            self._bar(text, 0, 15)
        elif text in msgs:
            self._bar(msgs[text], 2 if level == "ok" else 1)
        elif text.startswith("refused:"):
            why = text.split(":", 1)[1]
            if why.startswith("locked field: "):
                self._bar(tr("The field {f} is locked by the room's owner; your change was not kept.").format(
                    f=why.split(": ", 1)[1]), 1)
            else:
                self._bar({
                    "view only": tr("You can only view this layer; your change was not kept."),
                    "cannot delete": tr("You can edit this layer but not delete from it; the feature is back."),
                    "data entry only: cannot delete": tr(
                        "You only have data-entry rights on this layer; the feature is back."),
                    "data entry only: cannot add features": tr(
                        "You only have data-entry rights on this layer; new features cannot be added."),
                    "data entry only: the shape cannot change": tr(
                        "You only have data-entry rights on this layer; the shape change was not kept."),
                    "only the host changes fields": tr("Only the host can change columns of a shared layer."),
                    "frozen": tr("Editing is frozen by the host; your change was not kept."),
                    "outside your area": tr("That feature is outside your area of work; your change was not kept."),
                }.get(why, tr("The host did not accept a change: {w}").format(w=why)), 1)
        elif text.startswith(("rejoin:", "fault:")):   # the engine's own words are English: kept in the log
            QgsMessageLog.logMessage(text, "Biruni", Qgis.MessageLevel.Warning)
            self._bar(tr("Could not reconnect to the room yet. Your edits are kept and it is tried again.")
                      if text.startswith("rejoin:") else
                      tr("Something received from the room could not be handled. See the message log."), 1)
        elif text.startswith("external:"):
            self._bar(tr("Joining from outside could not start: {e}").format(e=text.split(":", 1)[1]), 1)
        elif level == "warn" and text:
            self._bar(text, 1)
        self._refresh.start()

    def _entry(self, e, quiet=False):
        n = self.node
        if n is None:
            return
        lyr = n.layers.get(e["layer"])
        what = tr("added a feature to {l}") if e["kind"] == "put" and not e.get("prev") else (
            tr("deleted a feature from {l}") if e["kind"] == "del" else tr("edited a feature in {l}"))
        if e["kind"] == "field":
            what = tr("added a column to {l}")
        text = f"{_when(e['ts'])}  {e.get('name') or '?'} " + what.format(l=lyr.name() if lyr else e["layer"])
        if e.get("note") == "merged":
            text += " · " + tr("joined with another edit")
        it = QListWidgetItem(text)
        it.setIcon(QIcon(_dot(color_of(e["author"]))))
        it.setData(Qt.ItemDataRole.UserRole, e)
        self.feed.insertItem(0, it)
        while self.feed.count() > 300:
            self.feed.takeItem(self.feed.count() - 1)
        if not quiet:
            self._refresh.start()

    def _join_request(self, req):
        self._bar(tr("{name} asks to join the room. Let them in from the Control panel.").format(name=req["name"]), 0, 10)
        self.tabs.setCurrentIndex(1)
        self.show()
        self.raise_()

    # ---- actions -------------------------------------------------------------------------------------------
    def open_room(self):
        if not QgsProject.instance().fileName():
            self._bar(tr("Save the map first: the room keeps its record next to it."), 1)
            return
        d = OpenDialog(self.iface.mainWindow())
        if run_dialog(d) != QDialog.DialogCode.Accepted or not d.layers():
            return
        session.set_my_name(d.me.text())
        try:
            node = session.open_room(d.layers(), d.name.text().strip() or tr("Team room"), d.approve.isChecked(),
                                     False, d.rights.currentData())
        except Exception as e:  # noqa: BLE001
            self._bar(tr("The room could not be opened: {e}").format(e=e), 1, 10)
            return
        self.attach(node)
        if d.way_drive.isChecked():
            self._drive_room()
            return
        self._bar(tr("The room is open. Give your team the code: {code}").format(code=session.room_code(node)), 2, 15)

    def _drive_room(self):
        """A new room over Google Drive: its folder is made at once, and the window says the two things to share."""
        d = drive_ui.DriveRoomDialog(self.node, self)
        d.create_folder()
        run_dialog(d)
        self.refresh_folder()

    def join_room(self):
        d = JoinDialog(self.iface.mainWindow())
        if d.exec() != QDialog.DialogCode.Accepted or not d.result_data:
            return
        self.open_ready(self._keep(d.result_data))

    # ---- a join the host accepted -------------------------------------------------------------------------
    def _keep(self, res):
        """Hold the accepted join until it is opened. -> the room's tag."""
        tag = session.codes.RoomKeys(res["code"]).tag
        self._ready[tag] = res
        if res.get("drive_folder"):      # over Drive it can be asked for again after a restart
            session.save_pending_join(res["code"], os.path.dirname(res["folder"]), drive_folder=res["drive_folder"],
                                      room_name=res["hello"]["room"].get("name", ""),
                                      offline_ok=bool(res.get("offline_ok")))
        self._refresh_pending()
        return tag

    @staticmethod
    def _unsaved():
        prj = QgsProject.instance()
        return bool(prj.isDirty() or temporary_with_features(prj) or any(
            isinstance(x, QgsVectorLayer) and x.isEditable() and x.isModified() for x in prj.mapLayers().values()))

    def _may_replace_map(self, name):
        """The room's map takes the place of the one on screen: only on the user's word when that one holds anything.
        False: later."""
        unsaved = self._unsaved()
        if not unsaved and not QgsProject.instance().mapLayers():
            return True
        box = QMessageBox(QMessageBox.Icon.Question, tr("Team room"),
                          tr("You were let in to the room {name}. Opening it closes the map on screen.")
                          .format(name=name), parent=self.iface.mainWindow())
        notes = []
        if unsaved:
            notes.append(tr("The map has unsaved changes: you are asked about saving them before it is closed."))
        temporary = temporary_with_features()
        if temporary:
            notes.append(tr("Temporary layers: {names}").format(names=", ".join(temporary[:5])))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText("\n".join(notes))
        yes = box.addButton(tr("Open the Room"), QMessageBox.ButtonRole.AcceptRole)
        later = box.addButton(tr("Later"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(yes)
        box.setEscapeButton(later)
        run_dialog(box)
        if box.clickedButton() is not yes:
            return False
        return not unsaved or leave_current(self.iface)    # the engine's questions: save, discard or stay

    def open_ready(self, tag):
        res = self._ready.get(tag)
        if res is None or self.node is not None or self._opening:
            return
        self._opening = True
        try:
            if not self._may_replace_map(res["hello"]["room"].get("name") or res["name"]):
                return
            if current() is not None:
                session.close_room(current())
            try:
                node, gone = session.finish_join(res)
            except Exception as e:  # noqa: BLE001 - kept: it can be tried again
                self._bar(tr("The room could not be opened: {e}").format(e=e), 1, 10)
                return
            del self._ready[tag]
            self.attach(node)
            text = tr("You are in the room. Edit as usual: your work is shared as you go.")
            if gone:
                text += " " + tr("Some layers are files only the host has: {names}").format(names=", ".join(gone[:5]))
            self._bar(text, 2, 12)
        finally:
            self._opening = False
            self._refresh_pending()

    def _offer_ready(self, tag):
        """A message with a button, not a window: a timer must not interrupt the user's work."""
        bar = self.iface.messageBar()
        res = self._ready[tag]
        item = bar.createMessage(tr("Team room"), bar_text(tr("You were let in to the room {name}.").format(
            name=res["hello"]["room"].get("name") or res["name"])))
        b = QPushButton(tr("Open the Room"))
        b.clicked.connect(lambda: QTimer.singleShot(0, lambda: (bar.popWidget(item), self.open_ready(tag))))
        item.layout().addWidget(b)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 0)

    def leave(self):
        if self.node is None:
            return
        host = self.node.role == "host"
        q = tr("Close the room? Members keep their copies and can no longer share edits until you open it again.") \
            if host else tr("Leave the room? Your copy stays on this computer.")
        if QMessageBox.question(self, tr("Team room"), q) != QMessageBox.StandardButton.Yes:
            return
        node = self.node
        self.attach(None)
        session.close_room(node, forget=not host)

    def undo(self):
        if self.node is None:
            return
        e = self.node.undo_last()
        if e is None:
            self._bar(tr("Nothing of yours to undo in this room."), 0, 4)

    def shared_folder(self):
        from . import folder as rf

        if self.node is None:
            return
        cur = self.node.store.get("folder_carrier") or ""
        if cur:
            box = QMessageBox(QMessageBox.Icon.Question, tr("Shared folder"),
                              tr("This room travels through:\n{0}").format(cur), parent=self)
            change = box.addButton(tr("Choose Another Folder…"), QMessageBox.ButtonRole.AcceptRole)
            stop = box.addButton(tr("Stop Using It"), QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is stop:
                rf.use_folder(self.node, None)
                self.refresh_folder()
                return
            if box.clickedButton() is not change:
                return
        d = QFileDialog.getExistingDirectory(self, tr("A folder the whole team syncs"), cur)
        if d:
            try:
                rf.use_folder(self.node, d)
            except rf.FolderError as e:
                why = e.args[0] if e.args else ""
                if why == "no-room-here":
                    msg = tr("No team room was found in that folder.")
                elif why == "no-parent":
                    msg = tr("That folder does not exist.")
                elif why == "not-host":
                    msg = tr("Only the host can create the room folder.")
                else:
                    msg = tr("Could not use that folder.")
                QMessageBox.warning(self, tr("Shared folder"), msg)
            except OSError as e:
                QMessageBox.warning(self, tr("Shared folder"), tr("Could not use that folder.") + " " + str(e))
            self.refresh_folder()

    def drive_wizard(self):
        if self.node is None:
            return
        d = drive_ui.DriveRoomDialog(self.node, self)
        run_dialog(d)
        self.refresh_folder()

    def _set_host_right(self, member_id, allow):
        if self.node is None:
            return
        try:
            self.node.set_host_right(member_id, allow)
        except PermissionError as e:
            self._bar(str(e), 1)
        self.refresh()

    def _make_me_host(self):
        if self.node is None or not self.node.can_make_host():
            return
        r = QMessageBox.question(
            self,
            tr("Make This Computer the Host"),
            tr("Use this only when the host's computer is gone. Changes only that computer had are lost."),
        )
        if r != QMessageBox.StandardButton.Yes:
            return
        res = self.node.make_me_host()
        if res == "ok":
            self._bar(tr("This computer is now the room's host."), 2, 8)
        elif res == "no-folder":
            self._bar(tr("The room's folder is not available on this computer."), 1, 8)
        else:
            self._bar(tr("Only members chosen by the room's owner can become the host."), 1, 8)
        self.refresh()

    def _enter_new_code(self):
        if self.node is None or self.node.role == "host":
            return
        code, ok = QInputDialog.getText(self, tr("Enter the Room's New Code"), tr("New room code"))
        if not ok or not code.strip():
            return
        if not self.node.apply_new_code(code.strip()):
            QMessageBox.warning(self, tr("Enter the Room's New Code"),
                                tr("No valid room was found in the folder for that code."))
            return
        self._bar(tr("Switched to the room's new code."), 2, 8)
        self.refresh()

    def _missing_box_members(self):
        n = self.node
        if n is None or n.role != "host" or n.hub is None:
            return []
        box_keys = n.store.get("box_keys") or {}
        return [m.get("name") or m["id"][:8] for m in n.hub.store.members()
                if m.get("state") != "out" and not box_keys.get(m["id"])]

    def _refresh_no_box_label(self):
        lab = getattr(self, "no_box_label", None)
        if lab is None:
            return
        missing = self._missing_box_members()
        if missing:
            lab.setText(safe_shown(tr("Give these members the new code yourself: {names}").format(names=", ".join(missing))))
            lab.setVisible(True)
        else:
            lab.setVisible(False)

    def _refresh_pending(self):
        waiting = [it for it in session.pending_joins() if it["tag"] not in self._ready]
        self.ready_button.setVisible(self.node is None and bool(self._ready))
        if self.node is not None or not (waiting or self._ready):
            self.pending_label.setVisible(False)
            self._pending_timer.stop()
            return
        lines = [tr("You were let in to the room {name}.").format(name=res["hello"]["room"].get("name") or res["name"])
                 for res in self._ready.values()]
        lines += [tr("Waiting for the host to let you in: {room}").format(room=it.get("room") or it["tag"][:8])
                  for it in waiting]
        self.pending_label.setText("\n".join(lines))
        self.pending_label.setVisible(True)
        if not waiting:
            self._pending_timer.stop()
            return
        if not self._pending_timer.isActive():
            self._pending_timer.start()
        self._poll_pending_joins()

    def _poll_pending_joins(self):
        if self.node is not None or self._pending_busy:
            return
        items = [it for it in session.pending_joins() if it["tag"] not in self._ready]
        if not items:
            self._refresh_pending()
            return
        self._pending_busy = True

        def run():
            for it in items:
                try:
                    res = session.join_from_folder(
                        it["code"], it["folder"], drive_folder=it.get("drive_folder") or None,
                        offline_ok=bool(it.get("offline_ok")), poll_once=True,
                    )
                    if res is not None:
                        self._pending_done.emit(res, "", it["tag"])
                        return
                except wire.WireError as e:
                    if "refused" in str(e):
                        self._pending_done.emit(None, "refused", it["tag"])
                        return
                except Exception:  # noqa: BLE001
                    pass
            self._pending_done.emit(None, "", "")

        threading.Thread(target=run, daemon=True).start()

    def _on_pending_join_done(self, res, err, tag):
        self._pending_busy = False
        if err == "refused" and tag:
            session.remove_pending_join(tag)
            self._bar(tr("The host did not let you in."), 1, 8)
            self._refresh_pending()
            return
        if res is not None:
            tag = self._keep(res)
            if self._unsaved() or QgsProject.instance().mapLayers():
                self._offer_ready(tag)
            else:
                self.open_ready(tag)      # nothing on screen to lose
        self._refresh_pending()

    def refresh_folder(self):
        """The shared folder's line, host sync table, waiting join requests, and offline warning."""
        from . import folder as rf

        lab = getattr(self, "folder_state", None)
        if lab is None:
            return
        c = rf.carrier_for(self.node)
        if c is None or self.node is None or c.node is not self.node:
            lab.setText("")
            self.folder_warning.setVisible(False)
            self.folder_table.setVisible(False)
            self.folder_waiting.setVisible(False)
            self.enter_new_code_btn.setVisible(False)
            return
        s = c.status
        state = s.get("state") or "ok"
        host = self.node.role == "host"
        self.folder_warning.setVisible(drive_ui.needs_offline_warning(s, self.node.store))
        self.enter_new_code_btn.setVisible(not host and bool(self.node.store.get("folder_carrier")))
        self.make_host_btn.setVisible(self.node.can_make_host())

        if host:
            rows = c.members_view()
            self.folder_table.clear()
            for r in rows:
                heard = _fmt_age(max(0, time.time() - r["last"])) if r.get("last") else tr("never")
                prog = tr("has {n} of {head} changes").format(n=r["seen"], head=r["head"])
                self.folder_table.addTopLevelItem(QTreeWidgetItem([r["name"], prog, heard]))
            self.folder_table.setVisible(bool(rows))
            waiting = list(self.node.hub.waiting.values()) if self.node.hub else []
            if waiting:
                self.folder_waiting.setText(safe_shown(tr("Waiting to join: {names}").format(
                    names=", ".join(r.get("name") or "?" for r in waiting))))
                self.folder_waiting.setVisible(True)
            else:
                self.folder_waiting.setVisible(False)
        else:
            self.folder_table.setVisible(False)
            self.folder_waiting.setVisible(False)

        when = time.strftime("%H:%M", time.localtime(s["last"])) if s.get("last") else "–"
        if state == "error" or s.get("error"):
            text = tr("Shared folder: cannot be reached ({0})").format((s.get("error") or "")[:120])
        elif state == "base-too-large":
            text = tr("Shared folder: the room's files are over 2 GB and cannot be sent through the folder")
        elif state == "no-drive":
            text = tr("Google Drive is not running")
        elif state == "missing":
            text = tr("The room's folder is gone from this computer - nothing is sent. Ask the host.")
        elif state == "no-marker":
            text = tr("This folder has no room")
        elif state == "host-silent":
            days = max(1, int((time.time() - float(s["host_made"])) // 86400)) if s.get("host_made") else 7
            text = tr("The host has not opened the room for {n} days").format(n=days)
        elif state == "rejoin-needed":
            text = tr("Fetching a fresh copy of the room")
        elif host:
            text = tr("Shared folder: synced at {0} · {1} other computers").format(when, s.get("devices", 0))
            if s.get("pending"):
                text += " · " + tr("{0} files still arriving").format(s["pending"])
        else:
            text = tr("Shared folder: synced at {0}").format(when)

        if not host and state in ("ok", "host-silent", "rejoin-needed"):
            heard = (_fmt_age(max(0, time.time() - s["host_made"]))
                     if s.get("host_made") is not None else tr("never"))
            out_n = self.node.store.outbox_count()
            parts = [text, tr("host heard: {0}").format(heard), tr("{n} of your changes wait").format(n=out_n)]
            if s.get("pending"):
                parts.append(tr("{0} files still arriving").format(s["pending"]))
            text = " · ".join(parts)
        if state in ("ok", "host-silent", "rejoin-needed"):
            extra = []
            if s.get("peer_applied"):
                extra.append(tr("{0} applied from teammates").format(s["peer_applied"]))
            if s.get("peer_waiting"):
                extra.append(tr("{0} waiting: a teammate's clock is ahead").format(s["peer_waiting"]))
            if extra:
                text = " · ".join([text] + extra)
        lab.setText(safe_shown(text))

    def time_machine(self):
        if self.node is None:
            return None
        from .timemachine import TimeMachine

        old = getattr(self, "_time_machine", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        self._time_machine = TimeMachine(self.iface.mainWindow(), self.node, self.iface)
        self._time_machine.show()
        return self._time_machine

    def history(self):
        n = self.node
        lyr = self.iface.activeLayer()
        key = n.key_of(lyr) if n and lyr else None
        if key is None or lyr.selectedFeatureCount() != 1:
            self._bar(tr("Select one feature of a shared layer first."), 1, 5)
            return
        run_dialog(HistoryDialog(self.iface.mainWindow(), n, key, lyr.selectedFeatureIds()[0], self.canvas))

    def _show_qr(self):
        drive_ui.show_qr(self.node, self)

    def _screen_source(self):
        """What the map shows while a change is made: the images (top first) and the scale."""
        names = []
        try:
            for lyr in QgsProject.instance().layerTreeRoot().checkedLayers():
                if lyr.type() == QgsMapLayer.LayerType.RasterLayer:
                    names.append(lyr.name())
        except RuntimeError:
            pass
        return {"img": names[:3], "scale": round(self.canvas.scale())}

    def _set_area(self, m):
        """The member may change features only inside the selected features of the current layer."""
        lyr = self.iface.activeLayer()
        sel = list(lyr.getSelectedFeatures()) if lyr is not None and hasattr(lyr, "getSelectedFeatures") else []
        a = area.make([f.geometry() for f in sel], lyr.crs()) if sel else None
        if a is None:
            self._bar(tr("Select the features that make the area first (a part of the work, a district…), "
                         "on any layer."), 1)
            return
        self.node.hub.set_area(m["id"], a)
        self._show_areas()
        self._bar(tr("{n} may now change features only inside the area shown on the map.").format(
            n=m.get("name", "")), 0)

    def _clear_areas(self):
        for b in self._area_bands:
            try:
                self.canvas.scene().removeItem(b)
            except RuntimeError:
                pass
        self._area_bands = []
        self._areas_key = None

    def _show_areas(self):
        """The areas of work on the map: every member's on the host, your own on a member's computer."""
        n = self.node
        want = {}
        if n is not None and n.role == "host" and n.hub is not None:
            for m in n.hub.store.members():
                a = area.of(m.get("rights"))
                if a and m.get("state") != "out":
                    want[m["id"]] = a
        elif n is not None:
            a = area.of((n.member or {}).get("rights"))
            if a:
                want[n.me_id or ""] = a
        key = json.dumps(want, sort_keys=True)
        if key == self._areas_key:
            return
        self._clear_areas()
        self._areas_key = key
        dest = self.canvas.mapSettings().destinationCrs()
        for mid, a in want.items():
            g = QgsGeometry.fromWkt(a["wkt"])
            src = QgsCoordinateReferenceSystem(a["crs"])
            if src.isValid() and dest.isValid() and src != dest:
                g.transform(QgsCoordinateTransform(src, dest, QgsProject.instance()))
            b = QgsRubberBand(self.canvas, Qgis.GeometryType.Polygon)
            b.setToGeometry(g, None)
            c = color_of(mid)
            b.setStrokeColor(c)
            fill = QColor(c)
            fill.setAlpha(18)
            b.setFillColor(fill)
            b.setWidth(2)
            b.setLineStyle(Qt.PenStyle.DashLine)
            self._area_bands.append(b)

    def _member_menu(self, pos):
        n = self.node
        it = self.members.itemAt(pos)
        if n is None or it is None or n.role != "host":
            return
        m = it.data(0, Qt.ItemDataRole.UserRole)
        if m.get("host"):
            return
        from ..menus.panels import Popup
        from ..menus.specs.panels import member_spec

        layers = tuple((key, layer.name()) for key, layer in n.layers.items())
        menu = Popup(self, member_spec(m, layers, area.of(m.get("rights")) is None))
        menu.popup(self.members.viewport().mapToGlobal(pos))

    def _member_action(self, mid, op, *args):
        n = self.node
        if n is None or n.role != "host":
            return
        member = next((m for m in n.roster if m["id"] == mid and m.get("state") != "out"), None)
        if not member or member.get("host") or mid == n.me_id:
            self._bar(tr("Unavailable"), 0)
            return
        if op == "rights":
            if args[0] in n.layers:
                n.hub.set_rights(mid, *args)
            else:
                self._bar(tr("Layer no longer available."), 0)
        elif op == "limit":
            self._set_area(member)
        elif op == "clear":
            n.hub.set_area(mid, None)
            self._show_areas()
        elif op == "back":
            self._revert_member(member, *args)
        elif op == "remove":
            n.hub.remove_member(mid)

    def _revert_member(self, m, secs):
        n = self.node
        if n is None or n.role != "host":
            return
        if secs is None:
            since = time.mktime(dt.date.today().timetuple())
        else:
            since = time.time() - secs if secs else 0
        count = len({(e["layer"], e["fid"]) for e in n.store.by_author_since(m["id"], since)})
        if not count:
            self._bar(tr("{name} changed nothing in that time.").format(name=m.get("name", "")), 0)
            return
        r = QMessageBox.question(self, tr("Take back this member's work"), safe_shown(tr(
            "Put the {n} features {name} changed back as they were before? What others changed in them afterwards "
            "is kept. Everyone gets the result; each feature can still be brought back from its history.").format(
            n=count, name=m.get("name", ""))))
        if r != QMessageBox.StandardButton.Yes:
            return
        done, left = n.revert_member(m["id"], since)
        text = tr("{d} features taken back.").format(d=done)
        if left:
            text += " " + tr("{k} were left as they are: others changed them too much since.").format(k=left)
        self._bar(text, 2)

    def _held_deletes(self, member_id):
        """The guard stopped a member deleting a lot at once: the host says yes or no."""
        n = self.node
        if n is None or n.hub is None:
            return
        name = next((m.get("name", "") for m in n.hub.store.members() if m["id"] == member_id), "?")
        bar = self.iface.messageBar()
        item = bar.createMessage(tr("Team room"), bar_text(tr(
            "{name} is deleting many features at once. Their deletions wait for you.").format(name=name)))
        yes, no = QPushButton(tr("Allow")), QPushButton(tr("Refuse"))

        def answer(allow):
            k = n.hub.release(member_id, allow) if n.hub is not None else 0
            bar.popWidget(item)
            self._bar((tr("{k} deletions carried out.") if allow else tr("{k} deletions refused; the features stay."))
                      .format(k=k), 2)
        yes.clicked.connect(lambda: answer(True))
        no.clicked.connect(lambda: answer(False))
        item.layout().addWidget(yes)
        item.layout().addWidget(no)
        from qgis.core import Qgis

        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)

    def _go_to_member(self, it, _col):
        p = (self.node.presence if self.node else {}).get(it.data(0, Qt.ItemDataRole.UserRole)["id"])
        if p and p.get("e"):
            self.canvas.setExtent(QgsRectangle(*p["e"]))
            self.canvas.refresh()

    def _go_to_entry(self, it):
        e = it.data(Qt.ItemDataRole.UserRole)
        lyr = self.node.layers.get(e["layer"]) if self.node else None
        if lyr is None:
            return
        f = lyr.getFeature(int(e["fid"]))
        if f.isValid() and f.hasGeometry():
            lyr.selectByIds([f.id()])
            self.canvas.zoomToSelected(lyr)

    # ---- conflicts as cards (merge engine) ------------------------------------------------------------
    def _fill_cards(self, conflicts):
        """Built again only when the open conflicts change, so that a refresh never moves the page under the
        user. Only the page shown is worked out (the current shapes are read for "Join both")."""
        engine = merge3.enabled("room")
        self.conflicts.setVisible(not engine)
        for b in self.conflict_buttons:
            b.setVisible(not engine)
        self.cards_scroll.setVisible(engine)
        dropped = self.node.store.get("lww_dropped", 0) if self.node is not None else 0
        self.lost_note.setText(tr("Older unanswered records of replaced values were removed to keep the list short: "
                                  "{n}").format(n=dropped) if dropped else "")
        self.lost_note.setVisible(bool(dropped))
        if not engine:
            self.legend.hide()
            return
        key = (id(self.node), tuple(c["id"] for c in conflicts))
        if key == self._cards_for:
            return
        self._cards_for = key
        self._cards_by = {str(c["id"]): c for c in conflicts}
        self._clear_shapes()
        by_layer = {}
        for c in conflicts:
            by_layer.setdefault(c["layer"], []).append(c)
        groups = []
        for layer, got in by_layer.items():
            lyr = self.node.layers.get(layer)
            groups.append((layer, words.name(lyr.name() if lyr else layer), len(got), _CardPage(self, got)))
        self.cards.set_said(groups)

    def _card(self, c):
        """One conflict as one card: what happened in words, and what may be done about it."""
        who = words.name(c.get("other") or "?")
        lww = c.get("mode") == "lww"
        items = c.get("items", [])
        kinds = {i.get("what") for i in items}
        if not lww:
            lines = [words.clean(x, 400) for x in _conflict_lines(c)]
            return said(str(c["id"]), tr("Feature {n}").format(n=words.count(c["fid"])), lines,
                        [("mine", tr("Keep mine")), ("keep", tr("Keep theirs"))])
        if "deleted" in kinds:
            title = tr("Feature {n}: {name} deleted it with a newer save. What you wrote is kept here.")
        elif "delete" in kinds:
            title = tr("Feature {n}: you deleted it, and a newer save by {name} brought it back.")
        else:
            title = tr("Feature {n}: {name} saved a newer change to it. Theirs is there now; yours is kept here.")
        lines = []
        for i in items:
            if i.get("what") == "field":
                lines.append(tr("{field}: yours {mine}, there now {now}").format(
                    field=words.column(i["field"]), mine=words.value(_shown(i.get("mine"))),
                    now=words.value(_shown(i.get("theirs")))))
        choices = [("mine", tr("Put mine back")), ("keep", tr("Keep what is there now"))]
        shapes = [i for i in items if i.get("what") == "geometry"]
        if shapes:
            lines.append(tr("The shape: your change is not in the shape that is there now."))
            if self._can_join(c, shapes):
                choices.append(("join", tr("Join both")))
            else:
                lines.append(tr("The two shapes cannot be joined: choose one of them."))
        return said(str(c["id"]), title.format(n=words.count(c["fid"]), name=who), lines, choices)

    def _can_join(self, c, shapes):
        from ..merge3.roads import room

        lyr = self.node.layers.get(c["layer"])
        cur = features.stored_state(lyr, c["fid"]) if lyr is not None else None
        return cur is not None and all(room.join_both(i, cur.get("g")) is not None for i in shapes)

    def _card_decided(self, qids, choice, _like, _min_move):
        try:
            c = self._cards_by.get(qids[0]) if qids else None
            if c is None or self.node is None:
                return
            self._clear_shapes()
            if choice == "join":
                if not self.node.resolve(c, True, join=True):
                    self._bar(tr("The two shapes cannot be joined: choose one of them."), 1, 8)
            else:
                self.node.resolve(c, choice == "mine")
            self._cards_for = None              # the pressed button comes up again if the conflict stays open
            self._refresh.start()
        except Exception:  # noqa: BLE001 - a slot
            logging.getLogger("biruni.merge3").exception("conflict decision")
            self._bar(tr("The decision could not be kept."), 1, 8)

    def _card_picked(self, row):
        """The shape there now (solid), yours (dashed) and the one both started from (dotted)."""
        try:
            c = self._cards_by.get(row.qid)
            lyr = self.node.layers.get(c["layer"]) if c is not None and self.node is not None else None
            if lyr is None:
                return
            before = next((i.get("base") for i in c.get("items", []) if i.get("what") == "geometry"), None)
            mine = (c.get("mine") or {}).get("g")
            cur = features.stored_state(lyr, c["fid"]) if c.get("mode") == "lww" else c.get("theirs")
            if self._shapes is None:
                self._shapes = mapview.Shapes(self.canvas, self)
            drawn = self._shapes.show(*(bytes.fromhex(g) if g else None for g in (before, (cur or {}).get("g"), mine)),
                                      layer_id=lyr.id())
            self.legend.setVisible(drawn)
        except Exception:  # noqa: BLE001 - a slot
            logging.getLogger("biruni.merge3").warning("conflict shapes", exc_info=True)

    def _clear_shapes(self):
        if self._shapes is not None:
            self._shapes.clear()
        self.legend.hide()

    def _current_conflict(self):
        it = self.conflicts.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _show_conflict(self):
        c = self._current_conflict()
        if c is None:
            return
        for b in self._bands:
            self.canvas.scene().removeItem(b)
        self._bands = []
        lyr = self.node.layers.get(c["layer"])
        if lyr is None:
            return
        for state, color in (((c.get("mine") or {}).get("g"), "#D6336C"), ((c.get("theirs") or {}).get("g"), "#1C7ED6")):
            if not state:
                continue
            g = QgsGeometry()
            g.fromWkb(bytes.fromhex(state))
            b = QgsRubberBand(self.canvas, g.type())
            b.setStrokeColor(QColor(color))
            fill = QColor(color)
            fill.setAlpha(40)
            b.setFillColor(fill)
            b.setWidth(2)
            b.setToGeometry(g, lyr)
            self._bands.append(b)
        f = lyr.getFeature(int(c["fid"]))
        if f.isValid():
            lyr.selectByIds([f.id()])
            self.canvas.zoomToSelected(lyr)
        self._bar(tr("Pink: your version. Blue: the other version."), 0, 6)

    def _resolve(self, mine):
        c = self._current_conflict()
        if c is None:
            return
        for b in self._bands:
            self.canvas.scene().removeItem(b)
        self._bands = []
        self.node.resolve(c, mine)

    def _decide(self, accept):
        it = self.waiting.currentItem() or (self.waiting.item(0) if self.waiting.count() == 1 else None)
        if it is None and self.waiting.count():
            self._bar(tr("Select the person in the list first."), 1)
        if it is not None and self.node and self.node.hub:
            self.node.hub.decide(it.data(Qt.ItemDataRole.UserRole), accept)
            self._panel_numbers()

    def _approve_toggled(self, on):
        if self.node and self.node.hub:
            self.node.hub.auto_accept = not on
            self.node.store.put("approve", bool(on))

    def _stop_outside(self):
        if not self.node:
            return
        self.node.stop_external()
        self.refresh()

    # ---- the owner's key: the room on a new computer (R2-4) ------------------------------------------------------
    def _password(self, title, text):
        word, ok = QInputDialog.getText(self, title, text, QLineEdit.EchoMode.Password)
        return word if ok else ""

    def _save_owner_key(self):
        title = tr("Save the Owner Key")
        word = self._password(title, tr("A password for the file (8 characters or more)"))
        if not word:
            return
        if len(word) < 8 or word != self._password(title, tr("The password again")):
            QMessageBox.warning(self, title, tr("The two passwords differ or are shorter than 8 characters. "
                                                "Nothing was saved."))
            return
        path, _ = QFileDialog.getSaveFileName(self, title, "room-owner.bks", "*.bks")
        if not path:
            return
        try:
            session.export_owner_key(path, word)
        except OSError as e:
            QMessageBox.warning(self, title, tr("The file could not be written: {e}").format(e=e))
            return
        self._bar(tr("Saved. With this file and its password, your rooms can be hosted on a new computer. Keep it "
                     "away from other people."), 2, 12)

    def _load_owner_key(self):
        title = tr("Load the Owner Key")
        if QMessageBox.question(self, title, tr(
                "Load it only on the computer that takes the old one's place. This computer then acts as the old one "
                "in every room, and rooms it joined as itself must be joined again. Go on?")) \
                != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getOpenFileName(self, title, "", "*.bks")
        if not path:
            return
        word = self._password(title, tr("The file's password"))
        if not word:
            return
        try:
            session.import_owner_key(path, word)
        except (OSError, ValueError):
            QMessageBox.warning(self, title, tr("The file was not loaded: wrong password, or not an owner key. "
                                                "Nothing was changed."))
            return
        session.close_room(self.node)
        self.attach(None)
        node = session.reopen()
        if node is not None:
            self.attach(node)

    def _change_code(self):
        """A new code for the room: after removing a member (who still knows the old one) or if the code leaked."""
        if not (self.node and self.node.hub):
            return
        r = QMessageBox.question(self, tr("Change the room code"), tr(
            "Make a new code for this room? The members in the room now get it sealed for them and switch by "
            "themselves in a few seconds. Removed members, and anyone else who knows the old code, can no longer "
            "find, read or join the room. Members who are not connected now will need the new code from you."))
        if r != QMessageBox.StandardButton.Yes:
            return
        new = self.node.change_code()
        if new:
            msg = tr("The new code is:\n\n{c}\n\nThe room switches to it in 20 seconds. Give it to members who "
                     "were not connected.").format(c=new)
            missing = self._missing_box_members()
            if missing:
                msg += "\n\n" + tr("Give these members the new code yourself: {names}").format(
                    names=", ".join(missing))
            QMessageBox.information(self, tr("Change the room code"), safe_shown(msg))

    def _freeze_toggled(self, on):
        if self.node and self.node.hub:
            self.node.hub.frozen = on
            self.node.hub._bump()

    def _peer_apply_toggled(self, on):
        if self.node and self.node.role == "host" and self.node.my_rank() == 0:
            self.node.set_peer_apply(on)

    def _send_notice(self):
        text = self.notice.text().strip()
        if text and self.node and self.node.hub:
            self.node.hub.notice = {"text": f"{self.node.ident['name']}: {text}", "ts": time.time()}
            self.node.hub._bump()
            self.notice.clear()
            self._bar(tr("Sent to everyone in the room."), 2, 4)

    def _backup(self, quiet=False):
        if not (self.node and self.node.hub):
            return
        self._backup_at = time.time()
        folder = os.path.join(os.path.dirname(self.node.store.path), "backups")
        try:
            dest = self.node.hub.backup(folder)
            if not quiet:
                self._bar(tr("Backed up to {p}").format(p=dest), 2, 8)
        except Exception as e:  # noqa: BLE001
            self._bar(tr("The backup failed: {e}").format(e=e), 1)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export the change log"), "room-changes.csv", "CSV (*.csv)")
        if not path:
            return
        from . import changelog

        try:
            changelog.write_log(self.node, path)
        except OSError as e:
            self._bar(tr("The file could not be saved: {e}").format(e=e.strerror or e), 1, 10)
            return
        self._bar(tr("Saved {p}").format(p=path), 2, 6)

    def _heat(self):
        n = self.node
        crs = QgsProject.instance().crs()
        out = QgsVectorLayer("Point?field=member:string&field=time:string", tr("Today's team work"), "memory")
        out.setCrs(crs)   # also a custom system, which has no authority code to write in the address
        feats = []
        since = time.mktime(dt.date.today().timetuple())   # today, not the last 24 hours
        seq = 0
        while True:
            rows = n.store.since(seq, 5000)
            if not rows:
                break
            seq = rows[-1]["seq"]
            for e in rows:
                if e["ts"] < since:
                    continue
                st = e.get("state") or e.get("prev") or {}
                lyr = n.layers.get(e["layer"])
                if not st.get("g") or lyr is None:
                    continue
                g = QgsGeometry()
                g.fromWkb(bytes.fromhex(st["g"]))
                c = g.centroid()
                if lyr.crs() != crs:
                    try:
                        c.transform(QgsCoordinateTransform(lyr.crs(), crs, QgsProject.instance()))
                    except Exception:  # noqa: BLE001
                        continue
                f = QgsFeature(out.fields())
                f.setAttributes([e["name"], _when(e["ts"])])
                f.setGeometry(c)
                feats.append(f)
        if not feats:
            self._bar(tr("No changes today yet."), 0, 4)
            return
        out.dataProvider().addFeatures(feats)
        r = QgsHeatmapRenderer()
        r.setRadius(18)
        ramp = QgsStyle.defaultStyle().colorRamp("Inferno") or QgsStyle.defaultStyle().colorRamp("Reds")
        if ramp:
            r.setColorRamp(ramp)
        out.setRenderer(r)
        out.setOpacity(0.75)
        QgsProject.instance().addMapLayer(out)

    def _probe(self):
        n = self.node
        if not (n and n.hub):
            return
        t0 = time.perf_counter()
        found = wire.find_on_network(n.keys, wire.Sealer(n.keys.key), wait=1.2)
        ms = (time.perf_counter() - t0) * 1000
        mine = [f for f in found if f.get("hid") == n.me_id]
        if mine:
            self._bar(tr("The room answers on this network ({ms} ms). Members here can find it by the code.").format(
                ms=round(ms)), 2, 8)
        else:
            self._bar(tr("The room does not answer on this network: Windows Firewall may be blocking Biruni GIS. "
                         "Allow it on private networks."), 1, 12)

    def shutdown(self):
        if self._shapes is not None:
            self._shapes.teardown()
            self._shapes = None
        self._live.stop()
        self._pending_timer.stop()
        self.overlay.clear()
        self._clear_areas()
        try:
            self.canvas.xyCoordinates.disconnect(self._cursor)
        except (TypeError, RuntimeError):
            pass
        if self.node is not None:
            node = self.node
            self.attach(None)
            session.close_room(node)


_DOCK = {}


def open_dock(plugin):
    d = _DOCK.get(id(plugin))
    if d is None:
        d = TeamDock(plugin)
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
        d.refresh_theme()
        _DOCK[id(plugin)] = d
        QgsApplication.instance().aboutToQuit.connect(d.shutdown)
    elif current() is not d.node:
        d.attach(current())
    d.show()
    d.raise_()
    return d


def close_dock(plugin):
    d = _DOCK.pop(id(plugin), None)
    if d is not None:
        d.shutdown()
        plugin.iface.mainWindow().removeDockWidget(d)
        d.deleteLater()


def _ask_code(parent, name, wrong=False):
    """Ask for the code of a room whose saved code cannot be read here. -> the typed text, or "" when cancelled."""
    from qgis.PyQt.QtWidgets import QInputDialog, QLineEdit

    text = tr("This map belongs to the room {name}, but the code saved for it cannot be read on this computer. "
              "Enter the room's code to follow it.").format(name=name or "?")
    if wrong:
        text = tr("That is not this room's code. ") + text
    code, ok = QInputDialog.getText(parent, tr("Team room"), text, QLineEdit.EchoMode.Normal, "")
    return code.strip() if ok else ""


def on_project_read(plugin):
    """A map that belongs to a room was opened: follow the room again and show the panel."""
    if current() is not None:
        d = _DOCK.get(id(plugin))
        if d is not None:
            d.attach(None)
        session.close_room(current())
    node, code_given = None, None
    while True:
        try:
            node = session.reopen(code=code_given)
            break
        except session.CodeNeeded as need:
            # the saved code cannot be read on this computer (another Windows user, or the map was copied): ask for it
            code_given = _ask_code(plugin.iface.mainWindow(), need.name, need.wrong)
            if not code_given:
                from qgis.core import Qgis

                plugin.iface.messageBar().pushMessage(
                    tr("Team room"), bar_text(tr(
                        "The room of this map ({name}) was not opened: its code cannot be read on this computer. "
                        "Open the map again and enter the room's code.").format(name=need.name or "?")),
                    Qgis.MessageLevel.Warning, 12)
                return
    if node is not None:
        open_dock(plugin).attach(node)
