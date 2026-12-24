"""Step 3 of the dashboard designer: put the dashboard online so it opens while the computer is off. One sealed file in the user's own
Google Drive, one link. The page says what leaves this computer before anything does, and what nobody can promise (nobody is
counted; how fast a pause works)."""
import datetime
import os
import threading
import time

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QApplication, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                                 QMessageBox, QProgressBar, QPushButton, QScrollArea, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import current_code, tr
from ..pubmap import gdrive
from ..pubmap.dialog import APART, PER_DAY, _why
from ..ui_kit import fmt, safe
from ..ui_kit import tokens as tk
from ..ui_kit.banner import Banner
from ..ui_kit.chips import Segmented
from ..ui_kit.qss import kit_qss
from ..ui_kit.section import Section
from ..version import APP_NAME
from . import model, pub_build, pub_pack, pub_store

ROLE = Qt.ItemDataRole.UserRole
NAME = ("biruni-dash-", ".bdash")
DAYS = (("0", "No end"), ("1", "1 day"), ("7", "1 week"), ("30", "1 month"))
WHY = {      # why a widget is not in the file
    "personal": "reads a personal column",
    "feed": "needs this computer to be on",
    "totals": "would show one row at a time",
    "unsupported": "is not shown in the browser file",
    "empty": "has nothing left to show",
    "error": "could not be made",
}


class PublishPage(QWidget):
    closed = pyqtSignal()                    # the user pressed Back

    def __init__(self, plugin, dash_id, parent=None):
        super().__init__(parent)
        self.plugin, self.dash_id = plugin, dash_id
        self.d = model.get(QgsProject.instance(), dash_id) or {}
        self.item = pub_store.load(dash_id)
        self.saved_path = self.link = ""
        self.online = gdrive.ONLINE
        self._busy = False
        self._name = ""
        self._conns = safe.Connections()
        self.setObjectName("BiruniPublishDash")
        self.setMinimumSize(860, 520)
        title = self.item["title"] or self.d.get("title") or tr("Dashboard")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._header())
        body = QHBoxLayout()
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(18)
        body.addWidget(self._scroll(self._left(title)), 11)
        body.addWidget(self._scroll(self._right()), 9)
        col.addLayout(body, 1)
        for b in self.findChildren(QPushButton):          # Enter in a text box publishes; it never signs out or removes
            b.setAutoDefault(b is self.ok)
        self.ok.setDefault(True)
        self._look()
        self._account()
        self._fill()
        self._intro()
        self._say("info", tr("Not online."))
        if self.online and self.item["state"]:
            self._show_online()

    # ---- the parts of the page ----
    def _text(self, t="", name=""):
        w = QLabel(t)
        w.setWordWrap(True)
        w.setTextFormat(Qt.TextFormat.PlainText)
        if name:
            w.setObjectName(name)
        return w

    def _scroll(self, inner):
        a = QScrollArea()
        a.setWidgetResizable(True)
        a.setFrameShape(QFrame.Shape.NoFrame)
        a.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        a.setWidget(inner)
        return a

    def _header(self):
        h = QFrame()
        h.setObjectName("KitHeader")
        row = QHBoxLayout(h)
        row.setContentsMargins(16, 8, 16, 8)
        self.back = QPushButton(tr("Back"))
        self.back.setObjectName("Secondary")
        self._conns.connect(self.back.clicked, self._go_back)
        row.addWidget(self.back)
        self.heading = QLabel(tr("Publish the dashboard"))
        self.heading.setObjectName("KitTitle")
        row.addWidget(self.heading, 1)
        return h

    def _left(self, title):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(8)
        v.addWidget(Section(tr("What the readers get")))
        self.mode = Segmented()
        self.mode.set_items([("rows", tr("Full dashboard"), tr("Every chart and table you built, for any filter the reader picks.")),
                             ("totals", tr("Totals only"), tr("Counts and sums only: no row, no exact point, no group of fewer than 5 features."))])
        self.mode.set_current(self.item["mode"] if self.item["mode"] in ("rows", "totals") else "rows")
        self._conns.connect(self.mode.changed, self._on_mode)
        v.addWidget(self.mode)
        self.mode_note = self._text()
        v.addWidget(self.mode_note)
        v.addWidget(Section(tr("What leaves this computer")))
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setMinimumHeight(170)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setAccessibleName(tr("Columns of the dashboard's layers"))
        self._conns.connect(self.tree.itemChanged, self._changed)
        v.addWidget(self.tree, 1)
        self.warn = self._text("", "PubDashWarning")
        v.addWidget(self.warn)
        self.out_title = self._text(tr("Left out of the file:"))
        self.out_list = self._text()
        v.addWidget(self.out_title)
        v.addWidget(self.out_list)
        v.addWidget(Section(tr("Name")))
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.title = QLineEdit(title)
        self.title.setMaxLength(120)
        self.by = QLineEdit(self.item["by"])
        self.by.setMaxLength(80)
        self.by.setPlaceholderText(tr("Optional: your name or your office"))
        if QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft:         # a Latin title stays on the right too
            for x in (self.title, self.by):
                x.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        form.addRow(tr("Dashboard title"), self.title)
        form.addRow(tr("Published by"), self.by)
        v.addLayout(form)
        v.addWidget(Section(tr("Protection")))
        form2 = QFormLayout()
        form2.setHorizontalSpacing(12)
        self.password = QLineEdit(self.item["password"])
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(100)
        self.password.setPlaceholderText(tr("Optional"))
        self.password.setAccessibleName(tr("Password"))
        form2.addRow(tr("Password"), self.password)
        v.addLayout(form2)
        self.pw_note = self._text(tr("With a password, the link alone does not open the dashboard. Send the password a different way. "
                                     "Biruni keeps it on this computer so that updates keep it."))
        v.addWidget(self.pw_note)
        self.days = Segmented()
        self.days.set_items([(k, tr(t)) for k, t in DAYS])
        self.days.set_current(str(self.item["days"]) if str(self.item["days"]) in dict(DAYS) else "0")
        v.addWidget(self._text(tr("It stops opening after:")))
        v.addWidget(self.days)
        v.addStretch(1)
        return w

    def _right(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(Section(tr("Online")))
        self.banner = Banner("info", "")
        v.addWidget(self.banner)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setVisible(False)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setObjectName("Secondary")
        self.cancel_btn.setVisible(False)
        self._stop = threading.Event()
        self._conns.connect(self.cancel_btn.clicked, self._cancel)
        v.addWidget(self.bar)
        v.addWidget(self.cancel_btn)
        self.result_box = QWidget()
        rv = QVBoxLayout(self.result_box)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        row = QHBoxLayout()
        self.qr = QLabel()
        self.qr.setAccessibleName(tr("QR code of the link"))
        row.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.advice = self._text()
        col.addWidget(self.advice)
        self.copy_btn = QPushButton(tr("Copy the link"))
        self.open_btn = QPushButton(tr("Open the page"))
        self.pause_btn = QPushButton(tr("Pause"))
        self.renew = QPushButton(tr("Start a new link"))
        self.remove_btn = QPushButton(tr("Remove…"))
        for b in (self.copy_btn, self.open_btn, self.pause_btn, self.renew, self.remove_btn):
            b.setObjectName("Secondary")
            col.addWidget(b)
        col.addStretch(1)
        row.addLayout(col, 1)
        rv.addLayout(row)
        self.folder_btn = QPushButton(tr("Show the file in its folder"))
        self.folder_btn.setObjectName("Secondary")
        rv.addWidget(self.folder_btn)
        self.result_box.setVisible(False)
        v.addWidget(self.result_box)
        self._conns.connect(self.copy_btn.clicked, self.copy)
        self._conns.connect(self.open_btn.clicked, self._open_link)
        self._conns.connect(self.folder_btn.clicked, self._show_folder)
        self._conns.connect(self.pause_btn.clicked, self.pause_or_resume)
        self._conns.connect(self.renew.clicked, self.new_link)
        self._conns.connect(self.remove_btn.clicked, self.remove)
        self.ok = QPushButton(tr("Publish") if self.online else tr("Save the file…"))
        self.ok.setObjectName("Primary")
        self._conns.connect(self.ok.clicked, self._main)
        self.file_btn = QPushButton(tr("Save a file instead…"))
        self.file_btn.setObjectName("Secondary")
        self.file_btn.setToolTip(tr("For a place with no internet, or where Google Drive is not allowed: you send the file yourself."))
        self.file_btn.setVisible(self.online)
        self._conns.connect(self.file_btn.clicked, self._file)
        v.addWidget(self.ok)
        v.addWidget(self.file_btn)
        self.account = self._text()
        self.sign_out_btn = QPushButton(tr("Sign out of Google"))
        self.sign_out_btn.setObjectName("Secondary")
        self._conns.connect(self.sign_out_btn.clicked, self.sign_out)
        v.addWidget(self.account)
        v.addWidget(self.sign_out_btn)
        v.addWidget(Section(tr("Good to know")))
        self.notes = [
            self._text(tr("Nobody is counted. Biruni cannot tell who opened the dashboard, or how many did.")),
            self._text(tr("Pausing or removing closes the link at Google. Devices that are online stop showing the dashboard within "
                          "about 10 minutes. A device that is offline keeps its copy until it is online again.")),
            self._text(tr("The file is encrypted on this computer, then kept in your own Google Drive. Google cannot read it, but "
                          "its servers may be in another country: check that your work allows this.")) if self.online else self._text(
                tr("The file is encrypted. Send the file and its link: only those who have both can open it.")),
        ]
        for n in self.notes:
            v.addWidget(n)
        v.addStretch(1)
        return w

    # ---- look ----
    def _look(self):
        t = tk.tokens(self.plugin)
        sheet = kit_qss(t, self.objectName())
        if sheet != self.styleSheet():
            self.setStyleSheet(sheet)

    def refresh_theme(self):
        if safe.alive(self):
            self._look()

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)
        if e.type() == e.Type.PaletteChange and hasattr(self, "ok"):          # light <-> dark while the page is open
            self._look()

    def _go_back(self, *_a):
        if self._busy:
            return
        self.closed.emit()

    def shutdown(self):
        self._conns.close()

    # ---- what leaves ----
    def totals(self):
        return self.mode.current() == "totals"

    def include(self):
        """The personal columns the user ticked, from the tree: one key per source and column."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                c = top.child(k)
                if c.data(0, ROLE + 1) and c.checkState(0) == Qt.CheckState.Checked:
                    out.append(model.private_key(top.data(0, ROLE), c.data(0, ROLE)))
        return sorted(set(out))

    def _fill(self):
        """The list of columns and of widgets left out, for the mode and the ticked columns."""
        self.tree.blockSignals(True)
        keep = set(self.item["include"]) if not self.tree.topLevelItemCount() else set(self.include())
        self.tree.clear()
        if not self.d:
            self.tree.blockSignals(False)
            return
        info = pub_build.preview(self.d, QgsProject.instance(), self.totals(), keep)
        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        for s in info["sources"]:
            top = QTreeWidgetItem([s["layer"], ""])
            top.setData(0, ROLE, s["sid"])
            n_sent = sum(1 for c in s["columns"] if c["sent"])
            top.setText(1, tr("{n} columns sent").format(n=fmt.count(n_sent)))
            for c in s["columns"]:
                ch = QTreeWidgetItem([c["title"], ""])
                ch.setData(0, ROLE, c["name"])
                ch.setData(0, ROLE + 1, bool(c["personal"]))
                if c["personal"]:
                    # a name kept by an older version stood for that column of every source
                    ticked = not c["locked"] and (model.private_key(s["sid"], c["name"]) in keep or c["name"] in keep)
                    ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    ch.setCheckState(0, on if ticked else off)
                    ch.setDisabled(c["locked"])
                    ch.setText(1, tr("Marked personal: not sent") if c["locked"] else
                               tr("Personal: sent") if ticked else tr("Personal: not sent"))
                else:
                    ch.setText(1, tr("Sent") if c["sent"] else tr("Not used"))
                if not c["sent"] and not c["personal"]:
                    ch.setDisabled(True)
                top.addChild(ch)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self.listing = info
        lines = ["• {t}: {w}".format(t="\u2068" + x["title"] + "\u2069", w=tr(WHY.get(x["why"], x["why"]))) for x in info["left_out"]]
        self.out_list.setText("\n".join(lines))
        self.out_title.setVisible(bool(lines))
        self.out_list.setVisible(bool(lines))
        personal = sum(1 for i in range(self.tree.topLevelItemCount()) for k in range(self.tree.topLevelItem(i).childCount())
                       if self.tree.topLevelItem(i).child(k).data(0, ROLE + 1) and self.tree.topLevelItem(i).child(k).checkState(0) == on)
        self.warn.setText(tr("Personal columns chosen: {n}. Send them only if you may.").format(n=fmt.count(personal)) if personal else "")
        self.warn.setVisible(bool(personal))
        self.ok.setEnabled(bool(self.d) and bool(self.d.get("widgets")))
        self.file_btn.setEnabled(self.ok.isEnabled())

    def _on_mode(self, _key=""):
        self._intro()
        self._fill()

    def _changed(self, *_a):
        self._fill()

    def _intro(self):
        self.mode_note.setText(tr(
            "Counts and sums only. No row, no exact point and no group of fewer than 5 features is in the file. Tables of rows, "
            "shaded zones and photos are left out. Small groups are merged or left out, so a total may be a little lower than "
            "on your computer.") if self.totals() else tr(
            "Every chart and table you built, with the values of the columns they read. Readers can filter and see the same "
            "numbers you see. Personal columns stay on this computer unless you tick them."))

    # ---- making the file ----
    def _expiry(self):
        n = int(self.days.current() or 0)
        return int(time.time()) + n * 86400 if n else None

    def _say(self, kind, text):
        self.banner.set_kind(kind)
        self.banner.set_text(text)

    def _progress(self, on, text="", cancel=False):
        self._busy = on
        self.bar.setVisible(on)
        self.cancel_btn.setVisible(on and cancel)
        for b in (self.ok, self.file_btn, self.back, self.pause_btn, self.renew, self.remove_btn):
            b.setEnabled(not on)
        if on:
            self.bar.setValue(0)
            self._say("info", text)
        QApplication.processEvents()

    def _cancel(self, *_a):
        self._stop.set()

    def _tell(self, text, quiet=False):
        self._say("danger", text)
        if not quiet:
            QMessageBox.warning(self, APP_NAME, text)

    def _ask(self, text):
        return QMessageBox.question(self, APP_NAME, text) == QMessageBox.StandardButton.Yes

    def _make(self, rev, quiet=False):
        """The sealed file of what is chosen. -> build()'s result, or None after a message"""
        inc = self.include()
        self._progress(True, tr("Making the dashboard file…"))

        def say(pct, text=""):
            self.bar.setValue(pct)
            if text:
                self._say("info", text)
            QApplication.processEvents()

        try:
            r = pub_build.build(self.d, self.item["key"], None, self.item["id"], rev, title=self.title.text(), by=self.by.text(),
                                project=QgsProject.instance(), totals_only=self.totals(), include=inc, exp=self._expiry(),
                                password=self.password.text(), progress=say)
        except pub_build.BuildError as e:
            self._progress(False)
            self._tell(str(e), quiet)
            return None
        except Exception as e:  # noqa: BLE001 - shown to the user
            self._progress(False)
            self._tell(tr("The dashboard file was not made: {e}").format(e=e), quiet)
            return None
        self._progress(False)
        r["include"] = inc
        return r

    def _keep(self, r, rev):
        """What was chosen is kept before anything is uploaded: a version that stops half way is never reused, and a personal column that
        was ticked is no longer on the dashboard's list of private columns."""
        self.item.update(rev=rev, mode="totals" if self.totals() else "rows", include=r["include"], days=int(self.days.current() or 0),
                         title=self.title.text().strip(), by=self.by.text().strip(), password=self.password.text(), pub=r["pub"])
        sent = set(r["include"])
        pv = {sid: [c for c in cols if c not in sent and model.private_key(sid, c) not in sent]
              for sid, cols in (self.d.get("private") or {}).items()}
        if pv != (self.d.get("private") or {}):
            self.d["private"] = pv
            model.save(QgsProject.instance(), self.d)
        return pub_store.save(self.item, self.dash_id)

    def _log(self, where):
        act = getattr(self.plugin, "activity", None)
        if act is not None:
            try:
                act.log("share", "publish_dashboard", self.title.text().strip(), "", 1, where)
            except Exception:  # noqa: BLE001 - the log never stops a publish
                pass

    def _main(self, *_a):
        return self.publish() if self.online else self.save_file()

    def _file(self, *_a):
        return self.save_file()

    def save_file(self, path=None, quiet=False):
        from ..share.widgets import default_path

        if path is None:
            path, _f = QFileDialog.getSaveFileName(self, tr("Save the dashboard file"), default_path(
                self.title.text().strip(), ".bdash"), tr("Biruni dashboard") + " (*.bdash)")
            if not path:
                return None
        if not path.lower().endswith(".bdash"):
            path += ".bdash"
        rev = self.item["rev"] + 1
        r = self._make(rev, quiet)
        if r is None:
            return None
        try:
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(r["data"])
            os.replace(tmp, path)
        except OSError as e:
            self._tell(tr("The dashboard file was not made: {e}").format(e=e), quiet)
            return None
        kept = self._keep(r, rev)
        self.saved_path = path
        self.link = pub_pack.link(self.item["key"], r["pub"], self.item["file"] if self.item["state"] == "live" else "")
        lines = [tr("Saved: {file} ({size} MB)").format(file="\u2068" + os.path.basename(path) + "\u2069", size=max(0.1, round(r["size"] / 1e6, 1)))]
        if not kept:
            lines.append(tr("Save the project to keep this link for the next versions of the dashboard."))
        self._say("success", "\n".join(lines + r["warnings"]))
        self.advice.setText(tr("Send the file and the link to each reader. The link is the key of the dashboard: send it only to people who "
                               "may see it, best through a different way than the file."))
        self._show_link(file=True)
        self._log(path)
        return r

    # ---- online: the publisher's own Google Drive ----
    def _work(self, fn, text):
        """Run fn(progress, cancelled) in a thread while the page stays alive. -> its result, or raises DriveError"""
        box, state = {}, [0]
        self._stop.clear()

        def go():
            try:
                box["r"] = fn(lambda pct: state.__setitem__(0, pct), self._stop.is_set)
            except gdrive.DriveError as e:
                box["e"] = e
            except Exception as e:  # noqa: BLE001 - shown to the user
                box["e"] = gdrive.DriveError("other", f"{type(e).__name__}: {e}")

        self._progress(True, text, cancel=True)
        t = threading.Thread(target=go, daemon=True)
        t.start()
        while t.is_alive():
            self.bar.setValue(min(99, state[0]))
            QApplication.processEvents()
            t.join(0.03)
        self._progress(False)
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
        self.account.setText((tr("Google account: {name}").format(name="\u2068" + self._name + "\u2069") if self._name
                              else tr("Signed in to Google Drive.")) if on else "")
        self.account.setVisible(on)
        self.sign_out_btn.setVisible(on)

    def sign_out(self, *_a):
        gdrive.Drive.forget()
        self._name = ""
        self._account()

    def publish(self):
        """Build, upload and share. -> the link, or None after a message"""
        if not QgsProject.instance().fileName():
            self._tell(tr("Save the project first: Biruni keeps the dashboard's link with it, to update or remove it later."))
            return None
        now = time.time()
        self.item["pubs"] = [t for t in self.item["pubs"] if now - 86400 < t <= now]
        if len(self.item["pubs"]) >= PER_DAY:
            self._tell(tr("This dashboard was published {n} times today. Publish it again tomorrow.").format(n=PER_DAY))
            return None
        if self.item["pubs"] and now - self.item["pubs"][-1] < APART:
            self._tell(tr("This dashboard was published a moment ago. Wait a minute, then publish again."))
            return None
        try:
            if not gdrive.Drive.signed_in():
                self._sign_in()
        except gdrive.DriveError as e:
            if e.code != "cancelled":
                self._tell(_why(e))
            return None
        rev = self.item["rev"] + 1
        r = self._make(rev)
        if r is None:
            return None
        if not self._keep(r, rev):
            self._tell(tr("The dashboard's key could not be kept on this computer, so nothing was published."))
            return None

        def go(d, progress, cancelled):
            name = d.account()
            return d.publish(r["data"], self.item["file"], self._made, progress, cancelled, NAME), name

        try:
            up, name = self._drive(go, tr("Uploading to your Google Drive…"))
        except gdrive.DriveError as e:
            pub_store.save(self.item, self.dash_id)
            if e.code == "gone" and self.item["file"]:
                if self._ask(_why(e) + "\n\n" + tr("Publish it again with a new link? The old link will not show the new dashboard.")):
                    self._fresh()
                    return self.publish()
            elif e.code != "cancelled":
                self._tell(_why(e))
            return None
        self._account(name)
        self.item.update(file=up["id"], state="live", when=int(time.time()))
        self.item["pubs"].append(time.time())
        pub_store.save(self.item, self.dash_id)
        warn = list(r["warnings"])
        if up["old"]:
            warn.append(tr("Google has not deleted the previous version yet. It deletes old versions by itself after 30 days."))
        self._show_online(warn)
        self._log("Google Drive")
        return self.link

    def _made(self, fid):
        self.item["file"] = fid

    def _show_online(self, warnings=()):
        live = self.item["state"] == "live"
        self.link = pub_pack.link(self.item["key"], self.item["pub"], self.item["file"])
        day = datetime.datetime.fromtimestamp(self.item["when"]).strftime("%Y-%m-%d %H:%M") if self.item["when"] else ""
        text = (tr("Online since {day}. Version {n}.") if live else tr(
            "Paused. The link does not open the dashboard, and copies on readers' devices are erased when they next open it "
            "with internet.")).format(day="\u2066" + day + "\u2069", n=self.item["rev"])
        self._say("success" if live else "warning", "\n".join([text, *warnings]))
        self.advice.setText(tr("Send this link to your readers; they need nothing else. The link is the key of the dashboard: whoever has "
                               "it can open it."))
        self.pause_btn.setText(tr("Pause") if live else tr("Resume"))
        self.ok.setText(tr("Publish the new version"))
        self._show_link(file=False)

    def _show_link(self, file):
        self._show_qr()
        self.copy_btn.setText(tr("Copy the link"))
        self.folder_btn.setVisible(file)
        self.pause_btn.setVisible(not file)
        self.remove_btn.setVisible(not file)
        self.renew.setVisible(True)
        self.result_box.setVisible(True)

    def _do(self, fn, text):
        try:
            self._drive(lambda d, _p, _c: fn(d), text)
            return True
        except gdrive.DriveError as e:
            if e.code != "cancelled":
                self._tell(_why(e))
            return False

    def pause_or_resume(self, *_a):
        live, fid = self.item["state"] == "live", self.item["file"]
        if self._do((lambda d: d.pause(fid)) if live else (lambda d: d.share(fid)), tr("Talking to Google Drive…")):
            self.item["state"] = "paused" if live else "live"
            pub_store.save(self.item, self.dash_id)
            self._show_online()

    def remove(self, *_a):
        if not self._ask(tr("Remove this dashboard for good? Its link stops working, the file is deleted from your Google Drive, "
                            "and copies on readers' devices are erased when they next open it with internet.")):
            return
        fid = self.item["file"]
        if self._do(lambda d: d.remove(fid), tr("Talking to Google Drive…")):
            self._fresh()

    def _fresh(self):
        pub_store.fresh(self.item)
        pub_store.save(self.item, self.dash_id)             # the day's count of uploads stays
        self.link = ""
        self.result_box.setVisible(False)
        self.ok.setText(tr("Publish") if self.online else tr("Save the file…"))
        self._say("info", tr("Not online."))

    def new_link(self, *_a):
        if self.item["file"]:
            if not self._ask(tr("Start a new link? The dashboard under the old link is deleted from your Google Drive, and the "
                                "old link stops working for everyone. Then publish to get the new link.")):
                return
            fid = self.item["file"]
            if not self._do(lambda d: d.remove(fid), tr("Talking to Google Drive…")):
                return                     # still online: keep its record, or nobody could remove it
        elif not self._ask(tr("The next file will have a new link. Files you sent before still open with the old link. Continue?")):
            return
        self._fresh()

    def _show_qr(self):
        from ..gps.browser import qr_png
        from ..vendor import ensure_vendor

        ensure_vendor()
        pm = QPixmap()
        pm.loadFromData(qr_png(self.link, 4))
        self.qr.setPixmap(pm)
        self.qr.setMinimumSize(pm.size())

    def copy(self, *_a):
        QApplication.clipboard().setText(self.link)
        self.copy_btn.setText(tr("Copied"))

    def _open_link(self, *_a):
        QDesktopServices.openUrl(QUrl(self.link))

    def _show_folder(self, *_a):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.saved_path)))


def open_page(plugin, dash_id, parent=None):
    """-> the page (for a caller that has no designer: tests, a command)"""
    return PublishPage(plugin, dash_id, parent)
