r"""A disabled button of the accent colour still shows its word. Its base rule writes the text in ``accent_text`` (near
black in the dark theme); a ``:disabled`` rule that only greyed the background left «Start recording» in the Phone GPS
panel black on near black, and one without any ``:disabled`` rule looked ready to press.

Run:  engine\bin\python-qgis.bat tests\test_sweep_disabled_primary.py        (no window)
"""
import os
import re
import sys

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins", "biruni")
# a rule of a style sheet as it stands in an f-string: selectors, then {{ ... }} with {t['token']} inside
RULE = re.compile(r"^([^\n{}\"']*(?:\{r\}[^\n{}]*)?(?:QPushButton|QToolButton)[^\n{}]*?) *\{\{(.*?)\}\}", re.M | re.S)
NEVER_OFF = {"QToolButton#RibbonFile"}       # the File button is never disabled
failed = []
seen = 0
for folder, _dirs, files in os.walk(PKG):
    for name in files:
        if not name.endswith(".py"):
            continue
        path = os.path.join(folder, name)
        with open(path, encoding="utf-8") as f:
            rules = [(s.strip(), body) for head, body in RULE.findall(f.read()) for s in head.split(",")]
        for selector, body in rules:
            if selector in NEVER_OFF:
                continue
            if ":" in selector.replace("::", "") or not re.search(r"(?<![-\w])color: \{t\['accent_text'\]\}", body):
                continue
            seen += 1
            off = [b for s, b in rules if s == selector + ":disabled"]
            if not any(re.search(r"(?<![-\w])color: \{t(?:\['text_disabled'\]|\.get\('text_disabled', [^}]*\))\}", b) for b in off):
                failed.append(f"{os.path.relpath(path, PKG)}: {selector}")
for line in failed:
    print("FAIL", line)
print(f"{seen - len(failed)} accent buttons keep their word when disabled, {len(failed)} do not")
sys.exit(1 if failed or seen < 8 else 0)
