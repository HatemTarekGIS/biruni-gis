r"""The host's server against flooding and a wrong clock (S3 items 4, 5 and 9).

* item 4: the number of join nonces, of people waiting for the host's answer, of hellos from one address, of jobs
  waiting for the host's main thread, and of changes in one push are all limited - and a flood never costs a member
  that is already in;
* item 5: a member removed while its pull was waiting gets 401 and no changes;
* item 9: a computer whose clock is wrong is told so ("the clock of this computer is wrong"), not "HTTP 403" - and a
  wrong room key still says "HTTP 403" (the answer's text must not tell a stranger anything).

Run:  engine\bin\python-qgis.bat tests\test_team_s3_hub.py
"""
import os
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from biruni.secure import crypto  # noqa: E402
from biruni.team import code as codes, hub as hubmod, wire  # noqa: E402
from biruni.team.store import Store  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


root = tempfile.mkdtemp()
mem = QgsVectorLayer("Polygon?crs=EPSG:32638&field=owner:string", "P", "memory")
f = QgsFeature(mem.fields())
f.setAttributes(["o"])
f.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,10 0,10 10,0 10,0 0))"))
mem.dataProvider().addFeatures([f])
gpkg = os.path.join(root, "p.gpkg")
o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName = "GPKG"
o.layerName = "parcels"
QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, QgsCoordinateTransformContext(), o)
layer = QgsVectorLayer(gpkg + "|layername=parcels", "Parcels", "ogr")
store = Store(os.path.join(root, "room.sqlite"))
keys = codes.RoomKeys(codes.new_code())
hseed = "a" * 64
me = {"id": "0" * 32, "name": "Host", "pub": crypto.public_key(bytes.fromhex(hseed)).hex(), "rank": 0,
      "token": "hosttok", "rights": {"L1": "edit"}, "state": "in"}
hub = hubmod.Hub(store, keys, {"L1": layer}, me, epoch=1)
hub.auto_accept = True
port = hub.start(port=48310, bind="127.0.0.1")
addr = f"http://127.0.0.1:{port}"
cli = wire.Client(wire.Sealer(keys.key), addr)


def member(n):
    seed = f"{n:064x}"
    cid = f"{n:032x}"
    return cid, seed, crypto.public_key(bytes.fromhex(seed)).hex()


# ---- item 4: nonces ------------------------------------------------------------------------------------------------
for n in range(1, 600):
    cid, seed, pub = member(n)
    hub.hello({"id": cid, "name": "x", "pub": pub})        # asks for a proof: a nonce is kept for the answer
check(len(hub._nonces) <= hubmod.MAX_NONCES, f"join nonces are limited ({len(hub._nonces)} <= {hubmod.MAX_NONCES})")
cid, seed, pub = member(900)
check(wire.say_hello(cli, {"id": cid, "name": "Real", "pub": pub}, seed, keys.tag).get("status") == "ok",
      "... and a real member still joins after the flood")

# ---- item 4: people waiting for the host's answer -------------------------------------------------------------------
hub.auto_accept = False
for n in range(1000, 1100):
    cid, seed, pub = member(n)
    for _ in range(2):    # the first call is asked for a proof, the second is the proof
        r = wire.say_hello(cli, {"id": cid, "name": "w", "pub": pub}, seed, keys.tag)
check(len(hub.waiting) <= hubmod.MAX_WAITING, f"people waiting for the host are limited ({len(hub.waiting)})")
check(r.get("status") == "waiting", f"... and the one turned away is told to wait, as an old computer understands ({r})")
check(hub.jobs.qsize() <= hubmod.MAX_WAITING + 2, f"... and each is one job at most ({hub.jobs.qsize()})")

# ---- item 4: hello from one address ---------------------------------------------------------------------------------
hub2_hellos = []
for i in range(hubmod.HELLO_PER_MIN + 40):
    cid, seed, pub = member(2000 + i)
    hub2_hellos.append(hub.hello({"id": cid, "name": "n", "pub": pub}, addr="203.0.113.7").get("status"))
check(hub2_hellos.count("prove") <= hubmod.HELLO_PER_MIN and "waiting" in hub2_hellos[-5:],
      f"one address may say hello {hubmod.HELLO_PER_MIN} times a minute ({hub2_hellos.count('prove')} got a nonce)")
other = hub.hello({"id": member(2999)[0], "name": "n", "pub": member(2999)[2]}, addr="203.0.113.8").get("status")
check(other == "prove", f"... another address is not touched ({other})")
loop = [hub.hello({"id": member(3000 + i)[0], "name": "n", "pub": member(3000 + i)[2]}, addr="127.0.0.1").get("status")
        for i in range(hubmod.HELLO_PER_MIN + 40)]
check(loop.count("prove") == len(loop), "... the loopback is much freer (members of a link all come from it)")
check(len(hub._hello_at) <= 4096, f"... and the table of addresses stays small ({len(hub._hello_at)})")

# ---- item 4: jobs and changes per push -------------------------------------------------------------------------------
hub.auto_accept = True
cid, seed, pub = member(5000)
r = wire.say_hello(cli, {"id": cid, "name": "P", "pub": pub}, seed, keys.tag)
token = r["member"]["token"]
many = [{"uid": f"u{i}", "layer": "L1", "fid": 1, "kind": "put", "state": {"g": None, "a": {}}} for i in range(hubmod.MAX_PUSH_OPS + 1)]
try:
    cli.call("push", {"token": token, "ops": many}, timeout=20)
    check(False, "a push of more changes than the limit is refused")
except wire.WireError as e:
    check(e.status == 413, f"a push of {len(many)} changes is refused with 413 ({e.status})")
while not hub.jobs.empty():
    hub.jobs.get_nowait()
for _ in range(hubmod.MAX_JOBS):
    hub.jobs.put(hubmod._Job("note", {}))
box = {}


def late():
    try:
        box["r"] = cli.call("push", {"token": token, "ops": []}, timeout=20)
    except wire.WireError as e:
        box["e"] = e


t = threading.Thread(target=late)
t.start()
t.join(30)
check("e" in box and box["e"].status == 503, f"with {hubmod.MAX_JOBS} jobs waiting a new push is told the host is busy ({box})")
while not hub.jobs.empty():
    hub.jobs.get_nowait()
check(cli.call("pull", {"token": token, "since": 0, "wait": 0}).get("ops") is not None,
      "... and a member's pull goes on as before")

# ---- item 5: a member removed while its pull waits ---------------------------------------------------------------------
cid, seed, pub = member(6000)
tok = wire.say_hello(cli, {"id": cid, "name": "Leaver", "pub": pub}, seed, keys.tag)["member"]["token"]
pulled = {}


def pull():
    try:
        pulled["r"] = cli.call("pull", {"token": tok, "since": 0, "wait": 5}, timeout=20)
    except wire.WireError as e:
        pulled["e"] = e


t = threading.Thread(target=pull)
t.start()
time.sleep(0.5)
hub.remove_member(cid)
op = {"uid": "secret_after_expel", "layer": "L1", "fid": 1, "kind": "put", "author": me["id"], "name": "Host",
      "ts": time.time(), "state": {"g": None, "a": {"owner": "TOP_SECRET"}}}
hub.record(op, None, op["state"], 1)
t.join(15)
leaked = any(x.get("uid") == "secret_after_expel" for x in (pulled.get("r") or {}).get("ops") or [])
check(not leaked and "r" not in pulled and getattr(pulled.get("e"), "status", 0) == 401,
      f"a member removed while its pull waited gets 401 and no changes ({pulled.get('e')}, {list(pulled)})")

# ---- item 9: the clock --------------------------------------------------------------------------------------------------
skewed_sealer = wire.Sealer(keys.key)
skewed_sealer.clock = lambda: time.time() + 3 * 3600      # this computer's clock, three hours ahead
skewed = wire.Client(skewed_sealer, addr)
try:
    skewed.call("hello", {"id": "c" * 32, "name": "Late", "pub": "00"})
    check(False, "a computer with a clock three hours off is refused")
except wire.WireError as e:
    check("clock" in str(e) and e.status == 403 and getattr(e, "clock", False),
          f"a wrong clock says so: '{e}' ({e.status})")
stranger = wire.Client(wire.Sealer(os.urandom(32)), addr)
try:
    stranger.call("hello", {"id": "c" * 32, "name": "X", "pub": "00"})
    check(False, "a wrong room key is refused")
except wire.WireError as e:
    check(str(e) == "HTTP 403" and not getattr(e, "clock", False),
          f"a wrong room key still says only 'HTTP 403' - nothing for a stranger to learn ({e})")
import http.client  # noqa: E402

c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
c.request("POST", "/hello", body=os.urandom(40))
resp = c.getresponse()
body = resp.read()
check(resp.status == 403 and body == b"", f"the host's 403 body is still empty for old computers ({resp.status}, {len(body)} B)")
c.close()
# the old message "too old - check the computer's clock" is never put in the body, an old member's text is unchanged
hub.stop()
store.close()
print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
sys.exit(1 if failures else 0)
