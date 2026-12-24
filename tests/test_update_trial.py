r"""A freshly installed update is on trial: it is set aside only when its starts really fail. A second window, an early
close, one killed start or a power cut never set a good update aside, and no window's folder is deleted under it.

Each "window" is a real process that starts the way Biruni does: the installed copy's pick() (which a self-update can
never change, so old published versions of it are tried too), then the chosen copy's begin / healthy / ended.

All in a temporary folder, with a test key.

Run:  engine\bin\python-qgis.bat tests\test_update_trial.py
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))

from biruni.secure import crypto  # noqa: E402
from biruni.update import boot, client  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


WORK = tempfile.mkdtemp(prefix="biruni_trial_")
SRC = os.path.join(ROOT, "app", "plugins", "biruni")
SEED = os.urandom(32)
PUB = crypto.public_key(SEED).hex()

WINDOW = r'''
import sys
sys.path.insert(0, {plugins!r}); sys.path.insert(1, {python!r})
import biruni
from biruni.update import boot
getattr(boot, "begin", lambda: None)()          # what plugin.py does first
def say(x): print(x, flush=True)
import biruni.version
say("RUNS " + biruni.version.VERSION)
for line in sys.stdin:
    cmd = line.strip()
    if cmd == "ready":
        boot.healthy()
    elif cmd == "ready-not-alone":
        boot.healthy(others=True)
    elif cmd == "exit":
        getattr(boot, "ended", lambda: None)()
        say("OK")
        break
    say("OK")
'''


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def package(folder, version, boot_text=None):
    """The parts of Biruni that decide which copy runs."""
    for rel in ("__init__.py", "update/__init__.py", "update/boot.py"):
        os.makedirs(os.path.dirname(os.path.join(folder, rel)), exist_ok=True)
        shutil.copyfile(os.path.join(SRC, rel), os.path.join(folder, rel))
    if boot_text is not None:
        write(os.path.join(folder, "update", "boot.py"), boot_text)
    write(os.path.join(folder, "version.py"), f'VERSION = "{version}"\nUPDATE_KEY = "{PUB}"\n')


class Site:
    """One computer: an installed 0.2.0 (with the given old boot.py) and the user's updates folder."""

    def __init__(self, name, boot_text=None):
        self.base = os.path.join(WORK, name)
        self.updates = os.path.join(self.base, "updates")
        self.installed = os.path.join(self.base, "installed", "biruni")
        package(self.installed, "0.2.0", boot_text)
        os.environ["BIRUNI_UPDATES"] = self.updates
        self.open = []

    def stage(self, version, make=package):
        """A verified copy, set for the next start (what client.stage leaves)."""
        d = boot.copy_dir(self.updates, version)
        make(d, version)
        files = {rel: [client.sha256_file(p), os.path.getsize(p)] for rel, p in client.files_of(d).items()}
        data = json.dumps({"format": client.FORMAT, "version": version, "files": files, "seq": 1}).encode()
        with open(os.path.join(d, boot.MANIFEST), "wb") as f:
            f.write(data)
        write(os.path.join(d, boot.MANIFEST_SIGS), json.dumps(
            {"sigs": [{"k": PUB[:16], "s": crypto.sign(SEED, boot.SIG_PREFIX + data).hex()}]}))
        write(os.path.join(d, boot.MARK), json.dumps({"version": version, "verified": True}))
        state = boot.read_state(self.updates)
        state["next"] = version
        boot.write_state(self.updates, state)

    def state(self):
        return boot.read_state(self.updates)

    def window(self):
        return Window(self)

    def close_all(self):
        for w in self.open:
            w.kill()

    def here(self, version):
        return os.path.isfile(os.path.join(boot.copy_dir(self.updates, version), "update", "boot.py"))


class Window:
    def __init__(self, site):
        env = dict(os.environ, BIRUNI_UPDATES=site.updates, PYTHONDONTWRITEBYTECODE="1")
        env.pop("BIRUNI_NO_UPDATES", None)
        code = WINDOW.format(plugins=os.path.dirname(site.installed), python=os.path.join(ROOT, "app", "python"))
        self.p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=env)
        line = self.p.stdout.readline().strip()
        if not line.startswith("RUNS "):
            raise RuntimeError("the window did not start: " + self.p.stderr.read()[-600:])
        self.runs = line[5:]
        site.open.append(self)

    def send(self, cmd):
        self.p.stdin.write(cmd + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline().strip()
        if line != "OK":
            raise RuntimeError(cmd + " failed: " + self.p.stderr.read()[-600:])

    def ready(self):
        self.send("ready")

    def close(self):
        """A clean exit."""
        self.send("exit")
        self.p.wait(30)

    def kill(self):
        """A crash, End task, or a power cut."""
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait(30)


def scenarios(label, boot_text):
    def site(name):
        s = Site(f"{label}_{name}", boot_text)
        s.stage("0.2.1")
        return s

    s = site("normal")
    w = s.window()
    check(w.runs == "0.2.1", f"{label}: the staged update runs")
    w.ready()
    w.close()
    w = s.window()
    check(w.runs == "0.2.1" and "0.2.1" not in s.state().get("bad", []), f"{label}: started well once: it stays")
    w.close()

    s = site("second_window")
    a = s.window()
    b = s.window()                  # opened while the first is still starting
    check(a.runs == b.runs == "0.2.1", f"{label}: a second window during the trial runs the update too ({b.runs})")
    check("0.2.1" not in s.state().get("bad", []), f"{label}: ... and does not set it aside")
    a.ready()
    b.ready()
    check(s.here("0.2.1") and s.state().get("current") == "0.2.1", f"{label}: the running copy is still there")
    s.close_all()

    s = site("early_close")
    for _ in range(3):
        w = s.window()
        w.close()
    w = s.window()
    check(w.runs == "0.2.1", f"{label}: closing before the ready point, several times, is not a failure ({w.runs})")
    w.close()

    s = site("killed_once")
    s.window().kill()
    w = s.window()
    check(w.runs == "0.2.1", f"{label}: one killed start does not set the update aside ({w.runs})")
    w.ready()
    w.close()
    s.window().kill()
    s.window().kill()
    s.window().kill()
    w = s.window()
    check(w.runs == "0.2.1", f"{label}: a copy that once started well is not judged again ({w.runs})")
    w.close()

    s = site("two_killed_together")
    a = s.window()
    b = s.window()
    a.kill()
    b.kill()
    w = s.window()
    check(w.runs == "0.2.1", f"{label}: two windows cut off together count once ({w.runs})")
    w.close()

    s = site("crash_twice")
    s.window().kill()
    s.window().kill()
    s.window().kill()               # this start finds two failed ones and records the rollback
    w = s.window()
    st = s.state()
    check(w.runs == "0.2.0" and "0.2.1" in st.get("bad", []),
          f"{label}: a copy that keeps failing is set aside and the installed one runs ({w.runs})")
    w.ready()
    w.close()

    s = site("rollback_to_previous")
    w = s.window()
    w.ready()
    w.close()
    s.stage("0.2.2")
    for _ in range(3):
        s.window().kill()
    w = s.window()
    check(w.runs == "0.2.1" and "0.2.2" in s.state().get("bad", []),
          f"{label}: a failing update goes back to the one before ({w.runs})")
    w.ready()
    check(s.here("0.2.1"), f"{label}: ... which stays")
    w.close()

    s = site("update_over_update")
    a = s.window()
    a.ready()
    s.stage("0.2.2")
    b = s.window()
    s.stage("0.2.3")
    c = s.window()
    c.send("ready-not-alone")          # what support.py says while other windows are open
    check(a.runs == "0.2.1" and b.runs == "0.2.2" and c.runs == "0.2.3", f"{label}: each window runs what was newest")
    a.send("ready-not-alone")          # nothing an older window does may touch the newer copy
    c.send("ready-not-alone")
    check(s.state().get("current") == "0.2.3" and all(s.here(v) for v in ("0.2.1", "0.2.2", "0.2.3")),
          f"{label}: no copy that a running window uses is deleted ({sorted(os.listdir(s.updates))})")
    s.close_all()
    w = s.window()
    w.ready()
    check(not s.here("0.2.2") and s.here("0.2.3") and s.here("0.2.1"),
          f"{label}: alone again: the newest stays, and the one before that had started well, not the one that never did")
    w.close()

    s = site("misjudged")            # a window of an older version judged the trial (state written as it writes it)
    a = s.window()
    st = s.state()
    st.update(current=None, previous=None, trial=False, bad=["0.2.1"])
    st.pop("probation", None)
    boot.write_state(s.updates, st)
    a.ready()
    st = s.state()
    check(s.here("0.2.1"), f"{label}: the running copy is not deleted whatever the state file says")
    check(st.get("current") == "0.2.1" and "0.2.1" not in st.get("bad", []),
          f"{label}: it started well: it is current again and off the bad list ({st})")
    a.close()

    s = site("other_window_alive")   # an older version's window, known only by its instance marker
    a = s.window()
    a.ready()
    a.close()
    os.makedirs(os.path.join(s.updates, "0.1.9"))
    w = s.window()
    w.send("ready-not-alone")
    check(os.path.isdir(os.path.join(s.updates, "0.1.9")), f"{label}: with another window open nothing is deleted")
    w.ready()
    check(not os.path.isdir(os.path.join(s.updates, "0.1.9")), f"{label}: ... and it is deleted when alone")
    w.close()


def old_boot(tag):
    git = shutil.which("git") or os.path.join(os.environ.get("ProgramFiles", ""), "Git", "cmd", "git.exe")
    if not os.path.isfile(git):
        return None
    r = subprocess.run([git, "-C", ROOT, "show", f"{tag}:app/plugins/biruni/update/boot.py"], capture_output=True)
    return r.stdout.decode("utf-8") if r.returncode == 0 else None


scenarios("today", None)
for tag in ("v0.3.0", "v0.5.3"):
    text = old_boot(tag)
    if text:
        scenarios("installed_" + tag, text)
    else:
        print("SKIP the installed copy of " + tag + " (no git history)")

# ---- two profiles share the updates folder -------------------------------------------------------------------------
s = Site("profiles")
s.stage("0.2.1")
os.environ["APPDATA"] = os.path.join(s.base, "profile1")
a = s.window()
os.environ["APPDATA"] = os.path.join(s.base, "profile2")
b = s.window()
check(a.runs == b.runs == "0.2.1" and "0.2.1" not in s.state().get("bad", []), "two profiles: both run the update")
s.close_all()

# ---- a read-only updates folder stops nothing ----------------------------------------------------------------------
s = Site("read_only")
s.stage("0.2.1")
w = s.window()
w.ready()
w.close()
s.stage("0.2.2")
state_file = os.path.join(s.updates, boot.STATE)
os.chmod(state_file, stat.S_IREAD)
try:
    for n in range(3):
        w = s.window()
        w.ready()
        w.close()
    check(True, "a state file that cannot be written: Biruni still starts and closes")
finally:
    os.chmod(state_file, stat.S_IWRITE | stat.S_IREAD)

# ---- the real program is wired to it: plugin.py counts the start, support.py says when it is ready or closed --------
WIRED = r'''
import json, os, sys, types
sys.path.insert(0, {plugins!r}); sys.path.insert(1, {python!r})
from qgis.core import QgsApplication
app = QgsApplication([], True)
app.initQgis()
import biruni, biruni.plugin
from biruni.update import boot
from biruni import support
from qgis.PyQt.QtCore import QObject, pyqtSignal


def look():
    s = boot.read_state(os.environ["BIRUNI_UPDATES"])
    folder = os.path.join(os.environ["BIRUNI_UPDATES"], boot.RUNNING)
    return {{"version": biruni.version.VERSION, "trial": s.get("trial"), "probation": bool(s.get("probation")),
             "starting": len(os.listdir(folder)) if os.path.isdir(folder) else 0}}


class Iface(QObject):
    initializationCompleted = pyqtSignal()


iface = Iface()
helper = support.Support(types.SimpleNamespace(iface=iface))
helper.install()
out = {{"imported": look()}}
if {ready}:
    iface.initializationCompleted.emit()
    for _ in range(20):
        app.processEvents()
    out["ready"] = look()
else:
    helper.unload()
    out["closed"] = look()
print("RESULT " + json.dumps(out), flush=True)
os._exit(0)
'''


def wired(site, ready):
    env = dict(os.environ, BIRUNI_UPDATES=site.updates, PYTHONDONTWRITEBYTECODE="1",
               APPDATA=os.path.join(site.base, "appdata"), QGIS_CUSTOM_CONFIG_PATH=os.path.join(site.base, "config"))
    env.pop("BIRUNI_NO_UPDATES", None)
    code = WIRED.format(plugins=os.path.dirname(site.installed), python=os.path.join(ROOT, "app", "python"), ready=ready)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=240)
    line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT ")), "")
    if not line:
        print(r.stderr[-1500:])
    return json.loads(line[7:]) if line else {}


def whole_program(folder, version):
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(SRC, folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    with open(os.path.join(folder, "version.py"), encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r'^VERSION = ".*"$', f'VERSION = "{version}"', text, flags=re.M)
    write(os.path.join(folder, "version.py"), re.sub(r'^UPDATE_KEY = ".*"$', f'UPDATE_KEY = "{PUB}"', text, flags=re.M))


for ready in (True, False):
    s = Site(f"wired_{int(ready)}")
    whole_program(s.installed, "0.2.0")
    s.stage("0.2.1", whole_program)
    got = wired(s, ready)
    first = got.get("imported") or {}
    check(first == {"version": "0.2.1", "trial": False, "probation": True, "starting": 1},
          f"importing the program's plugin takes the trial over and counts this start ({first})")
    if ready:
        end = got.get("ready") or {}
        check(end.get("probation") is False and end.get("starting") == 0,
              f"the end of the start-up proves the copy at once ({end})")
    else:
        end = got.get("closed") or {}
        check(end.get("probation") is True and end.get("starting") == 0,
              f"closing before that leaves it on trial, without a failure counted ({end})")

# ---- preparing a version that is already there does not rebuild it under the window that runs it -------------------------
s = Site("staged_again")
s.stage("0.2.1")
w = s.window()
w.ready()
running = boot.copy_dir(s.updates, "0.2.1")
with open(os.path.join(running, boot.MANIFEST), "rb") as f:
    listed = f.read()
born = os.stat(os.path.join(running, "version.py")).st_mtime_ns
again = dict(json.loads(listed), _signed={"manifest": listed, "sigs": "x"})
got = client.stage(again, "http://127.0.0.1:9/", s.installed, s.updates)
check(got["downloaded"] == 0 and os.stat(os.path.join(running, "version.py")).st_mtime_ns == born
      and s.state().get("next") == "0.2.1", f"the running copy is kept and set for the next start ({got})")
w.close()

time.sleep(0.2)
shutil.rmtree(WORK, ignore_errors=True)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
