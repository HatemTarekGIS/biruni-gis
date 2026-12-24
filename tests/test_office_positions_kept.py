r"""A position is acknowledged only when it is on this computer's disk (review 12-24, F1), and only the phone it names
can speak for it (B2).

1. The ladder: no acknowledgement when the disk refuses; one that was refused is taken when it comes again; envelopes
   that name another member's phone change nothing for that phone.
2. The journal: what was not handled comes back, a torn line swallows nothing, two threads share one file.
3. The office process is killed again and again between receiving and writing, with a phone that deletes what was
   acknowledged: at the end no position is missing and none is there twice (shift files; then the map layer).

Run:  engine\bin\python-qgis.bat tests\test_office_positions_kept.py
"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from biruni.vendor import ensure_vendor  # noqa: E402

ensure_vendor()
from biruni.field_photos.ladder import Ladder  # noqa: E402

DEV = "phoneAAAA1"
SH = "shiftAAAA1"


# ---- the office, in a process of its own ----------------------------------------------------------------------------
def office(folder, key, how):
    """Lines in: sealed envelopes; lines out: "ack <sealed>" or "none". "end" closes it as Biruni does."""
    from biruni.field_photos.server import PhotoServer, all_phone_texts

    done = threading.Event()
    lines = []

    def reader():
        for line in sys.stdin:
            lines.append(line.strip())
        lines.append("end")

    if how == "map":
        from qgis.core import QgsApplication

        app = QgsApplication([], True)
        app.initQgis()
        from office_panel import map_dock
    srv = PhotoServer(os.path.join(folder, "photos"), os.path.join(folder, "cert"), all_phone_texts(), port=0,
                      bind="127.0.0.1")
    if hasattr(srv, "keep_journal"):
        srv.keep_journal()
    srv.set_ladder(key)
    if how == "map":
        dock = map_dock(srv)

        def turn():
            dock._read_events()
            app.processEvents()
    else:
        from biruni.field_photos.shift_tracks import TrackStore

        store = TrackStore(srv.store.folder)

        def turn():
            while not srv.events.empty():
                kind, p = srv.events.get_nowait()
                if kind == "pos":
                    store.add_pos(p)
                    if p.get("jn"):
                        srv.journal.done([p["jn"]],
                                         [store.path(p["id"], time.strftime("%Y-%m-%d", time.gmtime(p["t"] / 1000)))])

    def answers():      # the server's own threads take envelopes while the window does something else
        while not done.is_set():
            if not lines:
                time.sleep(0.001)
                continue
            s = lines.pop(0)
            if s == "end":
                done.set()
                return
            ack = srv.take_env(s, "tunnel")
            print("ack " + ack if ack else "none", flush=True)

    threading.Thread(target=reader, daemon=True).start()
    print("ready", flush=True)
    threading.Thread(target=answers, daemon=True).start()
    while not done.is_set():
        turn()
        time.sleep(0.05)
    if how == "map":
        dock.stop()
        app.processEvents()
    else:
        turn()
        if getattr(srv, "journal", None):
            srv.journal.close()
        srv.stop()
    print("closed", flush=True)
    os._exit(0)


if len(sys.argv) > 1 and sys.argv[1] == "--office":
    office(*sys.argv[2:5])

# ---- the test --------------------------------------------------------------------------------------------------------
from biruni.field_photos import bridge  # noqa: E402
from biruni.field_photos.server import clean_track  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


key = bridge.new_key()
phone = Ladder(key)
NOW = int(time.time() * 1000)


def env(rows, d=DEV, e="ep1", lo=None, **more):
    return phone.seal({"t": "lpos", "v": 1, "d": d, "e": e, "lo": lo if lo is not None else rows[0][0], "bl": len(rows),
                       "b": rows, "n": os.urandom(6).hex(), "ts": int(time.time() * 1000), **more})


def row(q, dev=DEV, sk="", sh=SH, t=None):
    p = {"id": dev, "name": "A", "lat": 24.0 + q * 0.0005, "lon": 46.7, "acc": 5, "t": t or NOW - 9_000_000 + q * 1000,
         "sk": sk}
    if sh:
        p.update(sh=sh, src="web")
    return [q, p]


# ---- 1. the ladder
lad = Ladder(key)
members = {"skA": DEV, "skB": "phoneBBBB1"}


def resolve(p):
    """An office with personal codes: a position without a member's code is nobody's."""
    return dict(p, id=members[p["sk"]]) if p.get("sk") in members else None


def take(s, **k):
    return lad.take(s, "tunnel", clean_track, resolve, mirror_ok=False, **k)


import inspect  # noqa: E402

HAS = "persist" in inspect.signature(Ladder.take).parameters
check(HAS, "the ladder can store before it acknowledges")
if HAS:
    order = []
    sign, lad.sign = lad.sign, lambda text: (order.append("sign"), Ladder.sign(lad, text))[1]
    got, ack = take(env([row(1, sk="skA"), row(2, sk="skA")]), persist=lambda *a: order.append("disk"))
    check(order[0] == "disk" and "sign" in order and lad.open(ack)["upto"] == 2,
          f"disk first, then the signature ({order[:2]})")

    def no_room(*_a):
        raise OSError(28, "No space left on device")

    s3 = env([row(3, sk="skA")])
    got, ack = take(s3, persist=no_room)
    check(got == [] and ack is None, "the disk refused: nothing is acknowledged")
    got, ack = take(s3, persist=lambda *a: None)
    check([p["seq"] for p in got] == [3] and lad.open(ack)["upto"] == 3, "the same envelope again is taken then")
else:
    take(env([row(1, sk="skA"), row(2, sk="skA"), row(3, sk="skA")]))

# other holders of the team's key
take(env([], lo=5000))
take(env([row(6000, dev="phoneBBBB1", sk="skB")], lo=6000))
take(env([row(7000, sk="nobody")], lo=7000))
take(env([[2 ** 60, {"id": DEV}], ["x", 5], [3.5, None], None], lo=8000))
got, ack = take(env([row(q, sk="skA") for q in range(4, 9)]))
check([p["seq"] for p in got] == [4, 5, 6, 7, 8] and ack and lad.open(ack)["upto"] == 8,
      f"the phone's own positions still arrive after others named it ({[p['seq'] for p in got]})")
got, ack = take(env([row(9, dev="phoneBBBB1", sk="skB")], d=DEV))
check(got == [] and ack is None, "another member's envelope cannot stand for this phone")
got, ack = take(env([row(1, dev="phoneBBBB1", sk="skB")], d="phoneBBBB1", e="ep7"))
check(len(got) == 1 and ack, "and is taken under its own")

# a phone that goes to another member: nothing of either is lost
got, ack = take(env([row(9, sk="skA"), row(10, sk="skB")]))
check(len(got) == 2 and lad.open(ack)["upto"] == 10,
      "a phone handed on, with something of both members in one envelope")
got, ack = take(env([row(11, sk="skA")]))
check(got == [] and ack is None, "then it is the second member's")
lad._states[(DEV, "ep1")]["at"] -= 11 * 60_000
got, ack = take(env([row(q, sk="skA") for q in range(5, 12)]))
check([p["seq"] for p in got] == list(range(5, 12)) and lad.open(ack)["upto"] == 11,
      f"after a while without them the first may go on, and none of theirs counts as here ({[p['seq'] for p in got]})")
shared = Ladder(key)
anyone = lambda p: dict(p) if p.get("id") else None  # noqa: E731 - an office with one code for all
shared.take(env([row(500, dev="phoneBBBB1")], e="ep3"), "tunnel", clean_track, anyone)
got, ack = shared.take(env([row(1), row(2)], e="ep3"), "tunnel", clean_track, anyone)
check(len(got) == 2 and shared.open(ack)["upto"] == 2,
      "with one code for all, a phone's own word comes before another's")

# ---- 2. the journal
try:
    from biruni.journal import Journal, append_line
except ImportError:
    Journal = None
check(Journal is not None, "there is a journal")
if Journal is not None:
    jdir = tempfile.mkdtemp(prefix="biruni-journal-")
    jp = os.path.join(jdir, "x.journal")
    j = Journal(jp, head=lambda: {"v": 7})
    a = j.append([{"a": 1}, {"a": 2}, {"a": 3}])
    j.done(a[:1])
    j.settle()
    with open(jp, "ab") as f:
        f.write(b'{"n":9,"r":{"a"')          # torn by a power cut
    j2 = Journal(jp)
    check([r["a"] for _n, r in j2.replay()] == [2, 3], "what was not handled comes back, a torn line does not")
    b = j2.append([{"a": 4}])
    j3 = Journal(jp)
    check([r["a"] for _n, r in j3.replay()] == [2, 3, 4] and b[0] > a[-1], "a line after a torn one is whole")
    j2.done(a + b)
    j2.close()
    j4 = Journal(jp)
    check(j4.replay() == [] and os.path.getsize(jp) < 200,
          f"all handled: the file is small again ({os.path.getsize(jp)})")
    many = []
    ths = [threading.Thread(target=lambda: many.extend(n for _ in range(50) for n in j4.append([{"q": 1}, {"q": 2}])))
           for _ in range(8)]
    began = time.monotonic()
    [t.start() for t in ths]
    [t.join() for t in ths]
    check(len(set(many)) == 800 and len(Journal(jp).replay()) == 800,
          f"eight threads: 800 records, 800 numbers ({time.monotonic() - began:.1f} s for 400 appends)")
    j4.close()
    full = Journal(os.path.join(jdir, "y.journal"), max_waiting=5)
    full.append([{}] * 5)
    try:
        full.append([{}])
        check(False, "a journal has an end")
    except OSError:
        check(True, "a journal has an end: then nothing more is taken")
    full.close()
    lp = os.path.join(jdir, "log.jsonl")
    append_line(lp, {"a": 1})
    with open(lp, "ab") as f:
        f.write(b'{"a": 2, "to')
    append_line(lp, {"a": 3})
    with open(lp, "rb") as f:
        rows_ = f.read().split(b"\n")
    check(json.loads(rows_[0]) == {"a": 1} and json.loads(rows_[2]) == {"a": 3}, "a line after a torn one stands alone")
    shutil.rmtree(jdir, ignore_errors=True)


# ---- 3. the office is killed again and again
class Office:
    def __init__(self, folder, how):
        self.p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--office", folder, key, how],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(os.path.join(folder, "office.log"), "a"), text=True,
                                  encoding="utf-8")
        self.until("ready")

    def until(self, *words):
        for line in self.p.stdout:
            if line.split(" ")[0].strip() in words:
                return line.strip()
        return ""

    def send(self, s):
        self.p.stdin.write(s + "\n")
        self.p.stdin.flush()


def kill_test(how, kills, count, sh):
    folder = tempfile.mkdtemp(prefix="biruni-kill-")
    queue_ = [row(q, sh=sh, t=NOW - 9_000_000 + q * 1000) for q in range(1, count + 1)]
    rnd = random.Random(7)
    o, killed, rounds = Office(folder, how), 0, 0
    while queue_ and rounds < 4000:
        rounds += 1
        batch = queue_[:50] + (queue_[-10:] if len(queue_) > 60 else queue_[50:60])
        o.send(env(batch))
        if killed < kills and rnd.random() < 0.5:
            line = o.until("ack", "none") if rnd.random() < 0.7 else ""       # with the answer, or before it
            time.sleep(rnd.random() * 0.06)
            o.p.kill()
            o.p.wait()
            killed += 1
        else:
            line = o.until("ack", "none")
        if line.startswith("ack "):
            upto = phone.open(line[4:])["upto"]
            queue_ = [r for r in queue_ if r[0] > upto]
        if o.p.poll() is not None:
            o = Office(folder, how)
    o.send("end")
    o.until("closed")
    o.p.wait()
    want = {NOW - 9_000_000 + q * 1000 for q in range(1, count + 1)}
    return folder, killed, len(queue_), want


t0 = time.monotonic()
folder, killed, left, want = kill_test("files", int(os.environ.get("KILLS", 40)), 5000, SH)
have = []
for base, _d, names in os.walk(os.path.join(folder, "photos", "tracks")):
    for n in names:
        if n.endswith(".jsonl"):
            with open(os.path.join(base, n), encoding="utf-8") as f:
                for line in f:
                    try:
                        have.append(json.loads(line)["t"])
                    except ValueError:
                        pass
check(killed >= 2 and not left, f"the office was killed {killed} times while a phone sent 5,000 positions "
      f"({time.monotonic() - t0:.0f} s)")
check(set(have) == want, f"none is missing ({len(want - set(have))} missing of {len(want)})")
check(len(have) == len(set(have)), f"none is there twice ({len(have) - len(set(have))})")
shutil.rmtree(folder, ignore_errors=True)

t0 = time.monotonic()
folder, killed, left, want = kill_test("map", 8, 2500, "")
import sqlite3  # noqa: E402

gpkg = os.path.join(folder, "photos", "field_photos.gpkg")
seen = []
if os.path.exists(gpkg):
    con = sqlite3.connect(gpkg)
    try:
        seen = [r[0] for r in con.execute("select seen from field_team_track")]
    except sqlite3.Error as e:
        print(e)
    con.close()
with open(os.path.join(folder, "office.log"), encoding="utf-8", errors="replace") as f:
    log = f.read()
check("Traceback" not in log and "failed" not in log, f"the office's own log is clean ({log[-1500:]})")
check(killed >= 6 and not left,
      f"the whole panel was killed {killed} times, positions outside a shift ({time.monotonic() - t0:.0f} s)")
check(len(set(seen)) == len(want), f"the map layer misses none ({len(want) - len(set(seen))} missing of {len(want)})")
check(len(seen) == len(set(seen)), f"and has none twice ({len(seen) - len(set(seen))})")
shutil.rmtree(folder, ignore_errors=True)

print("\nFAILED: %d" % len(failures) if failures else "\nALL PASSED", flush=True)
sys.exit(1 if failures else 0)
