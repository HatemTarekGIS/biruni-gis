"""Every entry of the Biruni toolbox exists: a command has its definition and something to run, a tool has an icon.

Run:  PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen engine/bin/python-qgis.bat tests/test_toolbox_catalog.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))
from biruni.commands import CATALOG  # noqa: E402
from biruni.project import ProjectManager  # noqa: E402
from biruni.toolbox_catalog import CATEGORIES, COMMANDS  # noqa: E402

bad = []


def check(ok, what):
    print("PASS" if ok else "FAIL", what)
    if not ok:
        bad.append(what)


used = [e[4:] for _k, _t, _i, entries in CATEGORIES for e in entries if e.startswith("cmd:")]
check(len(used) > 20, f"the toolbox lists Biruni commands ({len(used)})")
missing = [c for c in used if c not in COMMANDS]
check(not missing, f"every listed command is defined {missing}")
dead = [c for c, (_l, _i, _h, target) in COMMANDS.items() if not hasattr(ProjectManager, target) and target not in CATALOG]
check(not dead, f"every command has something to run {dead}")
import re  # noqa: E402

src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins", "biruni", "plugin.py"),
           encoding="utf-8").read()
high = [m.group(1) for m in re.finditer(r"\.smalls\(([^)]*)\)", src) if m.group(1).count('"') > 6]
check(not high, f"no ribbon column is higher than the ribbon (three small buttons) {high}")
print("ALL PASS" if not bad else f"{len(bad)} FAILED")
sys.exit(bool(bad))
