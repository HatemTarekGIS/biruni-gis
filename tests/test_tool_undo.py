r"""Taking a run back: only what the run did, and only while nothing else happened to the layer.

Run:  engine\bin\python-qgis.bat tests\test_tool_undo.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tool_run_lib as lib  # noqa: E402
from qgis.core import QgsGeometry, QgsProject, QgsVectorFileWriter, QgsCoordinateTransformContext  # noqa: E402
from qgis.core import QgsVectorLayer  # noqa: E402

from biruni.tool_window import result, undo  # noqa: E402

testing = lib.testing
check, done = testing.checker()
iface = lib.use_iface()
import tempfile  # noqa: E402

tmp = tempfile.mkdtemp(prefix="undo_")


def state(layer):
    """Every feature as it is now, the edit buffer included."""
    return sorted((f.id(), f.geometry().asWkt(6), str(f.attributes())) for f in layer.getFeatures())


def fresh(n=20, name="parcels", ogr=False):
    lib.clear()
    made = testing.make_layer("polygon", n, "EPSG:32636")
    made.setName(name)
    if ogr:
        path = os.path.join(tempfile.mkdtemp(dir=tmp), name + ".gpkg")
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName = "GPKG"
        QgsVectorFileWriter.writeAsVectorFormatV3(made, path, QgsCoordinateTransformContext(), o)
        made = QgsVectorLayer(path, name, "ogr")
    QgsProject.instance().addMapLayer(made)
    iface.active = made
    return made


def translate(layer, **kw):
    return lib.run("native:translategeometry", {"DELTA_X": 5}, in_place=True, **kw)


def card(record):
    c = result.card(record, record.host)
    c.show()
    testing.pump(10)
    return c


def move_one(layer):
    fid = next(layer.getFeatures()).id()
    g = QgsGeometry(layer.getFeature(fid).geometry())
    g.translate(100, 100)
    layer.beginEditCommand("mine")
    layer.changeGeometry(fid, g)
    layer.endEditCommand()


# ---- the engine's in-place run -----------------------------------------------------------------------------------
for ogr in (False, True):
    kind = "gpkg" if ogr else "memory"
    layer = fresh(ogr=ogr)
    before = state(layer)
    r = translate(layer)
    st = layer.undoStack()
    check(r.ok and r.changes and r.changes[0]["edited"] == 20, f"{kind}: 20 features changed ({r.changes})")
    check(st.text(st.index() - 1) == r.host.alg.displayName(), f"{kind}: the top command is the tool's ({st.text(st.index() - 1)})")
    check(r.outputs == [], "in place: nothing is listed as a new result")
    check(undo.can(r.ticket.undo), f"{kind}: it can be taken back")
    c = card(r)
    t = lib.texts(c)
    check("Features changed in parcels: 20." in t and "Not saved yet." in t, f"the card says it ({t[:200]!r})")
    check(c.undo_button.isVisibleTo(c.widget()) and c.save_button.isVisibleTo(c.widget()), "undo and save are shown")
    c.undo_button.click()
    check(state(layer) == before, f"{kind}: undo gives the shapes back exactly")
    check(not c.undo_button.isVisibleTo(c.widget()) and "These changes have been taken back." in lib.texts(c),
          "and the card says so")

# the user's own unsaved edit from before the run stays
layer = fresh()
layer.startEditing()
move_one(layer)
mine = state(layer)
r = translate(layer)
check(r.changes[0]["had_edits"] and undo.undo(r.ticket.undo) == 1 and state(layer) == mine,
      "only the run is taken back: the edit made before stays")

# selected only
layer = fresh()
layer.selectByIds([1, 2, 3])
r = translate(layer)
check(r.changes[0]["edited"] == 3 and r.ticket.count_in == 3 and r.ticket.selected_only, "selected only: 3")

# ---- after anything else there is no button ------------------------------------------------------------------------
def gone(what, then, expect):
    layer = fresh(ogr=True)
    r = translate(layer)
    c = card(r)
    check(c.undo_button.isVisibleTo(c.widget()), f"{what}: there before")
    then(layer)
    testing.pump(10)
    check(not undo.can(r.ticket.undo) and undo.undo(r.ticket.undo) == 0, f"{what}: cannot be taken back")
    check(not c.undo_button.isVisibleTo(c.widget()), f"{what}: the button goes")
    t = lib.texts(c)
    check(expect in t, f"{what}: the card says {expect!r} ({t[:260]!r})")
    return layer, r, c


gone("a later edit", move_one, "Not saved yet.")
layer, r, c = gone("a later edit then Ctrl+Z", lambda l: (move_one(l), l.undoStack().undo()), "Not saved yet.")
gone("the user's own Ctrl+Z", lambda l: l.undoStack().undo(), "These changes have been taken back.")
layer, r, c = gone("saved", lambda l: l.commitChanges(), "Saved.")
check(not c.save_button.isVisibleTo(c.widget()), "nothing left to save")
gone("rolled back", lambda l: l.rollBack(), "have been discarded")
gone("taken back, then saved", lambda l: (l.undoStack().undo(), l.commitChanges()),
     "These changes have been taken back.")
layer, r, c = gone("the layer removed", lambda l: QgsProject.instance().removeMapLayer(l.id()),
                   "no longer in the map")

# the card's own save button
layer = fresh(ogr=True)
r = translate(layer)
moved = state(layer)
c = card(r)
c.save_button.click()
check(not layer.isModified() and layer.isEditable(), "save writes the edits and keeps the edit session")
check(state(QgsVectorLayer(layer.source(), "x", "ogr")) == moved and "Saved." in lib.texts(c), "they are in the file")

# ---- stopped part way ---------------------------------------------------------------------------------------------
layer = fresh()
before = state(layer)
seen = []


def stop_after_five(widget):
    def changed(_fid, _g):
        seen.append(1)
        if len(seen) == 5:
            widget.feedback.cancel()

    layer.geometryChanged.connect(changed)


r = translate(layer, during=stop_after_five)
check(r is not None and r.cancelled, "cancelled in place, part way")
check(r.changes and 0 < r.changes[0]["edited"] < 20 and undo.can(r.ticket.undo),
      f"what had changed by then is counted ({r.changes and r.changes[0]['edited']})")
t = lib.texts(card(r))
check("stopped part way" in t and "Cancelled" in t, "and said")
undo.undo(r.ticket.undo)
check(state(layer) == before, "nothing of the cancelled run is left")

# ---- Biruni's own tools that change a layer in place ---------------------------------------------------------------
def with_names(values):
    lib.clear()
    made = QgsVectorLayer("Point?crs=EPSG:32636&field=name:string", "people", "memory")
    from qgis.core import QgsFeature

    feats = []
    for i, v in enumerate(values):
        f = QgsFeature(made.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"Point({i} {i})"))
        f.setAttributes([v])
        feats.append(f)
    made.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(made)
    return made


layer = with_names(["  Ahmed  ", "Mona   Ali", "Sara", "x  "])
before = state(layer)
r = lib.run("biruni:cleantable", {"INPUT": layer, "IN_PLACE": True})
check(r is not None and r.ok, f"clean my table in place runs ({lib.boxes})")
check(r.changes and r.changes[0]["edited"] >= 2 and undo.can(r.ticket.undo),
      f"it is seen and can be taken back ({r.changes})")
undo.undo(r.ticket.undo)
check(state(layer) == before, "clean my table: undo gives the values back")

layer = with_names(["Mohammed"] * 5 + ["Mohamed", "Mohammed"])
before = state(layer)
r = lib.run("biruni:spellvalues", {"INPUT": layer, "FIELD": "name", "APPLY": True, "THRESHOLD": 0.8})
check(r is not None and r.ok and r.changes and r.changes[0]["edited"] == 1 and undo.can(r.ticket.undo),
      f"spelling in place is seen ({r and r.changes})")
check(r.outputs and r.outputs[0]["count"] > 0, "and its list of variants is a result")
undo.undo(r.ticket.undo)
check(state(layer) == before, "spelling: undo gives the value back")

layer = with_names(["Sara", "Sara"])
r = lib.run("biruni:spellvalues", {"INPUT": layer, "FIELD": "name", "APPLY": True})
check(r.changes == [] and not undo.can(r.ticket.undo), "a run that changed nothing offers nothing")
check("Undo" not in lib.texts(card(r)), "and shows no button")

# ---- a background run never offers to take back what the user did meanwhile ----------------------------------
layer = fresh()
layer.startEditing()
r = lib.run("native:buffer", {"INPUT": layer, "DISTANCE": 1}, during=lambda _w: move_one(layer))
check(r.ticket.undo is None and r.changes == [] and not undo.can(r.ticket.undo),
      "a tool that runs in the background has no undo")

# ---- a command merged into the user's own cannot be taken back alone ------------------------------------------
layer = fresh()
layer.startEditing()
fid = next(layer.getFeatures()).id()


def nudge(dx):
    g = QgsGeometry(layer.getFeature(fid).geometry())
    g.translate(dx, 0)
    layer.changeGeometry(fid, g)


nudge(1)
token = undo.mark([layer.id()])
count = layer.undoStack().index()
nudge(2)
undo.seal(token)
merged = layer.undoStack().index() == count
check(merged == (not undo.can(token)), f"merged={merged}: offered only when the command stands alone")

rc = done()
sys.stdout.flush()
os._exit(rc)
