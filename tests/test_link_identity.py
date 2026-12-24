r"""The identity phones know this office by is never dropped to make room (review 12-24, L04-03).

  - 30 live shares, each with its own key, leave the identities of Field Photos, Phone GPS and printed papers as
  they were
  - a live share's identity is not stored; its page and its link still agree on it while it runs
  - other keys: the one unused for longest goes first; a key backup that is restored keeps the keys in use

Run:  engine\bin\python-qgis.bat tests\test_link_identity.py
"""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

from qgis.core import QgsApplication, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni.field_photos import bridge, handover  # noqa: E402
from biruni.field_photos.tunnel import protect  # noqa: E402

failures = []
LASTING = ("biruni/field-photos/bridge-key", "biruni/gps/bridge-key", "biruni/dashboard/paper-bridge-key")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def stored():
    return json.loads(QgsSettings().value(bridge.ID_STORE, "") or "{}")


def restart():
    bridge.forget_cached_identities()


st = QgsSettings()
keys = [bridge.load_key(st, name=n) for n in LASTING]
pins = [bridge.pin(k) for k in keys]
check(len(set(pins)) == 3 and len(stored()) == 3, "three lasting links, three identities")

# what LiveShare.start does for each share, without its server and its page
from biruni.live_share import share as live  # noqa: E402

frags = []


class Stop(Exception):
    pass


class Quiet:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, _n):
        return lambda *a, **k: "https://127.0.0.1/"


def host(address):
    frags.append(address.split("#", 1)[1])
    return Quiet()


live.ShareServer, live.MapService, live.bridge.BridgeHost = Quiet, Quiet, host
links = []
for _i in range(30):
    s = live.LiveShare(None, "")
    s.start()
    links.append((s.key, s.url()))
check(len({k for k, _u in links}) == 30 and all(f"k={k}&s={bridge.identity(k)[0]}" == f and f"&i={bridge.pin(k)}" in u
      for (k, u), f in zip(links, frags)), "the page of a live share and its link carry the same identity")
check(len(stored()) == 3, f"30 live shares stored nothing ({len(stored())} identities)")
restart()
check([bridge.pin(k) for k in keys] == pins, "after them and a restart the phones still know this office")

# an office that already has many identities of old shares
for _i in range(60):
    bridge.identity(bridge.new_key())
restart()
check([bridge.pin(k) for k in keys] == pins, "60 stored identities do not push out the lasting ones")
check(len(stored()) <= bridge.ID_KEEP, f"the store stays small ({len(stored())})")

# used last, kept longest
old = bridge.new_key()
pin = bridge.pin(old)
for _i in range(5):
    restart()
    check(bridge.pin(old) == pin, "an identity in use stays") if _i in (0, 4) else bridge.pin(old)
    for _j in range(bridge.ID_KEEP - 6):
        bridge.identity(bridge.new_key())

# a key backup from another computer with a full store
many = {bridge.identity_slot(bridge.new_key()): bridge._id_new() for _i in range(bridge.ID_KEEP + 4)}
handover._restore_v2_rest({"bridge": {}, "ids": many}, tempfile.mkdtemp(), None)
restart()
check([bridge.pin(k) for k in keys] == pins, "a restored key backup does not push them out either")

# a new code is a new identity, and the store may be damaged
QgsSettings().setValue(bridge.ID_STORE, json.dumps(["x"]))
restart()
p = bridge.pin(keys[0])
restart()
check(bridge.pin(keys[0]) == p, "a damaged store is made anew and then keeps the identity")
QgsSettings().setValue(LASTING[0], protect(bridge.new_key()))
check(bridge.pin(bridge.load_key(QgsSettings())) != p, "a new code has a new identity")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
app.exitQgis()
sys.exit(1 if failures else 0)
