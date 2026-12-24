"""A team vault backup comes back (review 12-24, L15-01, 02, 03, 06, 08, 11): waiting shards are sent without being
asked for, data shared with a snapshot under another password is stored again, a large snapshot is cut into packs every
member can take, two files of one name are both kept, a restore never writes over files, and the catalog never shows a
password. Every restore here is from the members' shards only, on a second profile, compared byte for byte. The
vault of 0.6.2 (read from git) restores what this one writes, and this one restores what it wrote.

Run:  engine\\bin\\python-qgis.bat tests\\test_vault_shards.py
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="biruni-vault-shards-")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(TMP, "profile")
os.makedirs(os.environ["QGIS_CUSTOM_CONFIG_PATH"], exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

import numpy as np  # noqa: E402

from biruni import team_vault  # noqa: E402
from biruni.team_vault import core, net, store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def read(path):
    with open(path, "rb") as f:
        return f.read()


def noise(n, seed):
    return np.random.RandomState(seed).randint(0, 256, n, dtype=np.uint8).tobytes()


def tree(folder):
    return {os.path.relpath(os.path.join(d, f), folder).replace("\\", "/"): read(os.path.join(d, f))
            for d, _s, files in os.walk(folder) for f in files}


class Room:
    """A board in memory, keepers that run in their own threads."""

    def __init__(self, name, members=5):
        self.name, self.board, self.keepers = name, net.Board(), {}
        for i in range(1, members + 1):
            self.add(f"m{i}", hashlib.sha256(f"{name}m{i}".encode()).digest())

    def add(self, mid, seed, hold=True, root=None, **kw):
        board, member = self.board, {"id": mid, "name": mid}

        class Link:
            def call(self, path, obj):
                status, res = board.route(path, obj, member)
                if status != 200:
                    raise net.LinkError(res.get("error"))
                return res

        link = Link()
        k = net.Keeper(core.Vault(root or os.path.join(TMP, self.name, mid), seed), lambda: link, name=mid,
                       hold=hold, have_every=0.2, tick=0.02)
        for key, value in kw.items():
            setattr(k, key, value)
        k.start()
        self.keepers[mid] = k
        return k

    def settle(self, owner, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            if not owner.out and not owner.pending and not owner.vault.outbox():
                break
            time.sleep(0.05)
        time.sleep(0.6)

    def lose(self, mid):
        k = self.keepers.pop(mid)
        k.stop()
        k.vault.close()

    def second_pc(self, seed, owner_root):
        """The owner's computer is gone: a new one with the recovery kit, nothing but the members' shards."""
        self.lose("owner")
        shutil.rmtree(owner_root)
        new = self.add("new", seed, hold=False, root=os.path.join(TMP, self.name, "second"))
        time.sleep(0.6)
        net._KEEPER[0] = new
        return new

    def close(self):
        net._KEEPER[0] = None
        for mid in list(self.keepers):
            self.lose(mid)


SEED = hashlib.sha256(b"owner").digest()
work = os.path.join(TMP, "work")
net.LIVE = 3.0

# ---- L15-01: shards that wait are sent by the keeper, and by Repair ----------------------------------------------
survey = os.path.join(work, "survey")
write(os.path.join(survey, "a.bin"), noise(900_000, 1))
room = Room("waiting", 0)
root = os.path.join(TMP, "waiting", "owner")
own = room.add("owner", SEED, hold=False, root=root, place_every=0.5)
r = own.vault.snapshot([survey], "before the team came", 3, 5)
first = own.place()
check(first["waiting"] == 5 and not first["queued"], "with no member in the room the shards wait")
for i in range(1, 6):
    room.add(f"m{i}", hashlib.sha256(f"w{i}".encode()).digest())
end = time.time() + 20
while own.vault.outbox() and time.time() < end:
    time.sleep(0.1)
check(not own.vault.outbox(), "waiting shards go out by themselves once members arrive")
r2_file = write(os.path.join(work, "b.bin"), noise(500_000, 2))
own.place_every = 1e9
own.vault.snapshot([r2_file], "not placed", 3, 5)
net._KEEPER[0] = own
rep = team_vault.repair(timeout=20)
room.settle(own)
check(not own.vault.outbox() and rep.get("queued") == 5, "Repair sends what waits instead of 'nothing to repair' (%s)"
      % rep)
second = room.second_pc(SEED, root)
dest = os.path.join(TMP, "out1")
snap = next(s for s in [r] if s)["snap"]
team_vault.restore(dest, snap, timeout=30)
check(tree(dest) == {"survey/a.bin": read(os.path.join(survey, "a.bin"))}, "... and it restores from shards only")
room.close()

# ---- L15-02: data shared with a snapshot under another password ------------------------------------------------
for case, (pw1, pw2) in enumerate((("سر أول 2026", None), (None, "سر ثان 2026"), ("first-pass", "second-pass"))):
    name = f"pw{case}"
    folder = os.path.join(work, name)
    write(os.path.join(folder, "same.bin"), noise(1_500_000, 3))
    room = Room(name)
    root = os.path.join(TMP, name, "owner")
    own = room.add("owner", SEED, hold=False, root=root)
    time.sleep(0.6)
    a = own.vault.snapshot([folder], "one", 3, 5, password=pw1)
    write(os.path.join(folder, "more.bin"), noise(400_000, 4))
    b = own.vault.snapshot([folder], "two", 3, 5, password=pw2)
    c = own.vault.snapshot([folder], "three", 3, 5, password=pw2)
    check(c["new"] == 0, "data saved under the same password is still stored once")
    want = tree(folder)
    own.place()
    room.settle(own)
    second = room.second_pc(SEED, root)
    dest = os.path.join(TMP, "out-" + name)
    try:
        out = team_vault.restore(dest, b["snap"], password=pw2, timeout=30)
        got = tree(dest)
    except core.VaultError as e:
        got = str(e)
    check(got == {f"{name}/{k}": v for k, v in want.items()},
          "passwords %s then %s: the second restores from shards with its own password"
          % (bool(pw1), bool(pw2)) + ("" if isinstance(got, dict) else f" ({got})"))
    try:
        team_vault.restore(os.path.join(TMP, "newest-" + name), password=pw2, timeout=30)
        ok = True
    except core.VaultError as e:
        ok = str(e)
    check(ok is True, f"the newest snapshot restores although another password's packs are in the room ({ok})")
    room.close()

# ---- L15-03: a snapshot larger than a member takes in one shard ------------------------------------------------
big = write(os.path.join(work, "big", "ortho.bin"), noise(70 << 20, 5))
room = Room("big", 2)
root = os.path.join(TMP, "big", "owner")
own = room.add("owner", SEED, hold=False, root=root)
time.sleep(0.6)
r = own.vault.snapshot([big], "large", 1, 2)
sizes = [os.path.getsize(p) for d in own.vault.outbox().values() for p in d.values()]
check(max(sizes) <= 64 << 20, "no shard is larger than a member accepts (largest %.0f MB)" % (max(sizes) / 1048576))
own.place()
room.settle(own, 90)
check(not own.vault.outbox(), "all of them reach the members")
second = room.second_pc(SEED, root)
dest = os.path.join(TMP, "out-big")
try:
    team_vault.restore(dest, r["snap"], timeout=60)
    ok = tree(dest) == {"ortho.bin": read(big)}
except core.VaultError as e:
    ok = str(e)
check(ok is True, f"a 70 MB file restores from shards only, byte for byte ({ok})")
hl = second.health()
check(len(hl) == 1 and hl[0]["state"] in ("safe", "at risk"), "the new computer lists it once (%d)" % len(hl))
check(not hasattr(core, "shard_cap") or core.shard_cap(5) * 5 <= 64 << 20,
      "five members answering at once stay within what an older version takes")
room.close()

# several packs, and removing one snapshot keeps the other whole
if hasattr(core, "shard_cap"):
    real = core.SHARD_MAX, core.SHARD_FLOOR
    core.SHARD_MAX = core.SHARD_FLOOR = 2 << 20
    v = core.Vault(os.path.join(TMP, "split"), SEED)
    d = os.path.join(work, "split")
    write(os.path.join(d, "x.bin"), noise(9 << 20, 6))
    one = v.snapshot([d], "one", 2, 3)
    write(os.path.join(d, "y.bin"), noise(1 << 20, 7))
    two = v.snapshot([d], "two", 2, 3)
    packs = v.packs_of(one["snap"])
    check(len(packs) > 1, "the snapshot is several packs (%d)" % len(packs))
    gone = v.remove_snapshot(one["snap"])
    check(all(p in v.outbox() for p in packs), "removing it keeps every pack of the group a later snapshot reads")
    found, _bad = core.scan_folders([os.path.join(v.root, "own", "out")])
    core.restore_from(found, two["pack"], os.path.join(TMP, "out-split"))
    check(tree(os.path.join(TMP, "out-split")) == {f"split/{k}": b for k, b in tree(d).items()},
          "and the later one restores")
    v.close()

    # 0.6.2 reads what this version writes
    v = core.Vault(os.path.join(TMP, "compat-new"), SEED)
    w = v.snapshot([d], "new writer", 2, 3, password="old-can-read")
    found, _bad = core.scan_folders([os.path.join(v.root, "own", "out")])
    core.SHARD_MAX, core.SHARD_FLOOR = real
else:
    v, w, found = None, None, None

# ---- the vault of 0.6.2 ----------------------------------------------------------------------------------------
old_dir = os.path.join(TMP, "oldpkg", "oldvault")
os.makedirs(old_dir)
for fn in ("core.py", "rs.py", "shamir.py", "store.py"):
    write(os.path.join(old_dir, fn), subprocess.check_output(
        [shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe", "-C", ROOT, "show", f"2df16af:app/plugins/biruni/team_vault/{fn}"]))
pkg = types.ModuleType("oldvault")
pkg.__path__ = [old_dir]
sys.modules["oldvault"] = pkg
from oldvault import core as old  # noqa: E402

old._crypto = core._crypto
if found:
    snaps = old.snapshots_in(found, "old-can-read")
    newest = snaps[0]
    old.restore_from(found, newest["pack"], os.path.join(TMP, "old-reads"), "old-can-read")
    check(tree(os.path.join(TMP, "old-reads")) == {f"split/{k}": b for k, b in tree(d).items()},
          "0.6.2 restores a snapshot of several packs")
    o = old.Vault(os.path.join(TMP, "old-adopts"), SEED)
    o.adopt(found, "old-can-read")
    s = o.snapshots()
    check(len(s) == 1 and set(o.packs_of(s[0]["id"])) == set(found), "0.6.2 lists it once, with all its packs")
    o.close()
    v.close()

ov = old.Vault(os.path.join(TMP, "old-writes"), SEED)
d = os.path.join(work, "oldw")
write(os.path.join(d, "p.bin"), noise(800_000, 8))
o1 = ov.snapshot([d], "locked", 2, 3, password="old-secret")
write(os.path.join(d, "q.bin"), noise(300_000, 9))
o2 = ov.snapshot([d], "open", 2, 3)                      # 0.6.2 reuses the locked pack: the L15-02 data as it is
found, _bad = core.scan_folders([os.path.join(ov.root, "own", "out")])
want = {f"oldw/{k}": b for k, b in tree(d).items()}
core.restore_from(found, o1["pack"], os.path.join(TMP, "old-1"), "old-secret")
check(tree(os.path.join(TMP, "old-1")) == {"oldw/p.bin": want["oldw/p.bin"]}, "a 0.6.2 snapshot restores")
try:
    core.restore_from(found, o2["pack"], os.path.join(TMP, "old-2"), None)
    why = "restored"
except core.VaultError as e:
    why = type(e).__name__
check(why == "OtherPassword", f"a mixed 0.6.2 snapshot says it needs the earlier password ({why})")
try:
    core.restore_from(found, o2["pack"], os.path.join(TMP, "old-3"), [None, "old-secret"])
    ok = tree(os.path.join(TMP, "old-3")) == want
except core.VaultError as e:
    ok = str(e)
check(ok is True, f"... and restores when it is given ({ok})")
names = [s["label"] for s in core.snapshots_in(found, "old-secret")]
check(sorted(names) == ["locked", "open"], f"both 0.6.2 snapshots are listed ({names})")
shutil.copytree(os.path.join(TMP, "old-writes", "own", "out"), os.path.join(TMP, "old-usb"))
# the new version on the old vault: it does not build on data under the other password
nv = core.Vault(os.path.join(TMP, "old-writes"), SEED)
n3 = nv.snapshot([d], "after update", 2, 3)
deps = nv.packs_of(n3["snap"])[1:]
check(o1["pack"] not in deps, "after the update a snapshot without a password does not lean on a locked pack")
nv.close()
ov.close()

# the window asks for the earlier password and then restores
from qgis.PyQt.QtWidgets import QInputDialog  # noqa: E402

from biruni.team_vault import ui  # noqa: E402

usb = os.path.join(TMP, "old-usb")
asked = []
QInputDialog.getText = staticmethod(lambda *a, **k: (asked.append(a[2]) or "old-secret", True))
win = ui.open_dialog(None, show=False)
win._restore(os.path.join(TMP, "from-window"), None, [], [usb])
end = time.time() + 30
while time.time() < end and not (asked and win.job.done and not win.timer.isActive()):
    app.processEvents()
    time.sleep(0.05)
check(len(asked) == 1 and tree(os.path.join(TMP, "from-window")) == want and "Restored" in win.status.text(),
      "the window asks for the earlier password and restores (%s)" % win.status.text()[:120])
win.close()

# ---- L15-06: two files of one kept name ------------------------------------------------------------------------
x, y = os.path.join(work, "x"), os.path.join(work, "y")
write(os.path.join(x, "data.csv"), b"first")
write(os.path.join(y, "data.csv"), b"second")
write(os.path.join(x, "Plan", "p.txt"), b"one")
write(os.path.join(y, "plan", "p.txt"), b"two")
paths = [os.path.join(x, "data.csv"), os.path.join(y, "data.csv"), os.path.join(x, "Plan"), os.path.join(y, "plan"),
         os.path.join(x, "data.csv")]
kept = store.walk(paths)
check(len(kept) == 4 and len({r.casefold() for _f, r in kept}) == 4,
      "files and folders of one name are all kept, the same one once (%s)" % [r for _f, r in kept])
v = core.Vault(os.path.join(TMP, "names"), SEED)
s = v.snapshot(paths, "names", 1, 1)
v.restore_local(s["snap"], os.path.join(TMP, "out-names"))
check(sorted(tree(os.path.join(TMP, "out-names")).values()) == [b"first", b"one", b"second", b"two"],
      "... and come back")

# ---- L15-11: a restore never writes over files -----------------------------------------------------------------
home = os.path.join(TMP, "home")
write(os.path.join(home, "data.csv"), b"today's work")
res = v.restore_local(s["snap"], home)
check(read(os.path.join(home, "data.csv")) == b"today's work", "a file in the chosen folder is not written over")
folder = res.get("folder") or home
check(folder != home and os.path.dirname(folder) == home and read(os.path.join(folder, "data.csv")) == b"first",
      "the snapshot goes into a new folder inside it (%s)" % os.path.basename(folder))
again = v.restore_local(s["snap"], home)
check((again.get("folder") or home) != folder, "a second restore takes another folder")
write(os.path.join(TMP, "walhome", "data.csv-wal"), b"stray")
res = v.restore_local(s["snap"], os.path.join(TMP, "walhome"))
check(res.get("folder") != os.path.join(TMP, "walhome"), "a leftover -wal is never put beside a restored file")
v.close()

# ---- L15-08: a saved password is never shown -------------------------------------------------------------------
from biruni.vault import catalog, dock, preview  # noqa: E402

uri = "dbname='gis' host=db port=5432 user='u' password='s3cret' table=\"public\".\"roads\" (geom)"
e = catalog.Entry("item", "db:1", "roads", "vector", uri=uri, layer_type="vector", provider="postgres")
tip = dock.ResultDelegate.tip_text(None, e) if hasattr(dock, "ResultDelegate") else None
if tip is None:
    cls = next(c for c in vars(dock).values() if isinstance(c, type) and "tip_text" in vars(c))
    tip = cls.tip_text(None, e)
rows = repr(preview.info_rows(e, {})) if hasattr(preview, "info_rows") else ""
check("s3cret" not in tip and "roads" in tip, "the tooltip of a database table holds no password")
check("s3cret" not in e.shown_uri and e.uri == uri, "what is shown is cleaned, what loads the layer is kept")

shutil.rmtree(TMP, ignore_errors=True)
print("ALL PASSED" if not failures else f"{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
