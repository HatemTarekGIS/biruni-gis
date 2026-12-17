"""The dashboard service cannot be flooded by its viewers (security review 12-17, S11 and S4).

S11: a visitor's card is a new card on every request. What it costs is bounded now: a session that is already in
as a visitor gets the same card back; the results are cached by what a card lets through, not by its id, so a
visitor never makes a second compute; a visitor has no history; a visitor signing out writes nothing into the project;
a session gets at most 3 account cards; two sign-ins of one user share one history key.

S4: a filter is noted when it arrives and computed by one work timer, one session at a time: 30 viewers sending 20
filters each make at most 30 computes, and every viewer ends with the numbers of its last filter. The cache of results
keeps the 200 used last. A viewer may send 20 filters in 10 seconds over HTTP.

Run:  engine\\bin\\python-qgis.bat tests\\test_dashboard_flood.py
"""
import json
import os
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsProject  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

import dash_testlib  # noqa: E402
from biruni.dashboard import accounts, cards, data, ext_accounts, model, seals, service, showkit  # noqa: E402,F401
from biruni.dashboard.server import FILTER_N, LanServer, SessionHub  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


cards._TEST_SEED[:] = [bytes(range(32))]
seals._PATH[:] = [os.path.join(tempfile.mkdtemp(), "seals.sqlite")]
showkit.set_folder(tempfile.mkdtemp())
showkit.observe()
prj = QgsProject.instance()
lyr = dash_testlib.make("point", 600, "plots")
prj.addMapLayer(lyr)


def W(id_, type_, **k):
    w = {"id": id_, "type": type_, "title": id_, "x": 0, "y": 0, "w": 3, "h": 2, "source": "s1"}
    w.update(k)
    return w


D = model.blank("Flood")
D.update({"id": "d_flood", "sources": {"s1": {"layer": lyr.id(), "filter": ""}},
          "filters": [{"id": "f1", "source": "s1", "field": "district", "label": "District"},
                      {"id": "f2", "source": "s1", "field": "status", "label": "Status"}],
          "widgets": [W("kpi", "kpi", measure={"op": "count"}),
                      W("bar", "bar", measure={"op": "count"}, group={"field": "district"}),
                      W("owners", "table", measure={"op": "count"}, group={"field": "owner"})]})
assert not model.validate(D), model.validate(D)
model.save(prj, D)
DID = D["id"]

computes = [0]
_orig_compute = data.Computer.compute


def counting(self, *a, **k):
    computes[0] += 1
    return _orig_compute(self, *a, **k)


data.Computer.compute = counting

svc = service.DashboardService(prj)
accounts.set_visitor(DID, True, widgets=["kpi", "bar"], hide=["owner", "phone"], project=prj, definition=D)


def session(transport="lan", addr=None):
    box = []
    return svc.connect(box.append, transport, addr=addr), box


# ---- S11: a visitor session asking again and again ------------------------------------------------------------------
s, box = session()
s.receive({"t": "acct_visitor", "dash": DID})
first = next((m for m in box if m["t"] == "acct_card"), None)
check(first and first["who"] == "visitor" and s.ready and computes[0] == 1, f"a visitor gets in with one compute ({computes[0]})")
key0 = accounts.card_key(s.card)
box.clear()
revoked0 = len(cards.revoked(prj))
for _ in range(200):
    s.receive({"t": "acct_visitor", "dash": DID})
again = [m for m in box if m["t"] == "acct_card"]
check(len(again) == 200 and all(m["card"] == first["card"] for m in again), "200 more requests get the same card back")
check(computes[0] == 1 and not [m for m in box if m["t"] in ("dash", "data")], "... and nothing is computed or sent again")
showkit.flush()
check(not any(k.startswith(DID + "|v:") for k in showkit._h()) and not showkit._h(), "a visitor has no history")
n_visitors = 60
others = [session() for _ in range(n_visitors)]
for o, _b in others:
    o.receive({"t": "acct_visitor", "dash": DID})
check(all(o.ready for o, _b in others) and computes[0] == 1,
      f"{n_visitors} other visitor sessions with their own cards use the one cached result ({computes[0]} computes)")
check(len({o.card["id"] for o, _b in others}) == n_visitors and len({accounts.card_key(o.card) for o, _b in others} | {key0}) == 1,
      "... each has its own card id, all share one key")

# sign out and in again, over and over: nothing is written into the project, and the session is given 3 cards at most
loop, lbox = session()
for _ in range(200):
    loop.receive({"t": "acct_visitor", "dash": DID})
    loop.receive({"t": "acct_logout"})
check(len(cards.revoked(prj)) == revoked0, "200 visitor sign-outs revoke nothing (the project's list does not grow)")
check(getattr(loop, "_acct_cards", 0) == ext_accounts.MAX_CARDS == 3, "a session is given 3 account cards at most")
check(any(m.get("t") == "acct_err" and m.get("why") == "slow down" for m in lbox), "... then it is told to slow down")
check(computes[0] == 1, f"... and none of it computed anything again ({computes[0]})")
check(not loop.ready, "a signed-out visitor session needs a new hello")

# user sign-ins share one history key
accounts.set_user(DID, "mona", "mona-pass1", "Mona", project=prj)
u1, _ = session()
u1.receive({"t": "acct_login", "dash": DID, "user": "mona", "password": "mona-pass1"})
u2, _ = session()
u2.receive({"t": "acct_login", "dash": DID, "user": "mona", "password": "mona-pass1"})
check(u1.ready and u2.ready and u1.card["id"] != u2.card["id"], "two sign-ins of one user have two cards")
check(showkit.key_of(DID, u1.card) == showkit.key_of(DID, u2.card) == DID + "|u:mona", "... and one history key")
showkit.record(DID, u1.card, {"kpi": {"type": "kpi", "v": 1}}, 1000000.0)
showkit.record(DID, u2.card, {"kpi": {"type": "kpi", "v": 2}}, 1000000.0 + 90000)
check(sum(1 for k in showkit._h() if k.startswith(DID + "|")) == 1 and len(showkit.history(DID, u2.card)) >= 2,
      "the user's two sign-ins make one history")
showkit.record(DID, s.card, {"kpi": {"type": "kpi", "v": 1}}, 1000000.0)
showkit.visit(DID, s.card, {"kpi": {"type": "kpi", "v": 1}}, 1000000.0)
check(not showkit.history(DID, s.card) and showkit.last_visit(DID, s.card) is None, "nothing is kept for a visitor card")

# two visitor templates are not one: the narrower, newer template never gets the wider, older result
c_old = dict(s.card)
accounts.set_visitor(DID, True, widgets=["kpi"], hide=["owner", "phone", "district"], project=prj, definition=D)
n, nbox = session()
n.receive({"t": "acct_visitor", "dash": DID})
check(accounts.card_key(n.card) != accounts.card_key(c_old) and accounts.content_key(n.card) != accounts.content_key(c_old),
      "a visitor template with other widgets or hidden fields has another key")
dd = next((m for m in nbox if m["t"] == "dash"), None)
dt = next((m for m in nbox if m["t"] == "data"), None)
check(dd and [w["id"] for w in dd["def"]["widgets"]] == ["kpi"] and dt and list(dt["widgets"]) == ["kpi"],
      "... and sees only what its own template allows")
check(accounts.card_key({"id": "c_1"}) == "c_1" and accounts.card_key(None) == "preview", "an issued card keeps its id as key")

# ---- the history file stays small -----------------------------------------------------------------------------------
for i in range(showkit.MAX_KEYS + 50):
    showkit.record("d_x%d" % i, {"id": "c_%d" % i}, {"kpi": {"type": "kpi", "v": i}}, 2000000.0 + i)
    showkit.visit("d_x%d" % i, {"id": "c_%d" % i}, {"kpi": {"type": "kpi", "v": i}}, 2000000.0 + i)
check(len(showkit._h()) == showkit.MAX_KEYS and len(showkit._v()) == showkit.MAX_KEYS,
      f"the history and the visits keep {showkit.MAX_KEYS} keys at most")
check("d_x0|c_0" not in showkit._h() and ("d_x%d|c_%d" % (showkit.MAX_KEYS + 49, showkit.MAX_KEYS + 49)) in showkit._h(),
      "... the key unseen the longest goes first")
showkit.flush()
f = os.path.join(showkit.folder(), "dashboard_history.json")
check(os.path.exists(f) and len(json.load(open(f, encoding="utf-8"))) == showkit.MAX_KEYS, "the history file holds them")
# an old file bloated by visitor cards is cut on its first load
bloat = {"d_old|c_%d" % i: {"2026-01-01": {"ts": 1000.0 + i, "w": {}}} for i in range(1500)}
json.dump(bloat, open(f, "w", encoding="utf-8"))
showkit.set_folder(showkit.folder())
check(len(showkit._h()) == showkit.MAX_KEYS and "d_old|c_1499" in showkit._h(), "an old bloated file is cut to 500 keys when read")
# periodic writes do not wait for the disk, and never run two at a time
for _ in range(20):
    showkit.flush(wait=False)
t0 = time.time()
while showkit._wstate["busy"] and time.time() - t0 < 10:
    time.sleep(0.05)
check(not showkit._wstate["busy"] and len(json.load(open(f, encoding="utf-8"))) == showkit.MAX_KEYS,
      "background writes finish and leave a whole file")

# ---- S4: the filter flood -----------------------------------------------------------------------------------------
svc.reload(push=False)
card = cards.issue(DID, "Viewer", project=prj)
V = 30
viewers = []
for _ in range(V):
    v, vb = session("bridge", "127.0.0.1")
    v.receive({"t": "hello", "card": card})
    viewers.append((v, vb))
check(all(v.ready for v, _b in viewers), "30 viewers are in")
for _v, vb in viewers:
    vb.clear()
base = computes[0]
DISTRICTS = dash_testlib.DISTRICTS
for i in range(20):
    for j, (v, _vb) in enumerate(viewers):
        v.receive({"t": "filter", "values": {"f1": [DISTRICTS[(i + j) % 4]], "f2": ["Done"] if i % 2 == 0 else None}})
check(computes[0] == base, "no filter computes inside its own message")
check(all(v._dirty for v, _b in viewers), "... each is noted")
t0 = time.perf_counter()
svc.settle()
dt = time.perf_counter() - t0
made = computes[0] - base
check(made <= V, f"30 viewers x 20 filters make at most 30 computes ({made})")
ok = True
for j, (v, vb) in enumerate(viewers):
    want = {"f1": [DISTRICTS[(19 + j) % 4]]}
    if v.filters != want:
        ok = False
    datas = [m for m in vb if m["t"] == "data"]
    kpi = next((m["widgets"]["kpi"]["value"] for m in reversed(datas) if "kpi" in m["widgets"]), None)
    exp = sum(1 for f in lyr.getFeatures() if f["district"] == want["f1"][0])
    if kpi != exp:
        ok = False
check(ok, "every viewer ends with the numbers of its last filter")
check(not svc._waiting() and not svc._work.isActive(), "nothing waits when the queue is done")

# partial updates are applied in order, the latest explain wins
v0, v0b = viewers[0]
v0b.clear()
v0.receive({"t": "filter", "values": {"f1": ["North"]}})
v0.receive({"t": "filter", "values": {"f2": ["Done"]}})
v0.receive({"t": "filter", "values": {"f1": None}})
svc.settle()
check(v0.filters == {"f2": ["Done"]}, f"partial updates are applied in order ({v0.filters})")
v0b.clear()
v0.receive({"t": "filter", "values": {"f2": None}})        # a compute is queued, so explains wait their turn
v0.receive({"t": "explain", "widget": "bar", "key": "North"})
v0.receive({"t": "explain", "widget": "bar", "key": "South"})
svc.settle()
ex = [m for m in v0b if m["t"] == "explain"]
check(len(ex) == 1 and ex[0]["key"] == "South", f"the last explain is the one answered ({[m.get('key') for m in ex]})")
v0b.clear()
time.sleep(0.1)
svc.settle()
v0.receive({"t": "explain", "widget": "bar", "key": "East"})
check(any(m["t"] == "explain" and m["key"] == "East" for m in v0b), "an explain when nothing waits is answered at once")

# a session that closed while it was waiting is skipped
dead, _db = viewers[1]
dead.receive({"t": "filter", "values": {"f1": ["West"]}})
dead.close()
svc.settle()
check(dead not in svc.sessions, "a closed session is skipped")

# the pause: the work timer gives the main thread back between computes
base = computes[0]
for j, (v, _vb) in enumerate(viewers[2:12]):
    v.receive({"t": "filter", "values": {"f1": [DISTRICTS[(j + 1) % 4]], "f2": ["Pending"]}})
check(svc._work.isActive(), "the work timer is started")
end = time.time() + 5
while svc._waiting() and time.time() < end:
    app.processEvents()
    time.sleep(0.005)
check(not svc._waiting() and computes[0] - base <= 10, f"the timer drains the queue by itself ({computes[0] - base} computes)")

# the cache of results keeps the 200 used last
w = viewers[5][0]
cache_first = None
for i in range(260):
    w.filters = {"f1": ["x%d" % i]}
    svc._result(w)
    if i == 0:
        cache_first = list(svc._cache)[-1]
check(len(svc._cache) == service.CACHE_SIZE == 200, f"the cache keeps 200 results ({len(svc._cache)})")
check(cache_first not in svc._cache, "... the oldest went first")
w.filters = {"f1": ["x259"]}
before = computes[0]
svc._result(w)
check(computes[0] == before, "... and the newest is still there")
w.filters = {"f1": ["x60"]}
svc._result(w)
w.filters = {"f1": ["x59"]}
svc._result(w)
w.filters = {"f1": ["x60"]}
svc._result(w)
check(computes[0] == before + 1, "a result used again is kept (least recently used)")

# ---- over HTTP: at most FILTER_N filters per 10 seconds from one address ------------------------------------------
check(FILTER_N == 20, "20 filters per 10 seconds")
hub = SessionHub()
check(all(hub.rate_ok(("k", "a"), 20, 10) for _ in range(20)) and not hub.rate_ok(("k", "a"), 20, 10)
      and hub.rate_ok(("k", "b"), 20, 10), "rate_ok takes its own count and window")
srv = LanServer(hub, lambda: b"<html></html>", tempfile.mkdtemp(), addresses=["127.0.0.1"], port=0, bind="127.0.0.1", tries=1)
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
base_url = f"https://127.0.0.1:{srv.port}/d/{srv.token}/"


def post(body):
    req = urllib.request.Request(base_url + "m", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=8) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


st, j = post({"s": None, "m": {"t": "ping"}})
sid = j.get("s")
codes = [post({"s": sid, "m": {"t": "filter", "values": {"f1": ["North"]}}})[0] for _ in range(FILTER_N + 5)]
check(st == 200 and sid and codes[:FILTER_N] == [200] * FILTER_N and codes[FILTER_N:] == [429] * 5,
      f"the 21st filter in 10 seconds is refused with 429 ({codes[FILTER_N - 1:FILTER_N + 2]})")
check(post({"s": sid, "m": {"t": "ping"}})[0] == 200, "... while other messages still pass")
srv.stop()

data.Computer.compute = _orig_compute
svc.stop()
print("ALL PASSED" if not failures else f"FAILED: {len(failures)}", flush=True)
os._exit(1 if failures else 0)
