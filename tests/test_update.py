r"""Updates of Biruni's own code: only the files that changed are downloaded, the list is signed, the new copy
runs from the next start in the user's folder, a copy that does not start well is left for the one before, and
installing a newer Biruni wins over any update.

All on this PC: an installed copy of Biruni and a newer one in temporary folders, the published files served by
a small web server here, a test key.

Run:  engine\bin\python-qgis.bat tests\test_update.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))
work = tempfile.mkdtemp()
UPDATES = os.path.join(work, "updates")
os.environ["BIRUNI_UPDATES"] = UPDATES
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"   # a version.py rewritten within the same second and size would keep a stale .pyc

from biruni.secure import crypto  # noqa: E402
from biruni.update import boot, client  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def set_version(folder, version, key=None):
    p = os.path.join(folder, "version.py")
    s = open(p, encoding="utf-8").read()
    s = re.sub(r'^VERSION = ".*"$', f'VERSION = "{version}"', s, flags=re.M)
    if key:
        s = re.sub(r'^UPDATE_KEY = ".*"$', f'UPDATE_KEY = "{key}"', s, flags=re.M)
    open(p, "w", encoding="utf-8", newline="\n").write(s)


# ---- an installed Biruni 0.2.0, and a 0.2.1 with two files changed and one new -----------------------------------
seed = os.urandom(32)
pub = crypto.public_key(seed).hex()
key_file = os.path.join(work, "key.txt")
open(key_file, "w").write(seed.hex())
src = os.path.join(ROOT, "app", "plugins", "biruni")
ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
installed = os.path.join(work, "installed", "biruni")
shutil.copytree(src, installed, ignore=ignore)
set_version(installed, "0.2.0", pub)
newer = os.path.join(work, "newer", "biruni")
shutil.copytree(installed, newer, ignore=ignore)
set_version(newer, "0.2.1")
with open(os.path.join(newer, "update_marker.py"), "w", encoding="utf-8") as f:
    f.write('WHO = "the update"\n')
with open(os.path.join(newer, "about.py"), "a", encoding="utf-8") as f:
    f.write("\n# changed by the update\n")
site = os.path.join(work, "site")


def publish(source, *extra):
    return subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "publish_update.py"), site, "--key", key_file,
                           "--source", source, "--notes-ar", "إصلاحات", "--notes-en", "Fixes", *extra],
                          capture_output=True, text=True, encoding="utf-8")


r = publish(newer)
check(r.returncode == 0 and "version 0.2.1" in r.stdout, "the update is published: " + (r.stdout + r.stderr).strip()[-160:])
m_file = os.path.join(site, "updates", "manifest.json")
man = json.load(open(m_file, encoding="utf-8"))
blobs = sum(len(f) for _d, _s, f in os.walk(os.path.join(site, "updates", "files")))
check(man["version"] == "0.2.1" and len({v[0] for v in man["files"].values()}) == blobs and man["notes"]["ar"] == "إصلاحات",
      f"the list: {len(man['files'])} files, each stored once by its fingerprint")
check(publish(newer).returncode != 0, "the same version is not published twice (bump the version first)")
wrong = os.path.join(work, "wrong.txt")
open(wrong, "w").write(os.urandom(32).hex())
r2 = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "publish_update.py"), site, "--key", wrong,
                     "--source", newer], capture_output=True, text=True)
check(r2.returncode != 0 and "UPDATE_KEY" in (r2.stdout + r2.stderr), "a key that is not Biruni's is refused when publishing")


# ---- the web server: what is asked of it is counted ----------------------------------------------------------------
asked = []


class Serve(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=site, **k)

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        asked.append(self.path)
        super().do_GET()


httpd = ThreadingHTTPServer(("127.0.0.1", 0), Serve)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{httpd.server_address[1]}/updates/"

# ---- checking and staging -----------------------------------------------------------------------------------------
check(client.check(URL, pub, "0.2.1") is None, "a Biruni already at that version is told there is nothing new")
m = client.check(URL, pub, "0.2.0")
check(m is not None and m["version"] == "0.2.1", "a Biruni at 0.2.0 sees 0.2.1")
try:
    client.check(URL, os.urandom(32).hex(), "0.2.0")
    check(False, "a list checked with another key is refused")
except client.UpdateError:
    check(True, "a list checked with another key is refused")

# ---- counting the copies in use: the version numbers never ride on the list's request; a request of its own carries them --
asked.clear()
client.check(URL, pub, "0.2.1", "4.2.3-Biruni")
check(asked == ["/updates/manifest.json", "/updates/manifest.sigs"],
      f"a check asks for the list and its signatures, plain: {asked}")
check(client.count_query("0.3", None, "d") == "?v=0.3.0&n=d" and client.count_query("v0.3.1-beta", "4.2", "dm") == "?v=0.3.1&e=4.2&n=dm",
      "the query holds the version (always three numbers) and the engine's major.minor, nothing else")
check(client.count_query("0.3.0", "4.2", "x") == "" and client.count_query("0.3.0", "4.2", None) == "",
      "no query for anything but d and dm")
check(client.beacon_url("https://biruni-gis.com/updates/", "0.3.14", "4.2.3-Biruni", "dm")
      == "https://biruni-gis.com/api/check?v=0.3.14&e=4.2&n=dm", "the counting address is the site's /api/check, beside the folder")
check(client.beacon_url(URL, "0.2.1", "4.2.3", "x") == "" and client.beacon(URL, "0.2.1", "4.2.3", None) is None,
      "no counting request for a check that is not the first of a day")
asked.clear()
th = client.beacon(URL, "0.2.1", "4.2.3-Biruni", "d")
th.join(10)
check(asked == ["/api/check?v=0.2.1&e=4.2&n=d"], f"the beacon is one GET with v, e and n only (the answer 404 here is ignored): {asked}")
COUNT_PROBE = r"""
import json, os, sys, types, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, {plugins!r}); sys.path.insert(1, {python!r})
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
import datetime as dt
from qgis.core import QgsApplication, QgsSettings
app = QgsApplication([], False)
app.initQgis()
from biruni import support
S = support.Support
s = QgsSettings()
utc = lambda y, m, d: dt.datetime(y, m, d, 12, 0, tzinfo=dt.timezone.utc)
out = {{}}
out["first"] = S.count_mark(utc(2026, 12, 6))
fake = types.SimpleNamespace(_updating=True, iface=None, _ready_shown=None)
def done(kind, mark):
    fake.iface = types.SimpleNamespace(messageBar=lambda: types.SimpleNamespace(pushSuccess=lambda *a: None, pushWarning=lambda *a: None))
    S._on_update(fake, {{"kind": kind, "manual": False, "count": mark}})
done("error", out["first"])
out["after_error"] = S.count_mark(utc(2026, 12, 6))           # an error did not count: ask again
done("none", out["first"])
out["same_day"] = S.count_mark(utc(2026, 12, 6))               # counted today: nothing
out["next_day"] = S.count_mark(utc(2026, 12, 7))               # tomorrow, same month: n=d
done("none", out["next_day"])
out["next_month"] = S.count_mark(utc(2027, 1, 1))              # a new month: n=dm
s.setValue(support.CHECK_KEY, False)
out["check_off"] = S.count_mark(utc(2030, 1, 1))               # "Check for updates" off: nothing is ever sent
print("RESULT " + json.dumps(out))
"""
r = subprocess.run([sys.executable, "-c", COUNT_PROBE.format(plugins=os.path.join(ROOT, "app", "plugins"),
                    python=os.path.join(ROOT, "app", "python"))], capture_output=True, text=True, timeout=180)
line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT ")), "")
cnt = json.loads(line[7:]) if line else {}
check(cnt.get("first") == ["dm", "2026-12-06"], f"the first check ever is the first of the day and of the month {cnt} {r.stderr[-300:]}")
check(cnt.get("after_error") == ["dm", "2026-12-06"], "a check that failed does not count: the next one carries the numbers")
check(cnt.get("same_day") is None, "after a counted check the other checks of that UTC day carry nothing")
check(cnt.get("next_day") == ["d", "2026-12-07"], "the next UTC day in the same month: n=d")
check(cnt.get("next_month") == ["dm", "2027-01-01"], "the first check of a new month: n=dm")
check(cnt.get("check_off") is None, "with 'Check for updates' off nothing is sent")

asked.clear()
res = client.stage(m, URL, installed)
got = [p for p in asked if "/files/" in p]
check(got and not any("?" in p for p in asked), "the files are never asked with a query")
check(res["downloaded"] == 3 and len(got) == 3 and res["copied"] == len(m["files"]) - 3,
      f"only what changed is downloaded: {res['downloaded']} files, {res['bytes']} bytes; {res['copied']} copied from this computer")
copy = os.path.join(UPDATES, "0.2.1", "biruni")
check(os.path.isfile(os.path.join(copy, "update_marker.py")) and boot.folder_version(copy) == "0.2.1"
      and boot.read_state(UPDATES).get("next") == "0.2.1", "the new copy is in the user's folder, set for the next start")
check(boot.folder_version(installed) == "0.2.0" and not os.path.exists(os.path.join(installed, "update_marker.py")),
      "the installed program is not touched")

PROBE = r"""
import json, os, sys
sys.path.insert(0, {plugins!r}); sys.path.insert(1, {python!r})
import biruni, biruni.version
mk = None
try:
    import biruni.update_marker as u; mk = u.WHO
except ImportError:
    pass
if {healthy}:
    from biruni.update import boot; boot.healthy()
print(json.dumps({{"version": biruni.version.VERSION, "from": biruni.version.__file__, "marker": mk}}))
"""


def start(healthy=False):
    """Biruni starts: which copy runs?"""
    code = PROBE.format(plugins=os.path.dirname(installed), python=os.path.join(ROOT, "app", "python"), healthy=healthy)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ))
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": r.stderr[-300:]}


s1 = start()
check(s1.get("version") == "0.2.1" and s1.get("marker") == "the update" and UPDATES in (s1.get("from") or ""),
      f"the next start runs the update, every module from the user's folder ({s1})")
st = boot.read_state(UPDATES)
check(st.get("current") == "0.2.1" and st.get("trial") is True and not st.get("next"), "… on trial")
st["trial_since"] = time.time() - 300       # not a second window of the same moment
boot.write_state(UPDATES, st)
s2 = start()
st = boot.read_state(UPDATES)
check(s2.get("version") == "0.2.0" and "0.2.1" in st.get("bad", []),
      f"it never said it started well: the start after runs the installed copy again, 0.2.1 is set aside ({s2.get('version')})")
check(client.is_bad("0.2.1"), "… and the automatic check does not offer it again")
client.stage(m, URL, installed)
s3 = start(healthy=True)
s4 = start()
st = boot.read_state(UPDATES)
check(s3.get("version") == "0.2.1" and s4.get("version") == "0.2.1" and st.get("trial") is False and "0.2.1" not in st.get("bad"),
      "staged again and started well: it stays")

# ---- a damaged list, a damaged file, a bad name --------------------------------------------------------------------
good = open(m_file, "rb").read()
open(m_file, "wb").write(good.replace(b'"0.2.1"', b'"0.2.9"'))
try:
    client.check(URL, pub, "0.2.0")
    check(False, "a list changed after signing is refused")
except client.UpdateError:
    check(True, "a list changed after signing is refused")
open(m_file, "wb").write(good)
sha = man["files"]["update_marker.py"][0]
blob = os.path.join(site, "updates", "files", sha[:2], sha)
okb = open(blob, "rb").read()
open(blob, "wb").write(b'WHO = "someone else"\n')
shutil.rmtree(os.path.join(UPDATES, "0.2.1"))
st = boot.read_state(UPDATES)
st.update(current=None, previous=None, next=None)
boot.write_state(UPDATES, st)
try:
    client.stage(m, URL, installed)
    check(False, "a file changed on the server is refused")
except client.UpdateError as e:
    check("update_marker.py" in str(e) and not os.path.isdir(os.path.join(UPDATES, "0.2.1"))
          and not boot.read_state(UPDATES).get("next"), f"a file changed on the server is refused, nothing is staged ({e})")
open(blob, "wb").write(okb)
try:
    client.plan({"files": {"../../evil.py": ["0" * 64, 1]}}, installed)
    check(False, "a file name that leaves the folder is refused")
except client.UpdateError:
    check(True, "a file name that leaves the folder is refused")

# ---- installing a newer Biruni wins ----------------------------------------------------------------------------------
client.stage(m, URL, installed)
start(healthy=True)
set_version(installed, "0.3.0")
s5 = start()
check(s5.get("version") == "0.3.0" and UPDATES not in (s5.get("from") or ""), "a newer Biruni installed over it runs, not the older update")
set_version(installed, "0.2.0")

# ---- not an installed Biruni: the code runs as it is -----------------------------------------------------------------
env = {k: v for k, v in os.environ.items() if k not in ("BIRUNI_UPDATES", "BIRUNI_HOME")}
r = subprocess.run([sys.executable, "-c", PROBE.format(plugins=os.path.dirname(installed),
                    python=os.path.join(ROOT, "app", "python"), healthy=False)], capture_output=True, text=True, env=env)
out = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
check(installed in (out.get("from") or "") and out.get("marker") is None,
      "outside an installed Biruni (tests, development) no update is used " + (r.stdout + r.stderr).strip()[-200:])

# ======================================================================================================================
# Security review 12-14 (PC-F3, F12, F13): signatures of several keys, revocation, sequence numbers, a staged copy that
# proves itself at every start, safe names and sizes.
# ======================================================================================================================
import hashlib  # noqa: E402
import importlib.util  # noqa: E402

PUBLISH = os.path.join(ROOT, "scripts", "publish_update.py")
seed2, seed3 = os.urandom(32), os.urandom(32)
pub2, pub3 = crypto.public_key(seed2).hex(), crypto.public_key(seed3).hex()
key2_file, key3_file = os.path.join(work, "key2.txt"), os.path.join(work, "key3.txt")
open(key2_file, "w").write(seed2.hex())
open(key3_file, "w").write(seed3.hex())


def set_keys(folder, key, keys=(), revoked=()):
    p = os.path.join(folder, "version.py")
    t = open(p, encoding="utf-8").read()
    t = re.sub(r'^UPDATE_KEY = ".*"$', f'UPDATE_KEY = "{key}"', t, flags=re.M)
    t = re.sub(r'^UPDATE_KEYS = \(\n.*?^\)$', "UPDATE_KEYS = (\n    UPDATE_KEY,\n" + "".join(f'    "{k}",\n' for k in keys) + ")",
               t, flags=re.M | re.S)
    t = re.sub(r'^UPDATE_KEYS_REVOKED = \(\n.*?^\)$', "UPDATE_KEYS_REVOKED = (\n" + "".join(f'    "{k}",\n' for k in revoked) + ")",
               t, flags=re.M | re.S)
    open(p, "w", encoding="utf-8", newline="\n").write(t)


def publish_to(dest, source, *args):
    return subprocess.run([sys.executable, PUBLISH, dest, "--source", source, "--notes-en", "x", *args],
                          capture_output=True, text=True, encoding="utf-8")


def reset():
    shutil.rmtree(UPDATES, ignore_errors=True)
    os.makedirs(UPDATES)


class Overlay(SimpleHTTPRequestHandler):
    """The real site, with some answers replaced (bytes) or removed (None)."""
    overlay = {}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=site, **k)

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        if self.path in self.overlay:
            body = self.overlay[self.path]
            if body is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


def serve_overlay(overlay):
    handler = type("O", (Overlay,), {"overlay": overlay})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}/updates/"


def expect_refused(fn, what):
    try:
        fn()
        check(False, what)
    except client.UpdateError as e:
        check(True, what + f" ({e})")


def dump(d):
    return json.dumps(d, ensure_ascii=False, indent=0, sort_keys=True).encode("utf-8")


def sigs_of(data, *seeds):
    return json.dumps({"sigs": [{"k": crypto.public_key(sd).hex()[:16], "s": crypto.sign(sd, boot.SIG_PREFIX + data).hex()}
                                for sd in seeds]}).encode()


def embed(folder, version, *seeds, legacy_seed=None):
    """Put a signed list of the files of ``folder`` inside it (what stage() does), signed by ``seeds``."""
    files = {rel: [client.sha256_file(p), os.path.getsize(p)] for rel, p in client.files_of(folder).items()}
    data = dump({"format": client.FORMAT, "version": version, "files": files, "seq": 1})
    open(os.path.join(folder, ".biruni-manifest.json"), "wb").write(data)
    open(os.path.join(folder, ".biruni-manifest.sigs"), "wb").write(sigs_of(data, *seeds))
    if legacy_seed:
        open(os.path.join(folder, ".biruni-manifest.sig"), "w").write(crypto.sign(legacy_seed, data).hex())
    open(os.path.join(folder, ".biruni-update.json"), "w").write(json.dumps({"version": version, "verified": True}))


# ---- publishing: seq, expires, two signature files; the old way of calling it still works unattended ------------------
man = json.load(open(m_file, encoding="utf-8"))
check(isinstance(man.get("seq"), int) and man["expires"] == man["seq"] + 45 * 86400 and abs(man["seq"] - time.time()) < 600,
      "the list carries seq (the publishing time) and expires (45 days later)")
data0 = open(m_file, "rb").read()
sigs0 = open(os.path.join(site, "updates", "manifest.sigs"), "rb").read()
legacy0 = open(os.path.join(site, "updates", "manifest.sig"), encoding="ascii").read().strip()
check(client.verify(data0, legacy0, pub), "manifest.sig is the old signature: the key over the raw bytes, as every Biruni reads it")
check(boot.verify_manifest(data0, sigs0.decode(), "", [pub]) == "sigs" and json.loads(sigs0)["sigs"][0]["k"] == pub[:16],
      "manifest.sigs: an entry with the key's first 16 characters, over 'biruni-update-1\\n' + the list")
check(boot.verify_manifest(data0, "", legacy0, [pub]) == "legacy" and boot.verify_manifest(data0, "", legacy0, [pub2]) is None,
      "each signature verifies only with a key it was made by")
src_hidden = os.path.join(work, "src_hidden")
shutil.copytree(newer, src_hidden, ignore=ignore)
set_version(src_hidden, "0.2.5")
for hidden in (".biruni-update.json", ".biruni-manifest.json", ".biruni-manifest.sigs"):
    open(os.path.join(src_hidden, hidden), "w").write("x")
site_h = os.path.join(work, "site_hidden")
r = publish_to(site_h, src_hidden, "--key", key_file)
files_h = json.load(open(os.path.join(site_h, "updates", "manifest.json"), encoding="utf-8"))["files"]
check(r.returncode == 0 and not any(k.startswith(".biruni-") for k in files_h), "the .biruni-* files of a staged copy are never published")

# two keys: the spare key's public half is in version.py of the source being published
src2 = os.path.join(work, "src2")
shutil.copytree(newer, src2, ignore=ignore)
set_version(src2, "0.2.2")
set_keys(src2, pub, [pub2])
site2 = os.path.join(work, "site2")
r = publish_to(site2, src2, "--key", key_file, "--key", key2_file)
check(r.returncode == 0 and "2 signature(s)" in r.stdout, "published with two keys: " + (r.stdout + r.stderr).strip()[-120:])
sj = json.load(open(os.path.join(site2, "updates", "manifest.sigs")))
check([e["k"] for e in sj["sigs"]] == [pub[:16], pub2[:16]], "manifest.sigs holds an entry for each key")
r = publish_to(os.path.join(work, "site2b"), src2, "--key", key2_file)
check(r.returncode != 0 and "UPDATE_KEY" in r.stdout + r.stderr, "the first key must be UPDATE_KEY (the old signature file is made by it)")
r = publish_to(os.path.join(work, "site2c"), src2, "--key", key_file, "--key", key3_file)
check(r.returncode != 0 and "UPDATE_KEYS" in r.stdout + r.stderr, "a key that is not in version.py is refused")
src_rev = os.path.join(work, "src_rev")
shutil.copytree(src2, src_rev, ignore=ignore)
set_keys(src_rev, pub, [pub2], revoked=[pub2])
r = publish_to(os.path.join(work, "site2d"), src_rev, "--key", key_file, "--key", key2_file)
check(r.returncode != 0 and "REVOKED" in r.stdout + r.stderr, "a revoked key cannot sign")
seq_a = json.load(open(os.path.join(site2, "updates", "manifest.json"), encoding="utf-8"))["seq"]
r = publish_to(site2, src2, "--key", key_file)
check(r.returncode != 0 and "not newer" in r.stdout + r.stderr, "the same version is refused again without --refresh")
r = publish_to(site2, src2, "--key", key_file, "--key", key2_file, "--refresh")
seq_b = json.load(open(os.path.join(site2, "updates", "manifest.json"), encoding="utf-8"))["seq"]
check(r.returncode == 0 and seq_b > seq_a, f"--refresh publishes the same version with a higher seq ({seq_a} -> {seq_b})")
# the source has moved on (unreleased work, a new version number): --refresh still publishes only what was published
map_a = json.load(open(os.path.join(site2, "updates", "latest.json"), encoding="utf-8"))["files"]
set_version(src2, "0.2.3")
with open(os.path.join(src2, "about.py"), "a", encoding="utf-8") as f:
    f.write("# not released\n")
r = publish_to(site2, src2, "--key", key_file, "--key", key2_file, "--refresh")
again_m = json.load(open(os.path.join(site2, "updates", "latest.json"), encoding="utf-8"))
check(r.returncode == 0 and again_m["version"] == "0.2.2" and again_m["files"] == map_a,
      "--refresh keeps the published version and files, whatever the source holds")
set_version(src2, "0.2.2")

# a published list that Biruni's keys did not sign is never signed again; a half-copied file is written again
site_t = os.path.join(work, "site_t")
check(publish_to(site_t, src2, "--key", key_file).returncode == 0, "published for the damage tests")
blob_sha = json.load(open(os.path.join(site_t, "updates", "latest.json"), encoding="utf-8"))["files"]["about.py"][0]
blob = os.path.join(site_t, "updates", "files", blob_sha[:2], blob_sha)
whole = open(blob, "rb").read()
open(blob, "wb").write(whole[:20])
r = publish_to(site_t, src2, "--key", key_file, "--refresh")
check(r.returncode != 0 and "damaged" in r.stdout + r.stderr, "--refresh refuses a list whose file is half there")
set_version(src2, "0.2.3")
r = publish_to(site_t, src2, "--key", key_file)
with open(blob, "rb") as f:
    now_whole = f.read()
set_version(src2, "0.2.2")
check(r.returncode == 0 and (now_whole == whole or len(now_whole) > 20), "a half-copied file is copied again")
with open(os.path.join(site_t, "updates", "latest.json"), "ab") as f:
    f.write(b" ")
r = publish_to(site_t, src2, "--key", key_file, "--refresh")
check(r.returncode != 0 and "not signed" in r.stdout + r.stderr, "--refresh refuses a list that was altered")

# a folder of a git work tree must be committed
repo = os.path.join(work, "repo", "biruni")
shutil.copytree(src2, repo, ignore=ignore)


GIT = shutil.which("git") or os.path.join(os.environ.get("ProgramFiles", ""), "Git", "cmd", "git.exe")


def git(*args):
    subprocess.run([GIT, "-C", os.path.dirname(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *args],
                   check=True, capture_output=True)


git("init", "-q")
git("add", "-A")
git("commit", "-qm", "x")
r = publish_to(os.path.join(work, "site_g1"), repo, "--key", key_file)
check(r.returncode == 0, "a committed folder publishes " + (r.stdout + r.stderr)[-300:])
open(os.path.join(repo, "left over.bak"), "w").write("x")
r = publish_to(os.path.join(work, "site_g2"), repo, "--key", key_file)
check(r.returncode != 0 and "left over.bak" in r.stdout + r.stderr, "an untracked file is refused and named")
r = publish_to(os.path.join(work, "site_g3"), repo, "--key", key_file, "--allow-uncommitted")
check(r.returncode == 0, "--allow-uncommitted publishes it anyway")

# ---- a protected key file: asked for its passphrase; the plain one is read as before -----------------------------------
text = crypto.protect_seed(seed, "a long pass phrase")
pk = os.path.join(work, "protected.key")
open(pk, "w", encoding="ascii").write(text)
check(crypto.is_protected_seed(text) and seed.hex() not in text and text.startswith("BKS1\n"), "BKS1: the seed is not in the file")
check(crypto.load_signing_seed(pk, passphrase="a long pass phrase") == seed, "the right passphrase gives the seed back")
try:
    crypto.load_signing_seed(pk, passphrase="another one")
    check(False, "a wrong passphrase is refused")
except crypto.CryptoError:
    check(True, "a wrong passphrase is refused")
check(crypto.load_signing_seed(pk, ask=lambda prompt: "a long pass phrase") == seed, "the passphrase is asked when it is not given")
check(crypto.load_signing_seed(key_file) == seed, "the plain hex key file is read without any question (the publishing as it is today)")
spec = importlib.util.spec_from_file_location("publish_update_mod", PUBLISH)
pub_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub_mod)
plain = os.path.join(work, "plain.key")
open(plain, "w").write(seed.hex() + "\n")
answers = iter(["short", "x"])
pub_mod.getpass.getpass = lambda prompt="": next(answers)
try:
    pub_mod.protect_key(plain)
    check(False, "a short passphrase is refused")
except SystemExit:
    check(open(plain).read().strip() == seed.hex(), "a short passphrase is refused and the key file is left as it was")
answers = iter(["a long pass phrase", "a long pass phrase"])
pub_mod.protect_key(plain)
check(crypto.is_protected_seed(open(plain).read()) and crypto.load_signing_seed(plain, passphrase="a long pass phrase") == seed,
      "--protect-key replaces the plain file with a protected one that gives the same key")

# ---- the keys: several, revoked, the old signature only ----------------------------------------------------------------
url2 = serve_overlay({})                                  # the real site (0.2.1) ... and site2 below
srv2 = ThreadingHTTPServer(("127.0.0.1", 0), type("S2", (SimpleHTTPRequestHandler,), {
    "__init__": lambda self, *a, **k: SimpleHTTPRequestHandler.__init__(self, *a, directory=site2, **k),
    "log_message": lambda self, *a: None}))
threading.Thread(target=srv2.serve_forever, daemon=True).start()
URL2 = f"http://127.0.0.1:{srv2.server_address[1]}/updates/"
reset()
check(client.check(URL2, [pub2], "0.2.1", revoked=[])["version"] == "0.2.2", "a list signed by two keys is accepted when only the second is trusted")
check(client.check(URL2, [pub], "0.2.1", revoked=[])["version"] == "0.2.2", "… or only the first")
check(client.check(URL2, pub, "0.2.1", revoked=[])["version"] == "0.2.2", "a single key as text still works")
expect_refused(lambda: client.check(URL2, [pub3], "0.2.1", revoked=[]), "a key that did not sign is refused")
expect_refused(lambda: client.check(URL2, [pub2], "0.2.1", revoked=[pub2]), "a revoked key is refused even when it signed")
expect_refused(lambda: client.check(URL2, [pub, pub2], "0.2.1", revoked=[pub, pub2]), "… every revoked key is refused")
check(client.check(URL2, [pub, pub2], "0.2.1", revoked=[pub2]) is not None, "a revoked key does not stop the other key's signature")
reset()                                                 # (a list older than the one seen is refused: start the memory again)
nosigs = serve_overlay({"/updates/manifest.sigs": None})          # the old publisher: only manifest.sig, on the real site
check(client.check(nosigs, [pub], "0.2.0")["version"] == "0.2.1", "no manifest.sigs (404): the old signature file is used")
expect_refused(lambda: client.check(nosigs, [pub2], "0.2.0"), "… against the same list of keys: a key that did not make it is refused")
expect_refused(lambda: client.check(nosigs, [pub], "0.2.0", revoked=[pub]), "… and a revoked key is refused there too")
bad_sigs = serve_overlay({"/updates/manifest.sigs": b'{"sigs":[{"k":"0000000000000000","s":"00"}]}'})
check(client.check(bad_sigs, [pub], "0.2.0") is not None, "damaged signatures fall back to the old signature file")
garbage = serve_overlay({"/updates/manifest.sigs": b"not json at all", "/updates/manifest.sig": b"zz\n"})
expect_refused(lambda: client.check(garbage, [pub], "0.2.0"), "nothing that verifies: refused")

# ---- the list that is live today (no seq, no sigs) keeps working; seq cannot go back ---------------------------------------
reset()
legacy_d = {k: v for k, v in man.items() if k not in ("seq", "expires")}
legacy_data = dump(legacy_d)
live = serve_overlay({"/updates/manifest.json": legacy_data, "/updates/manifest.sig": crypto.sign(seed, legacy_data).hex().encode(),
                      "/updates/manifest.sigs": None})
ml = client.check(live, [pub], "0.2.0")
check(ml is not None and ml["version"] == "0.2.1" and ml.get("legacy") is True and "seq" not in ml,
      "a list without seq (the one live today), signed with manifest.sig only, is accepted and treated as the old kind")
r_live = client.stage(ml, live, installed)
s_live = start(healthy=True)
check(s_live.get("version") == "0.2.1" and UPDATES in (s_live.get("from") or ""),
      "… it stages, and the new boot accepts the copy by the old signature too")
check("seq" not in boot.read_state(UPDATES), "no seq is stored for the old kind")
reset()
no_seq_sigs_only = serve_overlay({"/updates/manifest.json": legacy_data, "/updates/manifest.sig": None,
                                  "/updates/manifest.sigs": sigs_of(legacy_data, seed)})
expect_refused(lambda: client.check(no_seq_sigs_only, [pub], "0.2.0"), "a list without seq is accepted through the old signature only")
check(client.check(URL, [pub], "0.2.0")["seq"] == man["seq"] and boot.read_state(UPDATES).get("seq") == man["seq"],
      "a list with seq: the highest seq is remembered in state.json")
expect_refused(lambda: client.check(live, [pub], "0.2.0"), "a list without seq after lists with seq is refused (downgrade)")
older = dict(man, seq=man["seq"] - 100)
older_data = dump(older)
oldsite = serve_overlay({"/updates/manifest.json": older_data, "/updates/manifest.sig": crypto.sign(seed, older_data).hex().encode(),
                         "/updates/manifest.sigs": sigs_of(older_data, seed)})
expect_refused(lambda: client.check(oldsite, [pub], "0.2.0"), "a signed list with a lower seq than the one seen is refused")
check(client.check(URL, [pub], "0.2.0") is not None, "the same seq again is fine")
newer_seq = dict(man, seq=man["seq"] + 100, expires=man["expires"] + 100)
nd = dump(newer_seq)
site_n = serve_overlay({"/updates/manifest.json": nd, "/updates/manifest.sig": crypto.sign(seed, nd).hex().encode(),
                        "/updates/manifest.sigs": sigs_of(nd, seed)})
check(client.check(site_n, [pub], "0.2.0") is not None and boot.read_state(UPDATES)["seq"] == man["seq"] + 100, "a higher seq is taken over")
for bad_seq in ("5", -1, True, 1.5):
    bd = dump(dict(man, seq=bad_seq))
    sv = serve_overlay({"/updates/manifest.json": bd, "/updates/manifest.sig": crypto.sign(seed, bd).hex().encode(),
                        "/updates/manifest.sigs": sigs_of(bd, seed)})
    expect_refused(lambda sv=sv: client.check(sv, [pub], "0.2.0"), f"a seq that is not a whole number ({bad_seq!r}) is refused")

# ---- freshness is soft: an expired list still installs a newer version, flagged -----------------------------------------
reset()
fresh = client.check(URL, [pub], "0.2.0", now=man["expires"] - 10)
stale = client.check(URL, [pub], "0.2.0", now=man["expires"] + 10)
check(not fresh.get("stale") and stale.get("stale") is True and stale["version"] == "0.2.1", "past 'expires' the list is flagged stale, and still offered")
client.stage(stale, URL, installed)
check(start(healthy=True).get("version") == "0.2.1", "a stale list still installs")

# ---- sizes ------------------------------------------------------------------------------------------------------------
big = serve_overlay({"/updates/manifest.json": b"x" * (4 * 1024 * 1024 + 10)})
expect_refused(lambda: client.check(big, [pub], "0.2.0"), "a list larger than 4 MB is refused before it is read whole")
expect_refused(lambda: client.fetch(URL + "manifest.json", limit=10), "fetch(limit) refuses a longer answer")
reset()
mm = dict(m)
mm["files"] = dict(m["files"])
mm["files"]["update_marker.py"] = [m["files"]["update_marker.py"][0], m["files"]["update_marker.py"][1] - 1]
expect_refused(lambda: client.stage(mm, URL, installed), "a file longer than the list says is refused")
check(not os.path.isdir(os.path.join(UPDATES, "0.2.1")) and not os.path.isdir(os.path.join(UPDATES, "_staging-0.2.1")),
      "… and nothing is staged")

# ---- names and versions -----------------------------------------------------------------------------------------------
GOODSHA = "a" * 64
for rel in ("a\\b.py", "..\\x.py", "CON.py", "dir/aux.txt", "nul", "COM1.txt", "lpt9", ".hidden", "x/.biruni-manifest.json", "a//b.py",
            "C:evil.py", "name.", "x /y.py", "/abs.py", "a/../b.py", "bad<name.py", "q?.py", "", "a/./b.py", "x/y ."):
    expect_refused(lambda rel=rel: client.plan({"version": "0.2.1", "files": {rel: [GOODSHA, 1]}}, installed), f"the file name {rel!r} is refused")
check(client.plan({"version": "0.2.1", "files": {"ok/dir/name_1.py": [GOODSHA, 1], "icons/\u0627\u062e\u062a\u0628\u0627\u0631.png": [GOODSHA, 1]}},
                  installed)[1] != {}, "ordinary names (also Arabic ones) pass")
for bad_entry in ([GOODSHA], ["zz", 1], [GOODSHA, -1], [GOODSHA, "1"], [GOODSHA, 1 << 40], "nope"):
    expect_refused(lambda e=bad_entry: client.plan({"version": "0.2.1", "files": {"x.py": e}}, installed), f"the entry {bad_entry!r} is refused")
for bad_version in ("..\\..\\evil", "1.2", "1.2.3.4", "01.2.3x", "a.b.c", "1.2.3\n", "1000.0.0", "0.2.1/.."):
    expect_refused(lambda v=bad_version: client.plan({"version": v, "files": {}}, installed), f"the version {bad_version!r} is refused")
    bd = dump(dict(man, version=bad_version))
    sv = serve_overlay({"/updates/manifest.json": bd, "/updates/manifest.sig": crypto.sign(seed, bd).hex().encode(),
                        "/updates/manifest.sigs": sigs_of(bd, seed)})
    reset()
    expect_refused(lambda sv=sv: client.check(sv, [pub], "0.0.1"), f"… also when a signed list says {bad_version!r}")
expect_refused(lambda: client.stage(dict(m, version="..\\x"), URL, installed), "stage() refuses a bad version too")
expect_refused(lambda: client.stage({k: v for k, v in m.items() if k != "_signed"}, URL, installed),
               "stage() refuses a list that was not checked here")

# ---- the staged copy proves itself at every start ---------------------------------------------------------------------
reset()
m = client.check(URL, [pub], "0.2.0")
client.stage(m, URL, installed)
copy = os.path.join(UPDATES, "0.2.1", "biruni")
pins = boot.installed_pins(installed)
check(pins["keys"][0] == pub and len(pins["keys"]) == 2 and pins["revoked"] == [],
      "the keys are read from the INSTALLED version.py (the signing key and the spare)")
check(all(os.path.isfile(os.path.join(copy, n)) for n in (".biruni-manifest.json", ".biruni-manifest.sigs", ".biruni-update.json")),
      "the staged copy holds the signed list, its signatures and the mark")
t0 = time.perf_counter()
why = boot.verify_copy(copy, "0.2.1", pins)
cost = time.perf_counter() - t0
print(f"INFO  re-verification of a staged copy of {len(m['files'])} files ({sum(e[1] for e in m['files'].values()) / 1e6:.0f} MB): {cost * 1000:.0f} ms", flush=True)
check(why == "", f"an honest staged copy verifies ({why})")
os.makedirs(os.path.join(copy, "__pycache__"), exist_ok=True)
open(os.path.join(copy, "__pycache__", "planted.cpython-312.pyc"), "wb").write(b"x")
check(boot.verify_copy(copy, "0.2.1", pins) == "" and not os.path.exists(os.path.join(copy, "__pycache__")),
      "compiled caches are deleted before the check (a planted .pyc would run instead of the source)")
check(boot.verify_copy(copy, "0.2.1", {"keys": [pub2], "revoked": []}).startswith("the signed list inside the copy is not signed"),
      "another installation's keys do not vouch for it")
check(boot.verify_copy(copy, "0.2.1", {"keys": [pub], "revoked": [pub]}) != "" and boot.verify_copy(copy, "0.2.1", {}) != "",
      "a revoked key, or no keys at all, vouch for nothing")
check(boot.verify_copy(copy, "0.2.9", pins).startswith("the signed list inside the copy is not the list of this version"),
      "a list of another version does not do")
victim = os.path.join(copy, "about.py")
orig = open(victim, "rb").read()
open(victim, "ab").write(b"#")
check("differs" in boot.verify_copy(copy, "0.2.1", pins), "one changed byte is found")
open(victim, "wb").write(orig)
open(os.path.join(copy, "evil.py"), "w").write("print('hi')\n")
check("not in the signed list: evil.py" in boot.verify_copy(copy, "0.2.1", pins), "an extra file is found")
os.remove(os.path.join(copy, "evil.py"))
open(os.path.join(copy, "about.pyc"), "wb").write(b"x")
check("about.pyc" in boot.verify_copy(copy, "0.2.1", pins), "a .pyc next to a source is an extra file")
os.remove(os.path.join(copy, "about.pyc"))
moved = os.path.join(work, "about.moved")
shutil.move(victim, moved)
check("missing: about.py" in boot.verify_copy(copy, "0.2.1", pins), "a missing file is found")
shutil.move(moved, victim)
open(os.path.join(copy, ".biruni-manifest.json"), "ab").write(b" ")
check("not signed" in boot.verify_copy(copy, "0.2.1", pins), "an edited signed list is found")
client.stage(m, URL, installed)
check(boot.verify_copy(copy, "0.2.1", pins) == "", "staged again: whole again")
try:
    os.symlink(os.path.join(work, "installed"), os.path.join(copy, "linked"), target_is_directory=True)
    check("link" in boot.verify_copy(copy, "0.2.1", pins), "a link inside the copy is refused")
    os.remove(os.path.join(copy, "linked"))
except (OSError, NotImplementedError):
    print("SKIP  links cannot be made here", flush=True)

# end to end, in a fresh start of Biruni
reset()
client.stage(m, URL, installed)
open(os.path.join(UPDATES, "0.2.1", "biruni", "about.py"), "ab").write(b"\n# planted\n")
s_chg = start()
st = boot.read_state(UPDATES)
check(s_chg.get("version") == "0.2.0" and "0.2.1" in st.get("bad", []) and not st.get("current") and not st.get("next"),
      f"a staged copy with one changed byte is not run: the installed one is, and the version goes to 'bad' ({s_chg.get('version')})")
reset()
client.stage(m, URL, installed)
open(os.path.join(UPDATES, "0.2.1", "biruni", "extra_planted.py"), "w").write("X = 1\n")
check(start().get("version") == "0.2.0" and "0.2.1" in boot.read_state(UPDATES).get("bad", []), "… and so is a copy with an extra file")
# a planted copy that says 'verified' (the old trust): the mark alone is not enough
reset()
forged = os.path.join(UPDATES, "9.9.9", "biruni")
shutil.copytree(installed, forged, ignore=ignore)
set_version(forged, "9.9.9")
open(os.path.join(forged, "update_marker.py"), "w").write('WHO = "planted"\n')
open(os.path.join(forged, ".biruni-update.json"), "w").write(json.dumps({"version": "9.9.9", "verified": True}))
boot.write_state(UPDATES, {"next": "9.9.9"})
s_f = start()
check(s_f.get("version") == "0.2.0" and s_f.get("marker") is None and "9.9.9" in boot.read_state(UPDATES).get("bad", []),
      "a planted updates\\9.9.9 with a forged 'verified' mark is not run")
reset()
shutil.copytree(installed, forged, ignore=ignore)
set_version(forged, "9.9.9")
open(os.path.join(forged, "update_marker.py"), "w").write('WHO = "planted"\n')
embed(forged, "9.9.9", seed3)                             # a complete signed list ... of a key nobody trusts
boot.write_state(UPDATES, {"next": "9.9.9"})
check(start().get("marker") is None, "… nor with a complete list signed by a key this installation does not trust")
reset()
shutil.copytree(installed, forged, ignore=ignore)
set_version(forged, "9.9.9")
open(os.path.join(forged, "update_marker.py"), "w").write('WHO = "signed"\n')
embed(forged, "9.9.9", seed)
boot.write_state(UPDATES, {"next": "9.9.9"})
s_ok = start()
check(s_ok.get("version") == "9.9.9" and s_ok.get("marker") == "signed", "the same copy signed by the trusted key runs (the test fixture itself is sound)")
# the planted .pyc of a copy that is otherwise good
reset()
client.stage(m, URL, installed)
pyc_dir = os.path.join(UPDATES, "0.2.1", "biruni", "__pycache__")
os.makedirs(pyc_dir)
open(os.path.join(pyc_dir, "planted_cache.cpython-312.pyc"), "wb").write(b"junk")
s_p = start()
check(s_p.get("version") == "0.2.1" and not os.path.exists(os.path.join(pyc_dir, "planted_cache.cpython-312.pyc")),
      "a planted .pyc is purged and the copy still runs")
# a copy staged by the old client (no list inside it) is ignored, and staged again it runs
reset()
client.stage(m, URL, installed)
for n in (".biruni-manifest.json", ".biruni-manifest.sigs", ".biruni-manifest.sig"):
    if os.path.exists(os.path.join(UPDATES, "0.2.1", "biruni", n)):
        os.remove(os.path.join(UPDATES, "0.2.1", "biruni", n))
s_leg = start()
check(s_leg.get("version") == "0.2.0" and "0.2.1" in boot.read_state(UPDATES).get("bad", []),
      "a copy staged before this version (no signed list inside) is ignored")
client.stage(m, URL, installed)
check(start(healthy=True).get("version") == "0.2.1", "… staged again by this version it runs")
# the spare key: the installed copy knows it, the update is signed with it
reset()
inst2 = os.path.join(work, "installed2", "biruni")
shutil.copytree(installed, inst2, ignore=ignore)
set_keys(inst2, pub, [pub2])
src_r = os.path.join(work, "src_rot")
shutil.copytree(newer, src_r, ignore=ignore)
set_version(src_r, "0.2.4")
set_keys(src_r, pub2, [pub])
site_r = os.path.join(work, "site_rot")
r = publish_to(site_r, src_r, "--key", key2_file)
check(r.returncode == 0, "rotation: a release signed with the spare key alone (UPDATE_KEY moved to it): " + (r.stdout + r.stderr).strip()[-100:])
srv_r = ThreadingHTTPServer(("127.0.0.1", 0), type("SR", (SimpleHTTPRequestHandler,), {
    "__init__": lambda self, *a, **k: SimpleHTTPRequestHandler.__init__(self, *a, directory=site_r, **k),
    "log_message": lambda self, *a: None}))
threading.Thread(target=srv_r.serve_forever, daemon=True).start()
URLR = f"http://127.0.0.1:{srv_r.server_address[1]}/updates/"
expect_refused(lambda: client.check(URLR, [pub], "0.2.0", revoked=[]), "a copy that knows only the old key cannot take it (it needs the installer)")
mr = client.check(URLR, [pub, pub2], "0.2.0", revoked=[])
client.stage(mr, URLR, inst2)
code = PROBE.format(plugins=os.path.dirname(inst2), python=os.path.join(ROOT, "app", "python"), healthy=False)
rr = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ))
check('"0.2.4"' in rr.stdout, "an installation that lists the spare key runs the release signed by it " + (rr.stdout + rr.stderr).strip()[-120:])
set_keys(inst2, pub, [pub2], revoked=[pub2])
reset()
client.stage(mr, URLR, inst2)
rr = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ))
check('"0.2.0"' in rr.stdout, "… and once the spare key is revoked in the installed version.py, not any more")
reset()

# ---- a closing Biruni leaves the updates alone; the Biruni it opens again does not ----------------------------------
QUIET_PROBE = r'''
import json, os, sys
sys.path.insert(0, {plugins!r})
os.environ["BIRUNI_HOME"] = {plugins!r}
os.environ["LOCALAPPDATA"] = {lad!r}
os.environ.pop("BIRUNI_UPDATES", None)
os.environ.pop("BIRUNI_NO_UPDATES", None)
from qgis.PyQt.QtCore import QProcessEnvironment
from biruni.update import boot
from biruni import support
before = boot.root()
support.quiet_updates()
after = boot.root()
env = QProcessEnvironment.systemEnvironment()
env.remove(support.QUIET) if support._quiet["set"] else None
print(json.dumps({{"before": before, "after": after, "child": env.contains(support.QUIET)}}))
'''
lad = tempfile.mkdtemp()
r = subprocess.run([sys.executable, "-c", QUIET_PROBE.format(plugins=os.path.join(ROOT, "app", "plugins"), lad=lad)],
                   capture_output=True, text=True, env=dict(os.environ))
q = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
check(bool(q.get("before")) and q.get("after") is None and q.get("child") is False,
      "while closing, a late import does not put a staged copy on trial; the restarted Biruni still updates "
      + (r.stdout + r.stderr).strip()[-200:])

httpd.shutdown()
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
