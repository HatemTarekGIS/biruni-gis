r"""Saved views: the note goes to the view it was typed for, the tour leaves typing alone, a user file that cannot be
read is never overwritten, a layer list matches each entry once, and a delete is undone only in its own project.

Run:  engine\bin\python-qgis.bat tests\test_sweep_stops.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from qgis.core import QgsApplication, QgsProject, QgsRectangle, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QEvent, Qt  # noqa: E402
from qgis.PyQt.QtGui import QKeyEvent  # noqa: E402
from qgis.PyQt.QtWidgets import QLineEdit  # noqa: E402

from biruni.stops import model, pane, tour  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
TMP = tempfile.mkdtemp()
QgsApplication.bookmarkManager().initialize(os.path.join(TMP, "bookmarks.xml"))
plugin = T.make_plugin()
plugin.activity = None
mw, canvas = plugin.iface.mainWindow(), plugin.iface.mapCanvas()
mw.setCentralWidget(canvas)
mw.show()
canvas.setExtent(QgsRectangle(30, 29, 31, 30))
project = QgsProject.instance()
store = model.store_for(plugin)
a = store.capture(canvas, name="A", thumb=False)
b = store.capture(canvas, name="B", thumb=False)

# ---- L30-08: a note typed just before another view is clicked -----------------------------------------------
dock = pane.open_pane(plugin)
testing.pump(60)
dock.list.select_ids([a.id])
testing.pump(30)
dock.note.setFocus()
dock.note.setPlainText("gate north")
dock.list.select_ids([b.id])          # before the 700 ms timer fires
testing.pump(900)
check(store.get(a.id).note == "gate north" and store.get(b.id).note == "",
      f"the note goes to the view it was typed for: {store.get(a.id).note!r} / {store.get(b.id).note!r}")
check(dock.note.toPlainText() == "", "and the card shows the new view's note")
dock.note.setPlainText("typed then saved")
path = os.path.join(TMP, "p.qgz")
project.write(path)
project.clear()
project.read(path)
testing.pump(50)
check(store.get(b.id) is not None and store.get(b.id).note == "typed then saved", "saving the project takes a note being typed")

# ---- L30-14: the tour leaves text boxes and other windows alone ----------------------------------------------
edit = QLineEdit(mw)
edit.show()
mw.activateWindow()
t = tour.start_tour(plugin, store.stops(), pause_s=30)
testing.pump(50)


def press(widget, key, text=""):
    ev = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text)
    app.sendEvent(widget, ev)


edit.setFocus()
testing.pump(20)
press(edit, Qt.Key.Key_Space, " ")
press(edit, Qt.Key.Key_Left)
check(edit.text() == " " and not t.paused and t.index == 0, f"Space and arrows stay in a text box: {edit.text()!r}")
canvas.setFocus()
testing.pump(20)
press(canvas, Qt.Key.Key_Space)
check(t.paused, "on the map Space still pauses")
t.stop()

# ---- L30-16: each entry of a layer list is matched once ------------------------------------------------------
project.clear()
one = QgsVectorLayer("Point?crs=EPSG:4326", "wells", "memory")
two = QgsVectorLayer("Point?crs=EPSG:4326", "wells", "memory")   # a duplicate: same name and source
other = QgsVectorLayer("Point?crs=EPSG:4326&field=x:int", "other", "memory")
for lyr in (one, two, other):
    project.addMapLayer(lyr)
root = project.layerTreeRoot()
found = model.apply_layers([{"id": one.id(), "name": "wells", "source": one.source()}], project)
shown = [root.findLayer(x.id()).itemVisibilityChecked() for x in (one, two, other)]
check(found == 1 and shown == [True, False, False], f"a view that showed one copy shows that one only: {shown}")
found = model.apply_layers([{"id": "gone", "name": "other", "source": "elsewhere"}], project)
check(found == 1 and root.findLayer(other.id()).itemVisibilityChecked(), "by name when id and source are gone")

# ---- L30-17: undo stays in its project -----------------------------------------------------------------------
project.clear()
c = store.capture(canvas, name="C", thumb=False)
testing.pump(50)
dock.list.select_ids([c.id])
dock.delete_selected()
project.clear()                      # another project
testing.pump(50)
dock.undo()
testing.pump(50)
check([s.name for s in store.stops(model.PROJECT)] == [], f"nothing comes into the other project: {[s.name for s in store.stops()]}")
check(not dock.undo_bar.isVisible(), "and the undo bar is gone")

# ---- L30-15: a user file that cannot be read is kept ----------------------------------------------------------
user_file = os.path.join(TMP, "biruni-stops.json")
u = model.StopsStore(project, plugin.iface, user_file=user_file)
kept = u.capture(canvas, name="for all", scope=model.USER, thumb=False)
u.update(kept.id, note="precious")
good = open(user_file, "rb").read()


def fresh():
    return model.StopsStore(project, plugin.iface, user_file=user_file)


bar = []


class Bar:
    def pushWarning(self, *args):  # noqa: N802
        bar.append(args)


plugin.iface.messageBar = lambda: Bar()
# locked for a moment: read fails, the next change must not write an empty file over it
real_open = model.open if hasattr(model, "open") else open


def locked(path_, *args, **kw):
    if os.path.abspath(path_) == os.path.abspath(user_file) and "r" in (args[0] if args else kw.get("mode", "r")):
        raise PermissionError("locked")
    return real_open(path_, *args, **kw)


model.open = locked
s2 = fresh()
s2.capture(canvas, name="while locked", scope=model.USER, thumb=False)
del model.open
check(open(user_file, "rb").read() == good, "a locked file is left as it was")
check(bar, "and it is said")
check(s2.get(kept.id).note == "precious", "it is read again once it is free")
# damaged: kept aside, never lost
with open(user_file, "wb") as f:
    f.write(good[:-7])
bar.clear()
s3 = fresh()
s3.capture(canvas, name="after damage", scope=model.USER, thumb=False)
aside = [n for n in os.listdir(TMP) if n.startswith("biruni-stops.json.damaged")]
check(len(aside) == 1 and open(os.path.join(TMP, aside[0]), "rb").read() == good[:-7], f"the damaged file is kept aside: {aside}")
check(bar, "and it is said")
# a write that fails is said
bar.clear()
s4 = model.StopsStore(project, plugin.iface, user_file=os.path.join(TMP, "p.qgz", "no", "stops.json"))
s4.capture(canvas, name="cannot write", scope=model.USER, thumb=False)
check(bar, "a file that cannot be written is said")
pane.close_pane(plugin)
raise SystemExit(done())
