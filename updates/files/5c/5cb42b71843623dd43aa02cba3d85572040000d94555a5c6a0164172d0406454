"""What a job's outcome says to the user: the same words in the backup window and on the health screen."""
import os

from ..i18n import tr
from .restic import LOCKED, NO_REPO, STALLED, WRONG_PASSWORD

JOBS = (("backup", "Backup"), ("check", "Backup check"), ("restore", "Restore test"), ("vault", "Keys in the vault"),
        ("offsite", "Off-site copy"), ("recover", "Restore"),
        ("prune", "Delete old backups (administrator)…"))
FAILED = ("error", "failed")


def reason(code, text=""):
    """Why, and what to do about it."""
    known = {
        "tool": "A program it needs is missing from this computer or is not the expected one. Download it from this "
                "window, then try again.",
        STALLED: "It stopped moving for a long time and was ended. Check the backup disk or the network, then try again.",
        NO_REPO: "No backup was found in the chosen folder. Press Back up now first.",
        LOCKED: "The backup is in use by another program or computer. Try again later.",
        WRONG_PASSWORD: "The password does not open this backup. Restore the key backup of the computer that made it.",
    }
    if code in known:
        return tr(known[code])
    return str(text or "").strip() or tr("Unknown error (code {c}).").format(c=code)


def not_complete(r):
    """The sentences for what a backup left out (``r``: a run's result or the state's last_backup)."""
    out = []
    names = [os.path.basename(str(p)) or str(p) for p in (r.get("unreadable") or [])]
    skipped = int(r.get("skipped") or len(names))
    if skipped:
        out.append(tr("The last backup skipped {n} unreadable file(s): {names}.").format(
            n=skipped, names="، ".join(names[:5])))
    if r.get("missing"):
        out.append(tr("These folders were not found and are not in the backup: {names}.").format(
            names="، ".join(str(p) for p in r["missing"][:5])))
    if r.get("unverified"):
        out.append(tr("{n} photo(s) could not be verified in the backup.").format(n=r["unverified"]))
    return " ".join(out)


def sentence(kind, res):
    """The result a job returned, as one line."""
    status = res.get("status")
    name = tr(dict(JOBS)[kind])
    if status in FAILED:
        if kind == "check" and status == "failed":
            why = tr("The backup is damaged. Keep the original files and back up to another disk.")
        elif kind == "restore" and status == "failed":
            why = tr("A test restore did not match the originals ({n} file(s)). Check the backup disk.").format(
                n=len(res.get("mismatches") or []))
        else:
            why = reason(res.get("code"), res.get("error") or res.get("detail"))
        return tr("{job} failed: {why}").format(job=name, why=why)
    if status == "not-configured":
        return (tr("No cloud destination is set. Enter one, then press Save.") if kind == "offsite"
                else tr("No backup folder is chosen. Choose one, then press Save."))
    if status == "deferred":
        return tr("The backup disk is not connected, so nothing was done. Connect it and try again.")
    if status == "nothing":
        return tr("There is nothing to do yet.")
    if status == "partial":
        return tr("The backup finished but is not complete.") + " " + not_complete(res)
    if kind == "check":
        return tr("The check finished: no damage was found.")
    if kind == "restore":
        return tr("The test restore matched the originals.")
    if kind == "recover":
        return tr("Restored to {folder}.").format(folder=res.get("folder") or "")
    return tr("{job} finished.").format(job=name)


def failures(state):
    """[(job name, when, why)] of the jobs whose last outcome is a failure."""
    out = []
    jobs = state.get("jobs") or {}
    for kind, name in JOBS:
        rec = jobs.get(kind) or {}
        if rec.get("status") not in FAILED:
            continue
        if kind == "check" and rec["status"] == "failed":
            why = tr("The last check of the backup failed.")
        elif kind == "restore" and rec["status"] == "failed":
            why = tr("A test restore did not match the originals ({n} file(s)). Check the backup disk.").format(
                n=rec.get("mismatches") or 0)
        else:
            why = reason(rec.get("code"), rec.get("text"))
        out.append((tr(name), rec.get("at") or 0, why))
    return out
