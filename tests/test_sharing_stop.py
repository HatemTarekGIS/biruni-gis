r"""R5 lane B: each stop of "What is shared now", on the real panels and servers, every socket on this computer only.
After a stop the thing is really closed and the answer says so; forced to stay open, the answer says it is still open.
Google Drive is a local stand-in; the hidden relay pages are stand-ins.

Run:  engine\bin\python-qgis.bat tests\test_sharing_stop.py
"""
import json
import os
import socket
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ["BIRUNI_BRIDGE_RELAYS"] = "ws://127.0.0.1:9"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ["BIRUNI_BRIDGE_MQTT"] = ""
os.environ["BIRUNI_TEAM_NTFY"] = "https://127.0.0.1:9/"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sharing_testlib import Settings, WORK, check, finish  # noqa: E402,F401

_real_bind = socket.socket.bind


def _local_bind(self, address):
    if isinstance(address, tuple) and address and address[0] in ("0.0.0.0", ""):
        address = ("127.0.0.1",) + tuple(address[1:])
    return _real_bind(self, address)


socket.socket.bind = _local_bind

from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsMapCanvas, QgsMessageBar  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QMessageBox  # noqa: E402

from biruni.sharing_ui.ledger import Ledger  # noqa: E402
from biruni.sharing_ui.sources import copies, dashboards, files, live, phones, pubmaps, rooms  # noqa: E402

answers = [QMessageBox.StandardButton.Yes]
QMessageBox.question = staticmethod(lambda *a, **k: answers[0])
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.warning = staticmethod(lambda *a, **k: print("warning box:", a[-1] if a else ""))
QMessageBox.exec = lambda self: answers[0]


def free():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    n = s.getsockname()[1]
    s.close()
    return n


def answers_on(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def one(source, plugin, kind):
    rows = [i for i in source.items(plugin, Ledger()) if i.kind == kind]
    return rows[0] if rows else None


def section(name, fn):
    print(f"---- {name}", flush=True)
    try:
        fn()
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{name} raised")


# ---- a project and a window -------------------------------------------------------------------------------------
HOME = os.path.join(WORK, "مشروع #1 (50%) أ")
os.makedirs(HOME)
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "plots", "memory")
feature = QgsFeature(mem.fields())
feature.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,10 0,10 10,0 0))"))
mem.dataProvider().addFeatures([feature])
options = QgsVectorFileWriter.SaveVectorOptions()
options.driverName, options.layerName = "GPKG", "plots"
project = QgsProject.instance()
GPKG = os.path.join(HOME, "Probe.gpkg")
QgsVectorFileWriter.writeAsVectorFormatV3(mem, GPKG, project.transformContext(), options)
layer = QgsVectorLayer(GPKG + "|layername=plots", "plots", "ogr")
project.addMapLayer(layer)
project.setCrs(layer.crs())
project.setFileName(os.path.join(HOME, "Probe.qgz"))
project.write()


class Theme:
    def tokens(self):
        return {k: "#888888" for k in ("text", "text_dim", "accent", "panel", "border", "accent_text",
                                       "accent_hover", "mid", "icon")}


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)
        self.bar = QgsMessageBar(self.mw)

    def mainWindow(self):   # noqa: N802
        return self.mw

    def mapCanvas(self):   # noqa: N802
        return self.canvas

    def messageBar(self):   # noqa: N802
        return self.bar

    def addDockWidget(self, area, dock):   # noqa: N802
        self.mw.addDockWidget(area, dock)


from biruni.theme import ThemeManager  # noqa: E402

iface = Iface()
plugin = types.SimpleNamespace(iface=iface, toolbox=None, tracking=None,
                               activity=types.SimpleNamespace(log=lambda *a: None))
plugin.theme = ThemeManager(iface.mw)


# ---- Field Photos, codes, vehicles --------------------------------------------------------------------------------
def photos():
    from biruni.field_photos import dock as fd, resume, server as fs
    from biruni.secure import door

    door.door_ok = lambda *a, **k: True
    port = free()
    fs.PHOTO_PORT = port
    source = phones.PhonesSource()
    check(source.items(plugin, None) == [], "nothing to list before anything is on")
    d = fd.open_dock(plugin)
    d.mode.setCurrentIndex(d.mode.findData("local"))
    d.toggle()
    check(d.server is not None and answers_on(port), "Field Photos is receiving")
    resume.remember(True, "bridge")        # as if this project had been left receiving from anywhere
    item = one(source, plugin, "photos")
    check(item is not None and item.reach == "open" and item.stop == "stop" and item.who_can == "code", f"row: {item}")

    real_stop = d.stop
    d.stop = lambda: None                   # forced to stay open
    res = source.stop(plugin, item)
    check(not res.ok and res.reach == "open" and answers_on(port), f"forced open says still open: {res}")
    d.stop = real_stop
    if not d.server:
        d.toggle()
    resume.remember(True, "bridge")
    res = source.stop(plugin, item)
    check(res.ok and res.reach == "stopped" and not answers_on(port) and d.server is None, f"stopped, checked: {res}")
    check(not resume.wanted(), "the wish to receive again is forgotten")
    started = []
    real_start = fd.resume_receiving
    fd.resume_receiving = lambda p: started.append(p)
    check(resume.after_open(plugin) is False, "the resume logic itself starts nothing at the next opening")
    fd.resume_receiving = real_start
    check(source.check(plugin, item) == "stopped", "check says stopped")

    # a stop that half fails: the object stays although the panel says nothing
    d.toggle()
    server = d.server
    stuck = server.stop
    server.stop = lambda: None
    res = source.stop(plugin, one(source, plugin, "photos"))
    check(not res.ok and res.reach == "open", f"a server that did not close is not called stopped: {res}")
    stuck()

    # left receiving, not running now
    resume.remember(True, "bridge")
    w = one(source, plugin, "photos_waiting")
    check(w is not None and w.reach == "paused" and w.stop == "stop" and w.here, f"waiting row: {w}")
    res = source.stop(plugin, w)
    check(res.ok and not resume.wanted() and one(source, plugin, "photos_waiting") is None, f"wish stopped: {res}")

    # vehicles
    from biruni.fleet import start

    d.toggle()
    start.set_flag(d, True)
    v = one(source, plugin, "vehicles")
    check(v is not None, "vehicles row while the flag is on")
    res = source.stop(plugin, v)
    check(res.ok and res.reach == "open" and not start.flag_on(d), f"vehicles off, connection said open: {res}")
    check(one(source, plugin, "vehicles") is None, "no vehicles row after")
    start.set_flag(d, True)
    real_set = start.set_flag
    start.set_flag = lambda *a: None
    res = source.stop(plugin, one(source, plugin, "vehicles"))
    check(not res.ok and res.reach == "open", f"a flag that stays on is said: {res}")
    start.set_flag = real_set
    start.set_flag(d, False)

    # a code of one surveyor
    d._remind_unshare = lambda *a, **k: None
    from biruni.field_photos.server import PhotoStore

    got = d.issue_surveyor_qr("علي <b>")
    row = one(source, plugin, "surveyor_code")
    check(row is not None and row.reach == "open" and row.stop == "revoke" and got["secret"] not in repr(row),
          f"code row without the secret: {row}")
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open", f"shared mode: the link still holds the shared code, said open: {res}")
    d.server.store.set_qr_mode("per_surveyor")
    got = d.issue_surveyor_qr("Omar")
    row = one(source, plugin, "surveyor_code")
    real = d.revoke_surveyor_qr
    d.revoke_surveyor_qr = lambda *a, **k: None
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open", f"a cancel that did nothing is said: {res}")
    d.revoke_surveyor_qr = real
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "stopped", f"own-code mode: cancelled: {res}")
    check(d.server.store.resolve_pos({"sk": got["secret"], "id": "x"}) is None,
          "the server itself refuses the cancelled code")
    check(one(source, plugin, "surveyor_code") is None, "a cancelled code is not listed")
    d.issue_surveyor_qr("Sara")
    d.toggle()
    row = one(source, plugin, "surveyor_code")
    check(row is not None and row.reach == "paused", f"not receiving: the code is paused: {row}")
    PhotoStore(d._active_folder(), d.form()).set_qr_mode("shared")


def gps():
    from biruni.tracking import TrackingDock

    source = phones.PhonesSource()
    plugin.tracking = TrackingDock(plugin)
    port = free()
    check(plugin.tracking.source.listen(port), "the GPS waits for a phone")
    row = one(source, plugin, "gps")
    check(row is not None and row.reach == "open", f"gps row: {row}")
    real = plugin.tracking.disconnect_source
    plugin.tracking.disconnect_source = lambda: None
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open", f"forced open: {res}")
    plugin.tracking.disconnect_source = real
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "stopped" and not plugin.tracking.source.is_active(), f"gps stopped: {res}")
    check(one(source, plugin, "gps") is None, "no gps row after")


# ---- the phone page on this network ------------------------------------------------------------------------------
def hub():
    from biruni.phone_hub import dock as hd

    source = phones.PhonesSource()
    d = hd.open_dock(plugin)
    d.port, d.addresses, d.bind = free(), ["127.0.0.1"], "127.0.0.1"
    d.start()
    port = d.server.port
    row = one(source, plugin, "phone_page")
    check(answers_on(port) and row is not None and row.reach == "open", f"the phone page is listed: {row}")
    real = d.stop
    d.stop = lambda: None
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open" and answers_on(port), f"forced open: {res}")
    d.stop = real
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "stopped" and not answers_on(port), f"phone page stopped: {res}")
    check(one(source, plugin, "phone_page") is None, "no row after")


# ---- See My Map ---------------------------------------------------------------------------------------------------
def see_my_map():
    import queue

    from biruni.field_photos import bridge
    from biruni.live_share import dock as ld

    class NoHost:
        def __init__(self, *a):
            self.events, self.log, self.on = queue.Queue(), [], True

        def running(self):
            return self.on

        def stop(self):
            self.on = False

    bridge.BridgeHost = NoHost
    source = live.LiveSource()
    d = ld.open_dock(plugin)
    d.start()
    port = d.share.server.port
    check(answers_on(port), f"See My Map is on, port {port}")
    row = one(source, plugin, "live")
    check(row is not None and row.who_can == "approved" and row.reach == "open" and row.since, f"live row: {row}")
    real = d.stop
    d.stop = lambda *a: None
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open" and answers_on(port), f"forced open: {res}")
    d.stop = real
    d.share.stop = (lambda r: lambda *a: r(0.1))(d.share.stop)
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "stopped" and not answers_on(port), f"live stopped: {res}")
    check(source.check(plugin, row) == "stopped" and source.items(plugin, None) == [], "no row after")


# ---- the dashboard and its cards --------------------------------------------------------------------------------------
def dashboard():
    from biruni.dashboard import cards, dock as dd, model
    from biruni.dashboard.sharing import Sharing

    cards._TEST_SEED.append(b"\x07" * 32)
    source = dashboards.DashboardsSource()
    d = model.save(project, model.blank("Numbers"))
    card = cards.issue(d["id"], "For the mayor", days=3, project=project)
    payload = cards.parse(card, project=project)
    row = one(source, plugin, "dash_card")
    check(row is not None and row.reach == "paused" and row.stop == "revoke" and card not in repr(row),
          f"card row while nothing is shared: {row}")
    port = free()
    panel = dd.open_ui(plugin)
    panel._sharing_factory = lambda service: Sharing(service, addresses=["127.0.0.1"], port=port, bind="127.0.0.1")
    panel.on_lan.setChecked(True)
    check(panel.sharing is not None and answers_on(port), "the dashboard is shared")
    panel.hide()
    row = one(source, plugin, "dash_live")
    check(row is not None and row.reach == "open", f"a hidden panel still shares, and is listed: {row}")
    check(one(source, plugin, "dash_card").reach == "open", "the card is open while shared")
    real = panel.stop_sharing
    panel.stop_sharing = lambda: None
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open" and panel.on_lan.isChecked(), f"forced open: {res}")
    panel.stop_sharing = real

    crow = one(source, plugin, "dash_card")
    real_revoke = cards.revoke
    cards.revoke = lambda *a, **k: None
    res = source.stop(plugin, crow)
    check(not res.ok and res.reach == "open", f"a cancel that did nothing is said: {res}")
    cards.revoke = real_revoke
    res = source.stop(plugin, crow)
    check(res.ok and res.reach == "stopped", f"card cancelled: {res}")
    try:
        cards.parse(card, project=project)
        check(False, "the owner still takes the card")
    except cards.CardError as e:
        check(e.why == "revoked", "the owner itself refuses the card")
    check(one(source, plugin, "dash_card") is None, "a cancelled card is not listed")
    check(payload["id"] in cards.revoked(project), "the owner's list names it")

    res = source.stop(plugin, row)
    check(res.ok and res.reach == "stopped" and not answers_on(port) and panel.sharing is None, f"dash stopped: {res}")
    check(not panel.on_lan.isChecked(), "the panel's switch says it is off")
    check(one(source, plugin, "dash_live") is None, "no live row after")

    # the builder's own preview server
    from biruni.dashboard import builder

    dd._DOCK[0] = None
    port = free()
    own = Sharing(dd.DashboardDock.service(panel), addresses=["127.0.0.1"], port=port, bind="127.0.0.1")
    builder._OWN[0] = own
    own.start()
    row = one(source, plugin, "dash_live")
    check(row is not None and row.key.endswith(":preview"), f"the builder's preview server is listed: {row}")
    res = source.stop(plugin, row)
    check(res.ok and not answers_on(port), f"preview stopped: {res}")
    builder._OWN[0] = None
    dd._DOCK[0] = panel


# ---- the team room ------------------------------------------------------------------------------------------------
def room():
    from biruni import team
    from biruni.team import session

    source = rooms.RoomsSource()
    check(source.items(plugin, None) == [], "no room, no row")
    session.set_my_name("probe")
    node = session.open_room([layer], "غرفة <b>", approve=False)
    server = node.hub.server
    row = one(source, plugin, "room")
    check(row is not None and row.who_can == "members" and row.stop == "leave" and "change_code" in dict(row.more),
          f"room row: {row}")
    answers[0] = QMessageBox.StandardButton.No
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open" and team.current() is node, f"said no: nothing changed: {res}")
    res = source.stop(plugin, row, action="change_code")
    check(not res.ok, f"said no to a new code: {res}")
    answers[0] = QMessageBox.StandardButton.Yes
    res = source.stop(plugin, row, action="change_code")
    check(res.ok and res.reach == "open" and node.hub.rekey, f"new code: {res}")
    from biruni.team import dock as td

    real = td.TeamDock.leave
    real_close = session.close_room
    session.close_room = lambda *a, **k: None           # the panel lets go, the room does not close
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "open" and server.socket.fileno() != -1, f"forced open: {res}")
    session.close_room = real_close
    td.TeamDock.leave = real
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "stopped" and team.current() is None and server.socket.fileno() == -1,
          f"room closed, checked: {res}")
    check(source.items(plugin, None) == [], "no row after")


# ---- published maps and dashboards, Google Drive as a local stand-in ----------------------------------------------
def drive():
    from biruni.dashboard import pub_store
    from biruni.pubmap import gdrive, maps

    state = {"public": True, "stuck": False, "exists": True, "mine": True, "down": False, "keep": False}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b"{}"):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):   # noqa: N802
            if state["down"]:
                return self._send(403, b'{"error":{"errors":[{"reason":"x"}],"message":"no"}}')
            if not state["exists"] or not state["mine"]:
                return self._send(404)
            perms = [{"id": "anyoneWithLink", "type": "anyone"}] if state["public"] else []
            self._send(200, json.dumps({"permissions": perms, "id": "f1"}).encode())

        def do_DELETE(self):   # noqa: N802
            if "/permissions/" in self.path:
                if not state["stuck"]:
                    state["public"] = False
            elif not state["keep"]:
                state["exists"] = False
            self._send(204, b"")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    gdrive.API = "http://127.0.0.1:%d" % srv.server_address[1]
    gdrive.Drive.keep({"access": "probe", "until": time.time() + 600})
    source = pubmaps.PubMapsSource()
    m = maps.new()
    m.update(title="North plots", file="f1", state="live", rev=1, when=int(time.time()) - 100 * 86400)
    check(maps.save(m, project), "a published map is kept")
    row = one(source, plugin, "pubmap")
    check(row is not None and row.reach == "online" and row.stop == "pause" and "100" in row.detail, f"row: {row}")

    state["stuck"] = True
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "online", f"Drive keeps it shared: still open: {res}")
    state.update(stuck=False, down=True)
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "unknown", f"Drive refuses every question: unknown: {res}")
    state["down"] = False
    state["mine"] = False
    for action in ("pause", "remove"):
        res = source.stop(plugin, row, action=action)
        check(not res.ok and res.reach == "unknown" and state["public"] and maps.load(project)["file"] == "f1",
              f"another Google account ({action}): nothing claimed, record kept: {res}")
    state["mine"] = True
    real_api = gdrive.API
    gdrive.API = "http://127.0.0.1:%d" % free()
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "unknown", f"Google does not answer: unknown: {res}")
    gdrive.API = real_api
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "paused" and not state["public"] and maps.load(project)["state"] == "paused",
          f"paused and checked: {res}")
    row = one(source, plugin, "pubmap")
    check(row.reach == "paused" and row.stop == "remove", f"the paused row offers remove: {row}")
    state["public"] = True
    res = source.stop(plugin, row, action="check_now")
    check(res.reach == "online" and maps.load(project)["state"] == "live", f"check now tells the truth: {res}")
    state["keep"] = True
    res = source.stop(plugin, row, action="remove")
    check(not res.ok and res.reach == "online", f"a delete that did nothing: still open: {res}")
    state["keep"] = False
    old = maps.load(project)["id"]
    res = source.stop(plugin, row, action="remove")
    check(res.ok and res.reach == "stopped" and not state["exists"], f"removed and checked: {res}")
    kept = maps.load(project)
    check(kept["id"] != old and not kept["file"] and not kept["state"], "the record is as the publish window leaves it")
    check(one(source, plugin, "pubmap") is None and source.check(plugin, row) == "stopped", "no row after")

    # a dashboard of another project
    state.update(exists=True, public=True)
    other = QgsProject()
    other.setFileName(os.path.join(HOME, "Other.qgz"))
    item = pub_store.new()
    item.update(file="f1", state="live", title="Figures", rev=1)
    check(pub_store.save(item, "d1", other), "a published dashboard of another project")
    row = one(source, plugin, "pubdash")
    check(row is not None and not row.here and "other" in row.detail.lower() and row.stop == "pause", f"row: {row}")
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "paused" and pub_store.load("d1", other)["state"] == "paused", f"paused: {res}")
    check(project.readEntry("Biruni", "/pubmap", "")[0] != item["id"], "the open project is not touched")
    res = source.stop(plugin, one(source, plugin, "pubdash"), action="remove")
    check(res.ok and res.reach == "stopped" and not pub_store.load("d1", other)["file"], f"removed: {res}")
    gdrive.Drive.forget()
    srv.shutdown()
    srv.server_close()
    QgsSettings().remove(maps.SETTING)
    QgsSettings().remove(pub_store.SETTING)


# ---- files --------------------------------------------------------------------------------------------------------
def file_lines():
    source = files.FilesSource()
    ledger = Ledger()
    lid = ledger.add({"kind": "web_map", "title": "Map", "path": os.path.join(HOME, "map.html"),
                      "project": project.fileName()})
    row = one(source, plugin, "web_map")
    check(row is not None and row.reach == "out" and row.stop == "forget", f"file row: {row}")
    real = Ledger.forget
    Ledger.forget = lambda self, i: None
    res = source.stop(plugin, row)
    check(not res.ok and res.reach == "out", f"a line that stays is said: {res}")
    Ledger.forget = real
    res = source.stop(plugin, row)
    check(res.ok and res.reach == "out" and not any(r["id"] == lid for r in ledger.lines()),
          f"forgotten; the file itself is still out: {res}")


for name, fn in (("photos", photos), ("gps", gps), ("phone page", hub), ("see my map", see_my_map), ("dashboard", dashboard),
                 ("room", room), ("drive", drive), ("files", file_lines)):
    section(name, fn)
    QApplication.processEvents()

socket.socket.bind = _real_bind
finish()
