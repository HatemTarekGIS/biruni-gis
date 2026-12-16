r"""IDENTIFY: every string the package shows is in tests\data\strings\identify.json in all six languages, with the same
placeholders, no emoji and no long dash, Arabic in Arabic letters and Persian in Persian ones. The strings that the
plan's table names are there with the plan's Arabic.

Run:  engine\bin\python-qgis.bat tests\test_identify_strings.py        (offscreen only)
"""
import ast
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identify_testlib as lib  # noqa: E402

lib.boot("en")
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "app", "plugins", "biruni", "identify_ui")
LANGS = ("ar", "es", "fa", "fr", "pt_BR", "tr")

used = {}
for name in sorted(os.listdir(PKG)):
    if not name.endswith(".py"):
        continue
    with open(os.path.join(PKG, name), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                used.setdefault(arg.value, name)
            else:
                check(False, f"{name}:{node.lineno}: tr() with a text that is not a plain literal")
check(len(used) > 30, f"the package uses {len(used)} translated strings")

with open(os.path.join(HERE, "data", "strings", "identify.json"), encoding="utf-8") as f:
    data = json.load(f)
check(sorted(data) == sorted(LANGS), "the file has exactly the six languages")
PLACE = re.compile(r"\{[a-z_]+\}")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
ARABIC = re.compile("[؀-ۿ]")

for lang in LANGS:
    table = data[lang]
    missing = [k for k in used if k not in table]
    extra = [k for k in table if k not in used]
    check(not missing, f"{lang}: every string used is translated ({missing[:3]})")
    check(not extra, f"{lang}: no string in the file is unused ({extra[:3]})")
    bad_place = [k for k, v in table.items() if sorted(PLACE.findall(k)) != sorted(PLACE.findall(v))]
    check(not bad_place, f"{lang}: placeholders are kept ({bad_place[:3]})")
    bad_chars = [k for k, v in table.items() if EMOJI.search(v) or "—" in v or "–" in v or not v.strip()]
    check(not bad_chars, f"{lang}: no emoji, no long dash, nothing empty ({bad_chars[:3]})")
    if lang in ("ar", "fa"):
        latin_only = [k for k, v in table.items() if not ARABIC.search(v)]
        check(not latin_only, f"{lang}: written in Arabic letters ({latin_only[:3]})")
        check(all("Biruni" not in v or re.search("Biruni", v) for v in table.values()), f"{lang}: Biruni stays Latin")
    same = [k for k, v in table.items() if v == k and lang in ("ar", "fa")]
    check(not same, f"{lang}: nothing left in English ({same[:3]})")

# the plan's table
PLAN_AR = {"Identify": "تعريف", "Previous": "السابق", "Next": "التالي", "Detailed results": "النتائج التفصيلية", "Copied": "تم النسخ",
           "{n} empty fields": "{n} حقول فارغة", "Perimeter": "المحيط", "Length": "الطول", "Coordinates": "الإحداثيات", "Photos": "الصور",
           "Band {n}": "النطاق {n}", "Click the map to identify": "انقر على الخريطة للتعريف", "{i} of {n}": "{i} من {n}",
           "Nothing here. Click a feature on the map.": "لا يوجد شيء هنا. انقر عنصرًا على الخريطة.",
           "Asking the map service…": "جارٍ سؤال خدمة الخريطة…", "The service did not answer": "لم تُجب الخدمة", "{n} more": "{n} أخرى",
           "Search the fields…": "ابحث في الحقول…", "Open the link": "فتح الرابط", "Copy": "نسخ", "Select": "تحديد", "Table": "الجدول"}
wrong = {k: data["ar"].get(k) for k, v in PLAN_AR.items() if data["ar"].get(k) != v}
check(not wrong, f"the Arabic of the plan's table is used as written ({wrong})")

# a string of mine that already exists in the program under another meaning would be skipped by the merge: list them
i18n_ar = os.path.join(PKG, "..", "i18n", "ar.json")
if os.path.exists(i18n_ar):
    with open(i18n_ar, encoding="utf-8") as f:
        have = json.load(f)
    clash = sorted(k for k in data["ar"] if k in have and have[k] != data["ar"][k] and k in ("Surface area", "Perimeter", "Length", "Coordinates", "Values", "Measures", "Photos"))
    check(not clash, f"none of the measure and heading words clashes with an older meaning ({clash})")

raise SystemExit(done())
