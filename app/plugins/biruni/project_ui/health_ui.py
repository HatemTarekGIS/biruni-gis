"""Office safety check (System Health) and the small windows around it: account owners, someone who left, the owner
of a new service account. The checks run in the background; the window shows what needs attention first."""
import os
import time

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout,
                                 QWidget)

from ..health import checks, owners, runbook
from ..i18n import is_rtl, tr
from ..ui_kit import fmt
from ..ui_kit.banner import Banner
from ..ui_kit.dialogs import keep_one
from ..ui_kit.flow import FlowLayout
from ..ui_kit.jobs import JobRunner
from ..ui_kit.section import Section
from ..ui_kit.states import StateStack
from . import ask
from .base import BANNER_KIND, Finding, KitDialog, button, iso, label, main_window

LEVEL_WORD = {"ok": "No problem", "warn": "Attention", "bad": "Action needed", "na": "Not reported"}
ORDER = ("bad", "warn", "ok", "na")


def _make_ctx():
    from ..health.dialog import make_ctx

    return make_ctx()


def _run_work(args, feedback):
    """Worker: every registered check. The context holds plain values and the way to read the settings."""
    return checks.run(args[0])


def _by_level(row):
    return ORDER.index(row["level"]) if row["level"] in ORDER else len(ORDER)


class HealthDialog(KitDialog):
    """``HealthDialog(plugin, parent, ctx_factory)``; ``rows`` are the results of the last check, ``found`` the rows
    shown. It does not block: the checks run in the background and the window fills when they are done."""

    def __init__(self, plugin, parent=None, ctx_factory=None):
        super().__init__(plugin, "BiruniSystemHealth", tr("Office safety check"), "shield-check", "", parent,
                         width=640)
        self.resize(720, 620)
        self._ctx_factory = ctx_factory or _make_ctx
        self.rows = []
        self.found = []
        self._by_key = {}
        self.summary = Banner("info", tr("Checking…"))
        self.body.addWidget(self.summary)
        tools = FlowLayout(None, 8, 8)
        self.owners_btn = button(tr("Owners…"), "Secondary", self.open_owners)
        self.left_btn = button(tr("Someone left…"), "Secondary", self.open_someone_left)
        self.print_btn = button(tr("Print emergency sheet…"), "Secondary", self.print_runbook)
        for b in (self.owners_btn, self.left_btn, self.print_btn):
            tools.addWidget(b)
        holder = QWidget()
        holder.setObjectName("PlainBody")
        holder.setLayout(tools)
        self.body.addWidget(holder)
        self.stack = StateStack()
        self.stack.retry.connect(self.refresh)
        self.stack.cancel.connect(self._cancel)
        self.out = QWidget()
        self.out.setObjectName("PlainBody")
        self.out_lay = QVBoxLayout(self.out)
        self.out_lay.setContentsMargins(0, 0, 0, 0)
        self.out_lay.setSpacing(0)
        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.out)
        self.stack.set_content(scroll)
        self.body.addWidget(self.stack, 1)
        self.refresh_btn = button(tr("Refresh"), "Primary", self.refresh)
        self.close_btn = button(tr("Close"), "Secondary", self.close)
        self.foot(end=[self.close_btn, self.refresh_btn])
        self._jobs = JobRunner(self, 0)
        self._jobs.done.connect(self._checked)
        self._jobs.failed.connect(self._failed)
        self.finish()
        self.refresh_btn.setFocus()
        self.refresh()

    # ---- checking ----------------------------------------------------------------------------------------------------
    def _ctx(self):
        return self._ctx_factory()

    def refresh(self, _checked=False):
        if not self.rows:
            self.stack.show_loading(tr("Checking…"))
        self.refresh_btn.setEnabled(False)
        self._jobs.submit(_run_work, (self._ctx(),))

    def _cancel(self):
        self._jobs.cancel()
        self.refresh_btn.setEnabled(True)
        self.stack.show_content()

    def _failed(self, _gen, text):
        self.refresh_btn.setEnabled(True)
        self.stack.show_error(tr("Could not check this item ({e}).").format(e=text))

    def _checked(self, _gen, rows):
        self.rows = list(rows)
        self.refresh_btn.setEnabled(True)
        w = checks.worst(self.rows)
        counts = {"bad": 0, "warn": 0, "ok": 0, "na": 0}
        for r in self.rows:
            counts[r["level"]] = counts.get(r["level"], 0) + 1
        n = fmt.count
        if w == "bad":
            headline = tr("Action needed: {b} critical issue(s), {w} warning(s).").format(b=n(counts["bad"]),
                                                                                           w=n(counts["warn"]))
        elif w == "warn":
            headline = tr("Attention needed: {w} warning(s), no critical issues.").format(w=n(counts["warn"]))
        elif w == "ok":
            headline = tr("All office safety checks passed ({n} OK).").format(n=n(counts["ok"]))
        else:
            headline = tr("Office safety check checked ({ok} OK, {na} not reported yet).").format(
                ok=n(counts["ok"]), na=n(counts["na"]))
        self.summary.set_kind(BANNER_KIND.get(w, "info"))
        self.summary.set_text(headline)
        self._show(sorted(self.rows, key=_by_level))
        self.stack.show_content()

    def _show(self, rows):
        while self.out_lay.count():
            item = self.out_lay.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self.found, self._by_key = [], {}
        titles = {"bad": tr("Needs attention"), "warn": tr("Needs attention"), "ok": tr("All good"),
                  "na": tr("Not reported yet")}
        last = None
        for i, r in enumerate(rows):
            head = titles.get(r["level"], titles["na"])
            if head != last:
                last = head
                self.out_lay.addWidget(Section(head))
            fix = r.get("fix") and r["level"] in ("bad", "warn")
            row = Finding(str(i), r["level"], r["title"], r["text"], tr("Fix…") if fix else "", r["group"],
                          tip=tr(LEVEL_WORD.get(r["level"], "Not reported")))
            self._by_key[str(i)] = r
            row.activated.connect(self._fix)
            self.found.append(row)
            self.out_lay.addWidget(row)
        self.out_lay.addStretch(1)
        self.refresh_theme()

    def _fix(self, key):
        row = self._by_key.get(key)
        if row is not None:
            self.run_fix(row)

    # ---- what the Fix button does -----------------------------------------------------------------------------------
    def run_fix(self, row):
        fix = row.get("fix") if isinstance(row, dict) else row
        if callable(fix):
            fix()
            self.refresh()
            return
        fix_str = str(fix or "")
        ctx = self._ctx()
        if fix_str == "owners":
            self.open_owners()
            return
        if fix_str.startswith("owner:"):
            sid = fix_str.split(":", 1)[1]
            if owners_dialog(self, ctx.cert_folder, focus_sid=sid):
                self.refresh()
            return
        if self.plugin is None:
            return
        if fix_str == "backup":
            from ..backup import dialog as backup_dialog

            backup_dialog.open_dialog(self.plugin)
            return
        from ..field_photos import dock as fp_dock

        d = fp_dock.open_dock(self.plugin)
        if fix_str == "key_backup":
            d._backup_key()
        elif fix_str == "second_copy":
            d._pick_mirror_folder()
        elif fix_str == "emergency_key":
            d._emergency_dialog()
        elif fix_str == "org_relay":
            d._open_org_relay()
        self.refresh()

    def open_owners(self, _checked=False):
        if owners_dialog(self, self._ctx().cert_folder):
            self.refresh()

    def open_someone_left(self, _checked=False):
        if someone_left_dialog(self, self._ctx().cert_folder):
            self.refresh()

    def print_runbook(self, _checked=False):
        ctx = self._ctx()
        model = runbook.runbook_model(ctx)
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        base_dir = docs if os.path.isdir(docs) else os.path.expanduser("~")
        default_path = os.path.join(base_dir, f"biruni-emergency-sheet-{model['made']}.pdf")
        path, _ = QFileDialog.getSaveFileName(self, tr("Print emergency sheet…"), default_path, tr("PDF file (*.pdf)"))
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            runbook.write_runbook(path, model)
        except Exception as e:  # noqa: BLE001
            ask.notify(self, "warning", tr("It could not be done: {e}").format(e=e), plugin=self.plugin)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


# ---- the owners of the accounts -----------------------------------------------------------------------------------------
def _plugin_of(parent):
    return getattr(parent, "plugin", None)


def _field(box, caption, placeholder="", value=""):
    """A caption and a line edit under it."""
    box.addWidget(label(caption, "Hint"))
    edit = QLineEdit(value)
    edit.setPlaceholderText(placeholder)
    box.addWidget(edit)
    return edit


class ServiceOwnerDialog(KitDialog):
    """Who manages one account: asked once, after Drive or Cloudflare is set up."""

    def __init__(self, parent, cert_folder, sid, service_label):
        super().__init__(_plugin_of(parent), "BiruniServiceOwner", tr("Account owner: {service}").format(
            service=service_label), "key", "", parent, width=460)
        self.cert_folder, self.sid = cert_folder, sid
        cur = (owners.load(cert_folder).get("services") or {}).get(sid) or {}
        self.body.addWidget(Banner("info", tr("Use the organisation's email for this account, not a personal one.")))
        self.hint(tr("Record who manages {service} so the office always knows who owns the account.").format(
            service=iso(service_label)))
        self.name_edit = _field(self.body, tr("Owner name:"), tr("Owner's full name"), cur.get("owner") or "")
        self.email_edit = _field(self.body, tr("Organisation email:"), tr("name@company.com"), cur.get("email") or "")
        self.warn = label("", "Error")
        self.body.addWidget(self.warn)
        self.email_edit.textChanged.connect(self._check_email)
        self._check_email(self.email_edit.text())
        self.foot(end=[button(tr("Later"), "Secondary", self.reject), button(tr("Save"), "Primary", self.accept)])
        self.finish()

    def _check_email(self, text):
        personal = owners.is_personal(text)
        self.warn.setText(tr("This looks like a personal email address. Prefer an organisation email address.")
                          if personal else "")
        self.warn.setVisible(personal)

    def save(self):
        name, email = self.name_edit.text().strip(), self.email_edit.text().strip()
        if name or email:
            owners.set_owner(self.cert_folder, self.sid, name, email)
            return True
        return False


def prompt_service_owner(parent, cert_folder, sid, service_label):
    """Ask for the owner's name and organisation email after Drive or Cloudflare setup, and save via
    `owners.set_owner`. -> True when something was saved."""
    dlg = ServiceOwnerDialog(parent, cert_folder, sid, service_label)
    ok = dlg.exec() == dlg.DialogCode.Accepted and dlg.save()
    dlg.deleteLater()
    return ok


class OwnersDialog(KitDialog):
    """The organisation, the owner of each cloud and domain account, and who holds the key backup."""

    def __init__(self, parent, folder, focus_sid=None):
        super().__init__(_plugin_of(parent), "BiruniOwners", tr("Account owners and key holders"), "users", "", parent,
                         width=580)
        self.folder = folder
        doc = owners.load(folder)
        self.body.addWidget(Banner("info", tr("Use the organisation's email for each account, not a personal one.")))
        self.body.addWidget(Section(tr("Organisation")))
        self.org_edit = _field(self.body, tr("Organisation name:"), tr("Office or organisation name"),
                               doc.get("org") or "")
        self.body.addWidget(Section(tr("Cloud and domain accounts")))
        names = {"drive": tr("Google Drive"), "cloudflare": tr("Cloudflare (Worker / Tunnel)"), "domain": tr("Domain")}
        self.edits = {}
        for sid in owners.SERVICES:
            info = (doc.get("services") or {}).get(sid) or {}
            self.body.addWidget(label(iso(names.get(sid, sid)), "Value"))
            row = QHBoxLayout()
            ne = QLineEdit(info.get("owner") or "")
            ne.setPlaceholderText(tr("Owner's full name"))
            ee = QLineEdit(info.get("email") or "")
            ee.setPlaceholderText(tr("name@company.com"))
            row.addWidget(ne, 1)
            row.addWidget(ee, 1)
            self.body.addLayout(row)
            self.edits[sid] = (ne, ee)
        self.body.addWidget(Section(tr("Office key backup (.biruni-key)")))
        kb = doc.get("key_backup") or {}
        self.holder = _field(self.body, tr("Key backup holder:"), tr("Who holds the password-locked key backup"),
                             kb.get("holder") or "")
        self.where = _field(self.body, tr("Where it is kept:"), tr("e.g. Office safe, USB #1 and manager's vault"),
                            kb.get("where") or "")
        if focus_sid in self.edits:
            self.edits[focus_sid][0].setFocus()
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), button(tr("Save"), "Primary", self._save)])
        self.finish()

    def _save(self, _checked=False):
        cur = owners.load(self.folder)
        cur["org"] = self.org_edit.text().strip()
        today = time.strftime("%Y-%m-%d")
        for sid, (ne, ee) in self.edits.items():
            prev = (cur.get("services") or {}).get(sid) or {}
            oname, oemail = ne.text().strip(), ee.text().strip()
            changed = (oname != (prev.get("owner") or "")) or (oemail != (prev.get("email") or ""))
            cur["services"][sid] = {
                "owner": oname,
                "email": oemail,
                "at": today if (changed and (oname or oemail)) else (prev.get("at") or (today if (oname or oemail) else "")),
            }
        cur["key_backup"] = {"holder": self.holder.text().strip(), "where": self.where.text().strip()}
        owners.save(self.folder, cur)
        if cur["org"]:
            try:
                from ..seal.core import set_office

                set_office(cur["org"])
            except Exception:  # noqa: BLE001
                pass
        self.accept()


def owners_dialog(parent, folder, focus_sid=None):
    """Dialog to view and edit service account owners, organisation name, and key backup holder/location."""
    dlg = OwnersDialog(parent, folder, focus_sid)
    ok = dlg.exec() == dlg.DialogCode.Accepted
    dlg.deleteLater()
    return ok


class LeftDialog(KitDialog):
    """Someone left: the accounts and key shares they held are flagged by the office safety check."""

    def __init__(self, parent, cert_folder):
        super().__init__(_plugin_of(parent), "BiruniSomeoneLeft", tr("Someone left…"), "user", "", parent, width=480)
        self.cert_folder = cert_folder
        doc = owners.load(cert_folder)
        _, holders = checks._load_emergency_holders(cert_folder)
        known = []
        for sid in owners.SERVICES:
            n = ((doc.get("services") or {}).get(sid) or {}).get("owner") or ""
            if n and n not in known:
                known.append(n)
        kb_h = (doc.get("key_backup") or {}).get("holder") or ""
        if kb_h and kb_h not in known:
            known.append(kb_h)
        for h in holders:
            if h and h not in known:
                known.append(h)
        self.hint(tr("Choose or type the name of the person who left the organisation. Office safety check will flag "
                     "every service account or emergency key share they held so you can replace it."))
        self.combo = QComboBox()
        self.combo.setEditable(True)
        for n in known:
            self.combo.addItem(n)
        self.combo.setCurrentText("")
        if self.combo.lineEdit() is not None:
            self.combo.lineEdit().setPlaceholderText(tr("Full name of the person who left"))
            self.combo.lineEdit().textChanged.connect(self._typed)
        self.body.addWidget(self.combo)
        self.left_map = doc.get("left") or {}
        if self.left_map:
            sep = "، " if is_rtl() else ", "
            self.body.addWidget(Banner("info", tr("Previously marked as left: {names}").format(
                names=sep.join(f"{iso(k)} ({fmt.isolate(str(d))})" for k, d in self.left_map.items()))))
        self.clear_btn = button(tr("Clear list"), "Secondary", self._clear)
        self.clear_btn.setVisible(bool(self.left_map))
        self.mark_btn = button(tr("Mark as left"), "Primary", self._mark)
        self.foot(start=[self.clear_btn], end=[button(tr("Cancel"), "Secondary", self.reject), self.mark_btn])
        self._typed("")
        self.finish()

    def _typed(self, _text):
        self.mark_btn.setEnabled(bool(self.combo.currentText().strip()))

    def _clear(self, _checked=False):
        cur = owners.load(self.cert_folder)
        cur["left"] = {}
        owners.save(self.cert_folder, cur)
        self.accept()

    def _mark(self, _checked=False):
        who = self.combo.currentText().strip()
        if who:
            owners.mark_left(self.cert_folder, who)
            self.accept()


def someone_left_dialog(parent, cert_folder):
    """Record that a team member left and immediately show which accounts or keys need to be rotated."""
    dlg = LeftDialog(parent, cert_folder)
    ok = dlg.exec() == dlg.DialogCode.Accepted
    dlg.deleteLater()
    return ok


def open_health_dialog(plugin):
    """Open or raise the System Health window (it does not block)."""
    dlg = getattr(plugin, "_system_health_dialog", None)
    if dlg is None or not _alive(dlg):
        dlg = HealthDialog(plugin, main_window(plugin))
        if plugin is not None:
            keep_one(plugin, "_system_health_dialog", dlg)
    else:
        dlg.refresh()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg


def _alive(dlg):
    from ..ui_kit import safe

    return safe.alive(dlg) and not dlg._released
