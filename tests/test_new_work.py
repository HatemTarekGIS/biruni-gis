r"""Field Photos: every project with its own photo folder, and "Start new work" beside the old one.

Run:  engine\bin\python-qgis.bat tests\test_new_work.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
from biruni.ui_kit import testing  # noqa: E402

LANG = os.environ.get("BIRUNI_TEST_LANG", "en")
testing.boot(LANG)
from qgis.core import QgsProject, QgsSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

from biruni.field_photos import folders, new_work  # noqa: E402
from biruni.field_photos.dock import open_layer  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg))
    if not cond:
        failures.append(msg)


def same(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


work = tempfile.mkdtemp()
s, project = QgsSettings(), QgsProject.instance()
a_dir, b_dir, common = (os.path.join(work, n) for n in ("A", "B", "common photos"))
for d in (a_dir, b_dir, common):
    os.makedirs(d)

# ---- which folder ---------------------------------------------------------------------------------------------------
check(folders.folder_for().endswith("Field photos") and folders.chosen_folder() == "", "nothing chosen: the default")
folders.set_folder(common)
check(same(s.value(folders.GLOBAL), common) and same(folders.folder_for(), common), "no saved project: for everything")
project.write(os.path.join(a_dir, "a.qgz"))
check(same(folders.folder_for(), common), "a project that has none keeps the common one, as in older versions")
mine = os.path.join(a_dir, "Field photos")
folders.set_folder(mine)
check(same(folders.folder_for(), mine) and same(s.value(folders.GLOBAL), common), "its own folder; the common one stays")
check(project.readEntry("Biruni", "/field-photos/folder")[0] == "Field photos", "written in the project as a relative path")
project.write()
project.clear()
project.write(os.path.join(b_dir, "b.qgz"))
check(same(folders.folder_for(), common), "another project is not touched")
elsewhere = os.path.join(work, "elsewhere")
folders.set_folder(elsewhere)
check(same(folders.folder_for(), elsewhere) and not project.readEntry("Biruni", "/field-photos/folder")[0],
      "outside the project: remembered here only, not written in the project")
moved = os.path.join(work, "A moved")
shutil.copytree(a_dir, moved)
project.read(os.path.join(moved, "a.qgz"))
check(same(folders.folder_for(), os.path.join(moved, "Field photos")), "a project that was moved finds its folder")
for bad in (r"\\evil\share", "//evil/share", "../../out", "C:/Windows", "/x", "..", "a/../../../x"):
    project.writeEntry("Biruni", "/field-photos/folder", bad)
    check(same(folders.folder_for(), common), f"a project cannot send the photos elsewhere: {bad}")
s.setValue(folders.BY_PROJECT, "not json")
s.setValue(folders.USED, "[1, null]")
check(same(folders.folder_for(), common), "broken settings do no harm")
s.remove(folders.BY_PROJECT)
s.remove(folders.USED)
project.clear()

# ---- new work -------------------------------------------------------------------------------------------------------
check(new_work.clean_name('  a<b>:"/\\|?*  c. ') == "a b c" and new_work.clean_name("حي الشمال") == "حي الشمال",
      "names that Windows takes")
check(new_work.clean_name("\u202egpj.exe\u202c") == "gpj.exe", "no hidden direction marks in a name")
project.write(os.path.join(a_dir, "a.qgz"))
old = os.path.join(a_dir, "Field photos")
os.makedirs(os.path.join(old, "jobs", "J1"), exist_ok=True)
for n, text in (("surveyor_keys.json", "{}"), ("devices.json", "{}"), ("blocked_devices.json", '{"x": 1}'),
                ("photos.jsonl", "{}\n"), ("jobs/J1/job.json", "{}")):
    with open(os.path.join(old, n), "w", encoding="utf-8") as f:
        f.write(text)
folders.set_folder(old)
first = open_layer(old)
first_id = first.id()
p = new_work.plan(old, "North / district")
check(same(p["folder"], os.path.join(a_dir, "Field photos - North district")), p["folder"])
before = sorted((r, tuple(fs)) for r, _d, fs in os.walk(old))
answer = dict(p, codes=False, jobs=False, keep_layer=True, new_code=False)
layer = new_work.apply(old, answer)
check(sorted(x for x in os.listdir(p["folder"]) if x.endswith(".json")) == ["blocked_devices.json"],
      "without codes and jobs: only the blocked phones stay blocked")
check(layer.isValid() and layer.featureCount() == 0 and layer.id() != first.id() and "North district" in layer.name(),
      f"a new empty layer: {layer.name()}")
check(project.mapLayer(first.id()) is not None and same(folders.folder_for(), p["folder"]), "the old layer stays")
check(sorted((r, tuple(fs)) for r, _d, fs in os.walk(old)) == before, "the old folder is whole")
p2 = new_work.plan(p["folder"], "North district")
check(p2["folder"] != p["folder"] and not os.path.exists(p2["folder"]), "the same name again: another folder")
third = new_work.apply(old, dict(p2, codes=True, jobs=True, keep_layer=False, new_code=False))
check(os.path.isfile(os.path.join(p2["folder"], "jobs", "J1", "job.json"))
      and os.path.isfile(os.path.join(p2["folder"], "surveyor_keys.json")), "codes and jobs come along when asked")
check(not os.path.exists(os.path.join(p2["folder"], "photos.jsonl")), "photos never do")
check(project.mapLayer(first_id) is None and project.mapLayer(layer.id()) is not None
      and os.path.isfile(os.path.join(old, "field_photos.gpkg")), "the old layer leaves the list, its file stays")
used = [os.path.normcase(x) for x in folders.used_folders()]
check(all(os.path.normcase(x) in used for x in (old, p["folder"], p2["folder"], common)), "a backup knows every folder")

# ---- what waits, and the windows --------------------------------------------------------------------------------------
rows = [{"q": [2, 3, 1, 9]}, {"q": [0, 0, 0, 4]}, {"q": None}, {"q": [1, 0, 0, 0]}]
check(new_work.waiting(rows) == (7, 2), f"waiting photos: {new_work.waiting(rows)}")
check("7" in new_work.waiting_text(rows) and "7" not in new_work.waiting_text([]), "the number is told when it is known")
shots = os.environ.get("BIRUNI_SHOTS", "")
for mode in ("light", "dark"):
    plugin = testing.FakePlugin(mode)
    d = new_work.NewWorkDialog(plugin, old, rows, False)
    check(not d.go.isEnabled(), "no name, no start")
    d.name.setText("حي الشمال" if LANG == "ar" else "North")
    check(d.go.isEnabled() and not d.warn.isHidden(), "a name starts it; what waits is told")
    check(d.answer()["folder"].endswith("Field photos - " + d.name.text()), "the answer")
    quiet = new_work.NewWorkDialog(plugin, old, [], False)
    check(quiet.warn.isHidden(), "nothing known to wait and the same code: no warning")
    quiet.fresh.setChecked(True)
    check(not quiet.warn.isHidden(), "a new code: the warning")
    r = new_work.ReplaceCodeDialog(plugin, rows)
    next(b for b in r.findChildren(QPushButton) if b.objectName() == "Primary").click()
    check(r.choice == "same", "continue with the same photos")
    r2 = new_work.ReplaceCodeDialog(plugin, [])
    r2._new()
    check(r2.choice == "new", "or new work")
    if shots:
        for w, n in ((d, "new_work"), (new_work.ReplaceCodeDialog(plugin, rows), "replace_code")):
            w.adjustSize()
            testing.grab(w, os.path.join(shots, f"{n}_{LANG}_{mode}.png"))

project.clear()
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.exit(1 if failures else 0)
