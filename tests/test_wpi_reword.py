r"""R5: the old sentences of sharing_ui.reword.TABLE are gone and the plain ones are in their place.

Run:  python tests\test_wpi_reword.py
"""
import ast
import os
import sys

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins", "biruni")
sys.path.insert(0, os.path.join(PKG, "sharing_ui"))
from reword import TABLE  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def strings(path):
    with open(path, encoding="utf-8") as f:
        return [n.value for n in ast.walk(ast.parse(f.read())) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


for name, old, new in TABLE:
    found = strings(os.path.join(PKG, *name.split("/")))
    check(old not in found, "%s: the old sentence is gone: %s" % (name, old[:60]))
    check(found.count(new) == 1, "%s: the new sentence stands once: %s" % (name, new[:60]))

print("\n" + ("FAILED: %d" % len(failures) if failures else "ALL PASSED"))
sys.exit(1 if failures else 0)
