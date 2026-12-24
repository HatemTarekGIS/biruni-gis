"""The update's download: several files at once, goes on from where it was cut, tries a bad line again; and the small step
that brings this downloader to older copies (publish_update.py --step), whose list has the same sequence number.

Run:  engine\\bin\\python-qgis.bat tests\\test_update_fast.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PLUGIN = os.path.join(ROOT, "app", "plugins", "biruni")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))
work = tempfile.mkdtemp(prefix="upd_fast_")
UPDATES = os.environ["BIRUNI_UPDATES"] = os.path.join(work, "updates")
os.makedirs(UPDATES)
from biruni.secure import crypto  # noqa: E402
from biruni.update import boot, client  # noqa: E402

fails = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        fails.append(what)


def refused(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return e
    return None


seed = os.urandom(32)
pub = crypto.public_key(seed).hex()
key_file = os.path.join(work, "key.txt")
open(key_file, "w").write(seed.hex())


def small(name, version, n, text):
    """A little plugin folder: version.py with the test's key and ``n`` files."""
    d = os.path.join(work, name, "biruni")
    os.makedirs(os.path.join(d, "data"))
    t = open(os.path.join(PLUGIN, "version.py"), encoding="utf-8").read()
    t = re.sub(r'^VERSION = ".*"', f'VERSION = "{version}"', t, flags=re.M)
    t = re.sub(r'^UPDATE_KEY = ".*"', f'UPDATE_KEY = "{pub}"', t, flags=re.M)
    open(os.path.join(d, "version.py"), "w", encoding="utf-8").write(t)
    open(os.path.join(d, "__init__.py"), "w").write("")
    for i in range(n):
        open(os.path.join(d, "data", f"f{i}.txt"), "w").write(f"{text} {i}\n" * 20)
    open(os.path.join(d, "data", "twin.txt"), "w").write(f"{text} 0\n" * 20)       # the same content as f0
    return d


site = os.path.join(work, "site")
old, new = small("old", "0.2.0", 60, "old"), small("new", "0.3.0", 60, "new")


def publish(source, *extra):
    return subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "publish_update.py"), site, "--key", key_file,
                           "--source", source, "--notes-en", "x", *extra], capture_output=True, text=True, encoding="utf-8")


r = publish(new)
check(r.returncode == 0, "published " + r.stderr[-200:])
up = os.path.join(site, "updates")
same = all(open(os.path.join(up, "manifest" + e), "rb").read() == open(os.path.join(up, "latest" + e), "rb").read()
           for e in (".json", ".sig", ".sigs"))
check(same, "without a step both lists are the same")

asked, rule, live, most = [], [None], [0], [0]
lock = threading.Lock()


class Serve(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=site, **k)

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        with lock:
            asked.append(self.path)
            n = asked.count(self.path)
            live[0] += 1
            most[0] = max(most[0], live[0])
        try:
            what = rule[0](self.path, n) if rule[0] and "/files/" in self.path else None
            if what == "slow":
                time.sleep(0.1)
            elif what == "drop":
                self.connection.close()
                return
            elif what == "cut":
                self.send_response(200)
                self.send_header("Content-Length", "400")
                self.end_headers()
                self.wfile.write(b"half")
                self.close_connection = True
                return
            elif isinstance(what, int):
                self.send_error(what)
                return
            super().do_GET()
        finally:
            with lock:
                live[0] -= 1


httpd = ThreadingHTTPServer(("127.0.0.1", 0), Serve)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{httpd.server_address[1]}/updates/"
client.PAUSE = 0.05
parts = os.path.join(UPDATES, client.PARTS)


def files():
    return [p for p in asked if "/files/" in p]


def again(rule_=None):
    asked.clear()
    rule[0] = rule_
    most[0] = 0


def clean():
    time.sleep(0.4)            # files that were on their way when a download stopped
    shutil.rmtree(UPDATES, ignore_errors=True)
    os.makedirs(UPDATES)


m = client.check(URL, pub, "0.2.0", revoked=[], name="latest")
check(m["version"] == "0.3.0" and asked[:2] == ["/updates/latest.json", "/updates/latest.sigs"], "the new list is read by its own name")

again(lambda p, n: "slow")
steps = []
t = time.time()
res = client.stage(m, URL, old, progress=lambda i, n: steps.append((i, n)))
took = time.time() - t
check(res["downloaded"] == 61 and len(files()) == 61 and res["copied"] == 1, f"61 different files for 62 places, each once: {res}")
check(1 < most[0] <= client.AT_ONCE and took < 4, f"several at once, never more than {client.AT_ONCE} ({most[0]}; {took:.1f} s instead of 6.1)")
check(steps[-1] == (61, 61) and [i for i, _n in steps] == list(range(1, 62)), "progress counts every file")
copy = os.path.join(UPDATES, "0.3.0", "biruni")
check(not boot.verify_copy(copy, "0.3.0", {"keys": [pub], "revoked": []}) and boot.read_state(UPDATES)["next"] == "0.3.0",
      "the copy proves itself against its signed list and is set for the next start")
check(not os.path.exists(parts), "nothing of the download stays behind")

# ---- a bad line --------------------------------------------------------------------------------------------------------
for what, name in (("drop", "a line that drops"), ("cut", "an answer cut in the middle"), (503, "a busy server"), (429, "too many requests")):
    clean()
    again(lambda p, n, w=what: w if n == 1 and hash(p) % 3 == 0 else None)
    e = refused(lambda: client.stage(m, URL, old))
    check(e is None and os.path.isdir(copy) and len(files()) > 61, f"{name}: asked again, the update is complete {e or ''}")

# ---- cut for good, then going on ----------------------------------------------------------------------------------------
clean()
victim = m["files"]["data/f40.txt"][0]
again(lambda p, n: 503 if p.endswith(victim) else "slow")
e = refused(lambda: client.stage(m, URL, old))
kept = len([n for n in os.listdir(parts) if client.SHA_RE.match(n)])
check(isinstance(e, OSError) and files().count(f"/updates/files/{victim[:2]}/{victim}") == client.TRIES,
      f"a server that stays busy: {client.TRIES} tries, then an error of the network ({e})")
check(kept > 10 and not os.path.isdir(copy) and not boot.read_state(UPDATES).get("next"), f"nothing is staged, the {kept} files that came are kept")
bad = sorted(n for n in os.listdir(parts) if client.SHA_RE.match(n))[0]
open(os.path.join(parts, bad), "wb").write(b"changed by someone")
open(os.path.join(parts, "0" * 64), "wb").write(b"of an older list")
time.sleep(0.3)
kept = len([n for n in os.listdir(parts) if client.SHA_RE.match(n)]) - 2
again()
res = client.stage(m, URL, old)
check(res["downloaded"] == len(files()) <= 61 - kept and any(p.endswith(bad) for p in files()),
      f"the next time only the rest is asked for ({len(files())} files), and the changed one again")
check(not boot.verify_copy(copy, "0.3.0", {"keys": [pub], "revoked": []}), "… and the copy is right")

clean()
again(lambda p, n: 404 if p.endswith(victim) else None)
e = refused(lambda: client.stage(m, URL, old))
check(getattr(e, "code", 0) == 404 and files().count(f"/updates/files/{victim[:2]}/{victim}") == 1, "a file that is not there is asked for once")
blob = os.path.join(up, "files", victim[:2], victim)
okb = open(blob, "rb").read()
open(blob, "wb").write(okb.replace(b"new", b"bad"))
clean()
again()
e = refused(lambda: client.stage(m, URL, old))
check(isinstance(e, client.UpdateError) and "data/f40.txt" in str(e) and not os.path.isdir(copy), f"a file changed on the server is refused ({e})")
open(blob, "wb").write(okb)

clean()
again(lambda p, n: "slow")
n_seen = [0]


def stop():
    n_seen[0] += 1
    return n_seen[0] > 10


e = refused(lambda: client.stage(m, URL, old, cancelled=stop))
time.sleep(0.4)
left = len(files())
time.sleep(0.4)
check("cancelled" in str(e) and len(files()) == left < 61, "cancelled: no more files are asked for")

# closing Biruni in the middle: the process goes at once
code = f"""
import sys, threading, time
sys.path[:0] = [{os.path.join(ROOT, 'app', 'plugins')!r}, {os.path.join(ROOT, 'app', 'python')!r}]
from biruni.update import client
m = client.check({URL!r}, {pub!r}, "0.2.0", revoked=[], name="latest")
threading.Thread(target=client.stage, args=(m, {URL!r}, {old!r}), daemon=True).start()
time.sleep(0.6)
"""
clean()
again(lambda p, n: time.sleep(3) or None if n == 1 and len(files()) > 20 else "slow")
t = time.time()
subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
check(not boot.read_state(UPDATES).get("next") and os.path.isdir(parts) and os.listdir(parts), "Biruni closed in the middle: what came is kept")
again()
check(client.stage(m, URL, old)["downloaded"] < 61, "… and used the next time")

old_half = os.path.join(UPDATES, "_staging-0.1.0")
os.makedirs(old_half)
os.utime(old_half, (time.time() - 3 * 86400,) * 2)
client.stage(m, URL, old)
check(not os.path.exists(old_half), "a half-built copy of days ago is removed")

# ---- the small step for copies that read manifest.json ---------------------------------------------------------------------
clean()
step, newest = small("step", "0.2.5", 60, "old"), small("newest", "0.4.0", 60, "newest")
r = publish(newest, "--step", step, "--step-notes-en", "small")
check(r.returncode == 0, "published with a step " + (r.stdout + r.stderr)[-200:])
man, lat = (json.load(open(os.path.join(up, n + ".json"), encoding="utf-8")) for n in ("manifest", "latest"))
check((man["version"], lat["version"]) == ("0.2.5", "0.4.0") and man["seq"] == lat["seq"] > m["seq"], "two lists, one sequence number, higher than before")
check(man["notes"] == {"en": "small"}, "the step has its own notes")
m1 = client.check(URL, pub, "0.2.0", revoked=[])
again()
res = client.stage(m1, URL, old)
check(m1["version"] == "0.2.5" and res["downloaded"] == 1, f"an old copy takes the step: {res['downloaded']} file")
m2 = client.check(URL, pub, "0.2.5", revoked=[], name="latest")
check(m2["version"] == "0.4.0" and client.stage(m2, URL, step)["version"] == "0.4.0", "the step takes the newest version")
check(client.check(URL, pub, "0.2.0", revoked=[])["version"] == "0.2.5", "back on the old copy, its list is still accepted (same number)")
check(client.check(URL, pub, "0.3.0", revoked=[]) is None, "a copy newer than the step is told there is nothing")
r = publish(newest, "--refresh")
check(r.returncode == 0 and [json.load(open(os.path.join(up, n + ".json"), encoding="utf-8"))["version"]
                             for n in ("manifest", "latest")] == ["0.2.5", "0.4.0"],
      "--refresh signs each published list again: the step stays without its folder")
r = publish(newest, "--refresh", "--step", step)
check(r.returncode == 0 and json.load(open(os.path.join(up, "manifest.json"), encoding="utf-8"))["seq"] > man["seq"], "--refresh of both")
r = publish(small("n5", "0.5.0", 3, "a"), "--step", small("n6", "0.6.0", 3, "a"))
check(r.returncode != 0 and "older" in r.stdout + r.stderr, "a step that is not older than the version is refused")
nolist = small("nolist", "0.2.6", 3, "a")
t = open(os.path.join(nolist, "version.py"), encoding="utf-8").read().replace('UPDATE_LIST = "latest"', "")
open(os.path.join(nolist, "version.py"), "w", encoding="utf-8").write(t)
r = publish(os.path.join(work, "n5", "biruni"), "--step", nolist)
check(r.returncode != 0 and "latest.json" in r.stdout + r.stderr, "a step that would not go on from there is refused")
r = publish(os.path.join(work, "n5", "biruni"))
check(r.returncode == 0 and json.load(open(os.path.join(up, "manifest.json"), encoding="utf-8"))["version"] == "0.5.0",
      "a later release without a step: both lists name it again")

httpd.shutdown()
shutil.rmtree(work, ignore_errors=True)
print("\nALL PASSED" if not fails else "\nFAILED: " + "; ".join(fails))
sys.exit(bool(fails))
