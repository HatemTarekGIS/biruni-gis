r"""JobRunner and the field workers.

* ten submits in the debounce window make one run, and only the last one's result arrives;
* cancel is seen by the work within 100 ms; a stale generation is dropped;
* removing the layer mid-run ends cleanly with one ``failed``; the snapshot does not need the layer;
* a failing work gives ``failed`` and never raises; progress is at most ten per second;
* 50 runs with a garbage collection between them leave no task alive;
* distinct_counts, number_summary and field_profile give the right numbers, also through the runner.

Run:  engine\bin\python-qgis.bat tests\test_kit_jobs.py
"""
import gc
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")
from qgis.core import QgsApplication, QgsFeedback, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QObject  # noqa: E402

from biruni.ui_kit import jobs, sources, stats  # noqa: E402

check, done = testing.checker()


class Sink(QObject):
    def __init__(self):
        super().__init__()
        self.done, self.failed, self.progress = [], [], []

    def on_done(self, gen, result):
        self.done.append((gen, result))

    def on_failed(self, gen, text):
        self.failed.append((gen, text))

    def on_progress(self, gen, value):
        self.progress.append((gen, value, time.monotonic()))

    def reset(self):
        self.done.clear()
        self.failed.clear()
        self.progress.clear()


def make(debounce=40):
    parent = QObject()
    runner = jobs.JobRunner(parent, debounce_ms=debounce)
    sink = Sink()
    runner.done.connect(sink.on_done)
    runner.failed.connect(sink.on_failed)
    runner.progress.connect(sink.on_progress)
    return parent, runner, sink


def wait_for(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        testing.pump(5)
        if cond():
            return True
    return False


RUNS = []


def work_count(args, feedback):
    RUNS.append(args)
    return args


# ---- debounce ------------------------------------------------------------------------------------------------
parent, runner, sink = make(60)
gens = [runner.submit(work_count, i) for i in range(10)]
check(gens == sorted(gens) and len(set(gens)) == 10 and runner.busy(), "10 submits give 10 increasing generation numbers; busy")
ok = wait_for(lambda: sink.done)
testing.pump(150)
check(ok and len(RUNS) == 1 and RUNS == [9], f"10 submits inside the window make one run, with the last arguments {RUNS}")
check(len(sink.done) == 1 and sink.done[0] == (gens[-1], 9), f"one done, for the last generation {sink.done}")
check(not runner.busy() and runner.running() == 0, "idle after the result")

# ---- cancel within 100 ms ------------------------------------------------------------------------------------
STATE = {}


def work_wait(args, feedback):
    STATE["started"] = time.monotonic()
    while not feedback.isCanceled():
        time.sleep(0.002)
        if time.monotonic() - STATE["started"] > 5:
            break
    STATE["noticed"] = time.monotonic()
    return "late"


sink.reset()
runner.submit(work_wait)
check(wait_for(lambda: "started" in STATE), "the work started")
t0 = time.monotonic()
runner.cancel()
check(wait_for(lambda: "noticed" in STATE), "the work saw the cancel")
took = STATE["noticed"] - t0
check(took < 0.1, f"cancel seen within 100 ms ({took * 1000:.0f} ms)")
testing.pump(200)
check(not sink.done and not sink.failed and not runner.busy(), "a cancelled run gives neither done nor failed")
check(wait_for(lambda: runner.running() == 0), "the cancelled task has finished")

# ---- stale generation ----------------------------------------------------------------------------------------
STATE.clear()


def work_slow(args, feedback):
    end = time.monotonic() + 0.25
    while time.monotonic() < end and not feedback.isCanceled():
        time.sleep(0.005)
    return args


sink.reset()
parent2, fast, sink2 = make(0)
a = fast.submit(work_slow, "A")
testing.pump(80)
b = fast.submit(work_slow, "B")
ok = wait_for(lambda: sink2.done)
testing.pump(400)
check(ok and sink2.done == [(b, "B")] and a != b, f"a result of an older generation is dropped: {sink2.done}")
fast.teardown()

# ---- failing work --------------------------------------------------------------------------------------------


def work_fail(args, feedback):
    raise ValueError("boom")


sink.reset()
g = runner.submit(work_fail)
check(wait_for(lambda: sink.failed), "a failing work ends with failed")
check(sink.failed[0][0] == g and "ValueError" in sink.failed[0][1] and "boom" in sink.failed[0][1] and not sink.done, f"{sink.failed}")
check(not runner.busy(), "not busy after a failure")

# ---- progress ------------------------------------------------------------------------------------------------


def work_progress(args, feedback):
    for i in range(100):
        feedback.setProgress(i + 1)
        time.sleep(0.005)
    return "ok"


sink.reset()
runner.submit(work_progress)
check(wait_for(lambda: sink.done, 5), "work with progress finished")
testing.pump(50)
span = (sink.progress[-1][2] - sink.progress[0][2]) if len(sink.progress) > 1 else 1.0
rate = (len(sink.progress) - 1) / max(span, 0.2)
check(len(sink.progress) >= 2 and rate <= 11, f"progress at most ten a second ({len(sink.progress)} signals, {rate:.1f}/s)")
check(all(0.0 <= p[1] <= 1.0 for p in sink.progress), "progress is a fraction")

# ---- layer removed mid-run -----------------------------------------------------------------------------------
layer = testing.make_layer("point", 2000)
QgsProject.instance().addMapLayer(layer)
lid = layer.id()
snap = sources.snapshot(layer)
STATE.clear()


def work_scan(args, feedback):
    STATE["go"] = True
    n = 0
    end = time.monotonic() + 3
    while time.monotonic() < end and not feedback.isCanceled():
        for f in args["snap"].source.getFeatures():
            n += 1
        STATE["rounds"] = STATE.get("rounds", 0) + 1
    STATE["stopped"] = True
    return n


sink.reset()
g = runner.submit(work_scan, {"snap": snap}, layer_ids=(lid,))
check(wait_for(lambda: STATE.get("rounds", 0) >= 2), "the worker is reading the snapshot")
del layer
QgsProject.instance().removeMapLayer(lid)
check(wait_for(lambda: sink.failed), "removing the layer gives failed")
check(sink.failed == [(g, "The layer is no longer in the map")] and not sink.done, f"exactly one failed, no done {sink.failed}")
check(wait_for(lambda: STATE.get("stopped")), "the worker stopped (cancelled) and did not crash")
check(wait_for(lambda: runner.running() == 0) and not runner.busy(), "the task finished, runner idle")
testing.gc_storm()

# a layer that is not one of the job's layers does nothing
other = testing.make_layer("point", 10)
QgsProject.instance().addMapLayer(other)
sink.reset()
g = runner.submit(work_slow, "x", layer_ids=("some-other-layer",))
testing.pump(80)
QgsProject.instance().removeMapLayer(other.id())
check(wait_for(lambda: sink.done) and not sink.failed, "removing another layer does not touch the run")

# ---- 50 runs with collections --------------------------------------------------------------------------------
parent3, quick, sink3 = make(0)


def work_quick(args, feedback):
    return args * 2


good = 0
for i in range(50):
    g = quick.submit(work_quick, i)
    if wait_for(lambda: sink3.done and sink3.done[-1][0] == g, 3):
        good += 1 if sink3.done[-1][1] == i * 2 else 0
    gc.collect()
check(good == 50, f"50 runs with a collection between them all gave the right result ({good})")
wait_for(lambda: quick.running() == 0)
testing.gc_storm()
manager_tasks = QgsApplication.taskManager().tasks()
alive_tasks = [o for o in gc.get_objects() if type(o).__name__ == "_Task"]
check(quick.running() == 0 and not jobs._KEEP, "no task is held by the runner or the module")
check(len(manager_tasks) == 0, f"the task manager has no task left ({len(manager_tasks)})")
check(len(alive_tasks) == 0, f"no _Task object is alive in Python ({len(alive_tasks)})")

# ---- teardown ------------------------------------------------------------------------------------------------
parent4, last, sink4 = make(30)
last.submit(work_count, "never")
last.teardown()
testing.pump(150)
check(not sink4.done and not last.busy(), "teardown: a pending submit never runs")
g = last.submit(work_count, "after")
testing.pump(150)
check(not sink4.done, "teardown: a submit after it is ignored")
parent5, mid, sink5 = make(0)
mid.submit(work_wait)
STATE.clear()
check(wait_for(lambda: "started" in STATE), "a run is going")
mid.teardown()
check(wait_for(lambda: "noticed" in STATE), "teardown cancels the running work")
testing.pump(100)
check(not sink5.done and not sink5.failed, "teardown: no signal after it")
check(wait_for(lambda: mid.running() == 0), "the task finished after teardown")

# ---- the field workers ---------------------------------------------------------------------------------------
points = testing.make_layer("point", 7000)
sn = sources.snapshot(points)
check(sn.count == 7000 and sn.geometry_kind == "point" and sn.field_names() == ["id", "name", "use", "area", "built"],
      f"snapshot: count, kind and fields {sn.field_names()}")
check([sn.kind(n) for n in sn.field_names()] == ["int", "text", "text", "float", "date"], f"field kinds {[sn.kind(n) for n in sn.field_names()]}")
fb = QgsFeedback()
r = stats.distinct_counts({"snap": sn, "field": "use", "limit": 3}, fb)
top = dict(r["values"])
check(len(r["values"]) == 3 and r["distinct"] == 6 and not r["partial"] and r["nulls"] == 0 and r["scanned"] == 7000, f"distinct_counts: {r['values']} distinct {r['distinct']}")
check(r["values"][0] == ("residential", 2000) and top.get("commercial") == 1000, "distinct_counts: most frequent first, right counts")
r = stats.distinct_counts({"snap": sn, "field": "use", "max_features": 1500}, fb)
check(r["partial"] and sum(c for _t, c in r["values"]) <= 1500, f"distinct_counts: stops at its limit and says so (scanned {r['scanned']})")
r = stats.distinct_counts({"snap": sn, "field": "built", "limit": 5}, fb)
check(len(r["values"][0][0]) == 10 and r["values"][0][0][4] == "-", f"distinct_counts: dates as text {r['values'][0]}")
s = stats.number_summary({"snap": sn, "field": "area"}, fb)
check(len(s["bins"]) == 24 and sum(s["bins"]) == 7000 and 0 <= s["min"] < 5 and 1990 < s["max"] <= 2000 and 900 < s["mean"] < 1100, f"number_summary: min {s['min']:.1f} max {s['max']:.1f} mean {s['mean']:.1f}")
check(max(s["bins"]) < 7000 * 0.08 and min(s["bins"]) > 7000 * 0.02, "number_summary: an even spread gives even bins")
s = stats.number_summary({"snap": sn, "field": "id", "max_features": 100}, fb)
check(s["partial"] and s["count"] <= 100 and s["max"] <= 101, "number_summary: limit and partial")
prof = stats.field_profile({"snap": sn}, fb)
check(prof["id"]["unique"] and prof["id"]["numeric"] and prof["id"]["capped"], f"field_profile: id is unique and numeric (and capped at 5,000 values) {prof['id']}")
check(prof["use"]["distinct"] == 6 and not prof["use"]["unique"] and not prof["use"]["numeric"], f"field_profile: use has 6 types {prof['use']}")
check(prof["area"]["numeric"] and prof["name"]["unique"], "field_profile: numeric and unique are right")
cancelled = QgsFeedback()
cancelled.cancel()
r = stats.distinct_counts({"snap": sn, "field": "use"}, cancelled)
check(r["partial"] and r["scanned"] <= 1001, f"a cancelled worker stops at once ({r['scanned']})")
t0 = time.perf_counter()
stats.field_profile({"snap": sn, "max_features": 7000}, fb)
print(f"field_profile of 7000 features: {(time.perf_counter() - t0) * 1000:.0f} ms")

# through the runner (a thread)
parent6, thr, sink6 = make(0)
thr.submit(stats.distinct_counts, {"snap": sn, "field": "use"})
check(wait_for(lambda: sink6.done), "distinct_counts through the runner")
check(sink6.done and sink6.done[0][1]["values"][0] == ("residential", 2000), "same answer from the thread")
sink6.reset()
thr.submit(stats.field_profile, {"snap": sn})
check(wait_for(lambda: sink6.done) and sink6.done[0][1]["use"]["distinct"] == 6, "field_profile through the runner")
QgsProject.instance().addMapLayer(points)
sn2 = sources.snapshot(points)
sink6.reset()
thr.submit(stats.number_summary, {"snap": sn2, "field": "area"}, layer_ids=(points.id(),))
wait_for(lambda: sink6.done or sink6.failed, 5)
check(sink6.done or sink6.failed, "a job over a snapshot ends whatever happens to the layer")
QgsProject.instance().removeMapLayer(points.id())
for r_ in (runner, quick, thr):
    r_.teardown()
testing.gc_storm()

raise SystemExit(done())
