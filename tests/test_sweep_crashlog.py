r"""Two windows at once: the second one does not report the first as crashed, does not write over its log and does
not switch off its crash detection.

Run:  engine\bin\python-qgis.bat tests\test_sweep_crashlog.py
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
PLUGINS = os.path.join(HERE, "..", "app", "plugins")
sys.path.insert(0, PLUGINS)

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
from biruni import crashlog  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


where = tempfile.mkdtemp()
go = os.path.join(where, "go")
script = textwrap.dedent(f"""
    import ctypes, os, sys, time
    sys.path.insert(0, {PLUGINS!r})
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    from biruni import crashlog
    crashlog.start({where!r})
    crashlog.note("the first window is working")
    print("ready", flush=True)
    while not os.path.exists({go!r}):
        time.sleep(0.1)
    ctypes.string_at(0)
""")
first = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
for line in first.stdout:
    if line.strip() == "ready":
        break
try:
    check(crashlog.start(where) is None, "a second window does not report the first one as crashed")
    crashlog.note("the second window")
    log = open(os.path.join(where, "session.log"), encoding="utf-8", errors="replace").read()
    check("the first window is working" in log and "the second window" not in log, "and leaves its log alone")
    crashlog.stop()   # the second window closes normally
    open(go, "w").close()
    first.wait(timeout=60)
    time.sleep(0.5)
    found = crashlog.start(where)
    text = open(found, encoding="utf-8", errors="replace").read() if found else ""
    check("the first window is working" in text, "when the first one then crashes, the next start still finds it")
    crashlog.stop()
    check(crashlog.start(where) is None, "and it is reported once")
    crashlog.stop()
finally:
    if first.poll() is None:
        first.kill()

# the mark an older version left behind still counts
open(os.path.join(where, "running"), "w").close()
check(bool(crashlog.start(where)), "a session of the version before that did not end normally is found")
crashlog.stop()

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
