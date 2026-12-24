"""Who sees what, over time (review 12-24, L20 D1 and D10, L21 D5, D12 and D3): an account that is removed, turned off
or changed ends at once also on a page already open; a card limited to a zone gets no imagery outside it; a revoked card
stays revoked whichever store the project uses; presenter PIN tries are counted per card and per meeting; the sound page
lets the microphone go when its sheet closes.

Run:  engine\\bin\\python-qgis.bat tests\\test_dashboard_access.py
"""
import gc
import gc
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
TMP = tempfile.mkdtemp(prefix="biruni-access-test-")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(TMP, "profile")

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsSettings,  # noqa: E402
                       QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from biruni.dashboard import (accounts, basemap, cards, ext_accounts, ext_sound, meeting, model,  # noqa: E402,F401
                              seals, service)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


cards._TEST_SEED[:] = [bytes(range(32))]
seals._PATH[:] = [os.path.join(TMP, "seals.sqlite")]
prj = QgsProject.instance()
prj.setFileName(os.path.join(TMP, "p", "site.qgz"))
os.makedirs(os.path.join(TMP, "p"))
lyr = QgsVectorLayer("Point?crs=EPSG:4326&field=no:string", "points", "memory")
feats = []
for i in range(5):
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt(f"POINT({46.70 + i * 0.001} 24.70)"))
    f.setAttributes([f"P{i}"])
    feats.append(f)
lyr.dataProvider().addFeatures(feats)
prj.addMapLayer(lyr)
D = model.blank("Access test")
D["sources"] = {"s1": {"layer": lyr.id(), "filter": ""}}
D["widgets"] = [{"id": "k1", "type": "kpi", "title": "Points", "x": 0, "y": 0, "w": 4, "h": 2, "source": "s1",
                 "measure": {"op": "count"}}]
model.save(prj, D)
DID = D["id"]
svc = service.DashboardService(prj)


def sign_in(user, password="password-1"):
    accounts._ATTEMPTS.clear()
    box = []
    s = svc.connect(box.append, "lan")
    s.receive({"t": "acct_login", "dash": DID, "user": user, "password": password})
    card = next((m["card"] for m in box if m["t"] == "acct_card"), None)
    return s, box, card


def visit():
    box = []
    s = svc.connect(box.append, "lan")
    s.receive({"t": "acct_visitor", "dash": DID})
    return s, box, next((m["card"] for m in box if m["t"] == "acct_card"), None)


def ended(s, box, since):
    return s.closed and {"t": "error", "why": "revoked"} in box[since:]


def refused(card):
    box = []
    s = svc.connect(box.append, "lan")
    s.receive({"t": "hello", "card": card})
    return not s.ready and box and box[0]["t"] in ("error", "acct_end") and not any(m["t"] == "data" for m in box)


def add_point():
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt("POINT(46.7 24.7)"))
    lyr.dataProvider().addFeatures([f])
    svc.changed(lyr.id())
    svc.flush()


# ---- L20 D1: an account that goes takes its access with it ---------------------------------------------------------
for name in ("gone", "off", "changed", "stays"):
    accounts.set_user(DID, name, "password-1", project=prj)
gone, off, changed, stays = (sign_in(n) for n in ("gone", "off", "changed", "stays"))
check(all(x[0].ready and x[2] for x in (gone, off, changed, stays)), "four users are signed in")
n = {k: len(v[1]) for k, v in (("gone", gone), ("off", off), ("changed", changed), ("stays", stays))}
accounts.remove_user(DID, "gone", prj)
check(ended(gone[0], gone[1], n["gone"]), "removing an account ends its open page at once")
accounts.set_user(DID, "off", None, disabled=True, project=prj)
check(ended(off[0], off[1], n["off"]), "turning an account off ends its open page at once")
accounts.set_user(DID, "changed", "password-2", project=prj)
check(ended(changed[0], changed[1], n["changed"]), "a new password ends the sign-ins made with the old one")
check(not stays[0].closed, "the other users are not disturbed")
add_point()
check(any(m["t"] == "data" for m in stays[1][n["stays"]:]) and not any(m["t"] == "data" for m in gone[1][n["gone"]:]),
      "after an edit only the account that still exists gets numbers")
check(refused(gone[2]) and refused(off[2]) and refused(changed[2]), "their kept cards are refused at the next hello")
accounts.set_user(DID, "off", None, disabled=False, project=prj)
check(refused(off[2]), "turning the account on again does not revive the old card")
accounts.set_user(DID, "gone", "password-1", project=prj)
check(refused(gone[2]), "an account made again under the same name does not revive the old card")
n_stays = len(stays[1])
accounts.set_user(DID, "stays", None, "stays", project=prj)          # Edit, OK, nothing changed
check(not stays[0].closed and len(stays[1]) == n_stays, "saving an account without a change ends nothing")

# a change written behind the service's back (an older Biruni, another window) is caught at the next message or push
s, box, card = sign_in("stays")
acc = accounts.load(DID, prj)
acc["users"]["stays"]["disabled"] = True
allv = model._entries(prj, accounts.ENTRY)
allv[DID]["users"] = acc["users"]
model._put_entries(prj, accounts.ENTRY, allv)
mark = len(box)
s.receive({"t": "filter", "values": {}})
check(ended(s, box, mark), "a page is checked at its next message as well")

accounts.set_visitor(DID, True, widgets=["k1"], hide=[], project=prj, definition=D)
v = visit()
check(v[0].ready, "a visitor is in")
mark = len(v[1])
accounts.set_visitor(DID, True, widgets=["k1"], hide=[], project=prj, definition=D)
check(not v[0].closed, "saving the accounts window without a change keeps the visitors")
accounts.set_visitor(DID, False, widgets=["k1"], hide=[], project=prj, definition=D)
check(ended(v[0], v[1], mark) and refused(v[2]), "turning visitors off ends their access at once")
accounts.set_visitor(DID, True, widgets=["k1"], hide=[], project=prj, definition=D)
check(refused(v[2]), "turning visitors on again does not revive an old visitor card")

# the default visitor template hides a layer added after it was saved, also from a visitor who is already in
accounts.set_visitor(DID, True, widgets=["k1"], project=prj, definition=D)
v = visit()
check(v[0].ready and not v[0].closed, "a visitor of the default template is in")
svc.check_cards()
check(not v[0].closed, "and stays in while nothing changes")
late = QgsVectorLayer("Point?crs=EPSG:4326&field=mobile:string", "late", "memory")
prj.addMapLayer(late)
D["sources"]["s2"] = {"layer": late.id(), "filter": ""}
model.save(prj, D)
mark = len(v[1])
svc.reload()
check(ended(v[0], v[1], mark) and refused(v[2]), "a layer added to the dashboard ends the cards that would show it")
w = visit()
check(w[0].ready and "mobile" in cards.parse(w[2], project=prj)["hide"], "the next visitor card hides its columns")
svc.check_cards()
check(not w[0].closed, "and is good")

# ---- L21 D5: a revoked card stays revoked when the project's store changes --------------------------------------
card = cards.issue(DID, "guest", project=prj)
cid = cards.parse(card, project=prj)["id"]
kept_entries = model._entries(prj, "dashboard_revoked")
cards.revoke(cid, DID, prj)
model._put_entries(prj, "dashboard_revoked", kept_entries)          # an older copy of the project is opened
check(not cards.verify(card, project=prj), "a revoked card stays revoked with an older copy of the project")
QgsSettings().remove("biruni/dashboard/revoked")
card2 = cards.issue(DID, "guest2", project=prj)
cid2 = cards.parse(card2, project=prj)["id"]
cards.revoke(cid2, DID, prj)                                        # no GeoPackage yet: kept in the project
QgsSettings().remove("biruni/dashboard/revoked")
open(os.path.join(TMP, "p", "site.gpkg"), "wb").close()             # a GeoPackage of that name appears
check(not cards.verify(card2, project=prj), "a revocation is still read after a GeoPackage appears beside the project")
with open(os.path.join(TMP, "p", "site.gpkg"), "wb") as f:
    f.write(b"this is not a database " * 100)
card3 = cards.issue(DID, "guest3", project=prj)
check(not cards.verify(card3, project=prj), "a revocation list that cannot be read refuses the card")
gc.collect()
gc.collect()
os.remove(os.path.join(TMP, "p", "site.gpkg"))
check(cards.verify(card3, project=prj), "and it works again once the list can be read")

# ---- L20 D10: imagery stays near the zone whatever shape the page asks for --------------------------------------
zone = "POLYGON((46.70 24.70,46.71 24.70,46.71 24.71,46.70 24.71,46.70 24.70))"


class Fake:
    id, closed = "fake", False

    def _out(self, m):
        pass


bm = basemap.Basemaps(prj)
bm._next = lambda: None
import math  # noqa: E402


def drawn_extent(a):
    """What the map settings draw: the bbox widened to the pixel shape, in mercator."""
    x0, y0, x1, y1 = a["bbox"]
    R = 6378137.0
    mx = lambda lon: math.radians(lon) * R
    my = lambda lat: math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    w, h = mx(x1) - mx(x0), my(y1) - my(y0)
    res = max(w / a["pw"], h / a["ph"])
    return res * a["pw"] / (mx(46.71) - mx(46.70)), res * a["ph"] / (my(24.71) - my(24.70))


worst = 0
for w, h, box in ((4000, 16, [40, 20, 50, 30]), (16, 4000, [40, 20, 50, 30]), (800, 600, [40, 20, 50, 30]),
                  (400, 300, [46.705, 24.0, 46.705005, 25.0]), (400, 300, [46.0, 24.705, 47.0, 24.705005])):
    args = basemap.view_args({"bbox": box, "w": w, "h": h})
    bm.request(Fake(), "m", args, zone)
    a = bm.waiting.pop(("fake", "m"))[2]
    fx, fy = drawn_extent(a)
    worst = max(worst, fx, fy)
    check(16 <= a["pw"] <= basemap.MAX_SIDE and 16 <= a["ph"] <= basemap.MAX_SIDE, "the picture keeps a sane size")
check(worst < 1.8, "no asked shape draws far beyond the zone (widest: %.2f zone widths)" % worst)

# ---- L21 D12: PIN tries are counted per card and per meeting, not only per page ----------------------------------


class Page:
    def __init__(self, i, card):
        self.id, self.card = f"s{i}", card


def wrong_pin(m):
    return "000000" if m.pin != "000000" else "111111"


m = meeting.Meeting("d")
one = {"id": "c_one", "name": "x"}
out = [m.claim(Page(i, one), wrong_pin(m)) for i in range(40)]
check(out.count("wrong pin") <= 10, "one card gets few tries however often its page reloads (%d)" % out.count("wrong pin"))
check(m.claim(Page(99, one), m.pin) == "too many tries", "a blocked card is refused even with the right PIN")
check(m.claim(Page(100, {"id": "c_two"}), m.pin) == "", "another card can still present")
m = meeting.Meeting("d")
out = [m.claim(Page(i, {"id": f"c{i}"}), wrong_pin(m)) for i in range(200)]
check(out.count("wrong pin") <= 20, "many cards together get few tries (%d)" % out.count("wrong pin"))
real = meeting.time.time
meeting.time.time = lambda: real() + 3600
try:
    check(m.claim(Page(500, {"id": "c500"}), m.pin) == "", "after a quiet time the presenter gets in again")
finally:
    meeting.time.time = real

# ---- L21 D3: the sound page lets the microphone go (the page itself runs in test_dashboard_sound) --------------
js = ext_sound.JS
check("stopListening" in js and "isConnected" in js, "the listening sheet has one place that stops the microphone")

svc.stop()
print("ALL PASSED" if not failures else f"{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
