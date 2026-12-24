"""Backup faults from the review of 2026-12-24 (L02-7, L03-15, L03-26, L03-27, L03-28).

The real restic is used for the folder names when BIRUNI_RESTIC points to it (the pinned program).

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_backup.py
"""
import hashlib
import json
import os
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from backup_helpers import Env  # noqa: E402
from biruni.backup import engine, schedule, tools  # noqa: E402
from biruni.backup.restic import Restic  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def put(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


# ---- L03-15: an older copy under the plain name does not hide the pinned one ------------------------------------------
e = Env()
pins = {"restic": {"version": "9", "url": "https://x", "zip_sha256": "0" * 64,
                   "exe_sha256": hashlib.sha256(b"new").hexdigest(), "member": "restic_9.exe"}}
old, new = os.path.join(e.work, "old"), os.path.join(e.work, "new")
put(os.path.join(old, "restic", "restic.exe"), b"old")
put(os.path.join(new, "restic", "9", "restic_9.exe"), b"new")
os.environ["BIRUNI_TOOLS"] = old
try:
    got = tools.find("restic", pins, tools_dir=new)
except tools.ToolError as x:
    got = str(x)
check(got == os.path.join(new, "restic", "9", "restic_9.exe"), f"the pinned copy is found past an older one: {got}")
try:
    tools.find("restic", pins, tools_dir=os.path.join(e.work, "none"))
    check(False, "a copy that does not match is still refused")
except tools.ToolError:
    check(True, "a copy that does not match is still refused")
del os.environ["BIRUNI_TOOLS"]

# ---- L03-26: a disk that is away --------------------------------------------------------------------------------------
e = Env()
e.repo = os.path.join(e.work, "gone", "away", "deeper", "repo")
e.settings["biruni/backup/repo"] = e.repo
probes = []
real = engine.target_present
engine.target_present = lambda p: (probes.append(threading.current_thread() is threading.main_thread()), real(p))[1]
jobs = []


def later(work, done):
    """As background.run: the work off the window's thread, done() on it."""
    box = {}

    def run():
        box["r"] = work()

    t = threading.Thread(target=run)
    jobs.append((t, box, done))
    t.start()


def settle():
    while jobs:
        t, box, done = jobs.pop(0)
        t.join()
        done(box.get("r"), None)


sch = schedule.Scheduler(lambda: e.engine(), e.get, e.cert, runner=later)
for _ in range(5):
    sch.tick()
    settle()
engine.target_present = real
check(probes and not any(probes), "the disk is never asked for on the window's thread")
with open(os.path.join(engine.backup_dir(e.cert), "log.jsonl"), encoding="utf-8") as f:
    lines = [json.loads(x) for x in f]
check(len([r for r in lines if r.get("deferred")]) == 1, f"five looks at a missing disk, one log line: {len(lines)}")
check(sch.running is None, "nothing stays marked as running")

a, b = e.engine(), e.engine()
inside = threading.Event()
a.lock.acquire()
t = threading.Thread(target=lambda: (b._job("check", lambda: inside.set()), None), daemon=True)
t.start()
check(not inside.wait(0.5), "the window's job waits for the timer's job")
a.lock.release()
check(inside.wait(5), "... and then runs")

# ---- L03-27: an office without field photos ---------------------------------------------------------------------------
from biruni.backup import health_rows  # noqa: E402
from backup_helpers import other_volume  # noqa: E402

other_volume()
e = Env()
put(os.path.join(e.work, "data", "a.txt"))
e.settings["biruni/backup/extra-paths"] = os.path.join(e.work, "data")
e.engine().run_backup()
with engine.changing_state(e.cert) as st:
    st["first_backup"] = time.time() - 80 * 86400
e.engine().run_restore_test()
ctx = types.SimpleNamespace(setting=e.get, cert_folder=e.cert, photos_folder=e.photos, now=time.time())
row = next(r for r in health_rows._backup_rows(ctx) if r["id"] == "backup_restore")
check(row["level"] == "na", f"no field photos is not a failed restore test: {row['level']} {row['text']}")
e.add_photos(1)
e.engine().run_restore_test()
row = next(r for r in health_rows._backup_rows(ctx) if r["id"] == "backup_restore")
check(row["level"] == "bad", f"photos that were never restored are still reported: {row['level']}")

# ---- L02-7: any folder of any backup can come back --------------------------------------------------------------------
e = Env()
e.add_photos(2)
data = os.path.join(e.work, "site [2024] data")
put(os.path.join(data, "plan.txt"), b"plan")
e.settings["biruni/backup/extra-paths"] = data
e.engine().run_backup()
listed = e.engine().list_backups() if hasattr(engine.Engine, "list_backups") else {}
folders = [os.path.normcase(p) for p in (listed.get("backups") or [{}])[0].get("folders", [])]
check(os.path.normcase(data) in folders and os.path.normcase(e.photos) in folders, f"the backup lists its folders {folders}")


def restored(target, path):
    return os.path.isfile(os.path.join(target, *engine.snapshot_path(path).strip("/").split("/")))


if listed.get("status") == "ok":
    snap = listed["backups"][0]["id"]
    out = os.path.join(e.work, "one")
    res = e.engine().restore_latest(out, snap, data)
    check(res["status"] == "ok" and restored(out, os.path.join(data, "plan.txt")), "the added folder alone comes back")
    out = os.path.join(e.work, "all")
    res = e.engine().restore_latest(out, snap, "")
    check(res["status"] == "ok" and restored(out, os.path.join(data, "plan.txt"))
          and restored(out, os.path.join(e.photos, "2026-11-24", os.listdir(os.path.join(e.photos, "2026-11-24"))[0])),
          "everything comes back")

    from biruni.backup import dialog  # noqa: E402

    chooser = dialog.RestoreChooser(None, listed["backups"], e.photos)
    check(all(c.itemText(i)[0] == "\u2066" for c, i in ((chooser.when, 0), (chooser.what, 1))),
          "dates and paths keep their own order in a right-to-left window")
    check(os.path.normcase(chooser.what.currentData()) == os.path.normcase(e.photos) and chooser.what.count() > 2,
          "the window offers each folder and the photos first")
other_volume(False)

# ---- L03-14: rclone's configuration is really locked, with the real program -------------------------------------------
rc_exe = os.environ.get("BIRUNI_RCLONE", "")
if os.path.isfile(rc_exe):
    from biruni.backup import offsite  # noqa: E402

    e = Env()
    put(os.path.join(e.work, "repo0", "config"), b"x")
    rc = offsite.Rclone(rc_exe, cert_folder=e.cert)
    offsite.ensure_password(e.cert)
    conf = offsite.config_path(e.cert)
    put(conf, b"[old]\ntype = local\n")           # saved in plain text by an earlier version
    rc.copy_immutable(os.path.join(e.work, "repo0"), "old:" + os.path.join(e.work, "far"))
    with open(conf, "rb") as f:
        text = f.read()
    check(b"RCLONE_ENCRYPT_V" in text and b"type = local" not in text, "a plain configuration is locked before a copy")
    check("old:" in rc.run(["listremotes"])[1], "... and rclone still reads it")
    check(os.path.isfile(os.path.join(e.work, "far", "config")), "... and the copy was made")
    os.remove(conf)
    rc.lock_config()                                  # before the setup window opens
    rc.run(["config", "create", "loc", "local"])
    with open(conf, "rb") as f:
        check(b"RCLONE_ENCRYPT_V" in f.read(), "what the setup saves is locked from the start")
else:
    print("SKIP no BIRUNI_RCLONE")

# ---- L03-28: square brackets in a folder name, with the real program --------------------------------------------------
exe = os.environ.get("BIRUNI_RESTIC", "")
if os.path.isfile(exe):
    e = Env()
    src = os.path.join(e.work, "lot [1] a", "day")
    put(os.path.join(src, "p.jpg"), b"photo")
    put(os.path.join(e.work, "one [2].txt"), b"file")
    r = Restic(exe, os.path.join(e.work, "real"), "pw")
    r.init()
    res = r.backup([src, os.path.join(e.work, "one [2].txt")])
    out = os.path.join(e.work, "back")
    for path in (src, os.path.join(e.work, "one [2].txt")):
        try:
            r.restore(res["snapshot"], engine.snapshot_path(path), out)
        except Exception as x:  # noqa: BLE001
            print(x)
    check(restored(out, os.path.join(src, "p.jpg")), "restic brings back a folder with [ ] in its name")
    check(restored(out, os.path.join(e.work, "one [2].txt")), "... and a single file")
    other_volume()
    e = Env()           # the temporary folder is below C:\\Users, as Documents is
    e.add_photos(2)
    real_restic = lambda repo, pw: Restic(exe, repo, pw)      # noqa: E731
    first = e.engine(factory=real_restic).run_backup()
    tried = e.engine(factory=real_restic).run_restore_test()
    check(first["status"] == "ok" and tried["status"] == "ok", f"the restore test passes with the real program: {tried}")
    res = e.engine(factory=real_restic).restore_latest(os.path.join(e.work, "all"), "", "")
    check(res["status"] == "ok", f"everything comes back with the real program: {res}")
    other_volume(False)
else:
    print("SKIP no BIRUNI_RESTIC")

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
