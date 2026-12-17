"""Every module that imports a bundled library while it is loaded makes the library's folder reachable by itself: it
must not count on another window having done so before."""
import os
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PLUGIN = os.path.join(ROOT, "app", "plugins", "biruni")
LIBS = ("cryptography", "segno", "zxingcpp", "hijridate", "onnxruntime")
TOP = re.compile(r"^(?:from|import) (?:%s)\b" % "|".join(LIBS), re.M)
failures = 0


def check(ok, text):
    global failures
    print(("PASS " if ok else "FAIL ") + text)
    failures += 0 if ok else 1


found = []
for folder, dirs, files in os.walk(PLUGIN):
    dirs[:] = [d for d in dirs if d != "__pycache__"]
    for n in files:
        if n.endswith(".py"):
            with open(os.path.join(folder, n), encoding="utf-8") as f:
                text = f.read()
            m = TOP.search(text)
            if m:
                found.append(n)
                check("ensure_vendor()" in text[:m.start()], f"{n}: ensure_vendor() comes before its library")
check("ladder.py" in found, "the search finds the modules that load a library at once")

for mod in ("ladder", "parts", "mailbox"):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import importlib; "
            f"importlib.import_module('biruni.field_photos.{mod}'); print('loaded')")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "app", "plugins")], capture_output=True,
                         text=True, env=env, timeout=120)
    check("loaded" in out.stdout, f"field_photos.{mod} loads first in a new process {out.stderr[-200:]}")

print("ALL PASS" if not failures else f"{failures} FAILED")
sys.exit(1 if failures else 0)
