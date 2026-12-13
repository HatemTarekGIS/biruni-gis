"""lpos v2: positions inside a ladder envelope are sealed for the office computer(s), not just the team key.

A teammate (or anyone) holding the team link can open the outer envelope, but not the positions inside it.
The office computer opens them with its handover key; a computer without the right key sends no ack, so the
phone keeps the positions for a computer that can open them.
"""
import os
import secrets
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "python"))

from biruni.field_photos import envelope, handover  # noqa: E402
from biruni.field_photos.ladder import Ladder, b64u  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


work = tempfile.mkdtemp(prefix="biruni_lpos2_")
try:
    key = b64u(secrets.token_bytes(32))
    office = handover.HandoverKey(os.path.join(work, "office"))
    other = handover.HandoverKey(os.path.join(work, "other"))
    now = int(time.time() * 1000)
    pos = {"id": "dev-aaaa-1111", "name": "Ziad", "lat": 30.0444, "lon": 31.2357, "acc": 5, "t": now - 1000}
    hs = {"bt": 77, "ch": 1}

    def inner_v1(pub, b, hs_=None):
        meta = {"b": b}
        if hs_:
            meta["hs"] = hs_
        return handover.seal(pub, meta, b"")

    def outer(env):
        return Ladder(key).seal(env)

    def env_v2(x, **extra):
        e = {"t": "lpos", "v": 2, "d": "dev-aaaa-1111", "e": "ep1", "lo": 1, "bl": 1, "n": "nn", "ts": now,
             "x": b64u(x)}
        e.update(extra)
        return e

    def clean(p):
        return dict(p) if isinstance(p, dict) and isinstance(p.get("lat"), (int, float)) else None

    def resolve(p):
        return dict(p)

    # 1. the office computer opens a v2 envelope and acks it
    lad = Ladder(key)
    lad.inner_open = office.open
    s = outer(env_v2(inner_v1(office.public, [[1, pos]], hs)))
    acc, ack = lad.take(s, "relay", clean, resolve)
    check(len(acc) == 1 and acc[0]["lat"] == 30.0444 and ack is not None, f"the office opens the positions and acks ({acc})")
    check(isinstance((lad.last_info or {}).get("hs"), dict), f"the phone status inside is read too ({lad.last_info})")

    # 2. the team key alone shows nothing of the positions
    opened = Ladder(key).open(s)
    check(isinstance(opened, dict) and "b" not in opened and "hs" not in opened and "30.0444" not in str(opened),
          "with the team key alone the envelope shows no position and no status")

    # 3. a computer whose key it is not for: nothing taken, no ack (the phone keeps it)
    lad2 = Ladder(key)
    lad2.inner_open = other.open
    acc2, ack2 = lad2.take(outer(env_v2(inner_v1(office.public, [[1, pos]]))), "relay", clean, resolve)
    check(acc2 == [] and ack2 is None, "another computer's key: nothing taken and no ack")

    # 4. a ladder without an opener (an older set-up) takes nothing and acks nothing
    lad3 = Ladder(key)
    acc3, ack3 = lad3.take(outer(env_v2(inner_v1(office.public, [[1, pos]]))), "relay", clean, resolve)
    check(acc3 == [] and ack3 is None, "no opener: nothing taken and no ack")

    # 5. a damaged sealed part is refused
    bad = bytearray(inner_v1(office.public, [[1, pos]]))
    bad[-5] ^= 0x41
    acc4, ack4 = lad.take(outer(env_v2(bytes(bad), e="ep2")), "relay", clean, resolve)
    check(acc4 == [] and ack4 is None, "a changed sealed part is refused")

    # 6. positions placed outside the sealed part are ignored: only the sealed batch counts
    forged = dict(pos, lat=10.0, lon=10.0)
    acc5, _ = lad.take(outer(env_v2(inner_v1(office.public, [[1, pos]]), e="ep3", b=[[1, forged]],
                                    hs={"bt": 1})), "relay", clean, resolve)
    check(len(acc5) == 1 and acc5[0]["lat"] == 30.0444 and "hs" not in (lad.last_info or {}),
          f"an outer batch or status next to the sealed part is ignored ({acc5})")

    # 7. a v2 envelope for several computers (office + backup) opens on each
    backup = handover.HandoverKey(os.path.join(work, "backup"))
    m = b'{"b":[[1,' + str(pos).replace("'", '"').encode() + b"]]}"
    blob = envelope.seal_bytes([office.public, backup.public], len(m).to_bytes(4, "big") + m)
    lb = Ladder(key)
    lb.inner_open = backup.open
    acc6, ack6 = lb.take(outer(env_v2(blob, e="ep4")), "drive", clean, resolve)
    check(len(acc6) == 1 and ack6 is not None, "an envelope sealed for office and backup opens on the backup computer")

    # 8. v1 envelopes (older phones) still work unchanged
    v1 = {"t": "lpos", "v": 1, "d": "dev-aaaa-1111", "e": "ep5", "lo": 1, "bl": 1, "n": "n1", "ts": now, "b": [[1, pos]]}
    acc7, ack7 = lad.take(outer(v1), "relay", clean, resolve)
    check(len(acc7) == 1 and ack7 is not None, "an older phone's v1 envelope is still taken")

    # 9. an oversized or malformed x is refused before any work
    acc8, ack8 = lad.take(outer(dict(env_v2(b"", e="ep6"), x="!!notb64")), "relay", clean, resolve)
    check(acc8 == [] and ack8 is None, "a malformed sealed part is refused")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
