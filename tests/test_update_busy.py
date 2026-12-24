r"""An update whose file is held for a moment (a virus scanner, a backup) is not taken for a changed one: it is asked
again and stays for the next start. A changed or missing file is still refused for good. A second window opened in the
same moment does not judge the first one's trial.

All in a temporary folder, with a test key.

Run:  engine\bin\python-qgis.bat tests\test_update_busy.py
"""
import ctypes
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path[:0] = [os.path.join(ROOT, "app", "plugins"), os.path.join(ROOT, "app", "python")]

from biruni.secure import crypto  # noqa: E402
from biruni.update import boot  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


WORK = tempfile.mkdtemp(prefix="biruni_busy_")
UPDATES = os.path.join(WORK, "updates")
os.environ["BIRUNI_UPDATES"] = UPDATES
SEED = os.urandom(32)
PUB = crypto.public_key(SEED).hex()
INSTALLED = os.path.join(WORK, "home", "app", "plugins", "biruni")
os.makedirs(INSTALLED)
with open(os.path.join(INSTALLED, "version.py"), "w", encoding="utf-8") as f:
    f.write(f'VERSION = "0.5.0"\nUPDATE_KEYS = ("{PUB}",)\nUPDATE_KEYS_REVOKED = ()\n')


def stage(version, state):
    """A signed copy as the updater leaves it."""
    shutil.rmtree(UPDATES, ignore_errors=True)
    d = boot.copy_dir(UPDATES, version)
    os.makedirs(d)
    files = {"__init__.py": b"", "version.py": f'VERSION = "{version}"\n'.encode(), "code.py": b"x = 1\n" * 50}
    for name, data in files.items():
        with open(os.path.join(d, name), "wb") as f:
            f.write(data)
    data = json.dumps({"format": boot.FORMAT, "version": version, "files": {
        n: [hashlib.sha256(b).hexdigest(), len(b)] for n, b in files.items()}}).encode()
    sig = crypto.sign(SEED, boot.SIG_PREFIX + data).hex()
    for name, text in ((boot.MANIFEST, data), (boot.MANIFEST_SIGS, json.dumps({"sigs": [{"k": PUB, "s": sig}]}).encode()),
                       (boot.MARK, json.dumps({"version": version, "verified": True}).encode())):
        with open(os.path.join(d, name), "wb") as f:
            f.write(text)
    boot.write_state(UPDATES, state)
    return d


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                            wintypes.DWORD, wintypes.HANDLE]
k32.CloseHandle.argtypes = [wintypes.HANDLE]


def hold(path):
    """Opened for this program alone, as a virus scanner does."""
    h = k32.CreateFileW(path, 0x80000000, 0, None, 3, 0, None)
    assert h != wintypes.HANDLE(-1).value, path
    return h


def pick():
    return boot.pick(INSTALLED)


d = stage("0.6.0", {"next": "0.6.0"})
got = pick()
check(got == d, f"a sound copy is taken {boot.LAST_WHY}")

for name in ("code.py", "version.py", boot.MANIFEST, boot.MANIFEST_SIGS, boot.MARK):
    d = stage("0.6.0", {"next": "0.6.0"})
    h = hold(os.path.join(d, name))
    got = pick()
    st = boot.read_state(UPDATES)
    k32.CloseHandle(h)
    check(got is None and st.get("next") == "0.6.0" and "0.6.0" not in (st.get("bad") or []),
          f"{name} held: this start runs the installed copy, the update stays ({st})")
    check(pick() == d, f"{name} free again: the update runs")

d = stage("0.6.0", {"current": "0.6.0"})
h = hold(os.path.join(d, "code.py"))
got = pick()
k32.CloseHandle(h)
check(got is None and boot.read_state(UPDATES).get("current") == "0.6.0", "the copy in use, held: it stays the current one")
check(pick() == d, "…and runs again at the next start")

d = stage("0.6.0", {"next": "0.6.0"})
h = hold(os.path.join(d, "code.py"))
threading.Timer(0.6, lambda: k32.CloseHandle(h)).start()
check(pick() == d, "held for half a second: asked again, the update runs at once")

d = stage("0.6.0", {"next": "0.6.0"})
with open(os.path.join(d, "code.py"), "r+b") as f:
    f.write(b"y")
check(pick() is None and boot.read_state(UPDATES).get("bad") == ["0.6.0"], "a changed file is still refused for good")
d = stage("0.6.0", {"next": "0.6.0"})
os.remove(os.path.join(d, "code.py"))
check(pick() is None and boot.read_state(UPDATES).get("bad") == ["0.6.0"], "a missing file is still refused for good")

# two windows opened together: the second finds the mark of a start that is still going on
d = stage("0.6.0", {"next": "0.6.0"})
check(pick() == d and boot.read_state(UPDATES).get("trial") is True, "the first window takes the update")
check(pick() == d and "0.6.0" not in (boot.read_state(UPDATES).get("bad") or []), "the second window runs it too")
st = boot.read_state(UPDATES)
st["trial_since"] = time.time() - 300
boot.write_state(UPDATES, st)
check(pick() is None and "0.6.0" in boot.read_state(UPDATES).get("bad"), "minutes later with the mark still there: set aside")

shutil.rmtree(WORK, ignore_errors=True)
print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
