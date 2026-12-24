"""The Publish My Map window: choose what is published, put it online under one link (Google Drive), or save a file."""
import datetime
import os
import threading
import time

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                                 QLabel, QLineEdit, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import current_code, tr
from ..ui_kit.dialogs import keep_one
from ..version import APP_NAME
from . import build, gdrive, maps, pack

ROLE = Qt.ItemDataRole.UserRole
PER_DAY, APART = 30, 60        # uploads of one map a day, and the seconds between two


def _why(e):
    """What a failed call to Google means, in plain words."""
    return {
        "offline": tr("Google could not be reached. Check the internet connection, then try again."),
        "signin": tr("The sign-in to Google has ended. Sign in again."),
        "denied": tr("Google was not given permission, so nothing was published."),
        "scope": tr("On Google's page, the box that lets Biruni keep its own files in Google Drive was not ticked. "
                    "Nothing was published."),
        "full": tr("Your Google Drive is full. Free some space, then try again."),
        "forbidden": tr("This Google account does not allow sharing with a link. Organisations often forbid it: use "
                        "another account, or save a file instead."),
        "gone": tr("The published map was not found in this Google account. It was deleted, or it belongs to another "
                   "account."),
        "busy": tr("Google is busy right now. Try again in a few minutes."),
    }.get(e.code) or tr("Google gave an unexpected answer: {e}").format(e=e.detail or e.code)


class PublishMapDialog(QDialog):
    def __init__(self, plugin, parent=None):
        from ..share.widgets import project_name

        super().__init__(parent)
        self.plugin = plugin
        self.map = maps.load()
        self.opened_for = maps._slot(None)       # this window belongs to one project
        QgsProject.instance().cleared.connect(self._project_gone)
        self.saved_path = self.link = ""
        self.setObjectName("BiruniPublishMap")
        self.setWindowTitle(tr("Publish My Map"))
        self.resize(620, 720)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 12)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        area.setWidget(body)
        outer.addWidget(area, 1)
        v = QVBoxLayout(body)
        v.setContentsMargins(22, 18, 22, 10)
        v.setSpacing(10)
        self.online = gdrive.ONLINE
        v.addWidget(self._text(tr(
            "Puts your map online under one link. It opens in any browser, on a phone or a computer, while your "
            "computer is off. Publishing again keeps the same link.") if self.online else tr(
            "Makes one encrypted file of your map. Send the file and its link: the map opens in any browser, on a "
            "phone or a computer, while your computer is off. Only those who have the link can open it.")))
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.title = QLineEdit(self.map["title"] or project_name())
        self.title.setMaxLength(120)
        self.by = QLineEdit(self.map["by"])
        self.by.setMaxLength(80)
        self.by.setPlaceholderText(tr("Optional: your name or your office"))
        if QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft:      # a Latin title stays on the right too
            for w in (self.title, self.by):
                w.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        form.addRow(tr("Map title"), self.title)
        form.addRow(tr("Published by"), self.by)
        v.addLayout(form)
        v.addWidget(self._text(tr(
            "Choose the layers, and the columns readers may see. Columns that look personal are not chosen. Only what "
            "is chosen goes into the file.")))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(230)
        self.tree.setAccessibleName(tr("Layers and columns to publish"))
        v.addWidget(self.tree, 1)
        self.warn = self._text("")
        self.warn.setObjectName("PubMapWarning")
        v.addWidget(self.warn)
        self._fill()
        self.tree.itemChanged.connect(self._changed)
        if self.online:
            v.addWidget(self._text(tr(
                "The map is encrypted on this computer, then kept in your own Google Drive. Google cannot read it, but "
                "its servers may be in another country: check that your work allows this.")))
        self.account = self._text("")
        self.account.setTextFormat(Qt.TextFormat.PlainText)
        self.sign_out_btn = QPushButton(tr("Sign out of Google"))
        self.sign_out_btn.clicked.connect(self.sign_out)
        ar = QHBoxLayout()
        ar.addWidget(self.account, 1)
        ar.addWidget(self.sign_out_btn)
        v.addLayout(ar)
        self.result_box = QWidget()
        rv = QVBoxLayout(self.result_box)
        rv.setContentsMargins(0, 4, 0, 0)
        self.done = self._text("")
        rv.addWidget(self.done)
        row = QHBoxLayout()
        self.qr = QLabel()
        self.qr.setAccessibleName(tr("QR code of the link"))
        row.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.advice = self._text("")
        col.addWidget(self.advice)
        self.copy_btn = QPushButton(tr("Copy the link"))
        self.folder_btn = QPushButton(tr("Show the file in its folder"))
        self.open_btn = QPushButton(tr("Open the page"))
        self.pause_btn = QPushButton(tr("Pause the map"))
        self.remove_btn = QPushButton(tr("Remove the map…"))
        for b in (self.copy_btn, self.folder_btn, self.open_btn, self.pause_btn, self.remove_btn):
            col.addWidget(b)
        self.pause_btn.clicked.connect(self.pause_or_resume)
        self.remove_btn.clicked.connect(self.remove)
        col.addStretch(1)
        row.addLayout(col, 1)
        rv.addLayout(row)
        self.result_box.setVisible(False)
        v.addWidget(self.result_box)
        self.copy_btn.clicked.connect(self.copy)
        self.folder_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.saved_path))))
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.link)))
        bb = QDialogButtonBox()
        bb.setContentsMargins(22, 0, 22, 0)
        self.ok = bb.addButton(tr("Publish") if self.online else tr("Save the map file…"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.file_btn = bb.addButton(tr("Save a file instead…"), QDialogButtonBox.ButtonRole.ActionRole)
        self.file_btn.setToolTip(tr("For a place with no internet, or where Google Drive is not allowed: you send the file yourself."))
        self.file_btn.setVisible(self.online)
        self.file_btn.clicked.connect(lambda: self.run())
        self.renew = bb.addButton(tr("Start a new link"), QDialogButtonBox.ButtonRole.ActionRole)
        self.renew.setToolTip(tr("The old link stops working for everyone, and the next publish gets a new one.") if self.online else
                              tr("The next file gets a new link. Files you sent before still open with the old link."))
        bb.addButton(tr("Close"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(lambda: self.publish() if self.online else self.run())
        bb.rejected.connect(self.reject)
        self.renew.clicked.connect(self.new_link)
        outer.addWidget(bb)
        for b in self.findChildren(QPushButton):      # Enter in a text box publishes; it never signs out or removes
            b.setAutoDefault(b is self.ok)
        self.ok.setDefault(True)
        self.ok.setObjectName("Primary")
        self._look()
        self._changed()
        self._account()
        if self.online and self.map["state"]:
            self._show_online()

    def _project_gone(self):
        """Another project was opened: this window holds the first one's link and must not write it there."""
        try:
            QgsProject.instance().cleared.disconnect(self._project_gone)
        except TypeError:
            pass
        self.opened_for = None
        self.close()

    def _same_project(self):
        now = maps._slot(None)
        if self.opened_for == "":                  # opened before the project had a name
            self.opened_for = now
        if now == self.opened_for:
            return True
        self._tell(tr("The project changed since this window was opened. Close it and open Publish My Map again."))
        return False

    def _look(self):
        from ..field_photos.capture_ui import tokens
        from ..widgets import panel_qss

        sheet = panel_qss(tokens(self), self.objectName())
        if sheet != self.styleSheet():
            self.setStyleSheet(sheet)

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)
        if e.type() == e.Type.PaletteChange and hasattr(self, "ok"):      # light <-> dark while the window is open
            self._look()

    def _text(self, t):
        w = QLabel(t)
        w.setWordWrap(True)
        return w

    # ---- what is published ----
    def _fill(self):
        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        root, kept = QgsProject.instance().layerTreeRoot(), self.map["fields"]
        for lyr in root.layerOrder():
            if not isinstance(lyr, QgsVectorLayer) or not lyr.isValid() or not lyr.isSpatial():
                continue
            node = root.findLayer(lyr.id())
            it = QTreeWidgetItem([lyr.name()])
            it.setData(0, ROLE, lyr.id())
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            chosen = kept.get(lyr.id())
            it.setCheckState(0, on if (chosen is not None or (not kept and (node is None or node.isVisible()))) else off)
            for f in build.fields_of(lyr):
                note = tr("marked personal") if f["locked"] else tr("may hold personal data")
                text = f["title"] + ("  (" + note + ")" if f["personal"] else "")
                ch = QTreeWidgetItem([text])
                ch.setData(0, ROLE, f["name"])
                ch.setData(0, ROLE + 1, f["personal"])
                ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ticked = f["name"] in chosen if chosen is not None else not f["personal"]
                ch.setCheckState(0, on if ticked and not f["locked"] else off)
                ch.setDisabled(f["locked"])
                it.addChild(ch)
            self.tree.addTopLevelItem(it)
        if self.tree.topLevelItemCount() == 1:
            self.tree.topLevelItem(0).setExpanded(True)

    def chosen(self):
        """-> ([layers], {layer id: [columns]}, how many chosen columns look personal)"""
        layers, fields, personal, on = [], {}, 0, Qt.CheckState.Checked
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            lyr = QgsProject.instance().mapLayer(it.data(0, ROLE))
            if it.checkState(0) != on or lyr is None:
                continue
            cols = [it.child(k) for k in range(it.childCount()) if it.child(k).checkState(0) == on]
            personal += sum(bool(c.data(0, ROLE + 1)) for c in cols)
            layers.append(lyr)
            fields[lyr.id()] = [c.data(0, ROLE) for c in cols]
        return layers, fields, personal

    def _changed(self, *_a):
        layers, _f, personal = self.chosen()
        self.warn.setText(tr("Columns chosen that may hold personal data: {n}. Publish them only if you may.")
                          .format(n=personal) if personal else "")
        self.warn.setVisible(bool(personal))
        self.ok.setEnabled(bool(layers))
        self.file_btn.setEnabled(bool(layers))

    # ---- making the file ----
    def run(self, path=None, quiet=False):
        from ..share.widgets import default_path

        if not self._same_project():
            return None
        if path is None:
            path, _f = QFileDialog.getSaveFileName(self, tr("Save the map file"), default_path(
                self.title.text().strip(), ".bmap"), tr("Biruni map") + " (*.bmap)")
            if not path:
                return None
        if not path.lower().endswith(".bmap"):
            path += ".bmap"
        rev = self.map["rev"] + 1
        r = self._make(rev, quiet)
        if r is None:
            return None
        try:
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(r["data"])
            os.replace(tmp, path)
        except OSError as e:
            self._tell(tr("The map file was not made: {e}").format(e=e), quiet)
            return None
        layers, fields = r["chosen"]
        self.map.update(rev=rev, fields=fields, title=self.title.text().strip(), by=self.by.text().strip())
        kept = maps.save(self.map)
        self.saved_path = path
        self.link = pack.link(self.map["key"], r["pub"], self.map["file"] if self.map["state"] == "live" else "")
        lines = [tr("Saved: {file} ({size} MB)").format(file="\u2068" + os.path.basename(path) + "\u2069",
                                                        size=max(0.1, round(r["size"] / 1e6, 1)))]
        if not kept:
            lines.append(tr("Save the project to keep this link for the next versions of the map."))
        self.done.setText("\n".join(lines + r["warnings"]))
        self.advice.setText(tr(
            "Send the file and the link to each reader. The link is the key of the map: send it only to people who "
            "may see it, best through a different way than the file."))
        self._show_link(file=True)
        self._log(len(layers), path)
        return r

    def _log(self, layers, where):
        act = getattr(self.plugin, "activity", None)
        if act is not None:
            try:
                act.log("share", "publish_map", self.title.text().strip(), "", layers, where)
            except Exception:  # noqa: BLE001 - the log never stops a publish
                pass

    def _make(self, rev, quiet):
        """Build the encrypted file of what is chosen. -> build()'s result, with "chosen"; None after a message"""
        layers, fields, _p = self.chosen()
        prog = None if quiet else self._progress(tr("Making the map file…"))

        def say(pct, text=""):
            if prog is not None:
                prog.setValue(pct)
                prog.setLabelText(text or tr("Making the map file…"))
                QApplication.processEvents()

        try:
            r = build.build(layers, fields, self.title.text(), self.map["key"], self.map["id"], rev,
                            by=self.by.text(), progress=say)
        except Exception as e:  # noqa: BLE001 - shown to the user
            if prog is not None:
                prog.close()
            self._tell(tr("The map file was not made: {e}").format(e=e), quiet)
            return None
        if prog is not None:
            prog.close()
        r["chosen"] = layers, fields
        return r

    def _progress(self, text, cancel=""):
        p = QProgressDialog(text, cancel, 0, 100, self)
        if not cancel:
            p.setCancelButton(None)
        p.setMinimumDuration(0)
        p.setAutoClose(False)
        p.setAutoReset(False)
        p.setWindowModality(Qt.WindowModality.WindowModal)
        p.setWindowTitle(tr("Publish My Map"))
        p.setValue(0)
        return p

    def _tell(self, text, quiet=False):
        if not quiet:
            QMessageBox.warning(self, APP_NAME, text)

    def _ask(self, text):
        return QMessageBox.question(self, APP_NAME, text) == QMessageBox.StandardButton.Yes

    # ---- online: the publisher's own Google Drive ----
    def _work(self, fn, text):
        """Run fn(progress, cancelled) in a thread while the window stays alive. -> its result, or raises DriveError"""
        box, state, stop = {}, [0], threading.Event()

        def go():
            try:
                box["r"] = fn(lambda pct: state.__setitem__(0, pct), stop.is_set)
            except gdrive.DriveError as e:
                box["e"] = e
            except Exception as e:  # noqa: BLE001 - shown to the user
                box["e"] = gdrive.DriveError("other", f"{type(e).__name__}: {e}")

        prog = self._progress(text, tr("Cancel"))
        t = threading.Thread(target=go, daemon=True)
        t.start()
        while t.is_alive():
            if prog.wasCanceled():
                stop.set()
            else:
                prog.setValue(min(99, state[0]))
            QApplication.processEvents()
            t.join(0.03)
        prog.close()
        if "e" in box:
            raise box["e"]
        return box.get("r")

    def _open_browser(self, url):
        QDesktopServices.openUrl(QUrl(url))

    def _sign_in(self):
        s = gdrive.SignIn(tr("You can close this page and return to Biruni."), current_code())
        self._open_browser(s.url)
        gdrive.Drive.keep(self._work(lambda _p, stop: s.wait(stop), tr("Finish signing in to Google in your browser…")))

    def _drive(self, fn, text):
        """fn(drive, progress, cancelled) with a working sign-in: asks for it at first, or once more when it ended."""
        if not gdrive.Drive.signed_in():
            self._sign_in()
        d = gdrive.Drive()
        try:
            r = self._work(lambda p, c: fn(d, p, c), text)
        except gdrive.DriveError as e:
            if e.code != "signin":
                raise
            self._sign_in()
            r = self._work(lambda p, c: fn(d, p, c), text)
        self._account()
        return r

    def _account(self, name=""):
        on = self.online and gdrive.Drive.signed_in()
        if name:
            self._name = name
        who = getattr(self, "_name", "")
        self.account.setText((tr("Google account: {name}").format(name="\u2068" + who + "\u2069") if who
                              else tr("Signed in to Google Drive.")) if on else "")
        self.account.setVisible(on)
        self.sign_out_btn.setVisible(on)

    def sign_out(self):
        gdrive.Drive.forget()
        self._name = ""
        self._account()

    def publish(self):
        """Build, upload and share. -> the link, or None after a message"""
        if not self._same_project():
            return None
        if not QgsProject.instance().fileName():
            self._tell(tr("Save the project first: Biruni keeps the map's link with it, to update or remove the map later."))
            return None
        now = time.time()
        self.map["pubs"] = [t for t in self.map["pubs"] if now - 86400 < t <= now]
        if len(self.map["pubs"]) >= PER_DAY:
            self._tell(tr("This map was published {n} times today. Publish it again tomorrow.").format(n=PER_DAY))
            return None
        if self.map["pubs"] and now - self.map["pubs"][-1] < APART:
            self._tell(tr("This map was published a moment ago. Wait a minute, then publish again."))
            return None
        try:
            if not gdrive.Drive.signed_in():
                self._sign_in()
        except gdrive.DriveError as e:
            if e.code != "cancelled":
                self._tell(_why(e))
            return None
        rev = self.map["rev"] + 1
        r = self._make(rev, False)
        if r is None:
            return None
        layers, fields = r["chosen"]
        # kept before the upload: if it stops half way, the next version still gets a higher number
        self.map.update(rev=rev, fields=fields, title=self.title.text().strip(), by=self.by.text().strip(), pub=r["pub"])
        if not maps.save(self.map):
            self._tell(tr("The map's key could not be kept on this computer, so nothing was published."))
            return None

        def go(d, progress, cancelled):
            name = d.account()
            return d.publish(r["data"], self.map["file"], lambda fid: self.map.__setitem__("file", fid), progress, cancelled), name

        try:
            up, name = self._drive(go, tr("Uploading to your Google Drive…"))
        except gdrive.DriveError as e:
            maps.save(self.map)
            if e.code == "gone" and self.map["file"]:
                if self._ask(_why(e) + "\n\n" + tr("Publish it again with a new link? The old link will not show the new map.")):
                    self._fresh()
                    return self.publish()
            elif e.code != "cancelled":
                self._tell(_why(e))
            return None
        self._account(name)
        self.map.update(file=up["id"], state="live", when=int(time.time()))
        self.map["pubs"].append(time.time())
        maps.save(self.map)
        warn = list(r["warnings"])
        if up["old"]:
            warn.append(tr("Google has not deleted the previous version yet. It deletes old versions by itself after 30 days."))
        self._show_online(warn)
        self._log(len(layers), "Google Drive")
        return self.link

    def _show_online(self, warnings=()):
        live = self.map["state"] == "live"
        self.link = pack.link(self.map["key"], self.map["pub"], self.map["file"])
        day = datetime.datetime.fromtimestamp(self.map["when"]).strftime("%Y-%m-%d %H:%M") if self.map["when"] else ""
        text = (tr("Online since {day}. Version {n}.") if live else tr(
            "Paused. The link does not open the map, and copies on readers' devices are erased when they next open it "
            "with internet.")).format(day="\u2068" + day + "\u2069", n=self.map["rev"])
        self.done.setText("\n".join([text, *warnings]))
        self.advice.setText(tr(
            "Send this link to your readers; they need nothing else. The link is the key of the map: whoever has it can "
            "open it."))
        self.pause_btn.setText(tr("Pause the map") if live else tr("Resume the map"))
        self.ok.setText(tr("Publish the new version"))
        self._show_link(file=False)

    def _show_link(self, file):
        self._show_qr()
        self.copy_btn.setText(tr("Copy the link"))
        self.folder_btn.setVisible(file)
        self.pause_btn.setVisible(not file)
        self.remove_btn.setVisible(not file)
        self.result_box.setVisible(True)

    def _do(self, fn, text):
        try:
            self._drive(lambda d, _p, _c: fn(d), text)
            return True
        except gdrive.DriveError as e:
            if e.code != "cancelled":
                self._tell(_why(e))
            return False

    def pause_or_resume(self):
        if not self._same_project():
            return
        live, fid = self.map["state"] == "live", self.map["file"]
        if self._do((lambda d: d.pause(fid)) if live else (lambda d: d.share(fid)), tr("Talking to Google Drive…")):
            self.map["state"] = "paused" if live else "live"
            maps.save(self.map)
            self._show_online()

    def remove(self):
        if not self._same_project():
            return
        if not self._ask(tr("Remove this map for good? Its link stops working, the file is deleted from your Google Drive, "
                            "and copies on readers' devices are erased when they next open it with internet.")):
            return
        fid = self.map["file"]
        if self._do(lambda d: d.remove(fid), tr("Talking to Google Drive…")):
            self._fresh()

    def _fresh(self):
        self.reset_link()
        self.ok.setText(tr("Publish") if self.online else tr("Save the map file…"))

    def _show_qr(self):
        from ..gps.browser import qr_png
        from ..vendor import ensure_vendor

        ensure_vendor()
        pm = QPixmap()
        pm.loadFromData(qr_png(self.link, 4))
        self.qr.setPixmap(pm)
        self.qr.setMinimumSize(pm.size())

    def copy(self):
        QApplication.clipboard().setText(self.link)
        self.copy_btn.setText(tr("Copied"))

    def new_link(self):
        if not self._same_project():
            return
        if self.map["file"]:
            if not self._ask(tr("Start a new link? The map under the old link is deleted from your Google Drive, and the "
                                "old link stops working for everyone. Then publish to get the new link.")):
                return
            fid = self.map["file"]
            if not self._do(lambda d: d.remove(fid), tr("Talking to Google Drive…")):
                return                     # still online: keep its record, or nobody could remove it
        elif not self._ask(tr("The next file will have a new link. Files you sent before still open with the old link. "
                              "Continue?")):
            return
        self._fresh()

    def reset_link(self):
        fresh = maps.new()
        self.map.update({k: fresh[k] for k in ("id", "key", "rev", "file", "state", "pub", "when")})
        maps.save(self.map)                # the day's count stays
        self.link = ""
        self.result_box.setVisible(False)
        self.copy_btn.setText(tr("Copy the link"))


def open_dialog(plugin):
    """-> the window (kept on the plugin so it is not collected)"""
    win = None
    try:
        win = getattr(plugin, "iface", plugin).mainWindow()
    except Exception:  # noqa: BLE001 - no main window (tests)
        pass
    dlg = PublishMapDialog(plugin, win)
    keep_one(plugin, "_publish_map_dialog", dlg)
    dlg.show()
    return dlg
