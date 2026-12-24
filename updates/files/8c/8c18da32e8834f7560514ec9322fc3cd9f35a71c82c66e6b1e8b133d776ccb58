"""Google Drive wizard and warning helpers for team rooms."""
import os
import subprocess

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
                                 QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout)

from ..field_photos import drive, drive_guide
from ..i18n import tr
from ..project import safe_name
from . import folder as rf
from . import rules, session



def dress(dialog, name, plugin=None):
    """The look of Biruni's own windows for a dialog: margins, colours and buttons (light or dark)."""
    from ..ui_kit.qss import kit_qss
    from ..ui_kit.tokens import ambient, tokens

    dialog.setObjectName(name)
    dialog.setStyleSheet(kit_qss(tokens(plugin) if plugin is not None else ambient(dialog), name))
    lay = dialog.layout()
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(10)


def fit(dialog):
    """As tall as its wrapped texts need: Qt leaves a window at the height it had before they were filled."""
    lay = dialog.layout()
    lay.activate()
    if lay.hasHeightForWidth():
        dialog.resize(dialog.width(), max(dialog.minimumSizeHint().height(), lay.totalHeightForWidth(dialog.width())))


def named(widget, name):
    widget.setObjectName(name)
    return widget


def drive_here():
    """True when Google Drive for desktop has a folder on this computer."""
    try:
        return bool(drive.suggest_roots())
    except OSError:
        return False


def member_steps_text():
    """One step a line, so each keeps its own direction."""
    return "\n".join((
        tr("1. Open Google Drive in the browser → Shared with me."),
        tr("2. Right-click the room's folder → Organize → Add shortcut → My Drive."),
        tr("3. In File Explorer, right-click that folder → Offline access → Available offline (required).")))


def offline_warning_text():
    return tr(
        "This folder is streamed from Google Drive. Make it available offline, or changes may arrive late "
        "and Biruni may wait for downloads."
    )


def needs_offline_warning(status, store):
    """True when streamed without offline confirmation, or placeholders/slow/unreadable files were seen."""
    if not status:
        return False
    if status.get("streamed") and not (store.get("folder_offline_ok") if store else False):
        return True
    if int(status.get("unreadable") or 0) > 0 or bool(status.get("slow")):
        return True
    if int(status.get("placeholders") or 0) > 0:
        return True
    return False


def show_qr(node, parent):
    """Show the room code as a QR code dialog."""
    from ..gps.browser import qr_png
    from ..vendor import ensure_vendor

    ensure_vendor()
    code = session.room_code(node)
    pm = QPixmap()
    pm.loadFromData(qr_png(code, 8))
    d = QDialog(parent)
    d.setWindowTitle(tr("Room code"))
    v = QVBoxLayout(d)
    img = QLabel()
    img.setPixmap(pm)
    img.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.addWidget(img)
    lab = QLabel(code)
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.addWidget(lab)
    d.exec()


def _open_in_explorer(path):
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def _left_out_lines(items):
    why_map = {"raster": tr("raster"), "too large": tr("too large")}
    lines = []
    for item in items or ():
        why = why_map.get(item.get("why"), item.get("why") or "")
        lines.append(tr("{layer}: stays on this computer ({why}). Hand it over separately.").format(
            layer=item.get("name", ""), why=why))
    return "\n".join(lines)


class DriveRoomDialog(QDialog):
    """Wizard for setting up and managing a team room over Google Drive."""

    def __init__(self, node, parent=None):
        super().__init__(parent)
        self.node = node
        self.setWindowTitle(tr("Team over Google Drive"))
        self._lay = QVBoxLayout(self)
        from ..theme import TOKENS

        t = TOKENS["dark" if self.palette().window().color().lightness() < 128 else "light"]
        self.warning_label = QLabel(offline_warning_text())
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet(f"color: {t['warning']}; font-weight: bold;")
        self.left_out_label = QLabel()
        self.left_out_label.setWordWrap(True)

        if node.role == "host":
            self._build_host()
        else:
            self._build_member()

        self._lay.addWidget(self.left_out_label)
        self._lay.addWidget(self.warning_label)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        self._lay.addWidget(bb)
        self.refresh()
        dress(self, "BiruniDriveRoom")
        self.resize(540, 200)
        fit(self)

    def _build_host(self):
        self.create_btn = QPushButton(tr("Create the Folder"))
        self.create_btn.clicked.connect(self.create_folder)
        self._lay.addWidget(self.create_btn)

        self.no_drive_label = QLabel(tr("Google Drive for desktop is not running on this computer."))
        self.no_drive_label.setWordWrap(True)
        self.no_drive_label.setVisible(False)
        self._lay.addWidget(self.no_drive_label)
        self.get_drive_btn = QPushButton(tr("Get Google Drive for desktop"))
        self.get_drive_btn.clicked.connect(lambda: drive_guide.open_download())
        self.get_drive_btn.setVisible(False)
        self._lay.addWidget(self.get_drive_btn)

        self.choose_btn = QPushButton(tr("Choose a Folder…"))
        self.choose_btn.clicked.connect(self._choose_host_folder)
        self.choose_btn.setVisible(False)
        self._lay.addWidget(self.choose_btn)

        # the two things the team needs, each with its own buttons: the folder, and the code apart from it
        self.share_title = named(QLabel(tr("1. Share the folder")), "Section")
        self._lay.addWidget(self.share_title)
        self.host_steps = QLabel()
        self.host_steps.setWordWrap(True)
        self._lay.addWidget(self.host_steps)

        row = QHBoxLayout()
        self.web_btn = named(QPushButton(tr("Open Google Drive")), "Primary")
        self.web_btn.clicked.connect(self._open_web)
        row.addWidget(self.web_btn)
        self.explorer_btn = QPushButton(tr("Show in Explorer"))
        self.explorer_btn.clicked.connect(self._show_explorer)
        self.copy_name_btn = QPushButton(tr("Copy the Folder's Name"))
        self.copy_name_btn.clicked.connect(self._copy_name)
        for b in (self.explorer_btn, self.copy_name_btn):
            row.addWidget(named(b, "Secondary"))
        row.addStretch(1)
        self._lay.addLayout(row)

        self.code_title = named(QLabel(tr("2. Give the room code")), "Section")
        self._lay.addWidget(self.code_title)
        self.code_hint = QLabel(tr("By phone, QR or in person, never inside Google Drive: the folder alone opens nothing."))
        self.code_hint.setWordWrap(True)
        self._lay.addWidget(self.code_hint)
        row = QHBoxLayout()
        self.code_label = QLabel("\u2066" + session.room_code(self.node) + "\u2069")
        f = self.code_label.font()
        f.setFamily("Consolas")
        f.setPointSizeF(f.pointSizeF() * 1.4)
        self.code_label.setFont(f)
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.code_label)
        row.addStretch(1)
        self.copy_code_btn = named(QPushButton(tr("Copy the Code")), "Secondary")
        self.copy_code_btn.clicked.connect(self._copy_code)
        row.addWidget(self.copy_code_btn)
        self.qr_btn = named(QPushButton(tr("Show as QR")), "Secondary")
        self.qr_btn.clicked.connect(self._qr)
        row.addWidget(self.qr_btn)
        self._lay.addLayout(row)

    def _build_member(self):
        self.member_steps = QLabel(member_steps_text())
        self.member_steps.setWordWrap(True)
        self._lay.addWidget(self.member_steps)

        self.offline_cb = QCheckBox(tr("I made the folder available offline"))
        self.offline_cb.setChecked(bool(self.node.store.get("folder_offline_ok")))
        self.offline_cb.toggled.connect(self._offline_toggled)
        self._lay.addWidget(self.offline_cb)

        self.choose_member_btn = QPushButton(tr("Choose a Folder…"))
        self.choose_member_btn.clicked.connect(self._choose_member_folder)
        self._lay.addWidget(self.choose_member_btn)

    def _offline_toggled(self, on):
        self.node.store.put("folder_offline_ok", bool(on))
        self.node.changed.emit()
        self.refresh()

    def _folder_name(self):
        room_name = self.node.store.get("room_name", "") or "Room"
        clean = safe_name(room_name) or "Room"
        return f"Biruni Team - {clean}"

    def _finish_host_folder(self, parent):
        rf.create_room_folder(self.node, parent)
        if self.node.my_rank() == 0 and self.node.store.get(rules.PKEY) is None:
            self.node.set_peer_apply(True)
        rf.use_folder(self.node, parent)
        self.refresh()

    def _setup_host_parent(self, root):
        parent = os.path.join(root, self._folder_name())
        if not os.path.isdir(parent):
            os.mkdir(parent)
        self._finish_host_folder(parent)
        return parent

    def create_folder(self):
        """Host: create 'Biruni Team - <name>' under the first suggested Drive root."""
        roots = drive.suggest_roots()
        if not roots:
            self.no_drive_label.setVisible(True)
            self.get_drive_btn.setVisible(True)
            self.choose_btn.setVisible(True)
            return None
        self.no_drive_label.setVisible(False)
        self.get_drive_btn.setVisible(False)
        self.choose_btn.setVisible(False)
        try:
            return self._setup_host_parent(roots[0])
        except (OSError, rf.FolderError) as e:
            QMessageBox.warning(self, tr("Team over Google Drive"), str(e))
            return None

    def _choose_host_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("Choose a Folder…"))
        if not d:
            return
        try:
            if os.path.basename(os.path.normpath(d)) == self._folder_name():
                self._finish_host_folder(d)
            else:
                self._setup_host_parent(d)
        except (OSError, rf.FolderError) as e:
            QMessageBox.warning(self, tr("Team over Google Drive"), str(e))

    def _choose_member_folder(self):
        cur = self.node.store.get("folder_carrier") or ""
        d = QFileDialog.getExistingDirectory(self, tr("Choose a Folder…"), cur)
        if not d:
            return
        try:
            rf.use_folder(self.node, d)
        except (OSError, rf.FolderError) as e:
            why = e.args[0] if e.args else ""
            msg = tr("No team room was found in that folder.") if why == "no-room-here" else tr(
                "Could not use that folder.")
            QMessageBox.warning(self, tr("Team over Google Drive"), msg)
        self.refresh()

    def _show_explorer(self):
        folder = self.node.store.get("folder_carrier") or ""
        if folder and os.path.isdir(folder):
            _open_in_explorer(folder)

    def _open_web(self):
        self._copy_name()
        QDesktopServices.openUrl(QUrl("https://drive.google.com/drive/my-drive"))

    def _copy_code(self):
        QApplication.clipboard().setText(session.room_code(self.node))

    def _qr(self):
        show_qr(self.node, self)

    def _copy_name(self):
        folder = self.node.store.get("folder_carrier") or ""
        name = os.path.basename(os.path.normpath(folder)) if folder else self._folder_name()
        cb = QApplication.clipboard()
        if cb is not None and name:
            cb.setText(name)

    def refresh(self):
        """Update visible instructions, buttons, left-out layers, and offline warning."""
        folder = self.node.store.get("folder_carrier") or ""
        if self.node.role == "host":
            has_folder = bool(folder)
            for w in (self.share_title, self.host_steps, self.web_btn, self.explorer_btn, self.copy_name_btn,
                      self.code_title, self.code_hint, self.code_label, self.copy_code_btn, self.qr_btn):
                w.setVisible(has_folder)
            self.create_btn.setVisible(not has_folder)
            if has_folder:
                name = os.path.basename(os.path.normpath(folder))
                self.host_steps.setText(tr(
                    "Right-click «{name}» in Google Drive → Share, add each member's Google address with the role "
                    "Editor, then Send. The folder's name is copied for the search box."
                ).format(name="\u2068" + name + "\u2069"))
            left_out = self.node.hub.base_left_out() if self.node.hub is not None else []
        else:
            left_out = self.node.store.get("folder_left_out") or []

        lo_text = _left_out_lines(left_out)
        self.left_out_label.setText(lo_text)
        self.left_out_label.setVisible(bool(lo_text))

        c = rf.carrier_for(self.node)
        status = c.status if c is not None else {}
        self.warning_label.setVisible(needs_offline_warning(status, self.node.store))
        fit(self)
