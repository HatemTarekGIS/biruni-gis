r"""One bad file never stops the files beside it (review 12-24, B1), and a disk that takes nothing loses nothing (F3).

Drive photos (DriveIntake), Drive positions (PosIntake) and a photo over the network: each crafted file is refused by
name, the ten good ones beside it are all taken in, and what the disk refused is tried again, not refused for ever.

Run:  engine\bin\python-qgis.bat tests\test_office_bad_files.py
"""
import json
import os
import queue
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.vendor import ensure_vendor  # noqa: E402

ensure_vendor()
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from biruni.field_photos import bridge, drive, handover  # noqa: E402
from biruni.field_photos.ladder import Ladder  # noqa: E402
from biruni.field_photos.server import PhotoStore, clean_track  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni-bad-files-")
pc = handover.HandoverKey(os.path.join(work, "pc"))
k = bridge.new_key()
store = PhotoStore(os.path.join(work, "photos"))
root = os.path.join(work, "My Drive")
office = os.path.join(root, drive.folder_name(k))
DEV = "DEV00001"
folder = os.path.join(office, "p-" + DEV)
os.makedirs(folder)
KEY = ec.generate_private_key(ec.SECP256R1())
PUB = drive._b64u(KEY.public_key().public_bytes(serialization.Encoding.X962,
                                                serialization.PublicFormat.UncompressedPoint))
DEEP = "[" * 100_000 + "]" * 100_000
JPG = b"\xff\xd8\xff\xe0" + b"x" * 2000


def write(name, blob):
    with open(os.path.join(folder, name), "wb") as f:
        f.write(blob)
    return name


def photo(pid, n, raw_meta=None, **over):
    meta = {"id": pid, "t": 1763370000000, "lat": 24.7, "lon": 46.7, **over}
    real = handover.json.dumps
    if raw_meta is not None:
        handover.json.dumps = lambda *_a, **_k: raw_meta
    try:
        body = handover.seal(pc.public, meta, JPG)
    finally:
        handover.json.dumps = real
    h = {"room": drive.room_tag(k), "dev": DEV, "kid": drive.key_id(pc.public), "id": pid, "n": n,
         "t": 1763370000000, "pub": PUB, "cert": drive.cert(drive.auth_key(k, ""), PUB, DEV)}
    blob, name = drive.pack(h, body, KEY)
    return write(name, blob)


# ---- photos -------------------------------------------------------------------------------------------------------
bad = []
head = ("[" * 4000).encode()
write_name = "000001-" + "0" * 12 + ".bfp"
bad.append(write(write_name, b"BFP1" + len(head).to_bytes(2, "big") + head + b"0" * 64 + b"body"))
bad.append(photo("photo-deep", 2,
                 raw_meta='{"id":"photo-deep","t":1763370000000,"lat":24.7,"lon":46.7,"x":' + DEEP + "}"))
photo("photo-late", 3, t=1e300)
photo("photo-wide", 4, raw_meta='{"id":"photo-wide","t":1' + "0" * 400 + ',"lat":24.7,"lon":46.7}')
good = [f"photo-good{i}" for i in range(10)]
for i, pid in enumerate(good):
    photo(pid, 10 + i)

events = queue.Queue()
intake = drive.DriveIntake([root], store, pc, k, events)
error = ""
try:
    out = intake.scan()
except BaseException as e:  # noqa: BLE001 - the old code let it out: every photo behind the file waited for ever
    out, error = {"refused": [], "new": 0}, type(e).__name__
check(not error, f"the pass goes to its end ({error or 'no error'})")
check(all(p in store.records for p in good), f"the ten good photos are here ({sum(p in store.records for p in good)})")
named = {n.replace("\\", "/").split("/")[-1] for n, _why in out["refused"]}
check(named == set(bad), f"what cannot be read is refused by name ({sorted(named)})")
check({"photo-late", "photo-wide"} <= set(store.records), "a photo with an impossible time is kept, without that time")
again = intake.scan() if not error else {"new": 1, "refused": [1]}
check(again["new"] == 0 and not again["refused"], "and are not read again on every pass")

# ---- the disk takes nothing: the file is tried again -----------------------------------------------------------------
if hasattr(drive, "Later"):
    photo("photo-later", 30)
    real_save, store.save = store.save, lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "No space left on device"))
    out = intake.scan()
    full = [v for kind, v in list(events.queue) if kind == "full"]
    check(not out["refused"] and "photo-later" not in store.records and full,
          "a full disk refuses no photo for ever, and says so")
    store.save = real_save
    ends = time.monotonic() + 8
    while "photo-later" not in store.records and time.monotonic() < ends:
        intake.scan()
        time.sleep(0.2)
        intake._later = drive.Later(0.1)
    check("photo-later" in store.records, "the photo is taken in when there is room again")
else:
    check(False, "a full disk is told apart from a bad photo")

# ---- positions ------------------------------------------------------------------------------------------------------
g = os.path.join(office, "g-" + DEV)
os.makedirs(g)
lad, sender = Ladder(k), Ladder(k)
got = []
now = int(time.time() * 1000)


def take(s, via):
    positions, ack = lad.take(s, via, clean_track, lambda p: p)
    got.extend(positions)
    return ack


def bgp(first, sealed):
    with open(os.path.join(g, f"{first:09d}-{first:09d}-abc123.bgp"), "wb") as f:
        f.write(b"BGP1\n" + sealed.encode("ascii"))


def raw_env(first, point):
    real = json.dumps
    text = ('{"t":"lpos","v":1,"d":"%s","e":"ep1","lo":%d,"bl":0,"n":"n%d","ts":%d,"b":[[%d,%s]]}'
            % (DEV, first, first, now, first, point))
    json.dumps = lambda *_a, **_k: text
    try:
        return sender.seal({})
    finally:
        json.dumps = real


def point(first):
    return json.dumps({"id": DEV, "lat": 24.7, "lon": 46.7 + first / 1000, "t": now - 1000})


bgp(1, raw_env(1, DEEP))
bgp(2, raw_env(2, '{"id":"%s","lat":24.7,"lon":46.7,"t":1%s}' % (DEV, "0" * 400)))
bgp(3, raw_env(3, '{"id":"%s","lat":24.7,"lon":46.7,"t":1e300}' % DEV))
for i in range(4, 14):
    bgp(i, raw_env(i, point(i)))
error = ""
try:
    drive.PosIntake([root], k, take, interval=1).scan()
except BaseException as e:  # noqa: BLE001
    error = type(e).__name__
check(not error and {p["seq"] for p in got} >= set(range(4, 14)),
      f"ten good position files beside three bad ones are all read ({error or sorted(p['seq'] for p in got)})")

print("\nFAILED: %d" % len(failures) if failures else "\nALL PASSED", flush=True)
sys.exit(1 if failures else 0)
