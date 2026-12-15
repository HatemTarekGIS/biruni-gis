"""The first update check after a real start: the signature library is NOT on the path yet.

0.3.15 and 0.3.16 called a good list "not signed by Biruni's key" here, so they could not update. The other update
tests missed it because they load the library themselves before the check. Every case runs in a process of its own
that starts without Biruni's python folder on the path, as the program does.

Run: engine/bin/python-qgis.bat tests/test_update_fresh_start.py"""
import functools
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
APP = os.path.join(ROOT, "app")

CHILD = r'''
import importlib.util, json, os, sys, types
app, home, base, key = sys.argv[1:5]
os.environ["BIRUNI_HOME"] = home
bad = os.path.normcase(os.path.normpath(os.path.join(app, "python")))
sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.normpath(p or ".")) != bad]
out = {"library_at_start": importlib.util.find_spec("cryptography") is not None}
pkg = types.ModuleType("biruni")
pkg.__path__ = [os.path.join(app, "plugins", "biruni")]
sys.modules["biruni"] = pkg
from biruni.update import client
for n in ("first", "second"):
    try:
        m = client.check(base, [key], "0.0.1", revoked=[])
        out[n] = m["version"] if m else None
    except Exception as e:
        out[n] = type(e).__name__ + ": " + str(e)
print("RESULT " + json.dumps(out))
'''

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


sys.path.append(os.path.join(APP, "python"))
from cryptography.hazmat.primitives import serialization as ser  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: E402


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
    site = os.path.join(work, "site")
    os.makedirs(site)
    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw).hex()
    other = ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw).hex()
    data = json.dumps({"format": "biruni-update", "version": "9.9.9", "seq": int(time.time()), "expires": int(time.time()) + 86400,
                       "files": {}, "notes": {}}).encode()
    open(os.path.join(site, "manifest.json"), "wb").write(data)
    sigs = {"sigs": [{"k": pub[:16], "s": priv.sign(b"biruni-update-1\n" + data).hex()}]}
    open(os.path.join(site, "manifest.sigs"), "w").write(json.dumps(sigs))
    open(os.path.join(site, "manifest.sig"), "w").write(priv.sign(data).hex())
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    child = os.path.join(work, "child.py")
    open(child, "w", encoding="utf-8").write(CHILD)

    def run(name, home, key):
        env = {k: v for k, v in os.environ.items() if k not in ("BIRUNI_HOME", "PYTHONPATH")}
        env["LOCALAPPDATA"] = os.path.join(work, name)      # never the real update state
        env["PYTHONPATH"] = os.environ.get("PYTHONPATH", "")
        os.makedirs(env["LOCALAPPDATA"])
        r = subprocess.run([sys.executable, child, APP, home, base, key], env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        line = [x for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        if not line:
            print(r.stdout[-800:], r.stderr[-800:])
            return {}
        return json.loads(line[0][7:])

    r = run("good", APP, pub)
    check(r.get("library_at_start") is False, "the process starts without the signature library, like the program")
    check(r.get("first") == "9.9.9", f"the FIRST check of a start reads a good list ({r.get('first')})")
    check(r.get("second") == "9.9.9", f"and so does the second ({r.get('second')})")

    r = run("foreign", APP, other)
    check("not signed" in str(r.get("first")), f"a list signed by another key is still refused ({r.get('first')})")

    empty = os.path.join(work, "no_library")
    os.makedirs(empty)
    r = run("missing", empty, pub)
    check("UpdateError" in str(r.get("first")) and "library" in str(r.get("first")) and
          "not signed" not in str(r.get("first")),
          f"without the library the check is refused and says why, not 'not signed' ({r.get('first')})")
    srv.shutdown()

print("ALL PASS" if not fails else f"FAILED: {fails}")
sys.stdout.flush()
os._exit(1 if fails else 0)
