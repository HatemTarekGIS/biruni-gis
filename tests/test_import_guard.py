r"""Nothing is imported from the opened project's folder, the start folder or a relative entry (review G5-01, G5-05).

Run:  engine\bin\python-qgis.bat tests\test_import_guard.py
"""
import importlib
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-guard-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni import import_guard  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def plant(folder, name):
    with open(os.path.join(folder, name + ".py"), "w") as f:
        f.write("HERE = True\n")


def loads(name):
    sys.modules.pop(name, None)
    try:
        importlib.import_module(name)
    except ImportError:
        return False
    finally:
        sys.modules.pop(name, None)
    return True


project = tempfile.mkdtemp(prefix="job #3 ملف ").replace("\\", "/")    # the engine writes it with "/"
other = tempfile.mkdtemp(prefix="other job ").replace("\\", "/")
start = tempfile.mkdtemp(prefix="start ")
mine = tempfile.mkdtemp(prefix="my own ")
for folder in (project, other):
    for name in ("defusedxml", "numexpr", "brotli", "bcrypt", "planted_helper"):
        plant(folder, name)
os.makedirs(os.path.join(project, "planted_package"))
plant(os.path.join(project, "planted_package"), "__init__")
plant(start, "planted_start")
plant(mine, "my_helper")
old_cwd = os.getcwd()
os.chdir(start)
sys.path.insert(0, "")
sys.path.insert(1, start)
sys.path.append(mine)

import_guard.install()
p = QgsProject.instance()
undo = import_guard.watch(p)
check("" not in sys.path and start not in sys.path, "the start folder and '' are out at start")
check(not loads("planted_start"), "a file in the start folder does not load")
check(loads("my_helper"), "a folder the user added stays")

p.write(project + "/job.qgs")
# what the engine runs at every project
sys.path.append(project)
check(project not in sys.path, "the engine's append of the project folder is not taken")
for name in ("defusedxml", "numexpr", "brotli", "bcrypt", "planted_helper", "planted_package"):
    check(not loads(name), f"{name} beside the project does not load")
# the time between: the folder is on the list and no signal ran yet
list.append(sys.path, project)
check(not loads("planted_helper"), "the finder refuses it even while the folder is listed")
import_guard.purge()
check(project not in sys.path, "purge takes it out")

p.write(other + "/job2.qgs")
try:
    sys.path.remove(project)
    sys.path.append(other)              # the engine's one statement at the next project
    ok = True
except ValueError:
    ok = False
check(ok and other not in sys.path, "the engine's remove of the old folder raises nothing")
p.clear()
sys.path = list(sys.path) + [project, other]          # code that assigns a new list
check(not loads("planted_helper"), "folders of earlier projects stay refused")
import_guard.purge()
check(project not in sys.path and other not in sys.path, "and are taken out again")

with import_guard.allowed(project):
    sys.path.insert(0, project)
    check(loads("planted_helper"), "a script the user chose to run finds its own helper")
    sys.path.remove(project)
check(not loads("planted_helper"), "and only while it runs")
engine_dirs = [d for d in sys.path if d.lower().startswith(sys.prefix.lower())]
check(engine_dirs and loads("json"), "the program's own folders are untouched")
try:
    sys.path.remove(os.path.join(sys.prefix, "nowhere"))
    check(False, "removing a missing entry of ours still raises")
except ValueError:
    check(True, "removing a missing entry of ours still raises")

undo()
os.chdir(old_cwd)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
