"""The sealed .bdash file (dashboard/pub_pack.py): AES-256-GCM, an Ed25519 signature that is always checked against the key in
the link, small-order keys refused, an optional password, an expiry that cannot be moved, and a file that is not a map.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubdash_pack.py
"""
import json
import os
import struct
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.dashboard import pub_pack as pp  # noqa: E402
from biruni.pubmap import pack  # noqa: E402
from biruni.secure import crypto  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def refused(fn, *a, why=None, **k):
    try:
        fn(*a, **k)
    except pp.PackError as e:
        return why is None or why in str(e)
    except Exception as e:  # noqa: BLE001
        print("  (another kind of error:", repr(e), ")")
        return False
    return False


SEED, OTHER = b"\x07" * 32, b"\x09" * 32
KEY = bytes(range(32))
PUB = crypto.public_key(SEED).hex()
PARTS = {"dash.json.gz": b"dashboard " * 500, "xf.json.gz": b"numbers " * 900}
INFO = {"v": 1, "title": "Survey", "by": "Office", "mode": "rows"}

blob = pp.pack_dashboard(PARTS, INFO, KEY, SEED, "ab" * 16, 3)
index, parts = pp.unpack_dashboard(blob, KEY, PUB[:32])
check(parts == PARTS and index["title"] == "Survey" and index["rev"] == 3 and index["pub"] == PUB, "a file packs and opens again, with its signer")
check(blob.startswith(b"BDASH1\n") and b"dashboard" not in blob and b"Survey" not in blob, "its content is not readable from outside")
check(len(blob) < sum(map(len, PARTS.values())) + 600, "the envelope adds only a few hundred bytes")
check(pp.read_header(blob)["id"] == "ab" * 16 and not pp.needs_password(blob), "the header says what the file is, and that there is no password")

# ---- the key, the signer, tampering ----
check(refused(pp.unpack_dashboard, blob, bytes(32), PUB[:32]), "another key does not open it")
check(refused(pp.unpack_dashboard, blob, KEY, crypto.public_key(OTHER).hex()[:32]), "a file from another signer is refused: the link names who signs")
other = pp.pack_dashboard(PARTS, INFO, KEY, OTHER, "ab" * 16, 4)
check(refused(pp.unpack_dashboard, other, KEY, PUB[:32]) and pp.unpack_dashboard(other, KEY)[0]["pub"] == crypto.public_key(OTHER).hex(),
      "the signature is checked against the key in the link, not against the file's own claim")
for at, what in ((2, "magic"), (9, "header"), (40, "header"), (len(blob) // 2, "body"), (len(blob) - 3, "tag")):
    bad = bytearray(blob)
    bad[at] ^= 1
    check(refused(pp.unpack_dashboard, bytes(bad), KEY, PUB[:32]), f"one changed bit ({what}) and it is refused")
check(refused(pp.unpack_dashboard, blob[:-1], KEY, PUB[:32]) and refused(pp.unpack_dashboard, b"", KEY) and refused(pp.unpack_dashboard, os.urandom(300), KEY),
      "truncated, empty and random files are refused")
check(refused(pp.unpack_dashboard, blob + b"x", KEY, PUB[:32]), "bytes added at the end are refused")
check(refused(pack.unpack, blob, KEY, PUB[:32]) and refused(pp.unpack_dashboard, pack.pack(
    {"features.json.gz": b"x"}, {"title": "map"}, KEY, SEED, "ab" * 16, 1), KEY), "a map file is not a dashboard, and a dashboard is not a map")
check(refused(pp.pack_dashboard, {"evil.bin": b"x"}, INFO, KEY, SEED, "ab" * 16, 1) and refused(pp.pack_dashboard, PARTS, INFO, b"short", SEED, "ab" * 16, 1),
      "a part with another name, and a short key, are refused")
big = {"dash.json.gz": os.urandom(pp.MAX_FILE // 2), "xf.json.gz": os.urandom(pp.MAX_FILE // 2 + 100)}
check(refused(pp.pack_dashboard, big, INFO, KEY, SEED, "ab" * 16, 1, why="too large"), "a file over the limit is refused when it is made")

# ---- small-order keys ----
ident = bytes([1]) + bytes(31)
order2 = bytes.fromhex("ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f")
order4 = bytes(31) + bytes([0x80])
check(all(pp.small_order(x) for x in (ident, order2, bytes(32), order4)) and not pp.small_order(crypto.public_key(SEED)) and not pp.small_order(crypto.public_key(OTHER)),
      "keys of small order are told apart from real ones")

# ---- password ----
t0 = time.time()
sealed = pp.pack_dashboard(PARTS, INFO, KEY, SEED, "cd" * 16, 1, password="correct horse")
spent = time.time() - t0
h = pp.read_header(sealed)
check(pp.needs_password(sealed) and h["pw"]["i"] == 600000 and set(h["pw"]) == {"s", "i", "n", "w"}, "a password: PBKDF2-SHA256, 600,000 rounds")
check(refused(pp.unpack_dashboard, sealed, KEY, PUB[:32], why="password") and refused(pp.unpack_dashboard, sealed, KEY, PUB[:32], "wrong guess", why="wrong password"),
      "no password and a wrong one are told apart from a damaged file")
check(pp.unpack_dashboard(sealed, KEY, PUB[:32], "correct horse")[1] == PARTS, "the password opens it")
two = pp.pack_dashboard(PARTS, INFO, KEY, SEED, "cd" * 16, 1, password="\u0623\u062d\u0645\u062f")       # one letter, or alef and hamza
check(pp.unpack_dashboard(two, KEY, PUB[:32], "\u0627\u0654\u062d\u0645\u062f")[1] == PARTS, "the same Arabic word typed in either form")
check(refused(pp.unpack_dashboard, sealed, bytes(32), PUB[:32], "correct horse"), "the password without the link's key does not open it")
check(refused(pp.unpack_dashboard, sealed, KEY, PUB[:32], "Correct horse"), "the password is exact")
h2 = dict(h, pw=dict(h["pw"], i=1))              # a weaker setting written into the header is refused (the header is signed)
head = json.dumps(h2, separators=(",", ":"), sort_keys=True).encode()
forged = sealed[:7] + struct.pack(">I", len(head)) + head + sealed[7 + 4 + struct.unpack(">I", sealed[7:11])[0]:]
check(refused(pp.unpack_dashboard, forged, KEY, PUB[:32], "correct horse"), "the rounds cannot be lowered by changing the header")
print(f"  (making a file with a password took {spent:.2f} s)")

# ---- expiry ----
soon = int(time.time()) + 3600
timed = pp.pack_dashboard(PARTS, INFO, KEY, SEED, "ef" * 16, 1, exp=soon)
check(pp.unpack_dashboard(timed, KEY, PUB[:32])[0]["exp"] == soon and pp.read_header(timed)["exp"] == soon, "an expiry is in the header and in the signed index")
check(refused(pp.unpack_dashboard, timed, KEY, PUB[:32], now=soon + 1, why="expired"), "after the day it stops opening")
h3 = dict(pp.read_header(timed), exp=soon + 10 ** 6)
head = json.dumps(h3, separators=(",", ":"), sort_keys=True).encode()
moved = timed[:7] + struct.pack(">I", len(head)) + head + timed[7 + 4 + struct.unpack(">I", timed[7:11])[0]:]
check(refused(pp.unpack_dashboard, moved, KEY, PUB[:32], now=soon + 5), "a later expiry written into the header does not work")
check(pp.link(KEY, PUB, "file-id-0001").startswith("https://map.biruni-gis.com/d/#f=file-id-0001&k=") and "#" in pp.link(KEY, PUB)
      and PUB[:32] in pp.link(KEY, PUB), "the link keeps the key after the #, with the signer's first 32 characters")
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
sys.exit(1 if failures else 0)
