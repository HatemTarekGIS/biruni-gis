r"""Every text of the check is translated in all six languages with the same places to fill, and the Arabic sentences keep
names, numbers and codes readable.

Run:  engine\bin\python-qgis.bat tests\test_tool_check_texts.py
"""
import ast
import json
import os
import re

from tool_check_lib import HERE, check, clear, degrees_layer, done, found, layer, square, temp

from biruni import i18n

LANGUAGES = ("ar", "es", "fa", "fr", "pt_BR", "tr")
ROOT = os.path.join(HERE, "..", "app", "plugins", "biruni")


def keys():
    out = []
    for name in ("facts.py", "rules.py", "findings.py"):
        tree = ast.parse(open(os.path.join(ROOT, "tool_window", name), encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args:
                assert isinstance(node.args[0], ast.Constant), ast.dump(node.args[0])
                out.append(node.args[0].value)
    return sorted(set(out))


def table(language):
    """The plugin's table, with the strings of this lane on top until they are merged."""
    with open(os.path.join(ROOT, "i18n", language + ".json"), encoding="utf-8") as f:
        merged = json.load(f)
    extra = os.environ.get("BIRUNI_STRINGS") or os.path.join(HERE, "..", "..", "..", "r2", "B", "strings.json")
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            merged.update(json.load(f)[language])
    return merged


def places(text):
    return sorted(re.findall(r"\{[a-z0-9_]*\}", text))


used = keys()
check(len(used) > 60, f"{len(used)} texts in the check")
for language in LANGUAGES:
    have = table(language)
    missing = [k for k in used if not have.get(k)]
    check(not missing, f"{language}: every text is translated {missing[:3]}")
    wrong = [k for k in used if have.get(k) and places(have[k]) != places(k)]
    check(not wrong, f"{language}: the same places to fill {wrong[:3]}")
arabic = table("ar")
banned = [k for k in used if "خوارزم" in arabic.get(k, "")]
check(not banned, "the glossary: a tool is أداة")

# the Arabic sentences as the user meets them
i18n._TABLE = dict(arabic)
i18n.tr = lambda text: arabic.get(text, text)
from biruni.tool_window import rules  # noqa: E402

rules.tr = i18n.tr
clear()
land = degrees_layer("أراضي 2")
got = found("native:buffer", {"INPUT": land.id(), "DISTANCE": 10, "OUTPUT": temp()})
text = got["degrees"].text
check(text.startswith("هذه المسافة درجات") and "\u206610\u2069" in text and "كم" in text, f"12: {text!r}")
empty = layer("فارغة", [])
text = found("native:buffer", {"INPUT": empty.id(), "DISTANCE": 1, "OUTPUT": temp()})["empty"].text
check("\u2068فارغة\u2069" in text, f"a name is kept in one piece: {text!r}")
good = layer("جيدة", [square(500000 + i * 100, 3300000, 50) for i in range(3)])
text = found("native:buffer", {"INPUT": good.id(), "DISTANCE": 1, "OUTPUT": temp()}, run_deep=True)["ok"].text
check("\u20663\u2069" in text and "، " in text and "بالمتر" in text, f"the green line: {text!r}")
done()
