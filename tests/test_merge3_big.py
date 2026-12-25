r"""Proof 5 with the real writers: 100,000 parcels, 1 % changed on each side. Export with its ticket, plan and patch
off the window thread, write, undo. Records seconds, the ticket's size, the peak memory and the largest gap of a
50 ms timer on the window thread. Targets (plan 3.10): plan < 20 s, write < 20 s, gap < 250 ms, < 400 MB.

Run:  engine\bin\python-qgis.bat tests\test_merge3_big.py [count]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, diwan_file, main_rows, section, square_wkt, work  # noqa

import ctypes  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from ctypes import wintypes  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, QTimer  # noqa: E402

from biruni.merge3 import record, ticket  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
EDITS = COUNT // 100


class _Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "commit", "peak_commit")]


def memory():
    """(working set now, its peak) in MB."""
    m = _Memory()
    m.cb = ctypes.sizeof(m)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(m), m.cb)
    return m.now / 1e6, m.peak / 1e6


def job(name, fn):
    """Run ``fn`` off the window thread while this one ticks. -> its result."""
    out, ticks = {}, [time.perf_counter()]
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start(50)

    def run():
        try:
            out["value"] = fn()
        except BaseException as e:  # noqa: BLE001
            out["error"] = e

    before, start = memory()[0], time.perf_counter()
    top = before
    thread = threading.Thread(target=run)
    thread.start()
    looked = start
    while thread.is_alive():
        QCoreApplication.processEvents()
        if time.perf_counter() - looked > 0.1:
            looked, top = time.perf_counter(), max(top, memory()[0])
        time.sleep(0.005)
    thread.join()
    took = time.perf_counter() - start
    ticks.append(time.perf_counter())
    gap = max(b - a for a, b in zip(ticks, ticks[1:])) * 1000
    timer.stop()
    print(f"   {name}: {took:.1f} s, longest gap {gap:.0f} ms, +{top - before:.0f} MB (sampled)", flush=True)
    if "error" in out:
        raise out["error"]
    RESULTS[name] = (took, gap, top - before)
    return out.get("value")


RESULTS = {}


def edit(path, fids, fn, layer="t"):
    ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayerByName(layer) or ds.GetLayer(0)
    ds.StartTransaction()
    for fid in fids:
        f = lyr.GetFeature(fid)
        fn(f)
        lyr.SetFeature(f)
    ds.CommitTransaction()
    lyr = ds = None


def move(f):
    g = f.GetGeometryRef()
    x0, x1, y0, y1 = g.GetEnvelope()
    f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(x0, y0, x1 - x0 + 0.5, y1 - y0)))


def big():
    fields = (("owner", ogr.OFTString), ("n", ogr.OFTInteger), ("plot", ogr.OFTString), ("area", ogr.OFTReal),
              ("use", ogr.OFTString), ("note", ogr.OFTString))
    side = int(COUNT ** 0.5) + 1
    start = time.perf_counter()
    rows = ((square_wkt(500000 + 30 * (i % side), 2700000 + 30 * (i // side), 25),
             {"owner": f"مالك القطعة {i}", "n": i, "plot": f"P-{i:06d}", "area": 625.0, "use": "سكني", "note": None})
            for i in range(COUNT))
    p = diwan_file("big", ogr.wkbPolygon, rows, fields)
    print(f"   made {COUNT} parcels in {time.perf_counter() - start:.0f} s", flush=True)
    copy = os.path.join(work, "big_copy.gpkg")
    job("export with ticket", lambda: road.export(p, "t", copy))
    box = ticket.box_for(p)
    size = sum(os.path.getsize(os.path.join(box, n)) for n in os.listdir(box) if n.endswith(".ticket"))
    print(f"   ticket: {size / 1e6:.1f} MB; main file {os.path.getsize(p) / 1e6:.1f} MB", flush=True)

    third = EDITS // 3
    at = lambda share: int(COUNT * share) + 1  # noqa: E731
    edit(p, range(1, third + 1), lambda f: f.SetField("owner", "المكتب"))
    edit(p, range(at(0.01) + third, at(0.01) + 2 * third), move)
    edit(p, range(at(0.05), at(0.05) + EDITS - 2 * third), lambda f: f.SetField("note", "office"))
    edit(copy, range(at(0.2), at(0.2) + third), lambda f: f.SetField("owner", "الميدان"))
    edit(copy, range(at(0.3), at(0.3) + third), move)
    edit(copy, range(at(0.4), at(0.4) + third - third // 10), lambda f: f.SetField("note", "field"))
    conflicts = min(50, third)
    edit(copy, range(1, conflicts + 1), lambda f: f.SetField("owner", "آخر"))          # real conflicts
    ds = gdal.OpenEx(copy, gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayer(0)
    ds.StartTransaction()
    for i in range(25):
        lyr.DeleteFeature(at(0.5) + i)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(square_wkt(600000 + 30 * i, 2700000, 25)))
        f.SetField("n", COUNT + i)
        lyr.CreateFeature(f)
    ds.CommitTransaction()
    lyr = ds = None

    state = {}

    def compare():
        # a Plan keeps one database: it is made, used and closed by one thread
        plan = road.plan_return(p, "t", copy, work)
        patch = plan.patch()
        state.update(sets=len(patch.sets), adds=len(patch.adds), dels=len(patch.dels), ask=plan.open(),
                     counts=plan.counts)
        applied_at = time.perf_counter()
        applied = road.apply_return(p, "t", plan, "me", patch=patch)
        state["write"] = time.perf_counter() - applied_at
        state["run"] = applied.run_id
        state["warnings"] = applied.warnings
        plan.close()

    job("plan, patch and write", compare)
    print(f"   {state}", flush=True)
    check(state["ask"] == conflicts and state["adds"] == 25 and not state["warnings"], f"the expected questions and adds")

    def again():
        plan = road.plan_return(p, "t", copy, work)
        patch = plan.patch()
        state.update(second=(len(patch.sets), len(patch.adds), len(patch.dels), plan.open()))
        plan.close()

    job("second return", again)
    check(state["second"] == (0, 0, 0, conflicts),
          f"nothing is left but what was left for later, asked again ({state['second']})")

    def undo():
        plan = record.undo_plan(p, state["run"], work)
        road.apply_return(p, "t", plan, "me")
        state["undo_open"] = plan.open()
        plan.close()

    job("undo", undo)
    check(state["undo_open"] == 0, "undo without a question")
    print(f"   peak working set of the whole process: {memory()[1]:.0f} MB", flush=True)
    print(f"   write alone: {state['write']:.1f} s", flush=True)


section(big)
done()
