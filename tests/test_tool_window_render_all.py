r"""Every registered tool, engine's and Biruni's: dressed, checked on its defaults and taken off, without an error of ours.
The work is split over several processes.

Run:  engine\bin\python-qgis.bat tests\test_tool_window_render_all.py
"""
import json
import os
import subprocess
import sys
import time

import tool_window_testlib as lib

SHARDS = 12


def shard(index, count, report):
    plugin, _check, _done = lib.boot("en")
    import processing
    from biruni import tool_window
    from biruni.ui_kit import testing
    from qgis.core import QgsApplication, QgsProcessingException
    from qgis.PyQt.QtWidgets import QWidget

    said = []
    tool_window.log = said.append
    for module in ("dress", "host"):
        __import__(f"biruni.tool_window.{module}", fromlist=["x"]).log = said.append
    lib.set_active(lib.make_file("polygon", 5))
    out = {"total": 0, "dressed": 0, "plain": {}, "faults": {}, "engine": {}}
    ids = sorted(a.id() for a in QgsApplication.processingRegistry().algorithms())
    for number, alg_id in enumerate(ids[index::count]):
        out["total"] += 1
        said.clear()
        tool_window._state["failures"] = 0
        try:
            widget = processing.createAlgorithmDialog(alg_id)
            if widget is None:
                out["engine"][alg_id] = "no window"
                continue
            dressing = tool_window.dressing(widget)
            if dressing is None:
                alg = QgsApplication.processingRegistry().algorithmById(alg_id)
                why = ("the user's own" if tool_window.keeps_engine(alg_id) else
                       "a window of its own" if type(widget).__name__ not in ("AlgorithmWidget", "GdalAlgorithmWidget")
                       else "")
                if why:
                    out["plain"][alg_id] = why
                else:
                    out["faults"][alg_id] = "not dressed: " + "; ".join(said)[-300:]
                del alg
            else:
                dressing.check_now()
                if widget.findChild(QWidget, "biruniHeader") is None:
                    out["faults"][alg_id] = "no header"
                dressing.take_off()
                if widget.findChild(QWidget, "biruniHeader") is not None:
                    testing.gc_storm(1)
                if said:
                    out["faults"][alg_id] = "; ".join(said)[-300:]
                else:
                    out["dressed"] += 1
            widget.close()
        except QgsProcessingException as e:
            # the engine cannot build the tool at all, with or without us (no window has been made)
            out["engine" if "createInstance" in str(e) else "faults"][alg_id] = str(e)[:300]
        except Exception as e:  # noqa: BLE001
            out["faults"][alg_id] = f"{type(e).__name__}: {e}"[:300]
        widget = dressing = None
        if number % 20 == 0:
            testing.gc_storm(1)
            with open(report, "w", encoding="utf-8") as f:
                json.dump(out, f)
    with open(report, "w", encoding="utf-8") as f:
        json.dump(out, f)
    lib.finish(0)


def main():
    started = time.time()
    into = lib.folder("render_")
    reports = [os.path.join(into, f"shard{i}.json") for i in range(SHARDS)]
    logs = [open(os.path.join(into, f"shard{i}.log"), "w", encoding="utf-8") for i in range(SHARDS)]
    processes = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "--shard", str(i), str(SHARDS), reports[i]],
                                  stdout=logs[i], stderr=subprocess.STDOUT) for i in range(SHARDS)]
    failures = []
    total = {"total": 0, "dressed": 0, "plain": {}, "faults": {}, "engine": {}}
    for i, process in enumerate(processes):
        try:
            code = process.wait(timeout=540)
        except subprocess.TimeoutExpired:
            process.kill()
            code = "timeout"
        if code != 0:
            failures.append(f"process {i} ended with {code}: see {into}\\shard{i}.log")
        if os.path.exists(reports[i]):
            with open(reports[i], encoding="utf-8") as f:
                part = json.load(f)
            for key, value in part.items():
                if isinstance(value, dict):
                    total[key].update(value)
                else:
                    total[key] += value
    print(f"{total['total']} tools; dressed, checked and taken off: {total['dressed']}; left to the engine: "
          f"{len(total['plain'])}; no window at all: {len(total['engine'])}; faults: {len(total['faults'])}")
    for alg_id, why in sorted(total["plain"].items()):
        print(f"  engine's window: {alg_id}: {why}")
    for alg_id, why in sorted(total["engine"].items()):
        print(f"  {alg_id}: {why}")
    failures += [f"{a}: {w}" for a, w in sorted(total["faults"].items())]
    if total["total"] < 1000:
        failures.append(f"only {total['total']} tools were seen")
    for failure in failures[:60]:
        print("FAIL " + failure[:600])
    print(f"{time.time() - started:.0f} s; " + ("ALL PASS" if not failures else f"{len(failures)} FAILED"))
    sys.stdout.flush()
    os._exit(1 if failures else 0)


if __name__ == "__main__":
    if "--shard" in sys.argv:
        at = sys.argv.index("--shard")
        shard(int(sys.argv[at + 1]), int(sys.argv[at + 2]), sys.argv[at + 3])
    else:
        main()
