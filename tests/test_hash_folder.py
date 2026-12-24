r"""A folder named "job #3 ملف": the room backup, the new member's copy, the crash journal and the spatial rules work,
and a copy without a layer table is a failure (review L14-01, L11-06, L22-13).

Run:  engine\bin\python-qgis.bat tests\test_hash_folder.py
"""
import gc
import json
import os
import shutil
import sqlite3
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-hash-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsPointXY, QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from biruni import edit_journal  # noqa: E402
from biruni.georules import core  # noqa: E402
from biruni.team.hub import Hub  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="job #3 ملف ")
memory = QgsVectorLayer("Point?crs=EPSG:4326&field=a:string", "m", "memory")
feature = QgsFeature(memory.fields())
feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 2)))
memory.dataProvider().addFeatures([feature, QgsFeature(feature)])
source = os.path.join(work, "roads.gpkg")
options = QgsVectorFileWriter.SaveVectorOptions()
options.layerName = "roads"
QgsVectorFileWriter.writeAsVectorFormatV3(memory, source, QgsCoordinateTransformContext(), options)
layer = QgsVectorLayer(source + "|layername=roads", "roads", "ogr")


class Room:
    """What the two copy routines read of a hub."""
    layers = {"roads": layer}
    _copy_shared_gpkgs = Hub._copy_shared_gpkgs


def rows(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT COUNT(*) FROM roads").fetchone()[0]
    finally:
        con.close()


dest = Hub.backup(Room(), os.path.join(work, "backups"))
check(rows(os.path.join(dest, "roads.gpkg")) == 2, "the room backup holds the features")
member = os.path.join(work, "member")
os.makedirs(member)
files, layer_files = Room()._copy_shared_gpkgs(member)
check(rows(os.path.join(member, layer_files["roads"])) == 2, "the new member's copy holds the features")

journal = edit_journal.JournalFile(os.path.join(work, ".biruni", "journal", "p.sqlite"))
con = journal.open()
with con:
    con.execute("INSERT INTO layers VALUES ('l', 'roads', ?, 'ogr', '', '{}', '[]', '[]', 0)", (source,))
    con.execute("INSERT INTO feats VALUES ('l', 1, 'del', NULL, NULL)")
journal.close()
found = edit_journal.read_journal(journal.path)
check(len(found) == 1 and edit_journal.journal_session(journal.path) == edit_journal.SESSION,
      "the crash journal is read back")

check(core.save(layer, [core.rule("no_overlap")]) == "gpkg", "rules are saved in the GeoPackage")
layer.setCustomProperty(core.PROP, "")
read = core.load(layer)
check(bool(read) and read["rules"][0]["kind"] == "no_overlap", "and read from it")

# a copy with no layer table (the address pointed somewhere else): said, and nothing half-made stays
empty = os.path.join(work, "empty", "roads.gpkg")
os.makedirs(os.path.dirname(empty))
sqlite3.connect(empty).close()


class Provider:
    def dataSourceUri(self):  # noqa: N802
        return empty + "|layername=roads"


class Broken(Room):
    layers = {"roads": type("L", (), {"dataProvider": lambda self: Provider()})()}


def fails(fn):
    try:
        fn()
    except OSError as e:
        return str(e)
    return ""


store = os.path.join(work, "backups2")
os.makedirs(os.path.join(store, "20000101-000000"))
said = fails(lambda: Hub.backup(Broken(), store, keep=1))
check("roads.gpkg" in said, f"an empty backup is a failure ({said[:60]})")
check(os.listdir(store) == ["20000101-000000"], "the failed copy is removed and the old backups stay")
into = tempfile.mkdtemp(dir=work)
check(bool(fails(lambda: Broken()._copy_shared_gpkgs(into))), "an empty copy for a new member is a failure")
Room.layers.clear()
del layer
gc.collect()
try:
    shutil.rmtree(work)
    check(True, "every connection was closed")
except OSError as e:
    check(False, f"every connection was closed ({e})")

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.stdout.flush()
os._exit(1 if failures else 0)
