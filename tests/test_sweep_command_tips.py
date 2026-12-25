r"""Every command's tooltip is in every language. The Arabic ribbon showed two tooltips in English: one whose key in the
language files had another language's words in it, one that was never added; the extraction script did not collect
``tip=``, so nothing said so.

Run:  engine\bin\python-qgis.bat tests\test_sweep_command_tips.py        (no window)
"""
import ast
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "app", "plugins", "biruni")
with open(os.path.join(PKG, "commands.py"), encoding="utf-8") as f:
    tree = ast.parse(f.read())
tips = {k.value.value for n in ast.walk(tree) if isinstance(n, ast.Call) for k in n.keywords
        if k.arg == "tip" and isinstance(k.value, ast.Constant) and k.value.value}
with open(os.path.join(HERE, "data", "strings", "sweep.json"), encoding="utf-8") as f:
    lane = json.load(f)                       # until the integrator merges these into the language files
missing = []
for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
    with open(os.path.join(PKG, "i18n", lang + ".json"), encoding="utf-8") as f:
        have = set(json.load(f)) | set(lane.get(lang, {}))
    missing += [(lang, tip) for tip in sorted(tips - have)]

with open(os.path.join(HERE, "..", "scripts", "extract_strings.py"), encoding="utf-8") as f:
    collects = '"tip"' in f.read()
for lang, tip in missing:
    print("FAIL", lang, ascii(tip[:80]))
if not collects:
    print("FAIL scripts/extract_strings.py does not collect tip=")
print(f"{len(tips)} tooltips, {len(missing)} missing")
sys.exit(1 if missing or not collects or not tips else 0)
