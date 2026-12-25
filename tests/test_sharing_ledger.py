r"""sharing_ui.ledger: cap, pruning, corruption, no secret ever, two windows writing (R5 proof P9).

Run:  engine\bin\python-qgis.bat tests\test_sharing_ledger.py
"""
import base64
import datetime as dt
import json
import os
import random
import subprocess
import sys
import time

from sharing_testlib import HERE, WORK, Settings, check, finish

from qgis.core import QgsProject, QgsSettings
from qgis.PyQt.QtCore import QCoreApplication

from biruni.field_photos import bridge
from biruni.pubmap import pack
from biruni.secure import crypto
from biruni.sharing_ui import ledger as lg
from biruni.team import code as room_codes


def line(**kw):
    return {"kind": "web_map", "title": "North plots", "path": "D:\\out\\north.html", **kw}


s = Settings()
L = lg.Ledger(s)
a = L.add(line(who="Ahmed, 0501234567"))
b = L.add(line(path="D:\\out\\south.html", title="South", project="D:\\p\\a.qgz"))
check([r["id"] for r in L.lines()] == [a, b] and L.lines()[0]["who_can"] == "file" and L.lines()[0]["state"] == "out",
      "two lines, newest last, with their defaults")
check([r["id"] for r in L.lines("d:/p/a.qgz")] == [b], "lines of one project, whatever the case of the path")
check(L.add(line(title="")) == a and len(L.lines()) == 2, "the same file again is the same line")
check(L.lines()[-1]["who"] == "Ahmed, 0501234567" and L.lines()[-1]["title"] == "North plots", "what it knew is kept")
L.amend(a, who="Sara")
check(L.lines()[-1]["who"] == "Sara", "for whom can be changed")
L.mark(b, "back")
check({r["id"]: r["state"] for r in L.lines()}[b] == "back", "marked")
L.forget(b)
check([r["id"] for r in L.lines()] == [a], "forgotten")

# ---- the cap and the age --------------------------------------------------------------------------------------------
L = lg.Ledger(Settings())
for i in range(lg.CAP + 20):
    L.add(line(path=f"D:\\out\\{i}.html"))
rows = L.lines()
check(len(rows) == lg.CAP and rows[0]["path"].endswith("20.html"), f"at most {lg.CAP}, the oldest go")


def ago(days):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


L = lg.Ledger(Settings())
L.add(line(path="a", since=ago(lg.FILE_DAYS + 2)))
L.add(line(path="b", since=ago(lg.FILE_DAYS - 2)))
L.add(line(path="c", since=ago(lg.BACK_DAYS + 2), state="back", kind="copy"))
L.add(line(path="d", since=ago(lg.FILE_DAYS + 2), ref="abc", who_can="link"))
check([r["path"] for r in L.lines()] == ["b", "d"], "old files and old returned copies are dropped")

# ---- corruption ------------------------------------------------------------------------------------------------------
for raw in ("{not json", '{"a": 1}', "7", "[" * 100000):
    s = Settings()
    s.setValue(lg.SETTING, raw)
    L = lg.Ledger(s)
    ok = L.lines() == [] and L.warning == "corrupt" and s.value(lg.BROKEN) == raw
    L.add(line())
    check(ok and len(L.lines()) == 1, f"unreadable ({raw[:12]!r}): empty, a warning, the old value put aside")
s = Settings()
s.setValue(lg.SETTING, json.dumps([1, None, {"id": "x"}, "y"]))
check(lg.Ledger(s).lines() == [], "lines of the wrong shape are left out")

# ---- no secret, ever ------------------------------------------------------------------------------------------------
_rng = random.Random(5)              # the same keys every run: a rare miss must not make the test flicker
keys = [base64.urlsafe_b64encode(_rng.randbytes(32)).decode().rstrip("=") for _ in range(3000)]
check(len(keys[0]) == len(bridge.new_key()), "the keys tried have the shape of a real one")
codes = [room_codes.new_code() for _ in range(50)]
link = pack.link(crypto.random_key(), "ab" * 32, "1AbCdEfGhIjK")
secrets_ = [link, f"{bridge.PAGE_URL}#k={keys[0]}&i=abc", "see " + link, "https://x.test/r/abc", codes[0],
            "code: " + codes[1].lower().replace("-", " "), keys[1],
            "ya29.a0AfH6SMBx7Qw9ErTy12UiOpAsDf34GhJkL",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.dozjgNryP4J3jVmNHl0w5N",
            "0123456789abcdef" * 3, "ftp://user:pw@host/x"]
S = Settings()
L = lg.Ledger(S)
kept = []
for n, secret in enumerate(secrets_):
    for field in ("kind", "title", "who", "path", "ref", "project", "state", "who_can"):
        if field in ("path", "project") and secret in (codes[0], "code: " + codes[1].lower().replace("-", " ")):
            continue                   # a file name of that shape is a file name
        if field in lg.NAMES and secret in (keys[1], "0123456789abcdef" * 3) and lg.masked(secret, field) == secret:
            continue                   # a bare key as a name: seen all but always, counted below
        lid = L.add({**line(path=f"D:\\out\\{n}-{field}.html"), field: secret})
        raw = S.data.get(lg.SETTING, "")
        bare = secret.split(" ", 1)[1] if secret.startswith(("see ", "code: ")) else secret
        if not lid or bare in raw or json.dumps(bare)[1:-1] in raw:
            kept.append((field, secret[:20]))
check(not kept, f"no secret is kept, in any field {kept[:5]}")
check(len(L.lines()) > len(secrets_) * 5, "and no line is lost: only the part is masked")

missed = sum(not lg.looks_secret(k) for k in keys)
print(f"keys without a link around them that pass: {missed} of {len(keys)}", flush=True)
check(missed <= 6, "a bare 43-character key is all but always seen (links are always seen)")
missed = [c for c in codes if not lg.looks_secret(c)]
check(not missed, "every room code is seen")
fine = ["North plots 2026-12-25", "MyProjectMapVersion2Final2026", "مخطط الأراضي الشمالية", "Ahmed +966 50 123 4567",
        "biruni-map-1a2b3c4d.bmap", "Parcels_Block_12_final_v3 (copy)"]
for t in fine:
    if lg.looks_secret(t) or lg.looks_secret("C:\\Users\\x\\Documents\\" + t, "path"):
        check(False, f"an ordinary name is refused: {t!r}")
L = lg.Ledger(Settings())
L.add({"kind": "pubdash", "title": "d", "ref": pack.new_id(), "who_can": "link"})
L.add(line(path="G:\\My Drive\\biruni-room-0123456789abcdef", ref="d_1a2b3c4d"))
check(len(L.lines()) == 2, "ordinary names, ids and folders are kept")

# ---- the project file cannot put rows in -----------------------------------------------------------------------------
prj = QgsProject.instance()
prj.writeEntry("Biruni", "/sharing/ledger", json.dumps([{**{k: "x" for k in lg.FIELDS}}]))
prj.writeEntry("biruni", "/sharing/ledger", "[]")
prj.setFileName(os.path.join(WORK, "evil.qgz"))
prj.write()
prj.clear()
prj.read(os.path.join(WORK, "evil.qgz"))
QgsSettings().remove(lg.SETTING)
check(lg.Ledger().lines() == [], "a received project adds nothing")

# ---- two windows of Biruni writing at the same time (real QgsSettings, two processes) ---------------------------------
CHILD = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
from qgis.core import QgsApplication
app = QgsApplication([], False); app.initQgis()
from qgis.PyQt.QtCore import QCoreApplication
QCoreApplication.setOrganizationName(sys.argv[4]); QCoreApplication.setApplicationName(sys.argv[5])
from biruni.sharing_ui.ledger import Ledger
for i in range(int(sys.argv[3])):
    Ledger().add({"kind": "web_map", "title": "t", "path": "D:\\%s\\%d.html" % (sys.argv[2], i)})
os._exit(0)
'''
child = os.path.join(WORK, "child.py")
open(child, "w", encoding="utf-8").write(CHILD)
QgsSettings().remove(lg.SETTING)
QgsSettings().sync()
N = 40
plugins = os.path.join(HERE, "..", "app", "plugins")
procs = [subprocess.Popen([sys.executable if os.path.basename(sys.executable).lower().startswith("python") else "python",
                           child, plugins, name, str(N),
                           QCoreApplication.organizationName(), QCoreApplication.applicationName()], stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for name in "AB"]
outs = [p.communicate(timeout=200)[0] for p in procs]
check(all(p.returncode == 0 for p in procs), f"both writers ended well {[o[-300:] for o in outs if o]}")
rows = lg.Ledger().lines()
check(len(rows) == 2 * N, f"two windows, {N} lines each: {len(rows)} kept")
name = QgsSettings().fileName() + ".sharing-lock"
check(not os.path.exists(name), "no lock file is left")
open(name, "w").close()
os.utime(name, (1, 1))
lg.Ledger().add(line(path="after-crash"))
check(not os.path.exists(name), "a lock left by a crash is removed")
# ---- a profile nothing was ever saved in: its folder does not exist yet, and both start at the same moment -------------
FRESH = r'''
import os, sys, time
sys.path.insert(0, sys.argv[1])
from qgis.core import QgsApplication
app = QgsApplication([], False); app.initQgis()
from qgis.PyQt.QtCore import QCoreApplication
QCoreApplication.setOrganizationName("fresh"); QCoreApplication.setApplicationName("fresh")
from biruni.sharing_ui import ledger
held = []
enter = ledger._Lock.__enter__
def counting(self):
    enter(self); held.append(self.held); return self
ledger._Lock.__enter__ = counting
while time.time() < float(sys.argv[4]):
    pass
for i in range(int(sys.argv[3])):
    ledger.Ledger().add({"kind": "web_map", "title": "t", "path": "D:\\%s\\%d.html" % (sys.argv[2], i)})
print(held.count(False), len(ledger.Ledger().lines()), flush=True)
os._exit(0)
'''
fresh = os.path.join(WORK, "fresh.py")
open(fresh, "w", encoding="utf-8").write(FRESH)
env = dict(os.environ, QGIS_CUSTOM_CONFIG_PATH=os.path.join(WORK, "never-used"))
start = str(time.time() + 10)
PY = sys.executable if os.path.basename(sys.executable).lower().startswith("python") else "python"
procs = [subprocess.Popen([PY, fresh, plugins, name, str(N), start], env=env, stdout=subprocess.PIPE, text=True)
         for name in "AB"]
outs = [p.communicate(timeout=200)[0].split() for p in procs]
check(all(o and o[0] == "0" for o in outs), f"every write of a first run was locked: {outs}")
last = subprocess.run([PY, fresh, plugins, "C", "0", "0"], env=env, stdout=subprocess.PIPE, text=True, timeout=200).stdout
check(last.split()[1:] == [str(2 * N)], f"first run, two windows: {last.split()} kept")

finish()
