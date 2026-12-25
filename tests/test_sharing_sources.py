r"""R5 lane B: the list "What is shared now" reads what this computer keeps. Each part lists with its owner's module not
loaded, writes nothing, asks the network nothing; a part that cannot be read says so and the others stay; and it is
quick with much to read.

Run:  engine\bin\python-qgis.bat tests\test_sharing_sources.py
"""
import base64
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
import time
import types
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sharing_testlib import WORK, check, finish  # noqa: E402

from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402

from biruni.sharing_ui.ledger import SETTING as LEDGER, Ledger  # noqa: E402
from biruni.sharing_ui.sources import base, copies, dashboards, files, live, phones, pubmaps, rooms  # noqa: E402

OWNERS = ("field_photos.dock", "field_photos.server", "field_photos.resume", "live_share.dock", "live_share.share",
          "dashboard.dock", "dashboard.model", "dashboard.cards", "dashboard.sharing", "dashboard.pub_store",
          "pubmap.maps", "pubmap.gdrive", "pubmap.dialog", "team", "team.session", "team.dock", "merge3",
          "tracking", "fleet.dock")

# ---- what this computer keeps, written by hand (no owner imported) -----------------------------------------------
HOME = os.path.join(WORK, "مشروع رقم #1 (50%) أ")
os.makedirs(HOME)
project = QgsProject.instance()
QGZ = os.path.join(HOME, "Probe.qgz")
GPKG = os.path.join(HOME, "Probe.gpkg")
mem = QgsVectorLayer("Point?crs=EPSG:32638&field=name:string", "points", "memory")
feature = QgsFeature(mem.fields())
feature.setGeometry(QgsGeometry.fromWkt("POINT(1 1)"))
mem.dataProvider().addFeatures([feature])
options = QgsVectorFileWriter.SaveVectorOptions()
options.driverName, options.layerName = "GPKG", "points"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, GPKG, project.transformContext(), options)
project.addMapLayer(QgsVectorLayer(GPKG + "|layername=points", "points", "ogr"))
project.setFileName(QGZ)
project.write()
project.removeAllMapLayers()          # no layer holds the GeoPackage from here on
project.addMapLayer(QgsVectorLayer(GPKG + "|layername=points", "points", "ogr"))

settings = QgsSettings()
NOW = time.time()


def keyed(readable=True):
    from biruni.field_photos.tunnel import protect

    if not readable:
        return "AQAAANCMnd8BFdERjHoAwE" + "A" * 80
    return protect(base64.b64encode(os.urandom(32)).decode("ascii"))


def slot(name):
    return os.path.normcase(os.path.abspath(os.path.join(HOME, name)))


def record(i, state="live", name=None, readable=True, when=None):
    return {"id": f"id{i}", "key": keyed(readable), "rev": 1, "fields": {}, "title": f"Map {i}", "by": "",
            "file": f"f{i}", "state": state, "pubs": [], "pub": "", "when": when if when is not None else int(NOW)}


def put_maps(count):
    d = {slot("Probe.qgz"): record(0, when=int(NOW) - 100 * 86400), slot("Other.qgz"): record(1, "paused"),
         slot("Theirs.qgz"): record(2, readable=False)}
    d[slot("Offline.qgz")] = {**record(3), "file": "", "state": ""}
    for i in range(4, count + 1):
        d[slot(f"p{i}.qgz")] = record(i)
    settings.setValue(pubmaps.MAPS_KEY, json.dumps(d, ensure_ascii=False))


def put_surveyors(count):
    folder = os.path.join(HOME, "Field photos")
    os.makedirs(folder, exist_ok=True)
    survs = {f"srv_{i}": {"id": f"srv_{i}", "name": f"Surveyor {i}", "secret_p": keyed(), "revoked": i == 1,
                          "reason": "", "at": "2026-12-20T10:00:00+00:00"} for i in range(count)}
    with open(os.path.join(folder, phones.SURVEYORS), "w", encoding="utf-8") as f:
        json.dump({"qr_mode": "shared", "surveyors": survs}, f, ensure_ascii=False)


def put_ledger(count):
    rows = [{"id": uuid.uuid4().hex, "kind": "web_map" if i % 3 else "portal", "title": f"Map {i}", "who": "علي",
             "since": "2026-12-20T10:00:00Z", "project": QGZ if i % 2 else os.path.join(HOME, "Other.qgz"),
             "path": os.path.join("\\\\server-that-is-away\\share", f"{i}.html"), "ref": "", "who_can": "file",
             "state": "out"} for i in range(count)]
    rows.append({**rows[0], "id": "linked", "ref": "id0"})          # its own store lists it
    settings.setValue(LEDGER, json.dumps(rows, ensure_ascii=False))


def card(i, exp_days=3):
    return {"id": f"c{i}", "dash": "d1", "name": f"Card {i}", "iat": NOW, "exp": NOW + exp_days * 86400, "v": 1}


def put_cards(path, count):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS biruni_dashboard_cards (id TEXT PRIMARY KEY, dash TEXT, name TEXT, "
                "iat REAL, exp REAL, payload TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS biruni_dashboard_revoked (id TEXT PRIMARY KEY, dash TEXT, ts REAL)")
    for i in range(count):
        c = card(i, -1 if i == 1 else 3)
        con.execute("INSERT OR REPLACE INTO biruni_dashboard_cards VALUES (?,?,?,?,?,?)",
                    (c["id"], c["dash"], c["name"], c["iat"], c["exp"], json.dumps(c)))
    con.execute("INSERT OR REPLACE INTO biruni_dashboard_revoked VALUES ('c2', 'd1', 0)")
    con.commit()
    con.close()


def put_tickets(count, state="out", main="Probe.qgz"):
    box = os.path.join(HOME, ".sent")
    os.makedirs(box, exist_ok=True)
    made = []
    for i in range(count):
        tid = uuid.uuid4().hex
        con = sqlite3.connect(os.path.join(box, tid + ".ticket"))
        con.execute("CREATE TABLE r4_ticket (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("CREATE TABLE r4_tables (n INTEGER PRIMARY KEY, name TEXT, info TEXT)")
        meta = {"id": tid, "made_at": str(NOW), "to": f"Sami {i}", "main": main, "copy": f"copy {i}.gpkg",
                "state": state}
        con.executemany("INSERT INTO r4_ticket VALUES (?, ?)", meta.items())
        con.execute("INSERT INTO r4_tables VALUES (1, 'points', ?)", (json.dumps({"count": 7}),))
        con.commit()
        con.close()
        made.append(tid)
    return made


def snapshot():
    """Every setting and every file of the project's folder."""
    s = QgsSettings()
    s.sync()
    out = {k: str(s.value(k)) for k in s.allKeys()}
    for root, _dirs, names in os.walk(HOME):
        for name in names:
            path = os.path.join(root, name)
            with open(path, "rb") as f:
                out[path] = hashlib.sha1(f.read()).hexdigest()
    return out


asked = []
_connect = socket.socket.connect


def spy(self, address):
    asked.append(address)
    return _connect(self, address)


socket.socket.connect = spy

plugin = types.SimpleNamespace(tracking=None)
SOURCES = [phones.PhonesSource(), live.LiveSource(), dashboards.DashboardsSource(), pubmaps.PubMapsSource(),
           rooms.RoomsSource(), files.FilesSource(), copies.CopiesSource()]

# ---- an empty computer -------------------------------------------------------------------------------------------
before = snapshot()
empty = base.collect(plugin, Ledger(), SOURCES)
check(empty == [], f"nothing kept, nothing listed: {empty}")
check(snapshot() == before, "listing an empty computer writes nothing, and makes no table")

# ---- much to read --------------------------------------------------------------------------------------------------
put_maps(200)
put_surveyors(50)
put_ledger(300)
put_cards(GPKG, 40)
put_tickets(20)
put_tickets(1, "back")
open(os.path.join(HOME, "Another project.qgz"), "w").close()      # another project of the same folder
put_tickets(1, main="Another project.qgz")
settings.setValue(phones.WISHED, json.dumps([slot("Probe.qgz"), slot("Other.qgz")]))
settings.setValue(rooms.PENDING_KEY, json.dumps([{"tag": "t", "code": "x", "room": "غرفة <i>", "ts": 1700000000}]))
# a project that was moved: maps.load would write the record under its new name
project.writeEntry("Biruni", "/pubmap", "id5")

before = snapshot()
times = {}
rows = {}
for source in SOURCES:
    t = time.perf_counter()
    rows[source.name] = source.items(plugin, Ledger())
    times[source.name] = (time.perf_counter() - t) * 1000
print("items() ms:", {k: round(v, 1) for k, v in times.items()}, flush=True)
check(max(times.values()) < 1500 and sum(times.values()) < 3000, "each part is quick with much to read")
check(snapshot() == before, "listing writes nothing")
check(asked == [], f"listing asks the network nothing: {asked}")
loaded = [m for m in OWNERS if f"biruni.{m}" in sys.modules]
check(not loaded, f"no owner module is imported: {loaded}")

by = {k: {i.key: i for i in v} for k, v in rows.items()}
check(not any(i.kind == "unreadable" for v in rows.values() for i in v), "every part could be read")

p = rows["phones"]
wish = [i for i in p if i.kind == "photos_waiting"]
check(len(wish) == 2 and sorted((i.here, i.stop) for i in wish) == [(False, "none"), (True, "stop")]
      and all(i.reach == "paused" for i in wish), f"left receiving, both projects: {wish}")
codes = [i for i in p if i.kind == "surveyor_code"]
check(len(codes) == 49 and all(i.reach == "paused" and i.stop == "revoke" for i in codes),
      f"49 codes, the cancelled one left out: {len(codes)}")
check("secret" not in repr(p), "no secret in a row")
check(rows["live"] == [], "nothing is live")

maps = [i for i in rows["pubmaps"] if i.kind == "pubmap"]
check(len(maps) == 200 and "pubmaps:map:id3" not in by["pubmaps"], f"the map never put online is not here: {len(maps)}")
mine, other, theirs = (by["pubmaps"].get(f"pubmaps:map:id{i}") for i in range(3))
check(mine.here and mine.stop == "pause" and "100" in mine.detail, f"this project's: {mine}")
check(not other.here and other.reach == "paused" and other.stop == "remove" and "other" in other.detail.lower(),
      f"another project's, named: {other}")
check(theirs.stop == "none" and theirs.more == () and "cannot be managed" in theirs.detail,
      f"a key this user cannot read: no buttons: {theirs}")

cards = [i for i in rows["dashboards"] if i.kind == "dash_card"]
check(len(cards) == 38 and all(i.reach == "paused" for i in cards),
      f"cards read from the GeoPackage, expired and cancelled left out: {len(cards)}")

f = rows["files"]
check(len(f) == 300 and all(i.stop == "forget" and i.reach == "out" for i in f) and "files:linked" not in by["files"],
      f"the lines of the ledger: {len(f)}")
check(any(i.kind == "portal" and i.more for i in f), "a portal line opens its window")

c = rows["copies"]
check(len(c) == 21 and sorted({i.reach for i in c}) == ["back", "out"] and all(i.stop == "none" for i in c)
      and all(i.more == () for i in c), f"copies, without R4's window: {len(c)}")
check("7" in c[0].detail and c[0].who.startswith("Sami"), f"a copy row: {c[0]}")

# a copy with a record of its own stands once in the list, with the name written in the sharing window
import biruni.sharing_ui as sharing_ui  # noqa: E402

kept = c[0].key.split(":", 1)[1]
box = next(os.path.join(os.path.dirname(os.path.abspath(m)), copies.FOLDER) for m in copies.mains()
           if os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(m)), copies.FOLDER, kept + ".ticket")))
number = uuid.uuid4().hex
shutil.copy(os.path.join(box, kept + ".ticket"), os.path.join(box, number + ".ticket"))
con = sqlite3.connect(os.path.join(box, number + ".ticket"))
con.execute("UPDATE r4_ticket SET value='' WHERE key='to'")
con.commit()
con.close()
was = settings.value(LEDGER)
sent = os.path.join(HOME, "sent copy.gpkg")
with open(sent + ".diwan.json", "w", encoding="utf-8") as fh:
    json.dump({"ticket": number}, fh)


def in_files():
    """How often the list of files shows this copy (the ledger keeps 300 lines, so a count of all says nothing)."""
    return sum(i.title == "sent copy.gpkg" for i in files.FilesSource().items(plugin, None))


sharing_ui.note("copy", "sent copy.gpkg", path=sent)
sharing_ui.note("copy", "sent copy.gpkg", path=sent, who="Mona")
line = Ledger().lines()[-1]
check(line.get("ticket") == number and line["who"] == "Mona", f"the line knows the copy's record: {line}")
check(in_files() == 0, "and the list of files leaves it to the copies")
row = [i for i in copies.CopiesSource().items(plugin, None) if i.key == "copies:" + number]
check(len(row) == 1 and row[0].who == "Mona", f"which show it once, and for whom: {row}")
os.remove(os.path.join(box, number + ".ticket"))
check(in_files() == 1, f"without its record the line is back, once: {in_files()}")
sharing_ui.note("copy", "plain.gpkg", path=os.path.join(HOME, "plain.gpkg"))
check("ticket" not in Ledger().lines()[-1], "a copy without a record has a line of its own")
settings.setValue(LEDGER, was)
sys.modules["biruni.commands"] = types.SimpleNamespace(CATALOG={copies.COMMAND: object()})
c = copies.CopiesSource().items(plugin, None)
check(c and c[0].more and c[0].more[0][0] == "returns", "with R4's window there is a way to it")
del sys.modules["biruni.commands"]

r = rows["rooms"]
check(len(r) == 1 and r[0].kind == "room_pending" and r[0].stop == "none" and "x" != r[0].title, f"waiting join: {r}")

all_rows = base.collect(plugin, Ledger(), SOURCES)
check(len({i.key for i in all_rows}) == len(all_rows), "keys are all different")
check(all_rows[0].here and not all_rows[-1].here, "the open project's rows come first")

# ---- the GeoPackage in other states --------------------------------------------------------------------------------
project.removeAllMapLayers()


def card_count():
    return len([i for i in dashboards.DashboardsSource().items(plugin, None) if i.kind == "dash_card"])


writer = sqlite3.connect(GPKG, isolation_level=None)
writer.execute("BEGIN IMMEDIATE")
writer.execute("DELETE FROM biruni_dashboard_cards WHERE id='c5'")
check(card_count() == 38, "read while another connection writes: the saved state")
writer.execute("ROLLBACK")
writer.execute("BEGIN EXCLUSIVE")
got = dashboards.DashboardsSource().items(plugin, None)
check([i.kind for i in got] == ["unreadable"], f"a locked GeoPackage is said, not shown as empty: {got}")
writer.execute("ROLLBACK")
writer.execute("PRAGMA journal_mode=WAL")
writer.execute("BEGIN IMMEDIATE")
writer.execute("COMMIT")
writer.execute("INSERT INTO biruni_dashboard_revoked VALUES ('c3', 'd1', 0)")
check(os.path.exists(GPKG + "-wal") and card_count() == 37, "a WAL file: what was written last is seen")
writer.close()
check(not os.path.exists(GPKG + "-wal"), "the database is closed in WAL mode")
before = snapshot()
check(card_count() == 37, "a closed WAL database is read")
check(snapshot() == before and not os.path.exists(GPKG + "-wal") and not os.path.exists(GPKG + "-shm"),
      "and no file is made beside it")

# ---- a photo folder on a drive that does not answer ----------------------------------------------------------------
real_read = phones._surveyors
phones._surveyors = lambda folder: time.sleep(20)
t = time.perf_counter()
got = phones.PhonesSource().items(plugin, None)
spent = time.perf_counter() - t
check(spent < 3 and any(i.kind == "unreadable" for i in got) and any(i.kind == "photos_waiting" for i in got),
      f"a folder that does not answer is left after a moment ({spent:.1f} s)")
phones._surveyors = real_read

# ---- broken stores: one line, the others stay ------------------------------------------------------------------------
with open(os.path.join(HOME, "Field photos", phones.SURVEYORS), "w", encoding="utf-8") as fh:
    fh.write("{not json")
p = phones.PhonesSource().items(plugin, None)
check([i.kind for i in p].count("unreadable") == 1 and any(i.kind == "photos_waiting" for i in p),
      f"a broken file of codes does not hide the rest: {[i.kind for i in p]}")
settings.setValue(LEDGER, "][")
got = files.FilesSource().items(plugin, Ledger())
check([i.kind for i in got] == ["unreadable"], f"a broken list of files is said: {got}")
with open(os.path.join(HOME, ".sent", "0" * 32 + ".ticket"), "w") as fh:
    fh.write("not a database")
got = copies.CopiesSource().items(plugin, None)
check(sum(i.kind == "unreadable" for i in got) == 1 and sum(i.kind == "copy" for i in got) >= 1,
      "a broken record of a copy is said, the others stay")


class Broken(base.Source):
    name = "broken"

    def items(self, plugin, ledger):
        raise RuntimeError("on purpose")


got = base.collect(plugin, Ledger(), [Broken(), pubmaps.PubMapsSource()])
check(sum(i.source == "broken" for i in got) == 1 and any(i.kind == "pubmap" for i in got),
      "a part that raises gives one line and the others remain")

# ---- the copied names are the owners' ------------------------------------------------------------------------------
from biruni.dashboard import cards as ocards, model, pub_store  # noqa: E402
from biruni.field_photos import resume, server  # noqa: E402
from biruni.pubmap import maps as omaps  # noqa: E402
from biruni.team import session  # noqa: E402

check((phones.WISHED, phones.SURVEYORS) == (resume.KEY, server.SURVEYOR_KEYS_NAME), "Field Photos' names")
check((dashboards.SCOPE, dashboards.CARDS, dashboards.REVOKED, dashboards.REVOKED_KEY)
      == (model.SCOPE, model.CARDS, model.REVOKED, ocards.REVOKED_KEY), "the dashboard's names")
check((pubmaps.MAPS_KEY, pubmaps.DASH_KEY, rooms.PENDING_KEY)
      == (omaps.SETTING, pub_store.SETTING, session.PENDING_KEY), "the published and room settings")
check(pubmaps.records("map") == omaps._all(), "the maps read without the module are the module's")

socket.socket.connect = _connect
finish()
