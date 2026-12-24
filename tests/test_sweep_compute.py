r"""Team computing: a network hiccup does not abandon the room, a busy computer stays listed, turning sharing off
does not freeze the window, a custom coordinate system reaches the result, and the messages are translated.

Run:  engine\bin\python-qgis.bat tests\test_sweep_compute.py
"""
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsVectorLayer  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.team_compute import jobs, owner, ui, worker  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()

TILES = [{"tid": f"v{i}", "data": {"crs": QgsCoordinateReferenceSystem("EPSG:32638").toWkt(), "feats": [], "owned": [],
                                   "core": [i, 0, i + 1, 1]}} for i in range(6)]


def compute_here(task, params, data, **_kw):
    time.sleep(0.02)
    return {"overlaps": [], "gaps": []}


class Flaky:
    """A board that loses some messages: ``fail`` {path: [before|after, ...]}, "after" = applied, answer lost."""

    def __init__(self, fail):
        self.board = jobs.Board()
        self.fail = fail
        self.calls = []
        self.me = {"id": "me", "name": "me"}

    def call(self, path, obj):
        self.calls.append(path)
        how = self.fail.get(path, [])
        kind = how.pop(0) if how else ""
        if kind == "before":
            raise OSError("network")
        status, out = self.board.route(path, obj, self.me)
        if kind == "after":
            raise OSError("network")
        if status != 200:
            raise jobs.JobError(out.get("error", "refused"))
        return out


def run(link, **kw):
    o = owner.Owner(link, "overlapsgaps", {}, TILES, {}, run=compute_here, me="me", poll=0.02,
                    retry_waits=(0.01, 0.01), **kw)
    o.start()
    return o, o.wait(20)


# ---- L30-10 -------------------------------------------------------------------------------------------------------
link = Flaky({"work_take": ["before"], "work_post": ["after"], "work_claim": ["after"]})
o, ok = run(link)
check(ok and not o.error and len(o.accepted) == 6, f"the job finishes through hiccups ({o.error}, {len(o.accepted)})")
check(not o.offline, "one lost message does not abandon the room")
check("work_end" in link.calls and not link.board.jobs, "and the board is told the job ended")
link = Flaky({"work_take": ["before"] * 3, "work_claim": []})
o, ok = run(link)
check(ok and len(o.accepted) == 6 and o.offline, "a host that stays silent: the job finishes here")
check("work_end" in link.calls and not link.board.jobs, "work_end is still tried after giving up")
check(any("did not get through" in t for _, t in o.log), "and the log says so")

# an answer from a worker that was taken from the board but never reached the owner
link = Flaky({})
o = owner.Owner(link, "overlapsgaps", {}, TILES[:1], {}, run=compute_here, me="me", poll=0.02, retry_waits=(0.01,))
o._post()
peer = {"id": "peer", "name": "peer", "rights": {}}
got = link.board.route("work_get", {}, peer)[1]
link.board.route("work_put", {"job": o.job, "oid": got["oid"], "error": "x"}, peer)
link.board.route("work_take", {"job": o.job}, link.me)        # the answer that got lost
for _ in range(100):
    o._turn()
    if o.accepted:
        break
    time.sleep(0.02)
check(len(o.accepted) == 1, "a lost answer is noticed and the tile computed here")

# ---- L30-11 -------------------------------------------------------------------------------------------------------
board = jobs.Board()
jobs.SEEN, seen_was = 1, jobs.SEEN
worker.HEARTBEAT, beat_was = 0.2, getattr(worker, "HEARTBEAT", 5.0)


class Direct:
    def __init__(self, me):
        self.me = me

    def call(self, path, obj):
        status, out = board.route(path, obj, self.me)
        if status != 200:
            raise jobs.JobError(out.get("error", "refused"))
        return out


board.route("work_post", {"job": "j", "task": "overlapsgaps", "params": {}, "tiles": TILES[:2]}, {"id": "boss"})
release = threading.Event()


def slow(task, params, data, **_kw):
    release.wait(15)
    return {"overlaps": [], "gaps": []}


w = worker.Worker(lambda: Direct({"id": "w1", "name": "busy one"}), {"id": "w1", "seed": "11" * 32}, "light", run=slow)
w.start()
time.sleep(2.5)
names = [x["name"] for x in board._workers()]
check(names == ["busy one"], f"a busy computer stays in the list: {names}")
release.set()
w.stop(wait=5)

# a computer that said it beats and then vanished gives its tiles back early
o = owner.Owner(Direct({"id": "boss"}), "overlapsgaps", {}, TILES[:1], {}, run=compute_here, me="boss", poll=0.02)
o._post()
board.route("work_get", {}, {"id": "w2", "name": "gone"})
board.route("work_alive", {"busy": 1}, {"id": "w2", "name": "gone"})
o._turn()
for _ in range(150):
    o._turn()
    if o.accepted:
        break
    time.sleep(0.02)
check(len(o.accepted) == 1, "its tile is computed here long before the 10 minute limit")
jobs.SEEN, worker.HEARTBEAT = seen_was, beat_was

# ---- L30-18 -------------------------------------------------------------------------------------------------------
child = subprocess.Popen([worker.python_exe(), "-c", "import time; time.sleep(60)"],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
stuck = threading.Event()


class Hangs:
    def call(self, path, obj):
        stuck.wait(8)          # a message to a computer that no longer answers
        return {}


w = worker.Worker(lambda: Hangs(), {"id": "w3", "seed": "11" * 32}, "light")
w.start()
w._started(child)
time.sleep(0.3)
t0 = time.monotonic()
w.stop()
took = time.monotonic() - t0
check(took < 1.0, f"turning sharing off does not wait on the window's thread ({took:.1f} s)")
try:
    child.wait(5)
except subprocess.TimeoutExpired:
    pass
check(child.poll() is not None, "the running tile process is stopped")
child.kill()
stuck.set()

# ---- L30-07 and L30-19 --------------------------------------------------------------------------------------------
local = QgsCoordinateReferenceSystem.fromProj("+proj=tmerc +lat_0=24 +lon_0=46.7 +k=1 +x_0=1000 +y_0=2000 +ellps=WGS84 "
                                              "+units=m +no_defs")
src = QgsVectorLayer("Polygon", "site", "memory")
src.setCrs(local)
QgsProject.instance().addMapLayer(src)


class Job:
    def __init__(self, error=None):
        self.task, self.params, self.result, self.error = "overlapsgaps", {}, {}, error
        self.tiles_state, self.accepted, self.tiles, self.bad = {}, {}, {}, set()
        self.workers, self.by_worker = [], {}
        self.done = threading.Event()
        self.done.set()


plugin = T.make_plugin()
d = ui.RunDialog(plugin)
d.source.addItem("site", src.id())
d.source.setCurrentIndex(d.source.findData(src.id()))
d.layer = src
d.layer_name, d.crs = src.name(), src.crs()
QgsProject.instance().removeMapLayer(src.id())
before = set(QgsProject.instance().mapLayers())
d._finish(Job())
new = [QgsProject.instance().mapLayer(i) for i in set(QgsProject.instance().mapLayers()) - before]
check(len(new) == 2 and all(n.crs() == local for n in new),
      f"the results are in the input's custom system: {[n.crs().authid() for n in new]}")

ui.tr, real_tr = (lambda s: "«" + s + "»"), ui.tr
for why, part in (("cancelled", "«Cancelled»"), ("the board is full", "«The host is holding"),
                  ("Z_FACTOR must be between 0 and 1", "«A value is outside"), ("KeyError: 'x'", "KeyError")):
    d.job = Job(why)
    d._tick()
    check(part in d.status.text() and d.status.text().startswith("«Stopped"), f"{why!r} -> {d.status.text()!r}")
ui.tr = real_tr
raise SystemExit(done())
