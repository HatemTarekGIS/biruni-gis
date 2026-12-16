r"""The first package of a big project goes through a file on disk, one part at a time (S3 item 11): zipping, sealing,
writing, and - on the other computer - checking, unsealing and unzipping never hold the whole package (up to 2 GB)
in memory.

The parts are made small here (1 MB instead of 8) so that a 40 MB project shows what a 2 GB one would: the highest
memory the work asks for is measured (tracemalloc) and must stay a small part of the package.

Run:  engine\bin\python-qgis.bat tests\test_team_s3_bigpkg.py
"""
import hashlib
import os
import sys
import tempfile
import time
import tracemalloc

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.team import folder as rf, session  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


root = tempfile.mkdtemp()
office = os.path.join(root, "office")
os.makedirs(office)
gpkg = os.path.join(office, "parcels.gpkg")
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
f = QgsFeature(mem.fields())
f.setAttributes(["A"])
f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,10 0,10 10,0 10,0 0))"))
mem.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
o.layerName = "parcels"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, QgsCoordinateTransformContext(), o)
hl = QgsVectorLayer(gpkg + "|layername=parcels", "Parcels", "ogr")
prj = QgsProject.instance()
prj.addMapLayer(hl)
prj.write(os.path.join(office, "office.qgz"))
A = session.open_room([hl], "Big", approve=False)
view = os.path.join(root, "view")
os.makedirs(view)
rf.create_room_folder(A, view)
A.store.put("folder_carrier", view)
carrier = rf.FolderCarrier(A, view)

# a "project" of 40 MB that does not compress (like a raster), in three files
src = os.path.join(root, "pkgsrc")
os.makedirs(os.path.join(src, "data"))
sizes = {"data/a.tif": 17 << 20, "data/b.tif": 13 << 20, "data/c.bin": (10 << 20) + 12345}
digest = {}
for rel, n in sizes.items():
    h = hashlib.sha256()
    with open(os.path.join(src, rel), "wb") as fh:
        left = n
        while left:
            piece = os.urandom(min(left, 1 << 20))
            fh.write(piece)
            h.update(piece)
            left -= len(piece)
    digest[rel] = h.hexdigest()
with open(os.path.join(src, "versions.json"), "w", encoding="utf-8") as fh:
    fh.write('{"head": 1, "versions": [], "layer_files": {}, "extra": {}}')
total = sum(sizes.values())
A.hub.make_base = lambda: {"dir": src, "head": 1, "files": dict(sizes), "left_out": []}
rf.BASE_PART = 1 << 20

my_dir = os.path.join(rf.room_dir(view, A), "d-" + A.me_id)
os.makedirs(my_dir, exist_ok=True)
files, writes, meta = {}, [], {}
tracemalloc.start()
t0 = time.time()
pkg = carrier._ensure_base_pkg(files, writes, my_dir, time.time(), meta)
rf._perform_writes(my_dir, writes, [])
_cur, peak_build = tracemalloc.get_traced_memory()
tracemalloc.reset_peak()
check(pkg is not None and len(pkg["parts"]) >= 40, f"the package is in {len(pkg['parts']) if pkg else 0} sealed parts of 1 MB at most")
check(peak_build < total * 0.35, f"making it asked for {peak_build / 2**20:.1f} MB at the highest, the package is {total / 2**20:.0f} MB")
check(all(os.path.isfile(os.path.join(my_dir, p["name"])) and hashlib.sha256(open(os.path.join(my_dir, p["name"]), "rb").read()).hexdigest() == p["sha"]
          == files[p["name"]] for p in pkg["parts"]), "every part is on disk, and its sha is in the head's list")
stage = os.path.join(os.path.dirname(A.store.path), "stage")
leftover = os.listdir(stage) if os.path.isdir(stage) else []
check(not leftover, f"nothing is left in the room's staging folder when the parts are written ({leftover})")

# the other computer: parts are checked and unzipped one at a time
dest = os.path.join(root, "dest")
out = {"placeholders": 0, "pending": 0, "unreadable": 0}
fmap = dict(files)
tracemalloc.reset_peak()
info = rf.extract_base(my_dir, {"id": pkg["id"], "key": pkg["key"], "parts": pkg["parts"]}, dest)
_cur, peak_extract = tracemalloc.get_traced_memory()
tracemalloc.stop()
check(peak_extract < total * 0.35, f"unpacking it asked for {peak_extract / 2**20:.1f} MB at the highest")
same = all(hashlib.sha256(open(os.path.join(dest, rel), "rb").read()).hexdigest() == d for rel, d in digest.items())
check(same and info["head"] == 1, "the unpacked files are the same as the ones that were packed")
left = [x for x in os.listdir(dest) if x.endswith((".stage", ".zip", ".tmp"))]
check(not left, f"... and no temporary file is left ({left})")

# what the scan of a welcome keeps: no part's bytes
body = {"base": {"id": pkg["id"], "key": pkg["key"], "head": 1, "parts": pkg["parts"], "left_out": []}}
import inspect  # noqa: E402

src_scan = inspect.getsource(rf._scan_welcome_and_base)
check("parts_data[pname] = pdata" not in src_scan, "the scan of a welcome does not keep the parts' bytes in a dictionary")
# a part that was changed is still caught
bad = pkg["parts"][3]["name"]
with open(os.path.join(my_dir, bad), "r+b") as fh:
    fh.seek(100)
    fh.write(b"\0\0\0\0")
try:
    rf.extract_base(my_dir, {"id": pkg["id"], "key": pkg["key"], "parts": pkg["parts"]}, os.path.join(root, "dest2"))
    check(False, "a damaged part is refused")
except ValueError as e:
    check("damaged" in str(e), f"a damaged part is refused ({e})")
dest2 = os.path.join(root, "dest2")
check(not os.path.isdir(dest2) or not [x for x in os.listdir(dest2) if x.endswith((".zip", ".tmp", ".stage"))], "... and leaves no temporary file")

A.shutdown()
prj.clear()
print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
os._exit(1 if failures else 0)
