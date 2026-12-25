r"""sharing_ui.facts: quiet (no socket, no panel or server module, nothing written) and right, against the real project,
GeoPackage, presence file and layers (R5 proofs P2 and P11).

Run:  engine\bin\python-qgis.bat tests\test_sharing_facts.py
"""
import hashlib
import json
import os
import socket
import statistics
import sys
import time

from sharing_testlib import WORK, check, finish

from qgis.core import QgsProject, QgsSettings, QgsVectorFileWriter, QgsVectorLayer

opened = []
for name in ("socket", "create_connection", "getaddrinfo"):
    real = getattr(socket, name)
    if name == "socket":
        class Spy(real):
            def __init__(self, *a, **k):
                opened.append("socket")
                super().__init__(*a, **k)

        socket.socket = Spy
    else:
        setattr(socket, name, lambda *a, _r=real, _n=name, **k: (opened.append(_n), _r(*a, **k))[1])

HEAVY = ("biruni.field_photos.dock", "biruni.field_photos.server", "biruni.team.dock", "biruni.team.session",
         "biruni.pubmap.gdrive", "biruni.live_share.share", "biruni.live_share.dock", "biruni.dashboard.sharing",
         "biruni.dashboard.dock")
before = set(sys.modules)

from biruni.sharing_ui import facts  # noqa: E402


class Plugin:
    tracking = None


plugin = Plugin()
t = time.perf_counter()
empty = facts.quick(plugin)
cold = (time.perf_counter() - t) * 1000
check(not empty.saved and empty.layers == 0 and empty.fp_mode == "" and not empty.fp_paired and not empty.room
      and empty.r4 and empty.pub_online and not empty.has_dashboard, f"an empty program: {empty}")

# ---- a real project folder (name.qgz + name.gpkg) -------------------------------------------------------------------
home = os.path.join(WORK, "Survey")
os.makedirs(home)
mem = QgsVectorLayer("Point?crs=EPSG:4326&field=owner:string&field=phone:string", "p", "memory")
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName, o.layerName = "GPKG", "points"
prj = QgsProject.instance()
gpkg = os.path.join(home, "Survey.gpkg")
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, prj.transformContext(), o)
one = QgsVectorLayer(gpkg + "|layername=points", "one", "ogr")
two = QgsVectorLayer(gpkg + "|layername=points", "two", "ogr")
prj.addMapLayers([one, two])
prj.setFileName(os.path.join(home, "Survey.qgz"))
prj.write()

from biruni.share import columns  # noqa: E402

columns.set_marks(one, {"phone": True, "owner": False, "gone": True})
columns.set_marks(two, {"owner": True, "phone": False})
want = sum(len(columns.marked(x) & set(x.fields().names())) for x in (one, two))
got = facts.personal_counts()
check(got == (want, 2) and want == 4, f"personal columns are those share.columns keeps back {got} {want}")


def digest():
    return hashlib.sha256(open(gpkg, "rb").read()).hexdigest()


was = digest()
check(facts.has_dashboard() is False and digest() == was, "looking for a dashboard writes nothing in the GeoPackage")
from biruni.dashboard import model as dm  # noqa: E402

saved = dm.save(prj, dm.blank("Plots"))
was = digest()
check(facts.has_dashboard() is True and digest() == was, "a dashboard in the GeoPackage is found, read only")
dm.delete(prj, saved["id"])
check(facts.has_dashboard() is False, "deleted: none")

# ---- phones linked, from the real presence file ---------------------------------------------------------------------
from biruni.field_photos import folders, presence  # noqa: E402

folder = folders.folder_for()
os.makedirs(folder, exist_ok=True)
check(facts.quick(plugin).fp_paired is False, "no phone yet")
p = presence.Presence(folder)
p.note_hs({"d": "dev1", "name": "Ali", "tm": "live"})
p.save(force=True)
check(os.path.isfile(os.path.join(folder, presence.FILE)) and presence.FILE == "team_seen.json", "the real file")
f = facts.quick(plugin)
check(f.fp_paired is True, "a phone that was seen counts as linked")
check(f.saved and f.layers == 2 and f.personal_columns == 4 and f.personal_layers == 2, f"the project's facts {f}")

for value, mode in (("local", "local"), ("bridge", "bridge"), ("own", "own"), ("internet", "bridge"), ("junk", "")):
    QgsSettings().setValue("biruni/field-photos/mode", value)
    check(facts.quick(plugin).fp_mode == mode, f"saved mode {value!r} reads {mode!r}")
os.environ["BIRUNI_PUBMAP_FILE_ONLY"] = "1"
check(facts.quick(plugin).pub_online is False, "file-only publishing is seen")
os.environ.pop("BIRUNI_PUBMAP_FILE_ONLY")

# ---- a source that cannot be read leaves the default, the rest stays ----------------------------------------------
real = facts.personal_counts
facts.personal_counts = lambda project=None: 1 / 0
f = facts.quick(plugin)
facts.personal_counts = real
check(f.personal_columns == 0 and f.layers == 2, "one unreadable fact does not stop the others")

# ---- quiet ----------------------------------------------------------------------------------------------------------
check(not opened, f"no socket, no name looked up {opened}")
heavy = [m for m in HEAVY if m in sys.modules and m not in before]
check(not heavy, f"no panel or server module imported {heavy}")
settings_before = {k: str(QgsSettings().value(k)) for k in QgsSettings().allKeys()}
prj.setDirty(False)
facts.quick(plugin)
check({k: str(QgsSettings().value(k)) for k in QgsSettings().allKeys()} == settings_before and not prj.isDirty(),
      "nothing written")

times = []
for _ in range(20):
    t = time.perf_counter()
    facts.quick(plugin)
    times.append((time.perf_counter() - t) * 1000)
med = statistics.median(times)
for name, fn in (("drive", facts._drive_desktop), ("network", facts._has_network)):
    t = time.perf_counter()
    fn()
    print(f"one look at {name}: {(time.perf_counter() - t) * 1000:.1f} ms", flush=True)
print(f"facts.quick: first {cold:.0f} ms (with imports), then median {med:.1f} ms", flush=True)
check(med < 30, f"under 30 ms once warm ({med:.1f})")

# ---- reach: only through team.finder, never here ----------------------------------------------------------------------
from biruni.team import finder  # noqa: E402

for answer, want in ((True, True), (False, False), (None, True)):
    finder.relay_reachable = lambda a=answer: a
    check(facts.reach("relay") is want, f"reach: {answer} -> {want}")
finish()
