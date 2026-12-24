"""The "Backup" window: choose the backup disk, see what ran, run a job now, and copy the restic repository
off-site (rclone, 9d). Folder sync (9c) is not offered: nothing runs it; who had set it up is told so. Not modal (the window stays usable; jobs run in
a background thread and report back)."""
import json
import os
import time

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                                 QFormLayout, QHBoxLayout,
                                 QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTabWidget,
                                 QVBoxLayout, QWidget)

from .. import background
from ..i18n import tr
from ..ui_kit.dialogs import run_dialog
from ..widgets import rtl_labels
from . import SETTINGS, engine, offsite, results, schedule, secret, syncthing, tools

KINDS = (("usb", "USB disk"), ("nas", "Network folder (NAS)"), ("folder", "Another folder"))


def _hint(text):
    from qgis.PyQt.QtWidgets import QApplication
    from ..theme import TOKENS

    app = QApplication.instance()
    dark = bool(app is not None and app.palette().window().color().lightness() < 128)
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet(f"color:{TOKENS['dark' if dark else 'light']['text_dim']}")
    return lab


def _ltr(text):
    """A path or a date keeps its own order inside a right-to-left window."""
    return f"\u2066{text}\u2069"


class RestoreChooser(QDialog):
    """A backup holds the photo folders, the archive, the keys and the folders the office added: any can come back."""

    def __init__(self, parent, backups, photos):
        super().__init__(parent)
        self.setWindowTitle(tr("Restore"))
        self.backups = {b["id"]: b for b in backups}
        self.photos = os.path.normcase(os.path.abspath(photos)) if photos else ""
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.when, self.what = QComboBox(), QComboBox()
        for b in backups:
            self.when.addItem(_ltr(b["time"][:16].replace("T", " ")), b["id"])
        f.addRow(tr("Backup made on"), self.when)
        f.addRow(tr("What to restore"), self.what)
        v.addLayout(f)
        self.buttons = QDialogButtonBox()
        ok = self.buttons.addButton(tr("Choose where to restore…"), QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = self.buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        ok.setDefault(True)
        cancel.setAutoDefault(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)
        self.when.currentIndexChanged.connect(self.fill)
        self.fill()
        rtl_labels(self)
        self.resize(520, self.sizeHint().height())

    def fill(self):
        before = self.what.currentData()
        self.what.clear()
        self.what.addItem(tr("Everything in this backup"), "")
        for p in self.backups[self.when.currentData()]["folders"]:
            self.what.addItem(_ltr(p), p)
            if os.path.normcase(os.path.abspath(p)) == self.photos:
                self.what.setCurrentIndex(self.what.count() - 1)
        if before is not None and self.what.findData(before) >= 0:
            self.what.setCurrentIndex(self.what.findData(before))


class BackupDialog(QDialog):
    def __init__(self, plugin=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin is not None and hasattr(plugin, "iface") else None))
        self.plugin = plugin
        self.setWindowTitle(tr("Backup"))
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.busy = False
        self.s = QgsSettings()
        self.cert = os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni")
        v = QVBoxLayout(self)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.sync_notice = QWidget()
        n = QHBoxLayout(self.sync_notice)
        n.setContentsMargins(0, 0, 0, 0)
        self.sync_notice_text = QLabel(tr(
            "Folder sync is set up on this computer, but Biruni does not run it, so no copy is being made on the other "
            "computer. Use a backup disk or a second copy folder."))
        self.sync_notice_text.setWordWrap(True)
        n.addWidget(self.sync_notice_text, 1)
        read = QPushButton(tr("Stop reminding me"))
        read.setAutoDefault(False)
        read.setToolTip(tr("Your sync settings and files are kept."))
        read.clicked.connect(self.sync_notice_read)
        n.addWidget(read)
        v.addWidget(self.sync_notice)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        self._target_tab()
        self._schedule_tab()
        self._offsite_tab()
        self._log_tab()
        row = QHBoxLayout()
        self.btns = {}
        tips = {"verify": tr("Reads the backup and checks that nothing in it is damaged. Nothing is restored."),
                "test": tr("Restores a few random files into a temporary folder and compares them with the originals, to prove the backup can really be used."),
                "prune": tr("Frees disk space by deleting old backups permanently. It asks for the organisation's name first. Biruni never does this by itself.")}
        for key, label, fn in (("now", tr("Back up now"), self.back_up_now), ("verify", tr("Check the backup now"), self.verify_now),
                               ("test", tr("Test restoring a sample"), self.test_restore), ("restore", tr("Restore…"), self.restore),
                               ("prune", tr("Delete old backups (administrator)…"), self.free_space)):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, f=fn: f())
            b.setToolTip(tips.get(key, ""))
            row.addWidget(b)
            self.btns[key] = b
        v.addLayout(row)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.close)
        v.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self.resize(640, 480)
        self.load()
        self.refresh()

    # ---- tabs -------------------------------------------------------------------------------------------------------
    def _target_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.enabled = QCheckBox(tr("Back up automatically while Biruni is open"))
        f.addRow(self.enabled)
        self.kind = QComboBox()
        for k, label in KINDS:
            self.kind.addItem(tr(label), k)
        f.addRow(tr("Type of backup location"), self.kind)
        r = QHBoxLayout()
        self.repo = QLineEdit()
        self.repo.setPlaceholderText(tr("A folder on another disk"))
        pick = QPushButton(tr("Choose…"))
        pick.clicked.connect(self.pick_repo)
        r.addWidget(self.repo)
        r.addWidget(pick)
        f.addRow(tr("Backup folder"), r)
        self.extra = QLineEdit()
        self.extra.setPlaceholderText(tr("Other folders to include, separated by ;"))
        f.addRow(tr("Also back up"), self.extra)
        self.auto_intake = QCheckBox(tr("This is a backup computer: read the office's Google Drive folder automatically"))
        f.addRow(self.auto_intake)
        save = QPushButton(tr("Save"))
        save.clicked.connect(self.save)
        f.addRow(save)
        dl_restic = QPushButton(tr("Download restic"))
        dl_restic.setAutoDefault(False)
        dl_restic.clicked.connect(lambda _=False: self.download_tool("restic"))
        f.addRow(dl_restic)
        f.addRow(_hint(tr(
            "Biruni never deletes old backups by itself. A program that runs as you could delete them too, so keep a "
            "second disk and swap the two every week.")))
        self.tabs.addTab(w, tr("Backup destination"))

    def _schedule_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.spins = {}
        for key, label, lo, hi in (("backup-hours", tr("Back up every (hours)"), 1, 168),
                                   ("check-days", tr("Check the backup every (days)"), 1, 90),
                                   ("restore-days", tr("Test restoring a sample every (days)"), 1, 365),
                                   ("vault-days", tr("Back up the photo encryption keys every (days)"), 1, 90)):
            sp = QDoubleSpinBox()
            sp.setDecimals(0)
            sp.setRange(lo, hi)
            if key == "vault-days":
                sp.setToolTip(tr("The keys that open the encrypted field photos are cut into pieces and handed to the team vault, so losing this computer does not lose them."))
            f.addRow(label, sp)
            self.spins[key] = sp
        f.addRow(_hint(tr("Backups run only while Biruni is open. The office safety check shows how old the last one is.")))
        self.tabs.addTab(w, tr("Schedule"))

    def _offsite_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.offsite_remote = QLineEdit()
        self.offsite_remote.setPlaceholderText(tr("Remote name and folder (for example: office-cloud:biruni-backup)"))
        f.addRow(tr("Cloud destination (rclone)"), self.offsite_remote)
        br = QHBoxLayout()
        cfg_btn = QPushButton(tr("Configure cloud remote…"))
        cfg_btn.clicked.connect(self.configure_offsite)
        copy_btn = QPushButton(tr("Copy off-site now"))
        copy_btn.clicked.connect(self.copy_offsite_now)
        dl_rc = QPushButton(tr("Download rclone"))
        dl_rc.clicked.connect(lambda _=False: self.download_tool("rclone"))
        br.addWidget(cfg_btn)
        br.addWidget(copy_btn)
        br.addWidget(dl_rc)
        f.addRow(br)
        save_off = QPushButton(tr("Save"))
        save_off.clicked.connect(self.save)
        f.addRow(save_off)
        f.addRow(_hint(tr(
            "Copies the encrypted backup repository to your own cloud account with rclone copy --immutable. Biruni "
            "never runs sync or deletes remote files, and the rclone configuration is locked with a password kept in "
            "your key backup. Make a new key backup after setting this up.")))
        self.tabs.addTab(w, tr("Off-site"))

    def _log_tab(self):
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.tabs.addTab(self.log, tr("Log"))

    # ---- settings -----------------------------------------------------------------------------------------------------
    def load(self):
        cfg = engine.config(lambda k, d=None: self.s.value(k, d))
        self.enabled.setChecked(cfg["enabled"])
        self.repo.setText(cfg["repo"])
        i = self.kind.findData(cfg["kind"])
        self.kind.setCurrentIndex(max(0, i))
        self.extra.setText(";".join(engine.extra_paths(lambda k, d=None: self.s.value(k, d))))
        self.auto_intake.setChecked(cfg["auto-intake"])
        for key, sp in self.spins.items():
            sp.setValue(cfg[key])
        self.offsite_remote.setText(cfg["offsite-remote"])

    def save(self):
        set_ = lambda k, v: self.s.setValue(SETTINGS + k, v)   # noqa: E731
        repo = self.repo.text().strip()
        first = bool(repo) and not secret.load_password(self.cert)
        set_("enabled", self.enabled.isChecked())
        set_("repo", repo)
        set_("kind", self.kind.currentData())
        set_("extra-paths", self.extra.text().strip())
        set_("auto-intake", self.auto_intake.isChecked())
        for key, sp in self.spins.items():
            set_(key, int(sp.value()))
        remote = self.offsite_remote.text().strip()
        set_("offsite-remote", remote)
        if remote:
            offsite.ensure_password(self.cert)
        if first:
            pw, _created = secret.ensure_password(self.cert)
            box = QMessageBox(QMessageBox.Icon.Information, tr("Backup password"), tr(
                "The backup's password was made and is kept on this computer. It is also saved inside your key backup: "
                "make a new key backup now. Write it down and keep it where the backup disk is not:\n\n{pw}").format(pw=pw),
                QMessageBox.StandardButton.Ok, self)
            box.open()      # shown once, not modal
        self.refresh()

    def pick_repo(self):
        d = QFileDialog.getExistingDirectory(self, tr("Backup folder"), self.repo.text() or os.path.expanduser("~"))
        if d:
            self.repo.setText(d)

    # ---- running jobs --------------------------------------------------------------------------------------------------
    def _run(self, name, fn, say=None, then=None):
        """``say(result)`` -> the line shown when it is done; ``then(result)`` goes on from there."""
        if self.busy:
            return
        self.busy = True
        self.status.setText(tr("Working: {name}…").format(name=name))
        for b in self.btns.values():
            b.setEnabled(False)

        def done(res, err):
            self.busy = False
            for b in self.btns.values():
                b.setEnabled(True)
            if err is not None:
                self.refresh()
                self.status.setText(tr("It could not be done: {e}").format(e=err))
            else:
                self.refresh()
                if say is not None:
                    self.status.setText(say(res))
                if then is not None:
                    then(res)
            self.fill_log()

        background.run(fn, done)

    def _run_job(self, kind, fn):
        name = tr(dict(results.JOBS)[kind])
        self._run(name, fn, say=lambda res: results.sentence(kind, res))

    def _engine(self):
        return schedule.make_engine(self.plugin)

    def back_up_now(self):
        self.save()
        self._run_job("backup", self._engine().run_backup)

    def verify_now(self):
        self._run_job("check", self._engine().run_check)

    def test_restore(self):
        self._run_job("restore", self._engine().run_restore_test)

    def restore(self):
        eng = self._engine()
        self._run(tr("Restore"), eng.list_backups, then=lambda res: self._restore_from(eng, res))

    def _restore_from(self, eng, res):
        if res.get("status") != "ok":
            self.status.setText(results.sentence("recover", res))
            return
        chosen = self.choose_restore(res["backups"], eng.photos)
        if chosen is None:
            return
        target = QFileDialog.getExistingDirectory(self, tr("Restore…"), os.path.expanduser("~"))
        if not target:
            return
        self._run_job("recover", lambda: eng.restore_latest(target, *chosen))

    def choose_restore(self, backups, photos):
        """Which backup and which of its folders: (snapshot id, folder or "" for all), or None."""
        dlg = RestoreChooser(self, backups, photos)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return None
        return dlg.when.currentData(), dlg.what.currentData()

    def free_space(self):
        eng = self._engine()
        text, ok = QInputDialog.getText(self, tr("Delete old backups (administrator)…"), tr(
            "This deletes old backups for good. Type the organisation's name to go on:"))
        if not ok:
            return
        if not eng.org_name() or text.strip() != eng.org_name():
            QMessageBox.warning(self, tr("Delete old backups (administrator)…"), tr("The name does not match; nothing was deleted."))
            return
        policy = {"keep-daily": 30, "keep-weekly": 26, "keep-monthly": 24}
        self._run(tr("Delete old backups (administrator)…"), lambda: eng.admin_prune(policy, text),
                  say=lambda _r: tr("Old backups were deleted."))

    def download_tool(self, name):
        self._run(name, lambda: tools.download(name), say=lambda _r: tr("{job} finished.").format(job=name))

    def configure_offsite(self):
        self.save()
        try:
            offsite.ensure_password(self.cert)
            offsite.Rclone(cert_folder=self.cert).open_config_console()
        except Exception as e:  # noqa: BLE001
            self.status.setText(tr("It could not be done: {e}").format(e=e))

    def copy_offsite_now(self):
        self.save()
        self._run_job("offsite", self._engine().run_offsite)

    # ---- what is shown --------------------------------------------------------------------------------------------------
    def sync_notice_read(self):
        self.s.setValue(SETTINGS + "sync-notice-off", True)
        self.sync_notice.hide()

    def refresh(self):
        st = engine.load_state(self.cert)
        off = engine.as_bool(self.s.value(SETTINGS + "sync-notice-off", False))
        enabled = engine.as_bool(self.s.value(SETTINGS + "sync-enabled", False))
        self.sync_notice.setVisible(not off and syncthing.configured(self.cert, enabled))
        if not self.busy:
            when = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t))   # noqa: E731
            lb = st.get("last_backup") or {}
            lines = [tr("Last backup: {t}.").format(t=when(lb["at"])) if lb.get("at") else tr("No backup has run yet.")]
            if results.not_complete(lb):
                lines.append(results.not_complete(lb))
            for job, at, why in results.failures(st):
                lines.append(tr("{job} failed on {t}: {why}").format(job=job, t=when(at), why=why))
            self.status.setText("\n".join(lines))
        self.fill_log()

    def fill_log(self):
        lines = []
        try:
            with open(os.path.join(engine.backup_dir(self.cert), "log.jsonl"), encoding="utf-8") as f:
                for raw in f.readlines()[-60:]:
                    try:
                        r = json.loads(raw)
                        lines.append(f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(r.get('at', 0)))}  {r.get('kind')}  "
                                     f"{'ok' if r.get('ok') else 'deferred' if r.get('deferred') else 'FAILED'}"
                                     f"{'' if r.get('ok') else '  ' + str(r.get('error') or '')[:120]}")
                    except ValueError:
                        continue
        except OSError:
            pass
        self.log.setPlainText("\n".join(reversed(lines)))


def open_dialog(plugin):
    dlg = getattr(plugin, "_backup_dialog", None)
    if dlg is None:
        dlg = BackupDialog(plugin)
        try:
            plugin._backup_dialog = dlg
        except AttributeError:
            pass
    else:
        dlg.load()
        dlg.refresh()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg
