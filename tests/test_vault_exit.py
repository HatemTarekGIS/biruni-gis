"""Closing the program while the Project Catalog's thread works: no crash, whatever the thread is doing.

The whole program, on a hidden desktop. "Destroyed while thread is still running" is a fatal error of Qt, so a bad
exit shows as an exit code.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import run_biruni  # noqa: E402

INNER = r'''
import json, os, time
import qgis.utils
from qgis.PyQt.QtCore import QTimer
import biruni.commands as commands

def leave():
    qgis.utils.iface.actionExit().trigger()

def go():
    dock = commands.vault_for_browser(qgis.utils.plugins["biruni"], force=True)
    if os.environ["BG_CASE"] == "slow":          # a network drive that does not answer
        dock.worker.stop_now = dock.worker.stop
        dock.worker.stop = lambda: dock.worker.stop_now(300)
        dock.worker.submit("slow", time.sleep, 60, priority=-1)
        time.sleep(0.2)
    elif os.environ["BG_CASE"] == "late":        # a refresh asked for just before the pane goes
        QTimer.singleShot(0, dock.refresh)
    with open(os.environ["BG_OUT"] + ".tmp", "w") as f:
        json.dump({"running": dock.worker.isRunning()}, f)
    os.replace(os.environ["BG_OUT"] + ".tmp", os.environ["BG_OUT"])
    leave()

qgis.utils.iface.initializationCompleted.connect(lambda: QTimer.singleShot(300, go))
'''

bad = 0
for case in ("plain", "late", "slow"):
    result, shown = run_biruni(INNER, env={"BG_CASE": case})
    ok = result.get("exit_code") == 0 and not shown
    bad += not ok
    print(f"  [{'PASS' if ok else 'FAIL'}] closing while the catalogue works: {case} {result} {shown}", flush=True)
print("ALL PASSED" if not bad else f"{bad} FAILED", flush=True)
sys.exit(bool(bad))
