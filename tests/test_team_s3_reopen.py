r"""Reopening a room whose saved code this computer can no longer decrypt (S3 item 8): the map asks for the code
instead of staying silent - and a wrong code is not accepted for a room that knows its tag.

The code is kept encrypted for this Windows user (DPAPI): a map copied to another computer, or a profile that was
renewed, keeps the room's database but not a code that can be read.

Run:  engine\bin\python-qgis.bat tests\test_team_s3_reopen.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.team import code as codes, current, dock as td, session  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


root = tempfile.mkdtemp()
gpkg = os.path.join(root, "parcels.gpkg")
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
f = QgsFeature(mem.fields())
f.setAttributes(["A"])
f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,10 0,10 10,0 10,0 0))"))
mem.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
o.layerName = "parcels"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, QgsCoordinateTransformContext(), o)
lyr = QgsVectorLayer(gpkg + "|layername=parcels", "Parcels", "ogr")
prj = QgsProject.instance()
prj.addMapLayer(lyr)
prj.setCrs(lyr.crs())
prj.write(os.path.join(root, "map.qgz"))

node = session.open_room([lyr], "Reopen test", approve=False)
code = session.room_code(node)
db = session.store_path(root)
session.close_room(node)

# a map moved to a computer that cannot read the saved code: the database holds something that does not decrypt
st = Store(db)
real_saved = st.get("code")
st.put("code", "bm90LWEtZHBhcGktYmxvYg==")
st.close()
try:
    session.reopen()
    check(False, "a room whose saved code cannot be read asks for it")
except session.CodeNeeded as e:
    check("Reopen test" in e.name and not e.wrong, f"a room whose saved code cannot be read asks for it ({e.name})")
except Exception as e:  # noqa: BLE001
    check(False, f"asks with CodeNeeded, not {e!r}")
else:
    pass
check(current() is None, "... and nothing is half opened")

# the right code opens the room and is kept again for next time
n = session.reopen(code=code)
check(n is not None and n.role == "host" and codes.RoomKeys(code).tag == n.keys.tag, "the right code opens the room")
session.close_room(n)
st = Store(db)
check(codes.normalize(session._unprotect(st.get("code", ""))) == codes.normalize(code), "... and it is saved again for this computer")
check(st.get("tag") == codes.RoomKeys(code).tag, "... with the room's tag, to check a code the next time")
st.put("code", "bm90LWEtZHBhcGktYmxvYg==")
st.close()

# a wrong code, well formed, for a room that knows its tag
other = codes.new_code()
try:
    session.reopen(code=other)
    check(False, "another room's code is not accepted")
except session.CodeNeeded as e:
    check(e.wrong, "another room's code is not accepted")
try:
    session.reopen(code="not a code")
    check(False, "something that is not a code is not accepted")
except session.CodeNeeded as e:
    check(e.wrong, "something that is not a code is not accepted")

# the map's opening (dock.on_project_read) asks, and tells when nobody answered
notices = []


class Bar:
    def pushMessage(self, title, text, level=0, duration=0):  # noqa: N802
        notices.append(text)


class Iface:
    def __init__(self):
        from qgis.gui import QgsMapCanvas
        from qgis.PyQt.QtWidgets import QMainWindow

        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)

    def mainWindow(self):  # noqa: N802
        return self.mw

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def activeLayer(self):  # noqa: N802
        return None

    def messageBar(self):  # noqa: N802
        return Bar()


class Theme:
    def tokens(self):
        return {k: "#888888" for k in ("text", "text_dim", "accent", "panel", "border", "accent_text",
                                       "accent_hover", "mid", "icon")}


class Plugin:
    def __init__(self):
        self.iface = Iface()
        self.theme = Theme()
        self.toolbox = None


plugin = Plugin()
asked = []
answers = [None]
td._ask_code = lambda parent, name, wrong=False: (asked.append((name, wrong)), answers.pop(0))[1]
td.on_project_read(plugin)
check(asked and asked[0][0] == "Reopen test", f"the map asks for the code of its room ({asked})")
check(any("Reopen test" in t for t in notices) and current() is None,
      f"... and says the room was not opened when nobody gave a code ({notices})")
asked.clear()
notices.clear()
answers[:] = [other, code]
td.on_project_read(plugin)
check(len(asked) == 2 and asked[1][1] is True, f"a wrong code is asked again, saying it was wrong ({asked})")
check(current() is not None and current().role == "host", "... and the right one opens the room in the panel")
# item 9: a join refused because of the clock says so in words, not "HTTP 403"
from biruni.team import wire  # noqa: E402

jd = td.JoinDialog(plugin.iface.mainWindow())
jd._done(None, wire.CLOCK_TEXT)
check("clock" in jd.state.text().lower() and "Joining failed" not in jd.state.text() and "403" not in jd.state.text(),
      f"a join refused because of the clock says the clock is wrong ({jd.state.text()})")
jd._done(None, "HTTP 403")
check("Joining failed" in jd.state.text(), "... and any other 403 is still reported as it was")
td.close_dock(plugin)
if current() is not None:
    session.close_room(current())

print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
os._exit(1 if failures else 0)
