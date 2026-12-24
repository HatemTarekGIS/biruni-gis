"""The offline copy of a feature service layer never duplicates or destroys data on the server (review 12-24,
L18-01, L18-02, L18-03, L18-11, L18-12), against tests/arcgis_strict_mock.py on 127.0.0.1 - the features on the
server are counted after every step.

Run:  engine\\bin\\python-qgis.bat tests\\test_arcgis_offline_sync.py
"""
import json
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
from osgeo import ogr  # noqa: E402
from qgis.core import (QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer,  # noqa: E402
                       QgsVectorLayerUtils)

from arcgis_strict_mock import Layer, Server  # noqa: E402
from biruni.arcgis_services import offline  # noqa: E402
from biruni.arcgis_services.rest import AUTH_APIKEY, Client, Connection, NeedsConfirmation, RestError  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_off_")
N = [0]


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def case(fn):
    print("---", fn.__name__)
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one broken case does not hide the others
        traceback.print_exc()
        check(False, f"{fn.__name__} raised {type(e).__name__}: {e}")


NAME = {"name": "name", "type": "esriFieldTypeString", "length": 40}


def line(y):
    return {"paths": [[[0, y], [10, y]]]}


def make(n=3, **kw):
    kw.setdefault("fields", [NAME])
    kw.setdefault("rows", [({"name": f"p{i}"}, line(i * 10)) for i in range(1, n + 1)])
    srv = Server(Layer(**kw))
    N[0] += 1
    path = os.path.join(TMP, f"c{N[0]}.gpkg")
    client = Client(Connection("c", srv.root), timeout=10)
    table = offline.take_offline(client, srv.url, path)
    return srv, client, path, table


def edit(path, table):
    lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
    assert lyr.isValid() and lyr.startEditing()
    return lyr


def save(lyr):
    assert lyr.commitChanges(), lyr.commitErrors()


def feat(lyr, name):
    return next(f for f in lyr.getFeatures() if f["name"] == name)


def add(lyr, name, wkt):
    f = QgsVectorLayerUtils.createFeature(lyr)
    f.setAttribute("name", name)
    f.setGeometry(QgsGeometry.fromWkt(wkt))
    assert lyr.addFeature(f)


def names(srv):
    return sorted(f["attributes"]["name"] for f in srv.layer.store.values())


def edits_sent(srv):
    return [q for op, q in srv.layer.requests if op == "applyEdits"]


def nothing(p):
    return (len(p.adds), len(p.updates), len(p.deletes)) == (0, 0, 0)


# ---- L18-01: whatever the object id is called ----------------------------------------------------------------------
def object_id_names():
    for oid in ("FID", "fid", "OBJECTID", "geom", "biruni_fid", "my id"):
        srv, client, path, table = make(oid=oid)
        p = offline.pending(path, table)
        rep = offline.sync(client, path, table)
        check(nothing(p) and len(srv.layer.store) == 3 and not edits_sent(srv) and
              (rep.added, rep.changed, rep.deleted) == (0, 0, 0),
              f"id field {oid!r}: no edit, nothing sent ({len(p.adds)} adds; {len(srv.layer.store)} on the server)")
        lyr = edit(path, table)
        lyr.changeAttributeValue(feat(lyr, "p2").id(), lyr.fields().indexOf("name"), "two")
        save(lyr)
        offline.sync(client, path, table)
        check(names(srv) == ["p1", "p3", "two"] and srv.layer.store[2]["attributes"]["name"] == "two",
              f"id field {oid!r}: a change stays a change")
        srv.close()


def ordinary_field_named_fid():
    srv, client, path, table = make(oid="OBJECTID", fields=[NAME, {"name": "fid", "type": "esriFieldTypeInteger"}],
                                    rows=[({"name": "a", "fid": 7}, line(0)), ({"name": "b", "fid": 7}, line(1))])
    lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
    check([f["fid"] for f in lyr.getFeatures()] == [7, 7], "an ordinary server field called fid is kept")
    offline.sync(client, path, table)
    check(len(srv.layer.store) == 2 and not edits_sent(srv), "and nothing is sent")
    srv.close()


def missing_id_column_stops():
    srv, client, path, table = make()
    ds = ogr.Open(path, 1)
    lyr = ds.GetLayerByName(table)
    lyr.DeleteField(lyr.GetLayerDefn().GetFieldIndex("OBJECTID"))
    ds = None
    try:
        offline.sync(client, path, table)
        check(False, "a copy without the id column is refused")
    except offline.OfflineError as e:
        check("OBJECTID" in str(e), f"a copy without the id column is refused ({e})")
    check(len(srv.layer.store) == 3 and not edits_sent(srv), "server untouched")
    srv.close()


def rewritten_ids_stop():
    srv, client, path, table = make()
    lyr = edit(path, table)
    for f in list(lyr.getFeatures()):
        lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("OBJECTID"), None)
    save(lyr)
    try:
        offline.sync(client, path, table)
        check(False, "cleared object ids stop the sync")
    except offline.OfflineError as e:
        check(True, f"cleared object ids stop the sync ({e})")
    check(names(srv) == ["p1", "p2", "p3"] and not edits_sent(srv), "nothing added, nothing deleted")
    srv.close()


def no_id_field_no_download():
    srv = Server(Layer(oid="", fields=[NAME]))
    try:
        offline.take_offline(Client(Connection("c", srv.root)), srv.url, os.path.join(TMP, "none.gpkg"))
        check(False, "a layer without an object id is not downloaded")
    except offline.OfflineError:
        check(not os.path.exists(os.path.join(TMP, "none.gpkg")), "no id field: stopped, no file left")
    srv.close()


def download_again():
    srv, client, path, table = make()
    srv.layer.store[1]["attributes"]["name"] = "newer"
    offline.take_offline(client, srv.url, path)
    lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
    check(lyr.featureCount() == 3 and "newer" in [f["name"] for f in lyr.getFeatures()] and
          nothing(offline.pending(path, table)), "a copy with nothing to send is refreshed in place")
    offline.sync(client, path, table)
    check(len(srv.layer.store) == 3 and not edits_sent(srv), "and nothing is sent afterwards")
    srv.close()


def table_without_shapes():
    srv, client, path, table = make(gtype=None, rows=[({"name": "a"}, None)])
    check(nothing(offline.pending(path, table)), "a table: nothing pending after download")
    ds = ogr.Open(path, 1)
    lyr = ds.GetLayerByName(table)
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("name", "b")
    lyr.CreateFeature(f)
    ds = None
    srv.layer.drop_after = 1
    try:
        offline.sync(client, path, table)
    except RestError:
        pass
    offline.sync(client, path, table)
    check(names(srv) == ["a", "b"], "a table row with a lost answer is there once")
    srv.close()


def cut_and_paste():
    """The original is gone and one row carries its ids: it is that feature, moved (GlobalID and history stay)."""
    for same_gid in (True, False):
        srv, client, path, table = make(global_ids=True)
        lyr = edit(path, table)
        src = feat(lyr, "p1")
        f = QgsFeature(src)
        f.setAttribute("biruni_fid", None)
        f.setAttribute("name", "moved")
        if not same_gid:        # pasted from another layer that happens to use the same object id
            f.setAttribute("GlobalID", "{FOREIGN}")
        lyr.addFeature(f)
        lyr.deleteFeature(src.id())
        save(lyr)
        rep = offline.sync(client, path, table)
        want = (0, 1, 0) if same_gid else (1, 0, 1)
        check((rep.added, rep.changed, rep.deleted) == want and len(srv.layer.store) == 3,
              f"cut and paste, same GlobalID={same_gid}: {rep.text()}")
        srv.close()


# ---- L18-02: split and copy-paste ----------------------------------------------------------------------------------
def split_offline():
    for gids in (False, True):
        srv, client, path, table = make(global_ids=gids, use_global_ids=gids)
        before = dict((o, f["attributes"].get("GlobalID")) for o, f in srv.layer.store.items())
        lyr = edit(path, table)
        lyr.selectByIds([feat(lyr, "p1").id()])
        lyr.splitFeatures([QgsPointXY(4, 5), QgsPointXY(4, 15)])
        save(lyr)
        check(lyr.featureCount() == 4, "split in the copy")
        rep = offline.sync(client, path, table)
        xs = sorted((f["geometry"]["paths"][0][0][0], f["geometry"]["paths"][0][-1][0])
                    for f in srv.layer.store.values() if f["geometry"]["paths"][0][0][1] == 10)
        check((rep.added, rep.changed, rep.deleted) == (1, 1, 0) and len(srv.layer.store) == 4 and
              xs == [(0, 4), (4, 10)], f"gids={gids}: both parts on the server ({rep.text()}; {xs})")
        if gids:
            new = max(srv.layer.store)
            check(srv.layer.store[new]["attributes"]["GlobalID"] not in before.values() and
                  srv.layer.store[1]["attributes"]["GlobalID"] == before[1],
                  "the new part has its own GlobalID; the original keeps its own")
        check(nothing(offline.pending(path, table)), "nothing pending")
        offline.sync(client, path, table)
        check(len(srv.layer.store) == 4, "a second sync adds nothing")
        lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
        check(sorted(f["OBJECTID"] for f in lyr.getFeatures()) == [1, 2, 3, 4], "the copy has its own id")
        srv.close()


def copy_and_paste():
    srv, client, path, table = make(global_ids=True, use_global_ids=False)
    lyr = edit(path, table)
    src = feat(lyr, "p2")
    for dy in (1, 2):
        f = QgsFeature(src)
        f.setAttribute("biruni_fid", None)
        g = QgsGeometry(src.geometry())
        g.translate(0, dy)
        f.setGeometry(g)
        f.setAttribute("name", f"copy{dy}")
        lyr.addFeature(f)
    save(lyr)
    original = json.dumps(srv.layer.store[2], sort_keys=True)
    rep = offline.sync(client, path, table)
    check((rep.added, rep.changed) == (2, 0) and len(srv.layer.store) == 5 and
          json.dumps(srv.layer.store[2], sort_keys=True) == original,
          f"two pasted copies are two adds, the original is untouched ({rep.text()})")
    check(len({f["attributes"]["GlobalID"] for f in srv.layer.store.values()}) == 5, "no GlobalID follows a copy")
    srv.close()


def duplicate_then_original_edited():
    """The copy stored before the original in no way decides: the original row is the update."""
    srv, client, path, table = make()
    lyr = edit(path, table)
    src = feat(lyr, "p1")
    f = QgsFeature(src)
    f.setAttribute("biruni_fid", None)
    f.setAttribute("name", "dup")
    lyr.addFeature(f)
    lyr.changeAttributeValue(src.id(), lyr.fields().indexOf("name"), "one")
    save(lyr)
    offline.sync(client, path, table)
    check(names(srv) == ["dup", "one", "p2", "p3"] and srv.layer.store[1]["attributes"]["name"] == "one",
          "one update on the original, one add")
    srv.close()


def merge_then_failed_update_keeps_the_others():
    srv, client, path, table = make(rows=[({"name": "a"}, {"paths": [[[0, 0], [5, 0]]]}),
                                          ({"name": "b"}, {"paths": [[[5, 0], [10, 0]]]})])
    lyr = edit(path, table)
    a = feat(lyr, "a")
    lyr.changeGeometry(a.id(), QgsGeometry.fromWkt("MULTILINESTRING((0 0,10 0))"))
    lyr.deleteFeature(feat(lyr, "b").id())
    save(lyr)
    srv.layer.fail = lambda kind, f: kind == "update"
    rep = offline.sync(client, path, table)
    check(len(srv.layer.store) == 2 and rep.deleted == 0 and rep.errors,
          "the merged shape was refused: the merged-away part is not deleted")
    srv.layer.fail = None
    offline.sync(client, path, table)
    check(len(srv.layer.store) == 1 and nothing(offline.pending(path, table)), "and both are sent once it works")
    srv.close()


def split_piece_refused_keeps_the_line():
    srv, client, path, table = make()
    lyr = edit(path, table)
    lyr.selectByIds([feat(lyr, "p1").id()])
    lyr.splitFeatures([QgsPointXY(4, 5), QgsPointXY(4, 15)])
    save(lyr)
    srv.layer.fail = lambda kind, f: kind == "add"
    offline.sync(client, path, table)
    g = srv.layer.store[1]["geometry"]["paths"][0]
    check(len(srv.layer.store) == 3 and (g[0][0], g[-1][0]) == (0, 10),
          "a split whose new part is refused does not shorten the line on the server")
    srv.layer.fail = None
    offline.sync(client, path, table)
    check(len(srv.layer.store) == 4 and nothing(offline.pending(path, table)), "both parts go on the next sync")
    srv.close()


# ---- L18-03: the connection drops ----------------------------------------------------------------------------------
def edited_copy(**kw):
    srv, client, path, table = make(**kw)
    lyr = edit(path, table)
    add(lyr, "new1", "MULTILINESTRING((0 90,10 90))")
    add(lyr, "new2", "MULTILINESTRING((0 91,10 91))")
    lyr.changeAttributeValue(feat(lyr, "p1").id(), lyr.fields().indexOf("name"), "one")
    lyr.deleteFeature(feat(lyr, "p3").id())
    save(lyr)
    return srv, client, path, table


WANT = ["new1", "new2", "one", "p2"]


def answer_lost():
    for gids in (False, True):
        srv, client, path, table = edited_copy(global_ids=gids, use_global_ids=gids)
        for attempt in range(4):
            srv.layer.drop_after = 1
            try:
                offline.sync(client, path, table)
            except RestError:
                pass
        srv.layer.drop_after = 0
        rep = offline.sync(client, path, table)
        check(names(srv) == WANT, f"gids={gids}: answers lost, the server has each feature once ({names(srv)})")
        check(not rep.conflicts and nothing(offline.pending(path, table)),
              f"gids={gids}: nothing pending, no false conflict ({rep.text()})")
        lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
        check(sorted(f["name"] for f in lyr.getFeatures()) == WANT, "the copy matches the server")
        srv.close()


def request_lost():
    for gids in (False, True):
        srv, client, path, table = edited_copy(global_ids=gids, use_global_ids=gids)
        srv.layer.drop_before = 1
        try:
            offline.sync(client, path, table)
            check(False, "a dropped request is reported")
        except RestError:
            pass
        check(names(srv) == ["p1", "p2", "p3"], "nothing reached the server")
        offline.sync(client, path, table)
        check(names(srv) == WANT, f"gids={gids}: sent once on the next sync ({names(srv)})")
        srv.close()


def pull_fails():
    srv, client, path, table = edited_copy()
    real = client.query_all
    client.query_all = lambda *a, **k: (_ for _ in ()).throw(RestError("network dropped"))
    try:
        offline.sync(client, path, table)
        check(False, "the failed pull is reported")
    except RestError:
        pass
    check(names(srv) == WANT, "sent once")
    p = offline.pending(path, table)
    check(nothing(p), f"what the server accepted is not pending ({len(p.adds)}, {len(p.updates)}, {len(p.deletes)})")
    client.query_all = real
    rep = offline.sync(client, path, table)
    check(names(srv) == WANT and not rep.conflicts, f"the retry adds nothing ({rep.text()})")
    srv.close()


def lost_answer_then_edited_again():
    srv, client, path, table = edited_copy(global_ids=True, use_global_ids=True)
    srv.layer.drop_after = 1
    try:
        offline.sync(client, path, table)
    except RestError:
        pass
    lyr = edit(path, table)
    lyr.changeAttributeValue(feat(lyr, "new1").id(), lyr.fields().indexOf("name"), "new1b")
    lyr.deleteFeature(feat(lyr, "new2").id())
    save(lyr)
    offline.sync(client, path, table)
    check(names(srv) == ["new1b", "one", "p2"], f"later edits of a sent feature are edits, not adds ({names(srv)})")
    srv.close()


def lost_answer_and_someone_elses_feature():
    """No GlobalIDs and the server has new features that are not clearly ours: ask, never guess."""
    srv, client, path, table = make()
    lyr = edit(path, table)
    add(lyr, "mine", "MULTILINESTRING((0 90,10 90))")
    save(lyr)
    srv.layer.drop_before = 1
    try:
        offline.sync(client, path, table)
    except RestError:
        pass
    srv.layer.insert({"name": "theirs"}, line(500))
    sent = len(edits_sent(srv))
    try:
        offline.sync(client, path, table)
        check(False, "an unclear case stops with a question")
    except offline.Undecided as e:
        check(e.count == 1, f"an unclear case stops with a question ({e})")
    check(len(edits_sent(srv)) == sent and len(srv.layer.store) == 4, "nothing was sent meanwhile")
    rep = offline.sync(client, path, table, unsure="hold")
    p = offline.pending(path, table)
    check(len(srv.layer.store) == 4 and rep.added == 0 and len(p.held) == 1 and p.count == 1,
          "'do not send': it stays in the copy, marked as not sent")
    lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
    check("mine" in [f["name"] for f in lyr.getFeatures()], "the feature is still in the copy")
    srv.close()

    srv, client, path, table = make()
    lyr = edit(path, table)
    add(lyr, "mine", "MULTILINESTRING((0 90,10 90))")
    save(lyr)
    srv.layer.drop_before = 1
    try:
        offline.sync(client, path, table)
    except RestError:
        pass
    srv.layer.insert({"name": "theirs"}, line(500))
    offline.sync(client, path, table, unsure="send")
    check(names(srv) == ["mine", "p1", "p2", "p3", "theirs"], "'send again' sends it once")
    srv.close()


# ---- partial success and conflicts ---------------------------------------------------------------------------------
def partial_success():
    srv, client, path, table = edited_copy()
    srv.layer.fail = lambda kind, f: (kind == "add" and f["attributes"]["name"] == "new2") or kind == "delete"
    rep = offline.sync(client, path, table)
    check((rep.added, rep.changed, rep.deleted) == (1, 1, 0) and len(rep.errors) == 2,
          f"each result is recorded ({rep.text()})")
    p = offline.pending(path, table)
    check((len(p.adds), len(p.updates), len(p.deletes)) == (1, 0, 1), "the failed ones stay pending")
    rep = offline.sync(client, path, table)
    check(len(rep.errors) == 2 and len(srv.layer.store) == 4, "tried again, still not marked as sent")
    lyr = QgsVectorLayer(f"{path}|layername={table}", "x", "ogr")
    check("new2" in [f["name"] for f in lyr.getFeatures()], "the failed feature is still in the copy")
    srv.layer.fail = None
    offline.sync(client, path, table)
    check(names(srv) == WANT and nothing(offline.pending(path, table)), "and goes when the server takes it")
    srv.close()


def conflict_is_kept():
    srv, client, path, table = make()
    lyr = edit(path, table)
    lyr.changeAttributeValue(feat(lyr, "p1").id(), lyr.fields().indexOf("name"), "mine")
    save(lyr)
    srv.layer.store[1]["attributes"]["name"] = "theirs"
    rep = offline.sync(client, path, table)
    check(len(rep.conflicts) == 1 and srv.layer.store[1]["attributes"]["name"] == "theirs",
          "a feature changed on the server is not overwritten")
    check(len(offline.pending(path, table).updates) == 1, "my edit is kept")
    srv.close()


def small_server_pages():
    """maxRecordCount 2: a feature outside the first page is not 'deleted on the server'."""
    srv, client, path, table = make(n=5, max_records=2)
    lyr = edit(path, table)
    for f in list(lyr.getFeatures()):
        lyr.changeAttributeValue(f.id(), lyr.fields().indexOf("name"), "x" + f["name"])
    save(lyr)
    rep = offline.sync(client, path, table, policy=offline.MINE)
    check(rep.changed == 5 and rep.added == 0 and len(srv.layer.store) == 5, f"5 changes, no adds ({rep.text()})")
    srv.close()


def chunks_and_cancel():
    srv, client, path, table = make(n=1)
    ds = ogr.Open(path, 1)
    lyr = ds.GetLayerByName(table)
    lyr.StartTransaction()
    for i in range(450):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("name", f"n{i:03}")
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"MULTILINESTRING((0 {i},1 {i}))"))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None

    class Stop(Exception):
        pass

    def stop_after_first(done, total):
        if done:
            raise Stop()

    try:
        offline.sync(client, path, table, progress=stop_after_first)
        check(False, "cancel stops the sync")
    except Stop:
        pass
    n = len(srv.layer.store)
    check(1 < n < 451 and len(offline.pending(path, table).adds) == 451 - n,
          f"cancelled between batches: {n - 1} sent, the rest pending")
    seen = []
    offline.sync(client, path, table, progress=lambda d, t: seen.append((d, t)))
    check(len(srv.layer.store) == 451 and len(set(names(srv))) == 451, "the next sync sends the rest once")
    check(seen and seen[-1][0] == seen[-1][1], "progress reaches the total")
    srv.close()


def locked_file_sends_nothing():
    """The journal cannot be written (another program holds the file): nothing may leave this computer."""
    import sqlite3

    for gids in (False, True):
        srv, client, path, table = edited_copy(global_ids=gids, use_global_ids=gids)
        other = sqlite3.connect(path, isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        try:
            offline.sync(client, path, table)
            check(False, "a locked file stops the sync")
        except offline.OfflineError as e:
            check(True, f"a locked file stops the sync ({e})")
        finally:
            other.execute("ROLLBACK")
            other.close()
        check(names(srv) == ["p1", "p2", "p3"] and not edits_sent(srv), "nothing was sent")
        offline.sync(client, path, table)
        check(names(srv) == WANT, "and everything goes once the file is free")
        srv.close()


# ---- old copies ----------------------------------------------------------------------------------------------------
def make_old(path, table, url, oid="OBJECTID"):
    """A copy as Biruni 0.5.9 wrote it: the key column is 'fid' and the facts table has no format version."""
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    lyr = ds.CreateLayer(table, geom_type=ogr.wkbMultiLineString, options=["FID=fid", "GEOMETRY_NAME=geom"])
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("name", "field work")
    f.SetGeometry(ogr.CreateGeometryFromWkt("MULTILINESTRING((0 0,1 1))"))
    lyr.CreateFeature(f)
    meta = ds.CreateLayer("biruni_sync_layers", geom_type=ogr.wkbNone)
    for n in ("layer", "url", "connection", "oid_field", "fields", "edit_fields", "geometry_type", "where"):
        meta.CreateField(ogr.FieldDefn(n, ogr.OFTString))
    m = ogr.Feature(meta.GetLayerDefn())
    for k, v in (("layer", table), ("url", url), ("connection", "c"), ("oid_field", oid),
                 ("fields", json.dumps([{"name": "name", "type": "esriFieldTypeString", "editable": True}])),
                 ("where", "1=1")):
        m.SetField(k, v)
    meta.CreateFeature(m)
    ds = None


def old_copy():
    srv = Server(Layer(fields=[NAME], rows=[({"name": "p1"}, line(0))]))
    client = Client(Connection("c", srv.root))
    path = os.path.join(TMP, "old.gpkg")
    make_old(path, "T", srv.url, oid="FID")
    try:
        offline.sync(client, path, "T")
        check(False, "a copy made by an older version is not synced")
    except offline.OldCopy as e:
        check(True, f"a copy made by an older version is not synced ({e})")
    check(len(srv.layer.store) == 1 and not srv.layer.requests, "the server was not even asked")
    try:
        offline.take_offline(client, srv.url, path, table="T")
        check(False, "an old copy with work in it is not replaced")
    except offline.OfflineError:
        check(True, "an old copy with work in it is not replaced")
    kept = os.path.join(TMP, "kept.gpkg")
    offline.keep_as_layer(path, "T", kept)
    lyr = QgsVectorLayer(f"{kept}|layername=T", "k", "ogr")
    check(lyr.featureCount() == 1 and next(lyr.getFeatures())["name"] == "field work",
          "the work is kept as an ordinary layer")
    check("T" not in offline.offline_layers(kept) and "T" in offline.offline_layers(path),
          "the new file is not an offline copy; the old one is unchanged")
    srv.close()


# ---- L18-12: Z, M, date only ---------------------------------------------------------------------------------------
def z_m_and_date_only():
    day = {"name": "day", "type": "esriFieldTypeDateOnly"}
    off = {"name": "seen", "type": "esriFieldTypeTimestampOffset"}
    for has_z, has_m in ((True, False), (False, True), (True, True)):
        extra = ([5] if has_z else []) + ([9] if has_m else [])
        geom = {"paths": [[[0, 0] + extra, [10, 0] + extra]]}
        srv, client, path, table = make(has_z=has_z, has_m=has_m, fields=[NAME, day, off],
                                        rows=[({"name": "a", "day": "2026-03-04",
                                                "seen": "2026-03-04T10:00:00.000+03:00"}, geom)])
        check(nothing(offline.pending(path, table)), f"z={has_z} m={has_m}: nothing pending after download")
        lyr = edit(path, table)
        lyr.changeGeometry(feat(lyr, "a").id(), QgsGeometry.fromWkt(
            "MultiLineString%s ((1 0 %s, 11 0 %s))" % (("ZM" if has_z and has_m else "Z" if has_z else "M"),
                                                       " ".join(map(str, extra)), " ".join(map(str, extra)))))
        lyr.changeAttributeValue(feat(lyr, "a").id(), lyr.fields().indexOf("name"), "b")
        add(lyr, "c", "MultiLineString%s ((0 1 %s, 10 1 %s))" % (
            ("ZM" if has_z and has_m else "Z" if has_z else "M"), " ".join(map(str, extra)),
            " ".join(map(str, extra))))
        save(lyr)
        offline.sync(client, path, table)
        got = sorted(f["geometry"]["paths"][0] for f in srv.layer.store.values())
        check(got == sorted([[[1, 0] + extra, [11, 0] + extra], [[0, 1] + extra, [10, 1] + extra]]),
              f"z={has_z} m={has_m}: heights and measures go back ({got})")
        a = srv.layer.store[1]["attributes"]
        check(a["day"] == "2026-03-04" and a["seen"] == "2026-03-04T10:00:00.000+03:00", "dates as they were")
        check(all("day" not in json.loads(q.get("updates") or "[{}]" )[0].get("attributes", {})
                  for q in edits_sent(srv) if q.get("updates")), "an unchanged date is not sent")
        check(nothing(offline.pending(path, table)), "nothing pending")
        srv.close()


# ---- L18-11: the key goes to its own server only -------------------------------------------------------------------
def key_stays_home():
    srv = Server(Layer(fields=[NAME], rows=[({"name": "p1"}, line(0))]))
    conn = Connection("k", srv.root, auth=AUTH_APIKEY, api_key="SECRETKEY")
    path = os.path.join(TMP, "shared.gpkg")
    table = offline.take_offline(Client(conn), srv.url, path)
    other = srv.url.replace("127.0.0.1", "localhost")       # another host name: "another server"
    ds = ogr.Open(path, 1)
    meta = ds.GetLayerByName("biruni_sync_layers")
    f = meta.GetNextFeature()
    f.SetField("url", other)
    meta.SetFeature(f)
    ds = None
    del srv.tokens[:]
    client = Client(conn)
    try:
        offline.sync(client, path, table)
        check(False, "an address inside the file does not get the key without a question")
    except NeedsConfirmation as e:
        check("localhost" in str(e.url) and e.problems == ["credentials"], "the question names the host")
    check(not [h for h, _t in srv.tokens if h.startswith("localhost")], f"the key was not sent ({srv.tokens})")
    client.approve_host(other)
    offline.sync(client, path, table)
    check([h for h, _t in srv.tokens if h.startswith("localhost")] != [], "after a yes it is")
    from biruni.arcgis_services.rest import _same_family
    check(_same_family("www.arcgis.com", "services.arcgis.com") and not _same_family("evilarcgis.com", "arcgis.com"),
          "only names inside arcgis.com are one family")
    srv.close()


# ---- the windows ---------------------------------------------------------------------------------------------------
def sync_window():
    from qgis.core import QgsProject

    from biruni.arcgis_services import ui

    srv, client, path, table = make()
    lyr = edit(path, table)
    add(lyr, "mine", "MULTILINESTRING((0 90,10 90))")
    save(lyr)
    del lyr
    srv.layer.drop_before = 1
    conn = Connection("c", srv.root)
    dlg = ui.SyncDialog(None, path, table, conn=conn)
    check(dlg.run() is None and "Sync failed" in dlg.result.text() and dlg.go.isEnabled(), "a dropped send is said")
    srv.layer.insert({"name": "theirs"}, line(500))
    asked, answers = [], [None, offline.HOLD]
    ui._ask_resend = lambda parent, e: asked.append((e.count, e.found)) or answers.pop(0)
    check(dlg.run() is None and asked == [(1, 1)] and len(srv.layer.store) == 4, "asks; 'later' sends nothing")
    rep = dlg.run()
    check(rep is not None and len(srv.layer.store) == 4 and "not sent: 1" in dlg.counts.text(),
          f"'do not send' keeps it in the copy and says so ({dlg.counts.text()})")

    old = os.path.join(TMP, "old_window.gpkg")
    make_old(old, "T", srv.url)
    dlg = ui.SyncDialog(None, old, "T", conn=conn)
    check(not dlg.go.isEnabled() and not dlg.keep.isHidden() and "older version" in dlg.result.text(),
          "an old copy cannot be synced from the window, and the reason is shown")
    before = len(srv.layer.requests)
    check(dlg.run() is None and len(srv.layer.requests) == before, "pressing it anyway does nothing")
    kept = dlg.keep_edits(os.path.join(TMP, "old_window_edits.gpkg"))
    check(kept is not None and kept.featureCount() == 1 and ui.offline_source(kept) is None,
          "the edits are kept as an ordinary layer in the map")
    QgsProject.instance().removeAllMapLayers()
    srv.close()


def cancel_waits_for_the_step():
    import time

    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QProgressDialog, QPushButton

    from biruni.arcgis_services.busy import Cancelled, run_in_thread

    done = []

    def job(ctl):
        time.sleep(1.2)        # a request on its way
        done.append(True)
        ctl.check()
        return "not cancelled"

    def press():
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QProgressDialog) and w.isVisible():
                w.findChild(QPushButton).click()

    QTimer.singleShot(700, press)
    try:
        run_in_thread(None, "x", job, finish_step=True)
        check(False, "cancel raises")
    except Cancelled:
        check(done == [True], "Cancel returns only after the step under way has finished")


for fn in (object_id_names, ordinary_field_named_fid, missing_id_column_stops, rewritten_ids_stop,
           no_id_field_no_download, download_again, table_without_shapes, cut_and_paste, split_offline, copy_and_paste,
           duplicate_then_original_edited,
           merge_then_failed_update_keeps_the_others, split_piece_refused_keeps_the_line, answer_lost, request_lost,
           pull_fails, lost_answer_then_edited_again, lost_answer_and_someone_elses_feature, partial_success,
           conflict_is_kept, small_server_pages, chunks_and_cancel, locked_file_sends_nothing, old_copy,
           z_m_and_date_only, key_stays_home, sync_window, cancel_waits_for_the_step):
    case(fn)

print()
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.exit(1 if failures else 0)
