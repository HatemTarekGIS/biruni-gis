"""Two windows of Biruni at once: what one run leaves must not be taken for the leftovers of a dead one (instances.py).

A child process claims a marker and sleeps. While it lives, its recovery copy of a temporary map and its edit journal
are not offered, not removed by Discard, and the sweep of the temporary folder does nothing. After the child is killed
they are offered, and the sweep works.

Run:  engine\\bin\\python-qgis.bat tests\\test_instances.py
"""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni import autosave, edit_journal as ej, external_tools, instances  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


CHILD = r"""
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("inst_child", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ok = m.claim(sys.argv[2], session=sys.argv[3])
print("ready" if ok else "failed", flush=True)
sys.stdin.read()          # alive until the parent closes this or kills the process
"""

TD = tempfile.mkdtemp(prefix="biruni_inst_test_")      # the "%APPDATA%/Biruni GIS/autosave" of this test
SCRIPT = os.path.join(TD, "child.py")
with open(SCRIPT, "w", encoding="utf-8") as f:
    f.write(CHILD)
TEMP = os.path.join(TD, "autosave")
os.makedirs(TEMP)

CHILD_SESSION = "c0ffee" * 5 + "ab"
C12 = CHILD_SESSION[:12]
MINE12 = ej.SESSION[:12]

# ---- nobody else is alive ------------------------------------------------------------------------------------------
check(not instances.others_alive(TEMP), "no other run alive: nothing found")
check(instances.claim(TEMP), "this run claims its marker")
check(os.path.exists(instances.marker(None, TEMP)), "the marker file exists")
check(instances.alive(ej.SESSION, TEMP) and instances.alive(MINE12, TEMP), "this run is alive (by full id and by the 12 characters)")
check(not instances.others_alive(TEMP), "this run does not count as another run")
check(instances.claim(TEMP), "claiming twice is harmless")

# the copies this run itself writes are never offered to it
mine = autosave.recovery_path("", TEMP)
check(os.path.basename(mine) == f"temporary.{MINE12}.autosave.qgz", f"the copy has the run's name ({os.path.basename(mine)})")
for p in (mine, ):
    with open(p, "wb") as f:
        f.write(b"own")
check(autosave.check_recovery("", TEMP) is None, "this run's own copy is not offered to it")

# the older fixed name is offered when no other run is alive
legacy = os.path.join(TEMP, "temporary.autosave.qgz")
with open(legacy, "wb") as f:
    f.write(b"old")
check(autosave.check_recovery("", TEMP) == legacy, "a copy with the old name is offered when nobody else is alive")

# ---- a second run -----------------------------------------------------------------------------------------------------
proc = subprocess.Popen([sys.executable, "-c", CHILD, os.path.join(HERE, "..", "app", "plugins", "biruni", "instances.py"),
                         TEMP, CHILD_SESSION], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
try:
    check(proc.stdout.readline().strip() == "ready", "the second run claimed its marker")
    check(instances.alive(C12, TEMP) and instances.others_alive(TEMP), "the second run is seen alive")
    check(os.path.exists(os.path.join(TEMP, "instances", CHILD_SESSION + ".alive")), "its marker is still there after being looked at")

    child_copy = os.path.join(TEMP, f"temporary.{C12}.autosave.qgz")
    child_gpkg = os.path.join(TEMP, f"temporary.{C12}.autosave.memory.gpkg")
    for p in (child_copy, child_gpkg):
        with open(p, "wb") as f:
            f.write(b"theirs")
    check(autosave.check_recovery("", TEMP) is None, "the other window's copy is not offered, nor the old-named one")
    saver = autosave.AutoSaver(None, temp_dir=TEMP)
    check(saver.offer_recovery("") is None, "no offer at all while the other window lives")
    check(os.path.exists(child_copy) and os.path.exists(child_gpkg), "…and nothing of it was removed")

    # its edit journal in a project folder
    proj = os.path.join(TD, "proj", "Plan.qgz")
    os.makedirs(os.path.join(TD, "proj", ".biruni", "recovery"))
    child_journal = ej.journal_path(proj, TEMP, session=CHILD_SESSION)
    with open(child_journal, "wb") as f:
        f.write(b"x")
    check(child_journal not in ej.journals_left(proj, TEMP), "a live window's journal is not a journal left behind")
    ej.discard_left(proj, TEMP)
    check(os.path.exists(child_journal), "Discard does not remove the live window's journal")

    # the sweep of the temporary folder
    base = os.path.join(TD, "sweepbase")
    os.makedirs(base)
    old_dir = os.path.join(base, "biruni_dem_task_old")
    os.makedirs(old_dir)
    past = time.time() - 3 * 86400
    os.utime(old_dir, (past, past))
    check(external_tools.sweep_stale_temp(base=base, marker_dir=TEMP) == 0 and os.path.isdir(old_dir),
          "the sweep does nothing while another run is alive")

    # ---- the second run dies ------------------------------------------------------------------------------------------
    proc.kill()
    proc.wait()
    proc.stdin.close()
    proc.stdout.close()
    time.sleep(0.2)
    check(os.path.exists(os.path.join(TEMP, "instances", CHILD_SESSION + ".alive")), "a crash leaves its marker behind")
    check(autosave.check_recovery("", TEMP) == child_copy, "after it died, its copy is offered (the newest of the dead runs' copies)")
    check(os.path.exists(os.path.join(TEMP, "instances", CHILD_SESSION + ".alive")) is False,
          "…and the marker nobody holds was removed when looked at")
    check(child_journal in ej.journals_left(proj, TEMP), "its journal is now one left behind")
    check(external_tools.sweep_stale_temp(base=base, marker_dir=TEMP) == 1 and not os.path.exists(old_dir),
          "the sweep works again")
    check(autosave.check_recovery("", TEMP) == child_copy, "the dead run's copy still comes before the old-named copy")
    autosave.discard(child_copy)
    check(autosave.check_recovery("", TEMP) == legacy, "after answering, the next copy is offered (the old-named one)")
    ej.discard_left(proj, TEMP)
    check(not os.path.exists(child_journal), "Discard removes the dead run's journal")
finally:
    if proc.poll() is None:
        proc.kill()

# ---- two crashed runs: the newest is offered first, the other at the next start -----------------------------------
os.remove(legacy)
a12, b12 = "a" * 12, "b" * 12
ca, cb = (os.path.join(TEMP, f"temporary.{x}.autosave.qgz") for x in (a12, b12))
for p, t in ((ca, time.time() - 600), (cb, time.time() - 60)):
    with open(p, "wb") as f:
        f.write(b"z")
    os.utime(p, (t, t))
check(autosave.check_recovery("", TEMP) == cb, "two dead runs: the newest copy first")
autosave.discard(cb)
check(autosave.check_recovery("", TEMP) == ca, "…and the other one next")

# ---- a folder that cannot be written ------------------------------------------------------------------------------------
blocked = os.path.join(TD, "a_file")
with open(blocked, "w") as f:
    f.write("not a folder")
check(instances.claim(blocked, session="d" * 32) is False and not instances.others_alive(blocked),
      "a folder that cannot be written: no claim, no failure, other runs behave as before")

# ---- the saver claims when installed and gives the marker up when removed ---------------------------------------------------
instances.release(TEMP)
check(not instances.alive(MINE12, TEMP), "released: no longer alive")
saver = autosave.AutoSaver(None, temp_dir=TEMP)
saver.install()
saver.timer.stop()
check(instances.alive(MINE12, TEMP), "installing the saver claims the marker")
saver.uninstall()
check(not instances.alive(MINE12, TEMP), "removing the saver releases it")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
