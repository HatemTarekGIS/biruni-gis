r"""Review 12-24, phase 3: a backup never hangs, every job's outcome is kept apart and shown, folder sync that was never
started is not offered, and the second copy is asked for once (no network, no binary).

Run:  engine\bin\python-qgis.bat tests\test_backup_jobs.py
"""
import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backup_helpers import PY_ENV, Checker, Env, fake_restic, other_volume  # noqa: E402
from biruni.backup import engine, health_rows, syncthing, tools  # noqa: E402
from biruni.backup.restic import Restic  # noqa: E402
from biruni.health import Ctx  # noqa: E402

check = Checker()
other_volume(True)


def rows(e):
    ctx = Ctx(get_setting=e.settings, cert_folder=e.cert, photos_folder=e.photos, now=time.time())
    return {r["id"]: r for r in health_rows._check_backup(ctx)}


def within(seconds, fn):
    """fn's result, or "HUNG"."""
    box = ["HUNG"]

    def run():
        try:
            box[0] = fn()
        except Exception as x:  # noqa: BLE001
            box[0] = x

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    return box[0]


def part(name, fn):
    try:
        fn()
    except Exception as x:  # noqa: BLE001 - one broken part must not hide the others
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {type(x).__name__}: {x}")


def many_locked_files():
    e = Env()
    e.add_photos(1)
    for i in range(600):
        open(os.path.join(e.photos, f"held-by-another-program-{i:04d}.locked"), "w").close()
    res = within(90, e.engine().run_backup)
    check(res != "HUNG", "600 locked files: the backup ends")
    if res == "HUNG":
        return
    check(res["status"] == "partial" and len(res["unreadable"]) == 600, f"all skipped files are reported ({res['status']})")
    check("600" in rows(e)["backup_last"]["text"], f"health counts all of them ({rows(e)['backup_last']['text'][:90]})")
    shutil.rmtree(e.work, ignore_errors=True)


def stalled():
    e = Env()
    e.add_photos(1)
    fake_restic(e.repo, "pw").init()
    from biruni.backup import secret

    secret.ensure_password(e.cert)
    shutil.rmtree(e.repo)

    def factory(repo, pw):
        r = fake_restic(repo, pw)
        r.stall_s = 3
        return r

    eng = e.engine(factory)
    eng.run_backup()
    open(os.path.join(e.repo, "STALL"), "w").close()
    t0 = time.time()
    res = within(30, eng.run_backup)
    check(res != "HUNG" and res["status"] == "error" and res["code"] == "stalled",
          f"a backup that stops moving is ended and reported ({res if res == 'HUNG' else res.get('code')}, {time.time() - t0:.0f}s)")
    check(rows(e)["backup_last"]["level"] == "bad", "... and the health row is red")
    shutil.rmtree(e.work, ignore_errors=True)


def records():
    e = Env()
    e.add_photos(2)

    def no_tool(repo, pw):
        raise tools.ToolError("restic is not installed on this computer yet")

    e.engine(no_tool).run_backup()
    r = rows(e)["backup_last"]
    check(r["level"] == "bad" and "program" in r["text"] and "has not run yet." != r["text"],
          f"a missing program is told as such ({r['text']})")

    def boom():
        raise ValueError("vault folder is damaged")

    os.makedirs(os.path.join(e.cert, "keybackup"), exist_ok=True)
    e.engine(vault_factory=boom).run_vault_snapshot()
    rs = rows(e)
    check("program" in rs["backup_last"]["text"], f"a failed vault job leaves the backup's error ({rs['backup_last']['text']})")
    check(rs.get("vault_auto", {}).get("level") == "bad" and "vault folder is damaged" in rs["vault_auto"]["text"],
          "the vault's own failure is in its own row")

    good = e.engine()
    good.run_backup()
    rs = rows(e)
    check(rs["backup_last"]["level"] == "ok" and rs["vault_auto"]["level"] == "bad", "a good backup clears only its own")

    open(os.path.join(e.repo, "LOCK"), "w").close()
    good.run_check()
    rs = rows(e)
    check(rs["backup_last"]["level"] == "ok", f"a failed check is not the backup's error ({rs['backup_last']['text']})")
    check(rs["backup_check"]["level"] in ("warn", "bad") and "in use" in rs["backup_check"]["text"],
          f"... and is shown on the check row ({rs['backup_check']['text']})")
    os.remove(os.path.join(e.repo, "LOCK"))

    res = good.run_restore_test(rng=type("R", (), {"choice": lambda self, x: 1 / 0})())
    check(res["status"] == "error" and engine.load_state(e.cert)["jobs"]["restore"]["status"] == "error",
          "an unexpected fault in a job is kept, not lost in the thread")
    shutil.rmtree(e.work, ignore_errors=True)


def not_verified():
    e = Env()
    e.add_photos(2)
    e.settings["biruni/backup/extra-paths"] = os.path.join(e.work, "gone-folder")
    res = e.engine().run_backup()
    r = rows(e)["backup_last"]
    check(res["status"] == "partial" and "gone-folder" in r["text"] and r["level"] == "warn",
          f"a folder to include that is missing is not a clean success ({res['status']}: {r['text']})")

    class BadDump(Restic):
        def dump_tar(self, snap, folder):
            from biruni.backup.restic import ResticError

            raise ResticError(1, "cannot read")

    e.settings["biruni/backup/extra-paths"] = ""
    e.add_photos(2, start=10)
    res = e.engine(lambda repo, pw: fake_restic(repo, pw, BadDump)).run_backup()
    r = rows(e)["backup_last"]
    check(res["status"] == "partial" and r["level"] == "warn" and "2" in r["text"],
          f"photos that could not be verified in the backup are said ({res['status']}: {r['text']})")
    shutil.rmtree(e.work, ignore_errors=True)


def big_ledger():
    """The check of what was verified, over 20,000 photos none of which the dump confirmed (its worst case)."""
    e = Env()
    day = os.path.join(e.photos, "2026-11-24")
    os.makedirs(day)
    expected = []
    for i in range(20000):
        path = os.path.join(day, f"p{i}.jpg")
        with open(path, "wb") as f:
            f.write(b"photo %d" % i)
        expected.append((str(i), path, hashlib.sha256(b"photo %d" % i).hexdigest()))
    eng = e.engine()
    t0 = time.time()
    n = eng._unverified(expected, [p for _i, p, _s in expected[:5000]])
    took = time.time() - t0
    check(n == 15000 and took < 180, f"20,000 photos: {n} unverified found in {took:.1f}s")
    shutil.rmtree(e.work, ignore_errors=True)


# ---- the window -------------------------------------------------------------------------------------------------------
from qgis.core import QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
# settings go to a file of this run, never to the registry
app.setOrganizationName("BiruniTest")
app.setApplicationName("backup-jobs")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, tempfile.mkdtemp(prefix="biruni_ini_"))
from biruni.backup import dialog, schedule  # noqa: E402


def pump(dlg, seconds=30):
    end = time.time() + seconds
    while dlg.busy and time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def window():
    e = Env()
    e.add_photos(1)
    s = QgsSettings()
    s.remove("biruni/backup")
    dlg = dialog.BackupDialog(None)
    dlg.cert = e.cert
    e.engine().run_backup()
    open(os.path.join(e.repo, "LOCK"), "w").close()
    dlg._engine = e.engine
    for name, fn in (("back up", lambda: dlg._run_job("backup", e.engine().run_backup)), ("check", dlg.verify_now)):
        fn()
        pump(dlg)
        t = dlg.status.text()
        check("failed" in t and "in use" in t, f"the window says that the {name} failed and why ({t})")
    dlg.refresh()
    check("failed" in dlg.status.text(), f"... and still says it when opened again ({dlg.status.text()})")
    os.remove(os.path.join(e.repo, "LOCK"))
    dlg.verify_now()
    pump(dlg)
    check("no damage" in dlg.status.text(), f"a passed check is said ({dlg.status.text()})")

    # folder sync was never started: not offered to anyone new
    tabs = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
    check(not any("Sync" in t for t in tabs), f"no sync tab ({tabs})")
    check(dlg.sync_notice.isHidden(), "nothing is said about sync to who never set it up")
    s.setValue("biruni/backup/sync-enabled", True)
    s.setValue("biruni/backup/sync-role", "center")
    dlg.load()
    dlg.refresh()
    check(not dlg.sync_notice.isHidden() and "no copy" in dlg.sync_notice_text.text(),
          "who set it up is told that no copy is being made")
    dlg.save()
    check(str(s.value("biruni/backup/sync-enabled")).lower() == "true" and s.value("biruni/backup/sync-role") == "center",
          "saving keeps their sync settings")
    e.settings["biruni/backup/sync-enabled"] = True
    check(rows(e).get("sync_off", {}).get("level") == "warn", "the safety check says it too")
    e.settings["biruni/backup/sync-notice-off"] = True
    check("sync_off" not in rows(e), "... until they have read it")
    s.remove("biruni/backup")
    dlg.close()
    shutil.rmtree(e.work, ignore_errors=True)


def sync_library():
    e = Env()
    st = syncthing.Syncthing([sys.executable, "-c", "import sys; sys.exit(1)"], home=os.path.join(e.work, "h"),
                             cert_folder=e.cert, env=PY_ENV)
    for bad in ("abc", "not an id at all", "ABCDEF1-2345678"):
        try:
            st.add_peer(bad)
            check(False, f"a mistyped computer ID is refused ({bad})")
        except ValueError:
            check(True, f"a mistyped computer ID is refused ({bad})")
    st.add_peer("ABCDEF1-2345678-ABCDEF1-2345678-ABCDEF1-2345678-ABCDEF1-2345678")
    check(st.device_id() == "", f"the other computer's ID is never shown as this one's ({st.device_id()})")
    shutil.rmtree(e.work, ignore_errors=True)


def second_copy():
    from biruni.backup import second_copy as sc

    e = Env(enabled=False, extra={"biruni/backup/repo": ""})
    values = dict(e.settings)

    def ctx():
        return Ctx(get_setting=values, cert_folder=e.cert, photos_folder=e.photos, now=time.time())

    check(not sc.needed(ctx()), "nothing received yet: not asked")
    e.add_photos(1)
    values["biruni/field-photos/key-backup"] = "x"
    check(sc.needed(ctx()), "photos without a second copy: asked")
    chosen = []
    box = sc.ask(None, lambda k, v: values.__setitem__(k, v), lambda: chosen.append(1))
    check(box.defaultButton() is not None and len(box.buttons()) == 2, "a choice and a way to say later")
    box.escapeButton().click()
    check(not chosen and not sc.needed(ctx()), "'later' is taken, and it is asked only once")
    values.pop(sc.ASKED)
    box = sc.ask(None, lambda k, v: values.__setitem__(k, v), lambda: chosen.append(1))
    box.defaultButton().click()
    check(chosen == [1], "the first button opens the folder choice")
    values.pop(sc.ASKED)
    values["biruni/field-photos/mirror-folder"] = os.path.join(e.work, "m")
    check(not sc.needed(ctx()), "a second copy folder is set: not asked")
    shutil.rmtree(e.work, ignore_errors=True)


for f in (many_locked_files, stalled, records, not_verified, window, sync_library, second_copy, big_ledger):
    part(f.__name__, f)
check.done()
