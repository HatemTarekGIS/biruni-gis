"""Update copies left behind after a full re-install (SZ-07): the start-up check lets go of staged copies that are not
newer than the installed program, and ``healthy`` removes their folders. A newer copy is chosen as before.

Run:  engine\\bin\\python-qgis.bat tests\\test_update_leftovers.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from biruni.update import boot  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


WORK = tempfile.mkdtemp(prefix="biruni_leftovers_")
UPDATES = os.path.join(WORK, "updates")
os.environ["BIRUNI_UPDATES"] = UPDATES
boot.usable = lambda updates, version, pins=None, vendor_dir=None: True      # the signatures are tested elsewhere


def installed_as(version):
    d = os.path.join(WORK, "installed_" + version.replace(".", "_"), "biruni")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "version.py"), "w", encoding="utf-8") as f:
        f.write(f'VERSION = "{version}"\n')
    return d


def stage(versions, state):
    shutil.rmtree(UPDATES, ignore_errors=True)
    for v in versions:
        d = os.path.join(UPDATES, v, "biruni")
        os.makedirs(d)
        with open(os.path.join(d, "x.py"), "w") as f:
            f.write("x")
    os.makedirs(os.path.join(UPDATES, "_staging-1"))
    boot.write_state(UPDATES, state)


def folders():
    return sorted(n for n in os.listdir(UPDATES) if os.path.isdir(os.path.join(UPDATES, n)))


# installed 0.6.0, copies 0.5.1 (current) and 0.5.0 (previous): both go
inst = installed_as("0.6.0")
stage(["0.5.1", "0.5.0"], {"current": "0.5.1", "previous": "0.5.0", "trial": False})
check(boot.pick(inst) is None, "the installed copy runs")
st = boot.read_state(UPDATES)
check(st.get("current") is None and st.get("previous") is None and not st.get("trial"), f"both copies are let go ({st})")
boot.healthy()
check(folders() == ["_staging-1"], f"healthy removes the folders, not the staging one ({folders()})")

# the same version as installed is not newer either
inst = installed_as("0.5.1")
stage(["0.5.1", "0.5.0"], {"current": "0.5.1", "previous": "0.5.0"})
check(boot.pick(inst) is None and boot.read_state(UPDATES).get("current") is None, "a copy of the installed version is let go")

# installed 0.5.0, current 0.5.1: unchanged and chosen; the previous one (0.5.0, not newer) is let go
inst = installed_as("0.5.0")
stage(["0.5.1", "0.5.0"], {"current": "0.5.1", "previous": "0.5.0"})
chosen = boot.pick(inst)
st = boot.read_state(UPDATES)
check(chosen == boot.copy_dir(UPDATES, "0.5.1") and st.get("current") == "0.5.1", f"the newer copy is chosen ({chosen})")
check(st.get("previous") is None, "…and a previous copy that is not newer than the installed one is let go")
boot.healthy()
check(folders() == ["0.5.1", "_staging-1"], f"healthy keeps the one in use ({folders()})")

# a previous copy that IS newer than the installed one stays
inst = installed_as("0.4.0")
stage(["0.5.1", "0.5.0"], {"current": "0.5.1", "previous": "0.5.0"})
boot.pick(inst)
check(boot.read_state(UPDATES).get("previous") == "0.5.0", "a previous copy newer than the installed one is kept")

# a version on trial that failed: the one before comes back, and it is not newer than the installed one either
inst = installed_as("0.6.0")
stage(["0.5.1", "0.5.0"], {"current": "0.5.1", "previous": "0.5.0", "trial": True})
check(boot.pick(inst) is None, "a failed trial under a newer install: the installed copy runs")
st = boot.read_state(UPDATES)
check(st.get("current") is None and st.get("previous") is None and "0.5.1" in st.get("bad", []) and not st.get("trial"),
      f"…and nothing is left to roll back to ({st})")

# a copy that is staged for the next start and newer than the installed one is untouched
inst = installed_as("0.5.0")
stage(["0.5.2", "0.4.0"], {"current": "0.4.0", "previous": None, "next": "0.5.2"})
chosen = boot.pick(inst)
st = boot.read_state(UPDATES)
check(chosen == boot.copy_dir(UPDATES, "0.5.2") and st.get("current") == "0.5.2" and st.get("trial") is True,
      f"a newer staged copy is taken ({st})")
check(st.get("previous") is None, "…and the old current one (0.4.0) is let go as it is not newer than the installed one")

# an unparsable version counts as 0.0.0 and is let go
inst = installed_as("0.5.0")
stage([], {"current": "garbage", "previous": "also-garbage"})
check(boot.pick(inst) is None and boot.read_state(UPDATES).get("current") is None
      and boot.read_state(UPDATES).get("previous") is None, "an unreadable version is let go")

# no state at all, or no updates folder: nothing happens
shutil.rmtree(UPDATES, ignore_errors=True)
check(boot.pick(inst) is None and not os.path.exists(UPDATES), "no updates folder: nothing is made")

shutil.rmtree(WORK, ignore_errors=True)
print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
