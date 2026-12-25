"""What the window says: every kind of question has a sentence and at most three decisions, outside text is made
safe, and the Arabic strings of the lane cover every text of merge3\\ui with its placeholders.

Run:  engine\\bin\\python-qgis.bat tests\\test_merge3_words.py"""
import ast
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "app", "plugins")]

import merge3_window_fixtures as fx  # noqa: E402

fx.boot("en")

from biruni.merge3 import model  # noqa: E402
from biruni.merge3.plan import Row  # noqa: E402
from biruni.merge3.ui import words  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
UI = os.path.join(HERE, "..", "app", "plugins", "biruni", "merge3", "ui")
KINDS = [getattr(model, n) for n in ("FIELD", "SHAPE", "CORNERS", "GONE_THERE", "GONE_HERE", "NO_BASE",
                                     "UNREADABLE", "NOT_ALLOWED", "ARCS", "HEIGHTS", "PARTS", "NO_SHAPE",
                                     "NEW_COLUMN", "NOT_IN_COPY", "FOUND_BY_LOOK", "UNSURE", "OTHER_SYSTEM",
                                     "CHILD_OF_NEW")]


def row(kind, field="owner", choices=("ours", "theirs"), **kw):
    values = dict(base="a", ours="b", theirs="c")
    values.update(kw)
    if kind == model.NEW_COLUMN:
        values["theirs"] = 7
    return Row("1|x", 1, "Parcel 4", kind, field, values["base"], values["ours"], values["theirs"], "",
               values.get("tie", ""), values.get("note", ""), "", "", choices)


def test_kinds():
    schema = fx.parcel_schema()
    for kind in KINDS:
        for field in ("owner", ""):
            for note in ("", "new feature", "cannot keep", "column gone", "another kind of shape", "parts",
                         "invalid", "room", "overwritten"):
                title, detail, choices = words.question(row(kind, field, note=note), {"owner": "Owner"}, schema)
                if not title or "{" in title + detail or len(choices) > 3 and note != "overwritten":
                    check(False, f"{kind} {field!r} {note!r}: {title!r} {detail!r} {choices}")
                    return
    check(True, "every kind, column or shape, every note: a sentence, at most three decisions")
    title, detail, choices = words.question(row(model.UNREADABLE, "area", ("ours",), theirs="x1"), {}, schema)
    check(choices == [] and "number column" in title and "stays" in detail, "information has no button")
    check(words.group_title(__import__("biruni.merge3.plan", fromlist=["Group"]).Group(
        "NO_BASE|owner|theirs-empty", model.NO_BASE, "owner", 3, ""), {"owner": "Owner"}).endswith(
            "(empty in the copy)"), "an old copy's groups say which side is empty")


def test_outside_text():
    nasty = "<img src=x>\u202e\n" + "A" * 4000
    title, detail, _c = words.question(Row("1|x", 1, nasty, model.FIELD, "owner", nasty, nasty, nasty, ""), {}, None)
    text = title + detail
    check("\u202e" not in text and "[U+202E]" in text and len(text) < 2000, "hidden characters shown, long cut")
    check(max(len(part) for part in re.split(r"[\s\u200b]", text)) <= 40, "nothing too long to wrap")


def strings_of_ui():
    found = []
    for path in glob.glob(os.path.join(UI, "*.py")):
        with open(path, encoding="utf-8") as f:
            for n in ast.walk(ast.parse(f.read())):
                if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "tr" \
                        and n.args and isinstance(n.args[0], ast.Constant):
                    found.append(n.args[0].value)
    return sorted(set(found))


def test_strings():
    path = fx.strings_file()
    mine = {}
    if path:
        with open(path, encoding="utf-8") as f:
            mine = json.load(f)
    for lang in ("ar", "es", "fa", "fr", "pt_BR", "tr"):
        with open(os.path.join(HERE, "..", "app", "plugins", "biruni", "i18n", f"{lang}.json"), encoding="utf-8") as f:
            have = json.load(f)
        have.update(mine.get(lang, {}))
        missing = [s for s in strings_of_ui() if s not in have]
        wrong = [s for s in strings_of_ui() if s in have
                 and sorted(re.findall(r"\{\w+\}", s)) != sorted(re.findall(r"\{\w+\}", have[s]))]
        check(not missing and not wrong, f"{lang}: {len(missing)} missing {missing[:3]}, {len(wrong)} wrong")


for test in (test_kinds, test_outside_text, test_strings):
    test()
sys.exit(done())
