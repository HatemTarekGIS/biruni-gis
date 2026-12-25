r"""R5 review, findings 1 to 16: the window never says more than was checked, on the real panels and servers, every socket on this computer only.
Real panels and servers, every socket on this computer only; Google Drive is a local stand-in.

Run:  engine\bin\python-qgis.bat tests\test_sharing_review.py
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
QMessageBox.exec = lambda self: 0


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


# ---- the review's own helpers --------------------------------------------------------------------------------------
from qgis.PyQt.QtWidgets import QLabel, QLineEdit, QMenu, QPushButton  # noqa: E402

from biruni.sharing_ui import choose, facts as factsmod, ledger as L, menus, registry  # noqa: E402
from biruni.sharing_ui.model import Facts, Item, StopResult  # noqa: E402
from biruni.sharing_ui.ui import panel, plan_card, privacy  # noqa: E402
from biruni.sharing_ui.ui.shared_now import result_text, who_word  # noqa: E402

plugin.docks = []
boxes = []                  # (text, default is No) of every question of ours
yes = [True]


def _exec(self):
    boxes.append((self.text(), self.defaultButton() is self.button(QMessageBox.StandardButton.No)))
    return QMessageBox.StandardButton.Yes if yes[0] else QMessageBox.StandardButton.No


QMessageBox.exec = _exec


def settle(n=40):
    for _ in range(n):
        QApplication.processEvents()
        time.sleep(0.01)


def texts(widget):
    return [w.accessibleName() or w.text() for w in widget.findChildren(QLabel) if not w.isHidden() and w.text()]


def who_lines(wid, facts=None):
    return [s for k, s in privacy.block(registry.way(wid), facts or factsmod.quick(plugin)) if k != "stays"]


def photo_dock(mode="local"):
    from biruni.field_photos import dock as fd, server as fs
    from biruni.secure import door

    door.door_ok = lambda *a, **k: True
    d = fd.open_dock(plugin)
    d._offer_second_copy = d._nag_keys_once = d._offer_indoor = d._offer_plain = lambda *a: None
    d._remind_unshare = lambda *a, **k: None
    if d.server is None:
        fs.PHOTO_PORT = free()
        d.mode.setCurrentIndex(d.mode.findData(mode))
    return d


def off():
    from biruni.field_photos import dock as fd, resume

    d = fd._DOCK.get(id(plugin))
    if d is not None and d.server is not None:
        d.stop()
    QgsSettings().remove(resume.KEY)


def open_project(path):
    """What plugin.py does when another project is read while receiving goes on."""
    from biruni.field_photos import dock as fd

    project.write(path)
    fd.on_project_changed(plugin)


# ---- 1: a stop that leaves something reachable says so ---------------------------------------------------------------
def f1_message():
    d = photo_dock()
    project.writeEntry("Biruni", "/field-photos/drive", True)
    d.toggle()
    dock = panel.open_dock(plugin, "shared")
    settle(150)
    row = [r for r in dock.page.mine.rows if r.item.kind == "photos"][0]
    row.buttons[0].click()
    settle(150)
    seen = " ".join(texts(dock.page))
    check("Google Drive stays shared" in seen, f"1: the window names what stays reachable: {seen[:300]}")
    check("it can no longer be reached" not in seen, "1: and does not say it can no longer be reached")
    kind, text = result_text(Item(key="rooms:current", source="rooms", kind="room", title="r", stop="leave"),
                             StopResult(True, "stopped", "You left the room.\nSome of your changes had not reached "
                                                         "the room."))
    check("had not reached" in text, f"1: the room's warning is shown: {text}")
    project.writeEntry("Biruni", "/field-photos/drive", False)
    panel.close_dock(plugin)
    off()


# ---- 2: a second window ------------------------------------------------------------------------------------------------
def f2_second_window():
    from biruni.field_photos import resume

    source = phones.PhonesSource()
    d = photo_dock()
    d.toggle()
    resume.remember(True, "bridge")
    other = types.SimpleNamespace(iface=iface, toolbox=None, tracking=None, theme=plugin.theme,
                                  activity=plugin.activity)
    w = one(source, other, "photos_waiting")
    res = source.stop(other, w)
    _kind, text = result_text(w, res)
    check(res.reach != "stopped" and "can no longer be reached" not in text and "Another window" in text,
          f"2: nothing is claimed about the other window: {res.reach} {text}")
    off()


# ---- 3: another project opened while receiving ---------------------------------------------------------------------
def f3_two_projects():
    from biruni.field_photos import resume

    source = phones.PhonesSource()
    a_path = project.fileName()
    b_path = os.path.join(HOME, "Other.qgz")
    d = photo_dock()
    d.toggle()
    port = d.server.port
    resume.remember(True, "bridge")               # A was left receiving from anywhere
    open_project(b_path)
    resume.remember(True, "bridge")               # and B had been left so too
    rows = source.items(plugin, Ledger())
    got = [i for i in rows if i.kind == "photos"][0]
    check(os.path.basename(got.project) == "Probe.qgz" and "Probe" in got.detail,
          f"3: the receiving row names project A: {got.project} / {got.detail!r}")
    waits = [os.path.basename(i.project).lower() for i in rows if i.kind == "photos_waiting"]
    check(waits == ["other.qgz"], f"3: no 'not receiving' row for the project being received: {waits}")
    res = source.stop(plugin, got)
    check(res.ok and not answers_on(port), f"3: stopped: {res}")
    check(resume.wanted(), "3: B's own wish is left alone")
    project.setFileName(a_path)
    check(not resume.wanted(), "3: A does not start again by itself")
    resume.remember(False)
    off()


# ---- 4: removing a published link asks first ------------------------------------------------------------------------
def f4_remove():
    from biruni.pubmap import gdrive, maps

    state = {"public": True, "exists": True}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b"{}"):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):   # noqa: N802
            if not state["exists"]:
                return self._send(404)
            perms = [{"id": "anyoneWithLink", "type": "anyone"}] if state["public"] else []
            self._send(200, json.dumps({"permissions": perms, "id": "f1"}).encode())

        def do_DELETE(self):   # noqa: N802
            if "/permissions/" in self.path:
                state["public"] = False
            else:
                state["exists"] = False
            self._send(204, b"")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    gdrive.API = "http://127.0.0.1:%d" % srv.server_address[1]
    gdrive.Drive.keep({"access": "probe", "until": time.time() + 600})
    source = pubmaps.PubMapsSource()
    m = maps.new()
    m.update(title="North plots", file="f1", state="live", rev=1, when=int(time.time()))
    maps.save(m, project)
    su.note("pubmap", "North plots", who="Eng. Sami", ref=m["id"], who_can="link")
    row = one(source, plugin, "pubmap")
    check(row.who == "Eng. Sami", f"10: the published map's row says for whom: {row.who!r}")
    del boxes[:]
    yes[0] = False
    res = source.stop(plugin, row, action="remove")
    check(len(boxes) == 1 and boxes[0][1] and state["exists"] and maps.load(project)["file"] == "f1" and not res.ok,
          f"4: one question, No is the default, nothing removed: {boxes} {res}")
    check("file is deleted" in (boxes[0][0] if boxes else ""), "4: the question says what is lost")
    del boxes[:]
    yes[0] = True
    res = source.stop(plugin, row, action="remove")
    check(len(boxes) == 1 and res.ok and not state["exists"], f"4: Yes removes it: {res}")
    gdrive.Drive.forget()
    srv.shutdown()
    QgsSettings().remove(L.SETTING)


# ---- 5, 15: codes and cards, also from the door's menu ----------------------------------------------------------------
def f5_cancel():
    from biruni.dashboard import cards, model
    from biruni.pubmap import maps

    d = photo_dock()
    d.toggle()
    d.server.store.set_qr_mode("per_surveyor")
    got = d.issue_surveyor_qr("Ahmed")

    def still():
        return d.server.store.resolve_pos({"sk": got["secret"], "id": "x"}) is not None

    elsewhere = QgsProject()
    elsewhere.setFileName(os.path.join(HOME, "Elsewhere.qgz"))
    m = maps.new()
    m.update(title="Far map", file="f9", state="live", rev=1, when=int(time.time()))
    maps.save(m, elsewhere)
    menu = QMenu()
    menus.fill(plugin, "field", menu)
    line = [a for a in menu.actions() if "Ahmed" in a.text()][0]
    check(line.text().startswith("Cancel the code") and not line.text().startswith("Stop"),
          f"5: the menu says what the press does: {line.text()!r}")
    del boxes[:]
    yes[0] = False
    line.trigger()
    check(len(boxes) == 1 and boxes[0][1] and still(), f"5: asked once, No keeps the code: {boxes}")
    del boxes[:]
    yes[0] = True
    line.trigger()
    check(len(boxes) == 1 and not still(), f"5: Yes cancels it: {boxes}")
    client = QMenu()
    menus.fill(plugin, "client", client)
    check(not [a for a in client.actions() if "Far map" in a.text()], "5: another project's link is not in the menu")
    cards._TEST_SEED.append(b"\x07" * 32)
    board = model.save(project, model.blank("Numbers"))
    card = cards.issue(board["id"], "For the mayor", days=3, project=project)
    source = dashboards.DashboardsSource()
    row = one(source, plugin, "dash_card")
    del boxes[:]
    yes[0] = False
    res = source.stop(plugin, row)
    check(len(boxes) == 1 and boxes[0][1] and not res.ok and cards.parse(card, project=project),
          f"5: a card is not cancelled without a Yes: {boxes} {res}")
    yes[0] = True
    check(source.stop(plugin, row).ok, "5: and is with it")
    d.issue_surveyor_qr("\u202eevil<b>x</b>&y")
    menu = QMenu()
    menus.fill(plugin, "field", menu)
    odd = [a.text() for a in menu.actions() if "evil" in a.text()]
    check(odd and "\u202e" not in odd[0], f"15: no direction marks from outside: {odd!r}")
    d.server.store.set_qr_mode("shared")
    d.issue_surveyor_qr("Sara")
    del boxes[:]
    yes[0] = False
    source = phones.PhonesSource()
    row = [i for i in source.items(plugin, Ledger()) if i.title == "Sara"][0]
    source.stop(plugin, row)
    check(boxes and "keeps working" in boxes[0][0], f"5: with the shared code the question says so: {boxes}")
    yes[0] = True
    off()


# ---- 6: who can read the photos ------------------------------------------------------------------------------------
def f6_photos():
    from biruni.field_photos import recipients

    d = photo_dock()
    cert = d._cert_folder()
    project.writeEntry("Biruni", "/field-photos/drive", True)
    recipients.set_plain(cert, True)
    for wid in ("fp_keep", "fp_bridge", "fp_local"):
        said = " ".join(who_lines(wid))
        check("Google Drive folder can see" in said and "Only this computer" not in said
              and "only this computer" not in said, f"6: {wid}, plain and Drive: {said}")
        check("only this computer reads" not in registry.way(wid).sentence, f"6: {wid}: its sentence claims no lock")
    recipients.set_plain(cert, False)
    said = " ".join(who_lines("fp_bridge"))
    check("locked" in said and "only this computer can open" in said, f"6: locked: {said}")
    doc = recipients.load(cert)
    doc["r"] = [{"p": "x", "role": "backup", "scope": ["photo"], "n": "n"}]
    recipients.save(cert, doc)
    said = " ".join(who_lines("fp_bridge"))
    check("only this computer" not in said and "1 others" in said, f"6: a backup computer can open too: {said}")
    os.remove(os.path.join(cert, recipients.FILE))
    project.writeEntry("Biruni", "/field-photos/drive", False)
    factsmod.forget_cache()
    real = factsmod._office_in_use
    factsmod._office_in_use = lambda: False          # a new office: its first start chooses normal pictures
    said = " ".join(who_lines("fp_bridge"))
    check("locked on the phone" not in said and "not locked" in said, f"6: a new office is not said to lock: {said}")
    factsmod._office_in_use = real
    factsmod.forget_cache()


# ---- 7: QField leaves the marked columns out -----------------------------------------------------------------------
def f7_qfield():
    from biruni.share import columns, qfield

    lyr = QgsVectorLayer("Point?crs=EPSG:32638&field=name:string&field=phone:string", "clients", "memory")
    f = QgsFeature(lyr.fields())
    f.setAttributes(["x", "0500000000"])
    f.setGeometry(QgsGeometry.fromWkt("POINT(1 1)"))
    lyr.dataProvider().addFeatures([f])
    project.addMapLayer(lyr)
    columns.set_marks(lyr, {"phone": True})
    project.write()
    out = qfield.package_for_qfield(project, WORK)
    g = [os.path.join(out, n) for n in os.listdir(out) if n.endswith(".gpkg")][0]
    names = [QgsVectorLayer(g + "|layername=" + t, "c", "ogr").fields().names() for t in ("clients",)][0]
    check("name" in names and "phone" not in names, f"7: the package really holds {names}")
    facts = factsmod.quick(plugin)
    way = registry.way("qfield")
    line = [s for k, s in privacy.block(way, facts) if k == "columns"]
    check(line and "left out" in line[0] and plan_card.primary_text(way, facts) != "Send with every column",
          f"7: and the card says so: {line}")
    project.removeMapLayer(lyr.id())


# ---- 8: a live map that is already running ------------------------------------------------------------------------
def f8_live():
    from biruni.field_photos import bridge
    from biruni.live_share import dock as ld
    import queue

    class NoHost:
        def __init__(self, *a):
            self.events, self.log, self.on = queue.Queue(), [], True

        def running(self):
            return self.on

        def stop(self):
            self.on = False

    bridge.BridgeHost = NoHost
    d = ld.open_dock(plugin)
    for entry, word in (("open", "Anyone with the link"), ("code", "Anyone with the link and the code")):
        d.entry.setCurrentIndex(d.entry.findData(entry))
        d.start()
        factsmod.forget_cache()
        dock = panel.open_dock(plugin, "", "c_live")
        settle()
        seen = " ".join(texts(dock.page))
        check("Only the people you let in" not in seen and "let them in" not in seen.lower()
              and "Waits until" not in seen, f"8: {entry}: the card does not say only the people let in: {seen[:400]}")
        check(("Anyone who has the link" in seen) if entry == "open" else ("types the code" in seen),
              f"8: {entry}: it says who really can")
        row = one(live.LiveSource(), plugin, "live")
        check(who_word(row.who_can) == word, f"8: {entry}: listed as {who_word(row.who_can)!r}")
        d.stop()
        panel.close_dock(plugin)


# ---- 9: names are kept, keys are not --------------------------------------------------------------------------------
def f9_names():
    rng = random.Random(9)
    en = ["Parcels", "Roads", "Asbuilt", "Water", "Network", "Survey", "Plan", "Block", "North", "South", "West", "East",
          "Riyadh", "Amaala", "AlWadi", "Qaryat", "Pkg", "Phase", "Final", "Rev", "Map", "Of", "Zone", "Sewer", "Line",
          "Main", "Gate", "Road", "Plot", "Area", "Data", "Copy", "New", "Old", "ROAD", "MAIN", "GATE", "WEST"]
    ar = ["أراضي", "مخطط", "شبكة", "المياه", "الطرق", "الشمالي", "مساحي", "قطعة", "حي", "الوادي", "نهائي", "مرحلة"]
    names = ["Parcels_AlWadi_2025_Rev3A", "RoadsAsbuiltPkg9SouthA1B2", "WaterNetwork_Amaala_Phase2_v3",
             "West Road Main Gate", "WEST-ROAD-MAIN-GATE", "Plan 2024 Road Main", "AlWadiParcels2025RevA3"]
    while len(names) < 4000:
        parts = []
        for _ in range(rng.randint(1, 7)):
            word = rng.choice(en if rng.random() < 0.7 else ar)
            if rng.random() < 0.35:
                word += str(rng.choice((rng.randint(1, 99), rng.randint(2019, 2027))))
            if rng.random() < 0.1:
                word += rng.choice("ABCD") + str(rng.randint(1, 9))
            parts.append(word)
        names.append(rng.choice(("_", "-", " ", "")).join(parts))
    lost = [(n, f) for n in names for f in ("title", "path", "project")
            if L.masked("C:\\maps\\" + n + ".kmz" if f != "title" else n + ".kmz", f)
            != ("C:\\maps\\" + n + ".kmz" if f != "title" else n + ".kmz")]
    check(not lost, f"9: of {len(names)} Arabic and English names none is touched: {lost[:6]} ({len(lost)})")
    lost = [n for n in names if L.masked(n, "who") != n]
    check(len(lost) <= len(names) // 200, f"9: in 'for whom' too: {len(lost)} touched {lost[:4]}")
    QgsSettings().remove(L.SETTING)
    for n, who, project_ in (("Parcels_AlWadi_2025_Rev3A.kmz", "", ""), ("RoadsAsbuiltPkg9SouthA1B2.kmz", "", ""),
                             ("map.html", "", r"C:\work\AlWadiParcels2025RevA3.qgz"),
                             ("map.html", "Ahmed, https://maps.example.com/x", ""),
                             ("plan.html", "code ABCD-EFGH-JKMN-PQRS", "")):
        check(bool(su.note("web_map", n, who=who, path="C:\\out\\" + n + who[:1], project=project_)),
              f"9: the line of {n!r} {who!r} is kept")
    raw = QgsSettings().value(L.SETTING, "")
    check("maps.example.com" not in raw and "PQRS" not in raw and "Ahmed" in raw,
          "9: the link and the code in it are masked, the name stays")
    QgsSettings().remove(L.SETTING)


# ---- 10: "for whom" only where it is kept --------------------------------------------------------------------------
def f10_who():
    for purpose, wid, shown in (("c_live", "live_view", False), ("f_vehicles", "fleet_start", False),
                                ("f_receive", "fp_local", False), ("t_whole", "package_zip", True),
                                ("c_sales", "sales_page", True)):
        dock = panel.open_dock(plugin, "", purpose)
        settle(5)
        dock.page._take(wid) if dock.page.plan.way != wid else None
        settle(5)
        have = bool(dock.page.findChildren(QLineEdit))
        check(have == shown, f"10: {wid}: the 'for whom' field {'is' if shown else 'is not'} shown ({have})")
        panel.close_dock(plugin)


# ---- 11: the receipt's code goes with what it shows ------------------------------------------------------------------
def receipt(purpose, wid):
    dock = panel.open_dock(plugin, "", purpose)
    settle()
    if dock.page.plan.way != wid:
        dock.page._take(wid)
    dock.page.primary.click()
    settle(60)
    if getattr(dock.page, "yes", None) is not None:
        dock.page.yes.click()
    settle(150)
    return dock


def code_shown(dock):
    return any(w.objectName() in ("BiruniSharingPicture", "BiruniSharingText") and w.isVisibleTo(dock.root)
               for w in dock.page.findChildren(QLabel))


def f11_receipt():
    from biruni.field_photos import dock as fd

    d = photo_dock()
    dock = receipt("f_receive", "fp_local")
    check(type(dock.page).__name__ == "ReceiptCard" and code_shown(dock), f"11: receipt with a code: {texts(dock.page)[:6]}")
    [r for r in dock.page.items.rows if r.item.kind == "photos"][0].buttons[0].click()
    settle(150)
    dock.page.tick()
    seen = " ".join(texts(dock.page))
    check(fd._DOCK[id(plugin)].server is None and not code_shown(dock), "11: after Stop the code is gone")
    check("does not work now" in seen and "Waiting for the first phone" not in seen
          and not [b for b in dock.page.widget.findChildren(QPushButton) if b.isVisibleTo(dock.root)],
          f"11: no dead buttons, no waiting: {seen}")
    panel.close_dock(plugin)
    d = photo_dock()
    dock = receipt("f_receive", "fp_local")
    d._qr_url = d._qr_url + "x"                       # the code on offer is another one now
    dock.page.tick()
    check(not code_shown(dock), "11: a changed code is not left on the screen")
    panel.close_dock(plugin)
    off()


# ---- 12: replace the code, then say what happened ------------------------------------------------------------------
def f12_new_code():
    from biruni.field_photos import bridge, new_work

    source = phones.PhonesSource()
    d = photo_dock()
    d.toggle()
    item = one(source, plugin, "photos")
    check("new_code" not in dict(item.more), "12: on the same Wi-Fi there is no code to replace")
    d.mode.setCurrentIndex(d.mode.findData("bridge"))
    before = bridge.load_key(QgsSettings())

    class Cancel(new_work.ReplaceCodeDialog):
        def exec(self):
            return 0

    real = new_work.ReplaceCodeDialog
    new_work.ReplaceCodeDialog = Cancel
    item = one(source, plugin, "photos")
    res = source.stop(plugin, item, action="new_code")
    _kind, text = result_text(item, res)
    check("not replaced" in text and bridge.load_key(QgsSettings()) == before, f"12: cancelled is said: {text}")
    new_work.ReplaceCodeDialog = real
    d.mode.setCurrentIndex(d.mode.findData("local"))
    off()


# ---- 13, 14, 16 ------------------------------------------------------------------------------------------------------
def f13_words():
    it = Item(key="pubmaps:map:x", source="pubmaps", kind="pubmap", title="t", reach="online", stop="pause")
    for res in (StopResult(True, "online", "Online: the link opens."), StopResult(True, "open", "New code soon.")):
        kind, text = result_text(it, res)
        check(kind != "danger" and "Still open" not in text, f"13: success is not red: {kind} {text}")
    kind, _text = result_text(it, StopResult(False, "online", "x"))
    check(kind == "danger", "13: a failure still is")


def f14_drive_folder():
    from biruni.sharing_ui.ways import failures

    check("drive_folder" in failures.PENDING, "14: an open room whose folder failed is no failure of the way")
    dock = panel.open_dock(plugin, "", "t_together")
    settle()
    page = dock.page
    page._did_not_work(choose.plan("t_together", Facts(saved=True, layers=1, drive_desktop=True, lan=True)),
                       Facts(saved=True, layers=1, drive_desktop=True, lan=True), "drive_folder", "x")
    check(page.next_plan is None, "14: no second room is offered")
    panel.close_dock(plugin)


def f16_rest():
    from biruni.sharing_ui.sources import files

    check(files.kind_label("zip") != files.kind_label("nope") and files.kind_label("copy") != files.kind_label("nope"),
          "16: zip and copy have their names")
    said = " ".join(who_lines("dash_live", Facts()))
    check("pause" not in said and "cancelled" in said, f"16: a card can only be cancelled: {said}")
    real = os.path.isdir
    os.path.isdir = lambda p: time.sleep(20) or True
    opened = []
    real_open = files.QDesktopServices.openUrl
    files.QDesktopServices.openUrl = lambda url: opened.append(url)
    lid = su.note("web_map", "n.html", path=r"\\gone\share\n.html")
    t = time.time()
    files.FilesSource().show(plugin, Item(key=f"files:{lid}", source="files", kind="web_map", title="n"))
    check(time.time() - t < 5 and opened, f"16: a silent network does not hold the window ({time.time() - t:.1f} s)")
    os.path.isdir, files.QDesktopServices.openUrl = real, real_open
    s = Settings()
    book = L.Ledger(s)
    book.add({"kind": "web_map", "title": "old", "path": "o"})
    real_now = L.dt.datetime

    class Later(real_now):
        @classmethod
        def now(cls, tz=None):
            return real_now.now(tz) + L.dt.timedelta(days=900)

    L.dt.datetime = Later
    book.add({"kind": "web_map", "title": "new", "path": "n"})
    L.dt.datetime = real_now
    check("old" in [r["title"] for r in book.lines()], "16: a wrong clock for one write deletes nothing")
    box = os.path.join(HOME, ".sent")
    os.makedirs(box, exist_ok=True)
    con = sqlite3.connect(os.path.join(box, "t1.ticket"))
    con.executescript("CREATE TABLE r4_ticket (key TEXT, value); CREATE TABLE r4_tables (info TEXT);")
    con.executemany("INSERT INTO r4_ticket VALUES (?,?)", [("main", "OldName.qgz"), ("copy", "c.gpkg"),
                                                          ("state", "out")])
    con.commit()
    con.close()
    rows = copies.CopiesSource().items(plugin, Ledger())
    check(any("OldName.qgz" in r.detail for r in rows), f"16: a renamed project's copy is still listed: {rows}")


import random  # noqa: E402
import sqlite3  # noqa: E402

import biruni.sharing_ui as su  # noqa: E402

only = sys.argv[1:]
for name, fn in (("1", f1_message), ("2", f2_second_window), ("3", f3_two_projects), ("4", f4_remove),
                 ("5", f5_cancel), ("6", f6_photos), ("7", f7_qfield), ("8", f8_live), ("9", f9_names),
                 ("10", f10_who), ("11", f11_receipt), ("12", f12_new_code), ("13", f13_words),
                 ("14", f14_drive_folder), ("16", f16_rest)):
    if not only or name in only:
        section(name, fn)
        QApplication.processEvents()

socket.socket.bind = _real_bind
finish()
