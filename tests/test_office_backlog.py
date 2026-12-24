r"""The panel while thousands of positions arrive at once (review 12-24, F4), and when the disk takes nothing (F3).

1. 10,000 positions of 40 phones: the window never stands still for long, all are written, the points show the newest.
2. A disk that refuses: the positions stay in the journal, the panel says so in words, and all is written afterwards.
3. A full drive: said in the panel, in the answer to the phone and in `ping`; cleared when there is room again.

Run:  engine\bin\python-qgis.bat tests\test_office_backlog.py
"""
import http.client
import os
import shutil
import ssl
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtCore import QEventLoop, Qt, QTimer  # noqa: E402

from biruni.field_photos import bridge  # noqa: E402
from biruni.field_photos import dock as fd  # noqa: E402
from biruni.field_photos.server import PhotoServer, all_phone_texts, clean_track  # noqa: E402
from office_panel import map_dock  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni-backlog-")
srv = PhotoServer(os.path.join(work, "photos"), os.path.join(work, "cert"), all_phone_texts(), port=0, bind="127.0.0.1")
if hasattr(srv, "keep_journal"):
    srv.keep_journal()
key = bridge.new_key()
srv.set_ladder(key)
d = map_dock(srv)
said = []
d._say = lambda text, *a: said.append(text)
d._notify = lambda text, *a: said.append(text)
NOW = int(time.time() * 1000)


def send(phone, first, n, sh):
    rows = [[q, {"id": f"phone{phone:05d}", "name": f"P{phone}", "lat": 24 + phone / 100 + q * 4e-4, "lon": 46.7,
                 "acc": 5,
                 "t": NOW - 5_000_000 + q * 1000, **({"sh": f"shift{phone:05d}", "src": "web"} if sh else {})}]
            for q in range(first, first + n)]
    return srv.take_env(srv.ladder.seal({"t": "lpos", "v": 1, "d": f"phone{phone:05d}", "e": "ep1", "lo": first,
                                         "bl": n,
                                         "b": rows, "n": os.urandom(6).hex(), "ts": int(time.time() * 1000)}), "tunnel")


def turns(until, seconds):
    """The event loop as in the program, and the longest time a 5 ms heartbeat had to wait."""
    loop, beat, poll = QEventLoop(), QTimer(), QTimer()
    state = {"worst": 0.0, "last": time.perf_counter(), "ends": time.monotonic() + seconds, "n": 0}

    def tick():
        now = time.perf_counter()
        state["worst"], state["last"] = max(state["worst"], now - state["last"]), now
        state["n"] += 1
        if state["n"] % 20 == 0 and (until() or time.monotonic() > state["ends"]):
            loop.quit()
        state["last"] = time.perf_counter()

    beat.setTimerType(Qt.TimerType.PreciseTimer)
    beat.timeout.connect(tick)
    poll.timeout.connect(d._read_events)
    beat.start(5)
    poll.start(400)
    loop.exec()
    beat.stop()
    poll.stop()
    return state["worst"]


def on_disk():
    n = 0
    for base, _d, names in os.walk(os.path.join(work, "photos", "tracks")):
        for name in names:
            if name.endswith(".jsonl"):
                with open(os.path.join(base, name), "rb") as f:
                    n += f.read().count(b"\n")
    return n


# ---- 1. ten thousand at once: 20 phones in a shift, 20 outside one
t0 = time.monotonic()
acks = sum(bool(send(p, first, 50, p < 20)) for first in range(1, 251, 50) for p in range(40))
print(f"     {acks * 50} positions acknowledged in {time.monotonic() - t0:.1f} s")
worst = turns(lambda: srv.events.empty() and not getattr(d, "_backlog", ()) and on_disk() >= 5000
              and not getattr(d, "_shift_dirty", None), 120)
print(f"     written in {time.monotonic() - t0:.1f} s")
check(worst < 1.5, f"the window never stood still for long ({worst:.2f} s)")
check(on_disk() == 5000, f"every position of a shift is in its file ({on_disk()})")
track = d.team_track
check(track.featureCount() == 10_000, f"every position is on the map's track ({track.featureCount()})")
pts = {f["device"]: f.geometry().asPoint().y() for f in d.team_live.getFeatures()}
check(len(pts) == 40 and all(abs(y - (24 + int(k[5:]) / 100 + 250 * 0.0004)) < 1e-6 for k, y in pts.items()),
      "each phone stands at its newest position")
check(len([s for s in said if "joined" in s]) <= 2, f"forty phones: a word or two, not forty messages ({len(said)})")

# ---- 2. the disk refuses for a while
HAS = hasattr(d, "disk_note")
check(HAS, "the panel has a place to say it")
if HAS:
    fd.RETRY_S = 0.3
    srv.journal.settle()
    left = srv.journal.waiting
    from biruni.field_photos import shift_tracks

    real = shift_tracks.TrackStore._append

    def refuse(*_a, **_k):
        raise OSError(28, "No space left on device")

    shift_tracks.TrackStore._append = refuse
    ok = bool(send(3, 251, 20, True))
    d._disk_at = 0.0
    turns(lambda: not d.disk_note.isHidden(), 5)
    text = d.disk_note.text()
    srv.journal.settle()
    check(ok and left == 0 and srv.journal.waiting == 20 and on_disk() == 5000,
          "what the disk refused waits in the journal")
    check(not d.disk_note.isHidden() and "No space" in text and "tried" in text, f"and the panel says so ({text})")
    shift_tracks.TrackStore._append = real

    def over():
        d._disk_at = 0.0
        return on_disk() == 5020 and d.disk_note.isHidden()

    turns(over, 10)
    srv.journal.settle()
    check(on_disk() == 5020 and srv.journal.waiting == 0 and d.disk_note.isHidden(),
          "afterwards all is written, the word is gone")

    # ---- 3. the drive is full
    real_room, srv.store.has_room = srv.store.has_room, lambda need: False
    real_usage = shutil.disk_usage
    shutil.disk_usage = lambda p: type("U", (), {"free": 300 * 1024 ** 2, "total": 1, "used": 1})()

    def ask(method, path, body=None):
        c = http.client.HTTPSConnection("127.0.0.1", srv.httpd.server_address[1],
                                        context=ssl._create_unverified_context(),
                                        timeout=10)
        c.request(method, f"/{srv.token}/{path}", body)
        r = c.getresponse()
        return r.status, r.read()

    code, body = ask("POST", "photo?m=%7B%7D", b"\xff\xd8\xff\xe0" + b"x" * 500)
    check(code == 507 and b'"full"' in body, f"the phone is told to keep it ({code} {body})")
    check(b'"full": 1' in ask("GET", "ping")[1], "ping says so before a phone sends")
    turns(lambda: not d.disk_note.isHidden(), 5)
    check("0.3" in d.disk_note.text() and "stay on the phones" in d.disk_note.text(),
          f"the panel says it ({d.disk_note.text()})")
    ok = bool(send(3, 271, 5, True))
    check(ok, "positions, which need little room, are still taken")
    srv.store.has_room, shutil.disk_usage = real_room, real_usage
    srv._full_at = -1e9
    check(b'"full"' not in ask("GET", "ping")[1], "ping no longer says so when there is room")
    d._disk_at = 0.0
    turns(lambda: d.disk_note.isHidden(), 5)
    check(d.disk_note.isHidden(), "nor does the panel")

    # the journal itself cannot be written: no phone hears "received"
    def no(*_a):
        raise OSError(28, "No space left on device")

    srv.journal.append, keep = no, srv.journal.append
    got = send(3, 276, 5, True)
    lan = clean_track({"id": "phone00003", "lat": 24.5, "lon": 46.7, "t": NOW})
    code, body = ask("POST", "pos", b'{"id":"phone00003","lat":24.5,"lon":46.7,"t":%d}' % NOW)
    check(got is None and lan and code == 507,
          f"positions the disk refuses are not acknowledged on any way ({got} {code})")
    d._disk_at = 0.0
    turns(lambda: not d.disk_note.isHidden(), 5)
    check("photo folder" in d.disk_note.text(), f"and the panel names the folder ({d.disk_note.text()})")
    srv.journal.append = keep
    check(bool(send(3, 276, 5, True)), "they are taken when they come again")

d.stop()
QgsProject.instance().clear()
shutil.rmtree(work, ignore_errors=True)
print("\nFAILED: %d" % len(failures) if failures else "\nALL PASSED", flush=True)
os._exit(1 if failures else 0)
