r"""SELECT: every text the window shows has a translation in all six languages (select.json, or the language files
already), with the same placeholders, formal Arabic, no emoji and no long dash.

Run:  engine\bin\python-qgis.bat tests\test_select_strings.py
"""
import ast
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "app", "plugins", "biruni")
LANGS = ("ar", "es", "fa", "fr", "pt_BR", "tr")
PLACE = re.compile(r"\{[^{}]*\}")
COLL = re.compile(r"(?<![ء-ي])(مش|اللي|ده|دي|عشان|علشان|بتاع|كمان|دلوقتي|إيه|ليه|فولدر|التليفون)(?![ء-ي])")
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅]")

fails = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def literals(path):
    out = set()
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if name == "tr" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                out.add(node.args[0].value)
    return out


keys = set()
base = os.path.join(PKG, "select_ui")
for fn in sorted(os.listdir(base)):
    if fn.endswith(".py"):
        keys |= literals(os.path.join(base, fn))
keys |= {k for k in literals(os.path.join(PKG, "selection_sets.py"))}

with open(os.path.join(HERE, "data", "strings", "select.json"), encoding="utf-8") as f:
    mine = json.load(f)
with open(os.path.join(HERE, "data", "strings", "ui_kit.json"), encoding="utf-8") as f:
    kit = json.load(f)
check(sorted(mine) == sorted(LANGS), "select.json has the six languages")

missing = {}
for lang in LANGS:
    with open(os.path.join(PKG, "i18n", lang + ".json"), encoding="utf-8") as f:
        have = json.load(f)
    have = {**kit.get(lang, {}), **have}
    for k in keys:
        if k not in have and k not in mine.get(lang, {}):
            missing.setdefault(lang, []).append(k)
check(not missing, "every text has a translation in every language" + (f": {dict((k, v[:3]) for k, v in missing.items())}" if missing else ""))

lens = {lang: len(mine.get(lang, {})) for lang in LANGS}
check(len(set(lens.values())) == 1, f"the same keys in every language ({lens['ar']})")
new = set(mine["ar"])
for lang in LANGS:
    check(set(mine[lang]) == new, f"{lang}: the same keys as Arabic")
    bad = [k for k, v in mine[lang].items() if sorted(PLACE.findall(k)) != sorted(PLACE.findall(v))]
    check(not bad, f"{lang}: the placeholders match" + (f" ({bad[:3]})" if bad else ""))
    odd = [k for k, v in mine[lang].items() if EMOJI.search(v) or "—" in v or "–" in v]
    check(not odd, f"{lang}: no emoji and no long dash" + (f" ({odd[:3]})" if odd else ""))
    empty = [k for k, v in mine[lang].items() if not v.strip()]
    check(not empty, f"{lang}: no empty translation")
col = [k for k, v in mine["ar"].items() if COLL.search(v)]
check(not col, "ar: no colloquial word" + (f" ({col[:3]})" if col else ""))
unused = sorted(k for k in new if k not in keys)
check(not unused, "every key of select.json is used by the window" + (f" (unused: {unused[:5]})" if unused else ""))
latin = [k for k, v in mine["ar"].items() if re.search(r"[A-Za-z]{3,}", PLACE.sub("", v).replace("Biruni", ""))]
check(not latin, "ar: no stray Latin words" + (f" ({latin[:3]})" if latin else ""))

print("ALL PASS" if not fails else f"{len(fails)} FAILED")
raise SystemExit(1 if fails else 0)
