r"""Vehicle tracking, office intake: the lpos envelope with the new item fields and the parked beat (g:3), the signed
ack fields (rn, th, w, ws) bound to the envelope's nonce, hostile values, duplicates, old-format items unchanged,
beats inside build_segments, and vt:1 advertised beside sm:1.

Run:  engine\bin\python-qgis.bat tests\test_vehicle_intake.py
"""
import json
import os
import secrets
import shutil
import socket
import ssl
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402

from biruni.field_photos import bridge, handover  # noqa: E402
from biruni.field_photos import policy  # noqa: E402
from biruni.field_photos.ladder import Ladder, b64u, unb64u  # noqa: E402
from biruni.field_photos.server import (  # noqa: E402
    PhotoServer, clean_pos, clean_track, phone_texts, track_event)
from biruni.field_photos.shift_tracks import (  # noqa: E402
    MAX_BEATS_PER_DAY, MAX_MARKERS_PER_DAY, TrackStore, build_segments)

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def verify(ip, sig, text):
    """Raw r||s ECDSA P-256 signature over text, as the app does it."""
    try:
        raw, s = unb64u(ip), unb64u(sig)
        if len(raw) != 65 or len(s) != 64:
            return False
        pk = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        pk.verify(encode_dss_signature(int.from_bytes(s[:32], "big"), int.from_bytes(s[32:], "big")),
                  text.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:  # noqa: BLE001
        return False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


work = tempfile.mkdtemp(prefix="biruni_vehicle_intake_")
try:
    key = bridge.new_key()
    office = handover.HandoverKey(os.path.join(work, "office"))
    now = int(time.time() * 1000)
    DEV, SH = "dev-aaaa-1111", "Shift123"

    def veh(t, **kw):
        d = {"id": DEV, "name": "Truck 4", "sh": SH, "src": "app", "lat": 30.05, "lon": 31.24, "acc": 6.0, "alt": 20.0,
             "speed": 11.2, "cog": 87.0, "t": t, "st": "m", "pe": 30.0, "vm": 14.5, "gt": t - 40}
        d.update(kw)
        return d

    def beat(t_, **kw):
        d = {"g": 3, "id": DEV, "name": "Truck 4", "sh": SH, "src": "app", "t": t_, "st": "p", "bat": 0.8, "chg": False}
        d.update(kw)
        return d

    def env_v1(items, e="ep1", n=None, **extra):
        env = {"t": "lpos", "v": 1, "d": DEV, "e": e, "lo": 1, "bl": len(items),
               "b": [[i + 1, it] for i, it in enumerate(items)], "n": n or b64u(secrets.token_bytes(9)), "ts": now}
        env.update(extra)
        return env

    def env_v2(items, e="ep2", n=None, **extra):
        inner = handover.seal(office.public, {"b": [[i + 1, it] for i, it in enumerate(items)]}, b"")
        env = {"t": "lpos", "v": 2, "d": DEV, "e": e, "lo": 1, "bl": len(items), "n": n or b64u(secrets.token_bytes(9)),
               "ts": now, "x": b64u(inner)}
        env.update(extra)
        return env

    def ladder(opener=True):
        lad = Ladder(key)
        if opener:
            lad.inner_open = office.open
        return lad

    def take(lad, env, via="tunnel"):
        acc, ack = lad.take(lad.seal(env), via, clean_track, lambda p: dict(p))
        return acc, (lad.open(ack) if ack else None)

    # ---- 1. a v2 envelope with a vehicle position (all new fields) and a parked beat
    lad = ladder()
    acc, ack = take(lad, env_v2([veh(now - 5000), beat(now - 1000)]))
    check(len(acc) == 2 and ack is not None, f"v2 envelope with a vehicle position and a beat is taken ({len(acc)})")
    p, b = (acc + [{}, {}])[:2]
    check(p.get("st") == "m" and p.get("pe") == 30.0 and p.get("vm") == 14.5 and p.get("gt") == now - 5040
          and p.get("speed") == 11.2 and p.get("cog") == 87.0, f"the position keeps st, pe, vm, gt, speed, cog ({p})")
    check(track_event(p) == "pos" and track_event(b) == "beat", "events: pos and beat")
    check(b.get("k") == "beat" and b.get("st") == "p" and b.get("bat") == 0.8 and b.get("chg") is False
          and b.get("sh") == SH and b.get("t") == now - 1000 and "lat" not in b, f"the beat keeps its fields ({b})")

    # ---- 2. the ack: as before without providers; with them the signed vehicle fields
    base_keys = {"t", "d", "e", "upto", "u2", "n", "ts", "ip", "is", "is2"}
    check(set(ack) == base_keys, f"no provider set: the ack is exactly as before ({sorted(ack)})")
    nonce = b64u(secrets.token_bytes(9))
    lad.watching = lambda: True
    lad.tunnel_name = lambda: "quiet-fox-123"
    acc, ack = take(lad, env_v2([veh(now - 4000)], e="ep3", n=nonce))
    check(ack is not None and ack["rn"] == nonce and ack["th"] == "quiet-fox-123" and ack["w"] == 1 and "ws" in ack,
          f"the ack carries rn, th, w, ws ({ack and sorted(ack)})")
    ip, d, e = ack["ip"], ack["d"], ack["e"]
    check(verify(ip, ack["ws"], f"BRLA4|{d}|{e}|{nonce}|quiet-fox-123|1"), "ws verifies over BRLA4|d|e|rn|th|w")
    check(not verify(ip, ack["ws"], f"BRLA4|{d}|{e}|{b64u(b'other-nonce')}|quiet-fox-123|1"),
          "ws is bound to the nonce: another nonce does not verify")
    check(not verify(ip, ack["ws"], f"BRLA4|{d}|{e}|{nonce}|quiet-fox-123|0")
          and not verify(ip, ack["ws"], f"BRLA4|{d}|{e}|{nonce}|evil-host-999|1")
          and not verify(ip, ack["ws"], f"BRLA4|{d}|other-epoch|{nonce}|quiet-fox-123|1"),
          "ws is bound to w, th and the epoch")
    check(verify(ip, ack["is"], f"BRLA1|{d}|{e}|{ack['upto']}")
          and verify(ip, ack["is2"], f"BRLA2|{d}|{e}|{ack['upto']}|{ack['u2']}"),
          "is and is2 still verify beside the new fields")
    check(ip == b64u(lad._sk.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)), "signed by the identity key")
    lad.watching = lambda: False
    lad.tunnel_name = lambda: "Not A Name!"
    acc, ack = take(lad, env_v2([veh(now - 3000)], e="ep4", n=nonce))
    check(ack["w"] == 0 and ack["th"] == "" and verify(ack["ip"], ack["ws"], f"BRLA4|{ack['d']}|{ack['e']}|{nonce}||0"),
          "not watching and a bad tunnel name: w 0, th empty, still signed")
    lad.watching = lambda: 1 / 0
    acc, ack = take(lad, env_v2([veh(now - 2000)], e="ep5"))
    check(ack is not None and "ws" not in ack, "a failing provider never stops the ack")
    lad.watching = lambda: True
    lad.tunnel_name = lambda: "quiet-fox-123"
    acc, ack = take(lad, env_v2([veh(now - 1000)], e="ep6", n="bad nonce|with|bars"))
    check(ack is not None and "ws" not in ack and "rn" not in ack, "a nonce that is not base64url gets no signed fields")
    acc, ack = take(lad, env_v1([veh(now - 900)], e="ep7", n=nonce))
    check(ack is not None and ack["rn"] == nonce and verify(ack["ip"], ack["ws"], f"BRLA4|{ack['d']}|{ack['e']}|{nonce}|quiet-fox-123|1"),
          "a v1 envelope is answered the same way")
    # the ltime answer for an envelope that is off time is unchanged
    old_env = env_v1([veh(now)], e="ep8", ts=now - 20 * 24 * 3600 * 1000)
    acc, ack = take(lad, old_env)
    check(acc == [] and ack is not None and ack.get("t") == "ltime" and "ws" not in ack, "ltime answers carry no vehicle fields")

    # ---- 3. duplicates
    lad = ladder()
    env = env_v2([veh(now - 8000), beat(now - 7000)], e="ep9")
    acc1, _ = take(lad, env)
    acc2, ack2 = take(lad, env)
    check(len(acc1) == 2 and acc2 == [] and ack2 is not None, "a resent envelope adds nothing but is acked again")

    # ---- 4. hostile values
    base = veh(now)
    c = clean_pos(dict(base, st="x"))
    check("st" not in c, "an unknown st is dropped")
    for bad_st in ("", None, 5, ["m"], "mm", "M"):
        check("st" not in clean_pos(dict(base, st=bad_st)), f"st {bad_st!r} is dropped")
    for field, bads in (("pe", (-1, 1001, "abc", None, True, float("nan"), float("inf"), [1], {"a": 1})),
                        ("vm", (-0.1, 200.5, "fast", None, False, float("nan"), float("-inf"))),
                        ("gt", (0, -5, 4_200_000_000_000, "now", None, True, float("nan")))):
        for v in bads:
            r = clean_pos(dict(base, **{field: v}))
            check(r is not None and field not in r, f"{field} {v!r} is dropped, the position stays")
    r = clean_pos(dict(base, pe=1000, vm=200, gt=1))
    check(r["pe"] == 1000.0 and r["vm"] == 200.0 and r["gt"] == 1, "the limits themselves are accepted")
    check(clean_pos(dict(base, lat=91)) is None and clean_pos(dict(base, id="../x")) is None,
          "a bad coordinate or device id still refuses the position")
    check(clean_track(beat(now, bat=1.5)) is None and clean_track(beat(now, bat=-0.1)) is None
          and clean_track(beat(now, bat="x")) is None and clean_track(beat(now, bat=float("nan"))) is None
          and clean_track(beat(now, bat=None)) is None, "a beat with bat outside 0..1 or not a number is refused")
    check(clean_track(beat(now, sh="")) is None and clean_track(beat(now, sh="a/b")) is None
          and clean_track(beat(now, t=0)) is None and clean_track(beat(now, t="x")) is None
          and clean_track(beat(now, id="no")) is None, "a beat without a valid shift, time or device is refused")
    check(clean_track(beat(now, st="m"))["st"] == "p" and clean_track(beat(now, st=None))["st"] == "p",
          "a beat is parked whatever st it says")
    check(clean_track(beat(now, chg="yes"))["chg"] is False and clean_track(beat(now, chg=True))["chg"] is True,
          "chg is true only for true")
    nasty = clean_track(beat(now, name="<script>alert(1)</script>" + "x" * 100, sk="s" * 500))
    check(nasty is not None and len(nasty["name"]) <= 40 and len(nasty["sk"]) <= 64, "name and sk are cut")
    check(clean_track({"g": 3}) is None and clean_track("beat") is None and clean_track(None) is None
          and clean_track({"g": 4, "id": DEV, "sh": SH, "t": now}) is None, "malformed items give nothing")
    r = clean_track(dict(base, g=3, bat=0.5))
    check(r is not None and r["k"] == "beat" and "lat" not in r, "g:3 wins over coordinates: it is a beat")

    # ---- 5. old-format items are unchanged
    old_keys = {"id", "name", "lat", "lon", "acc", "heading", "cog", "seen", "alt", "speed", "t", "sk", "tm", "net",
                "eff", "down", "ping", "crtt", "route", "bat", "chg", "sh", "src"}
    old = {"id": DEV, "name": "Ziad", "lat": 30.0, "lon": 31.0, "acc": 5, "t": now, "sh": SH, "src": "web"}
    ro = clean_pos(old)
    check(set(ro) == old_keys, f"a position without the new fields has exactly the old keys ({sorted(set(ro) ^ old_keys)})")
    check(clean_pos(dict(old, st="m")) == dict(ro, st="m"), "the new fields only add keys")
    check(clean_track(dict(old, g=1, dur=5000, why="nofix", t=now))["k"] == "gap"
          and clean_track(dict(old, g=2, ev="start", why="user", t=now))["k"] == "shev", "gaps and events as before")

    # ---- 6. the store: new fields, identical (device, t, kind), beat limit, old files
    folder = os.path.join(work, "photos")
    ts = TrackStore(folder)
    t0 = 1_765_000_000_000
    cp = clean_pos(veh(t0))
    check(ts.add_pos(cp), "a vehicle position is stored")
    check(not ts.add_pos(clean_pos(veh(t0, lat=30.06))), "an identical (device, t, kind) is dropped, even with other coordinates")
    check(ts.add_pos(clean_pos(veh(t0 + 5000))), "another time is stored")
    day = ts.days()[0]
    rec = ts.read(DEV, day)[0]
    check(rec["st"] == "m" and rec["pe"] == 30.0 and rec["vm"] == 14.5 and rec["gt"] == t0 - 40 and rec["k"] == "p",
          f"the new fields are stored ({rec})")
    ev_a = {"id": DEV, "t": t0, "ev": "start", "why": "user", "sh": SH, "src": "app"}
    check(ts.add_event(ev_a) and not ts.add_event(dict(ev_a)) and ts.add_event(dict(ev_a, ev="end")),
          "events: the same one is dropped, another in the same millisecond is kept")
    n_ok = 0
    for i in range(MAX_BEATS_PER_DAY + 30):
        n_ok += bool(ts.add_beat(clean_track(beat(t0 + 60_000 + i * 1000))))
    check(MAX_BEATS_PER_DAY == 400 and n_ok == 400, f"at most 400 beats a day per device ({n_ok})")
    ts2 = TrackStore(folder)
    check(not ts2.add_beat(clean_track(beat(t0 + 60_000 + 500_000))), "the beat limit holds after a restart")
    check(not ts2.add_beat(clean_track(beat(t0 + 60_000))), "and a stored beat is not stored twice")
    check(ts2.add_beat(clean_track(beat(t0 + 3 * 86400_000))), "the limit is per day")
    check(ts2.add_pos(clean_pos(veh(t0 + 10_000))) and ts2.add_gap({"id": DEV, "t": t0 + 20_000, "dur": 9000, "why": "nofix",
                                                                    "sh": SH}), "positions and gaps are not limited by beats")
    n_ok = sum(bool(ts2.add_event({"id": DEV, "t": t0 + 30_000 + i, "ev": "pause", "why": "user", "sh": SH}))
               for i in range(MAX_MARKERS_PER_DAY + 20))
    check(n_ok == MAX_MARKERS_PER_DAY - 3, f"beats do not use the marker allowance ({n_ok})")
    recs = ts2.read(DEV, day)
    check(sum(1 for r in recs if r["k"] == "b") == 400, "400 beats are on disk")
    dev2 = "dev-bbbb-2222"
    os.makedirs(os.path.join(ts.root, day), exist_ok=True)
    with open(os.path.join(ts.root, day, dev2 + ".jsonl"), "w", encoding="utf-8") as f:   # an old file, no new fields
        f.write('{"k":"p","t":1765000000000,"lat":30.0,"lon":31.0,"acc":5,"sh":"Shift123","src":"web","seq":1}\n')
        f.write('{"k":"p","t":1765000005000,"lat":30.0001,"lon":31.0,"acc":5,"sh":"Shift123","src":"web","seq":2}\n')
        f.write('{"k":"g","t":1765000100000,"dur":60000,"why":"hidden","sh":"Shift123","src":"web"}\n')
        f.write('{"k":"e","t":1765000200000,"ev":"end","why":"user","sh":"Shift123","src":"web"}\n')
    old_recs = ts2.read(dev2, day)
    check(len(old_recs) == 4 and len(build_segments(old_recs)) >= 1, "an old track file is read as before")
    check(ts2.add_pos({"id": dev2, "lat": 30.0002, "lon": 31.0, "t": 1765000010000, "sh": "Shift123"})
          and not ts2.add_pos({"id": dev2, "lat": 30.0, "lon": 31.0, "t": 1765000005000, "sh": "Shift123"}),
          "an old file also gives the duplicate check")

    # ---- 7. beats inside build_segments: a parked stretch is not a gap
    def P(t, lat, sh=SH):
        return {"k": "p", "t": t, "lat": lat, "lon": 31.0, "sh": sh, "src": "app", "st": "p"}

    def B(t, sh=SH):
        return {"k": "b", "t": t, "st": "p", "bat": 0.7, "chg": False, "sh": sh, "src": "app"}

    MIN = 60_000
    drive = [dict(P(0, 30.0), st="m"), dict(P(5000, 30.0001), st="s")]
    park_end = [P(2 * 3600 * 1000, 30.00011), P(2 * 3600 * 1000 + 5000, 30.0002)]
    beats = [B(i * 15 * MIN) for i in range(1, 8)]
    without = build_segments(drive + park_end)
    check([s["kind"] for s in without] == ["rec", "gap", "rec"] and without[1]["why"] == "silent",
          "without beats a two-hour quiet is a silent gap")
    withb = build_segments(drive + park_end + beats)
    check(len(withb) == 1 and withb[0]["kind"] == "rec" and withb[0]["n_pts"] == 4,
          f"with beats every 15 minutes the parked stretch keeps the line ({[(s['kind'], s['why']) for s in withb]})")
    check(all(s["why"] == "" for s in withb), "and no silence is reported across it")
    short = build_segments(drive + [dict(P(65_000, 30.0001), st="s"), P(130_000, 30.0001), dict(P(12 * MIN, 30.0001), st="m"), dict(P(12 * MIN + 5000, 30.0002), st="m")])
    check(len(short) == 1, "a short stop, parked before its first beat, is not a gap either")
    holes = [B(i * 15 * MIN) for i in range(1, 3)] + [B(i * 15 * MIN) for i in range(6, 8)]
    check([s["kind"] for s in build_segments(drive + park_end + holes)] == ["rec", "gap", "rec"],
          "beats missing for over 35 minutes leave the gap")
    check([s["kind"] for s in build_segments(drive + park_end + [B(t["t"], sh="Other123") for t in beats])] == ["rec", "gap", "rec"],
          "beats of another shift do not cover it")
    far = [P(2 * 3600 * 1000, 30.05), P(2 * 3600 * 1000 + 5000, 30.0501)]
    check([s["kind"] for s in build_segments(drive + far + beats)] == ["rec", "gap", "rec"],
          "a vehicle that is far from where it parked is a gap, not a solid line (tow or ferry)")
    marked = build_segments(drive + park_end + beats + [{"k": "g", "t": 2 * 3600 * 1000, "dur": 7000 * 1000, "why": "gpsoff",
                                                           "sh": SH}])
    check([s["kind"] for s in marked] == ["rec", "gap", "rec"] and marked[1]["why"] == "gpsoff",
          "a gap marker the phone sent still wins")
    paused = build_segments(drive + park_end + beats + [{"k": "e", "t": 3600 * 1000, "ev": "pause", "why": "hours", "sh": SH}])
    check(len(paused) == 2, "nothing is drawn across a pause, beats or not")
    check(build_segments(drive + park_end + [dict(b, t="x") for b in beats] + [{"k": "b"}]) is not None,
          "a damaged beat record does not break the drawing")

    # ---- 8. vt:1 advertised in every place sm:1 is
    page = bridge.receiver_page()
    page = page.decode("utf-8") if isinstance(page, bytes) else page
    check(page.count("pe:1,sm:1,vt:1,") == 3 and "pe:1,sm:1," not in page.replace("pe:1,sm:1,vt:1,", ""),
          f"hello, rhello and the carried hello all advertise vt:1 beside sm:1 ({page.count('pe:1,sm:1,vt:1,')})")
    phone = bridge.phone_page({"en": phone_texts(lambda s: s)})
    phone = phone.decode("utf-8") if isinstance(phone, bytes) else phone
    check("setVtCap" in phone and "m.vt===1" in phone, "the phone page reads vt:1 from a hello")
    port = free_port()
    texts = {"en": phone_texts(lambda s: s)}
    srv = PhotoServer(os.path.join(work, "photos2"), os.path.join(work, "cert"), texts, "en", (), port, ["127.0.0.1"],
                      bind="127.0.0.1")
    try:
        ctx = ssl._create_unverified_context()
        j = json.loads(urllib.request.urlopen(f"https://127.0.0.1:{port}/{srv.token}/ping", context=ctx, timeout=10).read())
        check(j.get("vt") == 1 and j.get("sm") == 1 and j.get("pe") == 1, f"the LAN ping says vt:1 beside sm:1 ({j})")
        check("j.vt===1" in srv.page.decode() if isinstance(srv.page, bytes) else "j.vt===1" in srv.page,
              "the served page reads vt from the ping")
        srv.set_ladder(key)
        check(callable(srv.ladder.watching) and callable(srv.ladder.tunnel_name), "the server gives the ladder its providers")
        srv.tunnel_host = "happy-owl-42"
        srv.watching = True
        nonce = b64u(secrets.token_bytes(9))
        # a v2 envelope must be sealed for the server's own handover key
        inner = handover.seal(srv.handover.public, {"b": [[1, veh(now - 500)], [2, beat(now - 400)]]}, b"")
        env = {"t": "lpos", "v": 2, "d": DEV, "e": "ep21", "lo": 1, "bl": 2, "n": nonce, "ts": now, "x": b64u(inner)}
        ack_s = srv.take_env(srv.ladder.seal(env), "tunnel")
        a = srv.ladder.open(ack_s)
        check(a and a.get("rn") == nonce and a.get("th") == "happy-owl-42" and a.get("w") == 1
              and verify(a["ip"], a["ws"], f"BRLA4|{DEV}|ep21|{nonce}|happy-owl-42|1"),
              "the server's ack names its tunnel and the watching flag, signed")
        kinds = []
        while not srv.events.empty():
            kinds.append(srv.events.get_nowait()[0])
        check(kinds.count("pos") == 1 and kinds.count("beat") == 1, f"the server queues a pos and a beat event ({kinds})")
        srv.watching = False
        a2 = srv.ladder.open(srv.take_env(srv.ladder.seal(dict(env, e="ep22", n=nonce)), "tunnel"))
        check(a2 and a2.get("w") == 0, "the watching flag follows the office")
    finally:
        srv.stop()

    # ---- 9. the signed policy carries the vehicle flag
    cert = os.path.join(work, "cert-pol")
    policy.set_policy(cert, mode="live")
    check(policy.load(cert)["veh"] is False and "veh" not in policy.build(cert, key[:12]),
          "a policy is not a vehicle policy by default and says nothing about it")
    pl0 = policy.signed(cert, key)
    check("veh" not in json.loads(pl0["l"]), "the default signed text is as before")
    policy.set_policy(cert, mode="live", veh=True)
    pl1 = policy.signed(cert, key)
    lst = json.loads(pl1["l"])
    check(lst.get("veh") == 1 and policy.load(cert)["veh"] is True, "the flag is in the signed text when the office sets it")
    _sk, pin = bridge.identity(key)
    check(policy.verify(pl1, key[:12], pin)["veh"] == 1, "the signed policy verifies with the flag")
    forged = dict(pl0, l=pl1["l"])
    try:
        policy.verify(forged, key[:12], pin)
        check(False, "adding veh to a signed policy breaks the signature")
    except policy.PolicyError:
        check(True, "adding veh to a signed policy breaks the signature")
    policy.set_policy(cert, mode="5")
    check(policy.load(cert)["veh"] is True, "saving without a choice keeps the flag")
    policy.set_policy(cert, mode="5", veh=False)
    check(policy.load(cert)["veh"] is False, "the office can switch it off")
    try:
        bad_l = json.loads(pl1["l"])
        bad_l["veh"] = 2
        from biruni.field_photos.recipients import canonical, sign_with
        l_text = canonical(bad_l)
        ip2, sig2 = sign_with(bridge.identity(key)[0], l_text, prefix=policy.SIGN_PREFIX)
        policy.verify({"l": l_text, "ip": ip2, "is": sig2}, key[:12], pin)
        check(False, "a veh other than 1 is refused")
    except policy.PolicyError:
        check(True, "a veh other than 1 is refused")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
