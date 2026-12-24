r"""Team rooms in the panel, the faults of review 12-24 (phase 3), off screen.

* the waiting list and the conflicts list keep their selection while the room refreshes (L14-05);
* a panel attached twice asks about held deletions once (L14-14);
* a room is not opened while a layer's edits cannot be saved (L15-12);
* the owner key moves the host to a new computer; without it the room says so (R2-4);
* team rooms no longer offer "outside this network"; one made that way says what to do (R2-2).

Run:  engine\bin\python-qgis.bat tests\test_team_fixes_1224_ui.py
"""
import os
import sqlite3
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
from biruni.ui_kit import testing  # noqa: E402

testing.boot("ar")
from qgis.core import (QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorFileWriter,  # noqa: E402
                       QgsVectorLayer)
from qgis.PyQt.QtCore import Qt  # noqa: E402

from biruni.team import dock as td, link, session, wire  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin("dark")
wire.find_on_network = lambda *a, **k: []
wire.find_published = lambda *a, **k: []
link.find_hosts = lambda *a, **k: []
root = tempfile.mkdtemp()
prj = QgsProject.instance()


def section(name, fn):
    print(f"\n== {name} ==", flush=True)
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one fault must not hide the others
        import traceback

        traceback.print_exc()
        check(False, f"{name}: {type(e).__name__}: {e}")


def make_map(name):
    folder = os.path.join(root, name)
    os.makedirs(folder)
    mem = QgsVectorLayer("Point?crs=EPSG:32638&field=owner:string", "Parcels", "memory")
    f = QgsFeature(mem.fields())
    f.setAttributes(["first"])
    f.setGeometry(QgsGeometry.fromWkt("POINT(0 0)"))
    mem.dataProvider().addFeatures([f])
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", "parcels"
    path = os.path.join(folder, "parcels.gpkg")
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, prj.transformContext(), o)
    prj.clear()
    lyr = QgsVectorLayer(path + "|layername=parcels", "Parcels", "ogr")
    prj.addMapLayer(lyr)
    prj.write(os.path.join(folder, name + ".qgz"))
    return lyr, path


def unsaved_edit():
    lyr, path = make_map("locked")
    lyr.startEditing()
    lyr.changeAttributeValue(next(lyr.getFeatures()).id(), 1, "not saved")
    con = sqlite3.connect(path, isolation_level=None, timeout=1)
    con.execute("BEGIN EXCLUSIVE")
    node, said = None, ""
    try:
        node = session.open_room([lyr], "Locked", approve=False)
    except ValueError as e:
        said = str(e)
    finally:
        con.execute("ROLLBACK")
        con.close()
    check(node is None and "Parcels" in said, "no room is opened over edits that cannot be saved")
    check(lyr.isEditable() and lyr.isModified(), "and the edits are still there")
    if node is not None:
        session.close_room(node)
    lyr.rollBack()


def lists_and_bars():
    lyr, _ = make_map("lists")
    node = session.open_room([lyr], "Lists", approve=True)
    asked = []
    with mock.patch.object(td.TeamDock, "_held_deletes", lambda self, m: asked.append(m)):
        d = td.TeamDock(plugin)
        d.attach(node)
        d.attach(node)
        node.deletesHeld.emit("x" * 32)
        testing.pump(100)
    check(len(asked) == 1, f"attached twice, held deletions are asked about once ({len(asked)})")
    for i, name in enumerate(("alice", "mallory")):
        cid = str(i) * 32
        node.hub.waiting[cid] = {"id": cid, "name": name, "pub": "ab" * 32, "fingerprint": name, "ts": i}
    d._panel_numbers()
    d.waiting.setCurrentRow(1)
    d._panel_numbers()          # the timer fires before the click
    it = d.waiting.currentItem()
    check(it is not None and it.data(Qt.ItemDataRole.UserRole) == "1" * 32, "the chosen person stays chosen")
    d._decide(False)
    check(list(node.hub.waiting) == ["0" * 32], "and the button acts on them")
    node.hub.waiting["2" * 32] = dict(node.hub.waiting["0" * 32], id="2" * 32)
    d.waiting.clear()
    d._panel_numbers()
    d._decide(True)
    check(len(node.hub.waiting) == 2, "with several waiting and nobody chosen, nobody is let in")

    for uid in ("c1", "c2"):
        node.store.add_conflict({"uid": uid, "layer": "L1", "fid": 1, "other": "bob",
                                 "items": [{"what": "field", "field": "owner", "mine": uid, "theirs": "z"}]})
    d.refresh()
    d.conflicts.setCurrentRow(1)
    chosen = d._current_conflict()["uid"]
    d.refresh()                 # an edit arrives before "Keep mine"
    c = d._current_conflict()
    check(c is not None and c["uid"] == chosen, "the chosen conflict stays chosen")

    box = getattr(d, "outside_box", None)
    check(box is not None and box.isHidden(), "a new room shows nothing about members outside this network")
    node.store.put("external", True)
    d.refresh()
    check(box is not None and not box.isHidden(), "a room made that way says what to do")
    with mock.patch.object(node, "stop_external", wraps=node.stop_external):
        d._stop_outside()
    check(not node.store.get("external") and box.isHidden(), "and the outside link can be stopped")
    d.attach(None)
    session.close_room(node)


def owner_key():
    lyr, _ = make_map("owner")
    mine = session.identity()
    node = session.open_room([lyr], "Owner", approve=False)
    key = os.path.join(root, "room-owner.bks")
    session.export_owner_key(key, "a good password")
    with open(key, "rb") as f:
        raw = f.read()
    check(mine["seed"].encode() not in raw and bytes.fromhex(mine["seed"]) not in raw, "the key is not readable")
    session.close_room(node)
    QgsSettings().remove(session.IDENT_KEY)          # another computer
    other = session.identity()
    node = session.reopen(prj)
    check(node is not None and getattr(node, "foreign_owner", False),
          "a room opened on another computer says its members will not follow")
    session.close_room(node)
    try:
        session.import_owner_key(key, "wrong password")
        bad = False
    except ValueError:
        bad = True
    check(bad and session.identity()["id"] == other["id"], "a wrong password changes nothing")
    session.import_owner_key(key, "a good password")
    back = session.identity()
    check((back["id"], back["seed"]) == (mine["id"], mine["seed"]), "the owner key brings the identity back")
    node = session.reopen(prj)
    check(node is not None and not getattr(node, "foreign_owner", False) and node.me_id == mine["id"],
          "and the room is hosted as before")
    session.close_room(node)


section("unsaved edits (L15-12)", unsaved_edit)
section("panel lists (L14-05, L14-14, R2-2)", lists_and_bars)
section("owner key (R2-4)", owner_key)
prj.clear()
testing.gc_storm()
rc = done()
sys.stdout.flush()
os._exit(rc)
