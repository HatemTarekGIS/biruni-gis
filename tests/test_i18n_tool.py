r"""An answer left in the work folder never lands on another string (review L28-03).

Run:  engine\bin\python-qgis.bat tests\test_i18n_tool.py
"""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("i18n_tool", os.path.join(HERE, "..", "scripts", "i18n_tool.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

tool.I18N = tempfile.mkdtemp()                       # never the real translations
work = tempfile.mkdtemp()


def save(name, data):
    with open(os.path.join(tool.I18N, name), "w", encoding="utf-8") as f:
        json.dump(data, f)


def answer(texts):
    with open(os.path.join(work, "keys.json"), encoding="utf-8") as f:
        keys = json.load(f)["keys"]
    with open(os.path.join(work, "out", "a.json"), "w", encoding="utf-8") as f:
        json.dump({i: [texts[english]] for i, english in keys.items()}, f)


save("ar.json", {"Delete": "حذف"})
tool.todo(work, langs=["fr"])
answer({"Delete": "Supprimer"})
tool.merge(work)
save("ar.json", {"Delete": "حذف", "Cancel": "إلغاء"})     # "Cancel" sorts first: it takes the old place
tool.todo(work, langs=["fr"])
ok = tool.merge(work)                                   # the old answer is still in out/
fr = tool._load(os.path.join(tool.I18N, "fr.json"))
good = ok and fr == {"Delete": "Supprimer"}
print(("PASS " if good else "FAIL ") + f"an old answer is not merged into a new string ({fr})")
answer({"Cancel": "Annuler"})
tool.merge(work)
done = tool._load(os.path.join(tool.I18N, "fr.json")) == {"Cancel": "Annuler", "Delete": "Supprimer"}
print(("PASS " if done else "FAIL ") + "the new answer is merged")
print("ALL PASS" if good and done else "FAILED")
sys.exit(0 if good and done else 1)
