"""The backup's rows on the System Health screen. They read state.json and a few settings only: no process is started,
so the screen opens at once. Registered with health.checks when this module is imported (health/__init__.py)."""
import os

from ..health import checks
from ..i18n import tr
from . import engine, results, secret, syncthing
from .restic import LOCKED

GROUP = "Backup"
DAY = 86400.0
PACK_FILE = "office-pack.bin"


def _row(rid, title, level, text, fix=None):
    return {"id": rid, "group": tr(GROUP), "title": tr(title), "level": level, "text": text, "fix": fix}


def _days(now, at):
    return max(0, int((now - float(at)) / DAY))


def _stale(now, at, warn_d, bad_d):
    """ok / warn / bad by age in days."""
    d = (now - float(at)) / DAY
    return "bad" if d >= bad_d else "warn" if d >= warn_d else "ok"


def _could_not(rid, title, rec):
    """A job that did not get as far as a result."""
    code = rec.get("code")
    text = tr("The last attempt failed: {why}").format(why=results.reason(code, rec.get("text")))
    return _row(rid, title, "warn" if code == LOCKED else "bad", text, "backup")


def _check_backup(ctx):
    return _backup_rows(ctx) + _side_rows(ctx)


def _backup_rows(ctx):
    get = lambda k, d=None: ctx.setting(k, d)   # noqa: E731
    cfg = engine.config(get)
    st = engine.load_state(ctx.cert_folder)
    now = ctx.now
    mirror = str(ctx.setting(engine.MIRROR_SETTING, "") or "").strip()
    rows = []

    if not cfg["enabled"] and not cfg["repo"] and not mirror and not checks.has_key(ctx.cert_folder) \
            and not checks.office_in_use(ctx):
        return [_row("backup_last", "Backup", "na", tr("Field photos are not in use on this computer."), None)]
    if not cfg["enabled"] or not cfg["repo"]:
        if mirror:
            rows.append(_row("backup_last", "Backup", "warn", tr(
                "No backup is set up. Photos have a second copy folder only; a disk of its own for a real backup is "
                "needed."), "backup"))
        else:
            rows.append(_row("backup_last", "Backup", "bad", tr(
                "No backup is set up and no second copy folder is set. Choose a backup disk now."), "backup"))
        if not cfg["enabled"] and not cfg["repo"]:
            return rows

    # ---- backup_last --------------------------------------------------------------------------------------------------
    lb = st.get("last_backup") or {}
    jobs = st.get("jobs") or {}
    rec = jobs.get("backup")
    if rec is None and st.get("last_error_code") is not None:      # a state written by an older version
        rec = {"status": "error", "code": st["last_error_code"]}
    why = results.reason(rec.get("code"), rec.get("text")) if rec and rec.get("status") == "error" else ""
    if cfg["repo"]:
        if not lb.get("at"):
            rows.append(_row("backup_last", "Backup", "bad" if why else "warn",
                             tr("The backup has not run yet. The last attempt failed: {why}").format(why=why) if why
                             else tr("The backup has not run yet. It runs while Biruni is open."), "backup"))
        else:
            age = _days(now, lb["at"])
            lvl = _stale(now, lb["at"], 2, 7)
            text = tr("Last backup {n} day(s) ago.").format(n=age)
            left_out = results.not_complete(lb)
            if why:
                lvl, text = "bad", tr("The last attempt failed: {why} The last good backup was {n} day(s) ago.").format(
                    why=why, n=age)
            elif left_out:
                lvl = "bad" if lvl == "bad" else "warn"
                text = left_out
            rows.append(_row("backup_last", "Backup", lvl, text, "backup"))

        # ---- backup_check ---------------------------------------------------------------------------------------------
        lc = st.get("last_check") or {}
        ref = lc.get("at") or st.get("first_backup")
        if (jobs.get("check") or {}).get("status") == "error":
            rows.append(_could_not("backup_check", "Backup check", jobs["check"]))
        elif lc.get("at") and not lc.get("ok"):
            rows.append(_row("backup_check", "Backup check", "bad", tr("The last check of the backup failed."), "backup"))
        elif ref:
            lvl = _stale(now, ref, 10, 21)
            if not lc.get("at") and lvl == "ok":
                rows.append(_row("backup_check", "Backup check", "na", tr("The backup has not been checked yet."), "backup"))
            else:
                rows.append(_row("backup_check", "Backup check", lvl,
                                 tr("The backup was checked {n} day(s) ago.").format(n=_days(now, ref)), "backup"))

        # ---- backup_restore -------------------------------------------------------------------------------------------
        lr = st.get("last_restore") or {}
        ref = lr.get("at") or st.get("first_backup")
        rt = jobs.get("restore") or {}
        if rt.get("status") == "error":
            rows.append(_could_not("backup_restore", "Restore test", rt))
        elif not lr.get("at") and rt.get("status") == "nothing" and rt.get("text") == "no field photos":
            rows.append(_row("backup_restore", "Restore test", "na", tr(
                "There are no field photos here, so there is no restore to test."), None))
        elif lr.get("at") and not lr.get("ok"):
            rows.append(_row("backup_restore", "Restore test", "bad", tr(
                "A test restore did not match the originals ({n} file(s)). Check the backup disk."
            ).format(n=len(lr.get("mismatches") or [])), "backup"))
        elif ref:
            lvl = _stale(now, ref, 40, 70)
            if not lr.get("at") and lvl == "ok":
                rows.append(_row("backup_restore", "Restore test", "na", tr("No test restore has run yet."), "backup"))
            else:
                rows.append(_row("backup_restore", "Restore test", lvl,
                                 tr("A restore was tested {n} day(s) ago.").format(n=_days(now, ref)), "backup"))

    # ---- backup_target --------------------------------------------------------------------------------------------------
    if not cfg["repo"]:
        rows.append(_row("backup_target", "Backup disk", "warn", tr("No backup disk is chosen."), "backup"))
    else:
        from ..field_photos.copies import different_volume

        if ctx.photos_folder and not different_volume(ctx.photos_folder, cfg["repo"]):
            rows.append(_row("backup_target", "Backup disk", "bad", tr(
                "The backup is on the same disk as the photos. Put it on another disk."), "backup"))
        elif mirror and not different_volume(mirror, cfg["repo"]):
            rows.append(_row("backup_target", "Backup disk", "warn", tr(
                "The backup is on the same disk as the second copy folder. Put it on another disk."), "backup"))
        elif not engine.target_present(cfg["repo"]):
            rows.append(_row("backup_target", "Backup disk", "warn", tr(
                "The backup disk is not connected. The backup waits for it."), "backup"))
        else:
            rows.append(_row("backup_target", "Backup disk", "ok", tr("The backup is on its own disk."), None))

    # ---- backup_password ------------------------------------------------------------------------------------------------
    if st.get("repo_init"):
        if st.get("password_bad") or not secret.load_password(ctx.cert_folder):
            rows.append(_row("backup_password", "Backup password", "bad", tr(
                "The backup exists but its password cannot be read on this computer. Restore the key backup."), "key_backup"))
        else:
            rows.append(_row("backup_password", "Backup password", "ok", tr("The backup password is kept safely."), None))

    return rows


def _side_rows(ctx):
    """Rows that do not depend on a backup disk: a backup PC's intake, and the keys snapshot."""
    get = lambda k, d=None: ctx.setting(k, d)   # noqa: E731
    cfg = engine.config(get)
    st = engine.load_state(ctx.cert_folder)
    now = ctx.now
    rows = []
    # ---- backup_intake (a backup PC reading the office's Drive folder) ---------------------------------------------------
    if cfg["auto-intake"] and ctx.cert_folder and os.path.isfile(os.path.join(ctx.cert_folder, PACK_FILE)):
        it = _intake_state(ctx.cert_folder)
        if not it.get("at") or now - float(it["at"]) > 3600:
            rows.append(_row("backup_intake", "Automatic intake", "warn", tr(
                "The automatic intake has not scanned for over an hour."), "backup"))
        elif int(it.get("refused") or 0) > 0:
            rows.append(_row("backup_intake", "Automatic intake", "warn", tr(
                "The automatic intake refused {n} file(s).").format(n=int(it["refused"])), "backup"))
        else:
            rows.append(_row("backup_intake", "Automatic intake", "ok", tr("The automatic intake is running."), None))

    # ---- vault_auto -------------------------------------------------------------------------------------------------------
    lv = st.get("last_vault") or {}
    jobs = st.get("jobs") or {}
    if (jobs.get("vault") or {}).get("status") == "error":
        rows.append(_could_not("vault_auto", "Keys in the vault", jobs["vault"]))
    elif lv.get("at"):
        n = int(lv.get("unplaced") or 0)
        rows.append(_row("vault_auto", "Keys in the vault", "warn" if n else "ok", tr(
            "{n} shard(s) of the keys snapshot are not with a holder yet.").format(n=n) if n
            else tr("The keys snapshot is with its holders."), "backup" if n else None))

    # ---- sync:<peer> (9c: amber below 100% for 24 h; red when unseen for 7 days) ------------------------------------------
    peers = st.get("sync_peers") or {}
    if isinstance(peers, dict):
        for pid in sorted(peers):
            p = peers[pid]
            if not isinstance(p, dict):
                continue
            name = str(p.get("name") or pid[:7])
            pct = int(round(float(p.get("completion") or 0.0)))
            seen = p.get("seen_at")
            below = p.get("below_100_since")
            if isinstance(seen, (int, float)) and (now - float(seen)) >= 7 * DAY:
                rows.append(_row(f"sync:{pid}", "PC sync", "bad", tr(
                    "Computer {name} has not been seen for {n} day(s).").format(name=name, n=_days(now, seen)), "backup"))
            elif pct < 100 and isinstance(below, (int, float)) and (now - float(below)) >= DAY:
                rows.append(_row(f"sync:{pid}", "PC sync", "warn", tr(
                    "Sync with {name} has stayed below 100% ({pct}%) for over 24 hours.").format(name=name, pct=pct),
                    "backup"))
            elif pct < 100:
                rows.append(_row(f"sync:{pid}", "PC sync", "ok", tr(
                    "Syncing with {name} ({pct}%).").format(name=name, pct=pct), None))
            else:
                rows.append(_row(f"sync:{pid}", "PC sync", "ok", tr(
                    "In sync with {name} (100%).").format(name=name), None))

    # ---- folder sync was set up, but nothing runs it (review 12-24, L03-03) ----------------------------------------------
    off_notice = engine.as_bool(ctx.setting(engine.SETTINGS + "sync-notice-off", False))
    if not off_notice and syncthing.configured(ctx.cert_folder, cfg["sync-enabled"]):
        rows.append(_row("sync_off", "PC sync", "warn", tr(
            "Folder sync is set up on this computer, but Biruni does not run it, so no copy is being made on the other "
            "computer. Use a backup disk or a second copy folder."), "backup"))

    # ---- offsite (9d: amber after 7 days; red after 30 days or on a failure) ----------------------------------------------
    lo = st.get("last_offsite") or {}
    if (jobs.get("recover") or {}).get("status") == "error":
        rows.append(_could_not("backup_recover", "Restore", jobs["recover"]))
    off = jobs.get("offsite") or {}
    if cfg.get("offsite-remote") or lo:
        if off.get("status") == "error" or (lo.get("at") and lo.get("ok") is False):
            why = results.reason(off.get("code"), off.get("text") or lo.get("error"))
            rows.append(_row("offsite", "Off-site copy", "bad", tr(
                "The last off-site copy failed. Check the remote connection.") + " " + why, "backup"))
        elif lo.get("at"):
            ref = lo.get("last_ok_at") or lo["at"]
            lvl = _stale(now, ref, 7, 30)
            rows.append(_row("offsite", "Off-site copy", lvl, tr(
                "Last off-site copy {n} day(s) ago.").format(n=_days(now, ref)), "backup" if lvl != "ok" else None))
        else:
            rows.append(_row("offsite", "Off-site copy", "warn", tr(
                "No off-site copy has run yet."), "backup"))

    return rows


def _intake_state(cert_folder):
    import json

    try:
        with open(os.path.join(engine.backup_dir(cert_folder), "intake.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


_check_backup.check_id = "backup"
_check_backup.check_group = "Backup"
_check_backup.check_title = "Backup"

checks.register(_check_backup, order=25)
