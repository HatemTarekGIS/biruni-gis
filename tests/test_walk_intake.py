"""Walk traverse, office intake: the segment chunk (g=4), the standing beat (g=5) and the saver event, every field with
its caps, hostile values, oversize, flood limits, chunk order, the store's per-day caps, and old/new compatibility
(an old app sends none of this and the stored lines are byte for byte what they were; an old office drops g=4 and g=5)."""
import json
import math
import os
import random
import secrets
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import walk_testkit as k  # noqa: E402

from biruni.field_photos.ladder import Ladder, b64u  # noqa: E402
from biruni.field_photos.server import (  # noqa: E402
    clean_event, clean_pos, clean_still, clean_track, clean_walk, track_event)
from biruni.field_photos.shift_tracks import (  # noqa: E402
    MAX_STILLS_PER_DAY, MAX_WALKS_PER_DAY, TrackStore, _day, build_segments)

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


DEV, SH = "dev-aaaa-1111", "AbCd1234"
T = 1_766_000_000_000
A = [24.7, 46.7, 5.0]
B = [24.7003, 46.7004, 6.0]
STEPS = k.straight_steps(20, 53.0)


def good(**over):
    c = k.chunk(DEV, SH, 0, 0, 1, STEPS, T, a=A, b=B, z=[0.7, 12.5], f=1)
    c.update(over)
    return c


def drop(key, **over):
    c = good(**over)
    c.pop(key, None)
    return c


work = tempfile.mkdtemp(prefix="biruni_walk_intake_")
try:
    # ---- a good chunk ----
    w = clean_track(good())
    check(w and w["k"] == "walk" and track_event(w) == "walk" and w["n"] == 20 and w["a"] == A and w["b"] == B
          and w["z"] == [0.7, 12.5] and w["f"] == 1 and w["i"] == 0 and w["c"] == 0 and w["e"] == 1,
          f"a good chunk is cleaned ({w and {x: y for x, y in w.items() if x not in ('h', 's')}})")
    check(w["sh"] == SH and w["id"] == DEV and w["src"] == "app" and w["t"] == T, "shift, device, source and time are kept")
    check(set(w) <= {"k", "id", "name", "sk", "sh", "t", "src", "d", "i", "c", "e", "n", "h", "s", "a", "b", "z", "f", "lost",
                     "why"}, "nothing else the phone wrote is kept")
    extra = clean_track(dict(good(), junk="x" * 5000, evil={"a": [1]}, __proto__="x"))
    check(extra and "junk" not in extra and "evil" not in extra and "__proto__" not in extra, "unknown keys are dropped")
    mid = clean_track(k.chunk(DEV, SH, 7, 3, 0, STEPS, T))
    check(mid and "a" not in mid and "b" not in mid and mid["c"] == 3 and mid["e"] == 0, "a middle chunk needs no fix")

    # ---- every field's caps ----
    def bad(label, c):
        check(clean_track(c) is None, f"refused: {label}")

    def keeps(label, chunk_in, **want):
        r = clean_track(chunk_in)
        check(r is not None and all(r.get(x) == y for x, y in want.items()), f"kept: {label}")

    keeps("d = 1", good(d=1), d=1)
    keeps("d = 7,200,000", good(d=7_200_000), d=7_200_000)
    bad("d = 0", good(d=0))
    bad("d = 7,200,001", good(d=7_200_001))
    bad("d is a float", good(d=1000.5))
    bad("d is a bool", good(d=True))
    bad("d is a string", good(d="1000"))
    bad("no d", drop("d"))
    keeps("i = 0", good(i=0), i=0)
    keeps("i = 65535", good(i=65535), i=65535)
    bad("i = -1", good(i=-1))
    bad("i = 65536", good(i=65536))
    bad("i is a float", good(i=1.0))
    bad("no i", drop("i"))
    keeps("c = 0 with its fix", good(c=0), c=0)
    c63 = k.chunk(DEV, SH, 0, 63, 1, STEPS, T, b=B)
    keeps("c = 63 (the last number)", c63, c=63)
    bad("c = 64", k.chunk(DEV, SH, 0, 64, 1, STEPS, T, b=B))
    bad("c = -1", k.chunk(DEV, SH, 0, -1, 1, STEPS, T))
    bad("e = 2", good(e=2))
    bad("e = True", good(e=True))
    bad("e = 'x'", good(e="1"))
    bad("no e", drop("e"))
    bad("t = 0", good(t=0))
    bad("t < 0", good(t=-5))
    bad("t beyond the year 2100", good(t=4_102_444_800_001))
    bad("t is NaN", good(t=float("nan")))
    bad("t is infinite", good(t=float("inf")))
    bad("no sh", drop("sh"))
    bad("a bad shift id", good(sh="bad id!"))
    bad("a bad device id", good(id="x"))
    bad("no id", drop("id"))
    # steps
    bad("n = 0", good(n=0))
    bad("n = 601", good(n=601))
    bad("n does not match h and s", good(n=19))
    bad("n is a float", good(n=20.0))
    bad("h is not text", good(h=[1, 2, 3]))
    bad("h has a padding character", good(h=good()["h"] + "="))
    bad("h has a bad character", good(h="!" * len(good()["h"])))
    bad("h is not canonical (spare bits)", good(h=good()["h"][:-1] + "B"))
    bad("s is shorter than n", good(s=good()["s"][:-4]))
    bad("s is empty", good(s=""))
    bad("h is huge", good(h="A" * 1_000_000))
    max_steps = k.straight_steps(600, 10.0)
    keeps("600 steps", k.chunk(DEV, SH, 0, 1, 0, max_steps, T), n=600)
    bad("601 steps", dict(k.chunk(DEV, SH, 0, 1, 0, max_steps, T), n=601, h=k.wf.b64u_encode(bytes(601)),
                          s=k.wf.b64u_encode(bytes(601))))
    # fixes
    bad("chunk 0 without its opening fix", drop("a"))
    bad("a middle chunk with an opening fix", k.chunk(DEV, SH, 0, 2, 0, STEPS, T, a=A))
    bad("a closing fix on a chunk that is not the last", good(e=0))
    bad("a fix with a latitude of 91", good(a=[91.0, 46.7, 5]))
    bad("a fix with a longitude of -181", good(b=[24.7, -181.0, 5]))
    bad("a fix with a NaN", good(a=[float("nan"), 46.7, 5]))
    bad("a fix with a bool", good(a=[True, 46.7, 5]))
    bad("a fix with a negative accuracy", good(a=[24.7, 46.7, -1]))
    bad("a fix with an accuracy of 1e9", good(a=[24.7, 46.7, 1e9]))
    bad("a fix with four numbers", good(a=[24.7, 46.7, 5, 6]))
    bad("a fix that is a dict", good(a={"lat": 24.7, "lon": 46.7}))
    bad("a fix that is text", good(a="24.7,46.7"))
    keeps("a fix without an accuracy", good(a=[24.7, 46.7]), a=[24.7, 46.7, 0.0])
    keeps("no closing fix (a segment cut short)", drop("b"), e=1)
    check("b" not in clean_track(drop("b")), "no b is stored when none was sent")
    # learned z
    keeps("z at the lower bound", good(z=[0.30, 0.0]), z=[0.3, 0.0])
    keeps("z at the upper bound", good(z=[1.20, 359.9]), z=[1.2, 359.9])
    for label, z in (("z length 0.29", [0.29, 10]), ("z length 1.21", [1.21, 10]), ("z angle 360", [0.7, 360]),
                     ("z angle -1", [0.7, -1]), ("z of three numbers", [0.7, 10, 1]), ("z text", "0.7,10"),
                     ("z NaN", [float("nan"), 10]), ("z bool", [True, 10])):
        r = clean_track(good(z=z))
        check(r is not None and "z" not in r, f"a bad learned z is dropped, the chunk kept ({label})")
    # state
    r = clean_track(good(f=7, why="<script>", lost=-4))
    check(r is not None and "f" not in r and "why" not in r and "lost" not in r, "unknown f, why and a bad lost are dropped")
    for f in (0, 1, 2):
        keeps(f"f = {f}", good(f=f), f=f)
    for why in ("carry", "ride", "pause", "end", "cap", "lost"):
        keeps(f"why {why}", good(why=why), why=why)
    keeps("lost = 600", good(lost=600), lost=600)
    check("lost" not in clean_track(good(lost=601)), "lost = 601 is dropped")
    check("f" not in clean_track(good(f=True)) and "f" not in clean_track(good(f=1.0)), "f as a bool or a float is dropped")
    check(len(json.dumps(clean_track(k.chunk(DEV, SH, 0, 0, 1, max_steps, T, a=A, b=B, z=[0.7, 10], why="end",
                                              lost=3)))) < 2400, "the biggest chunk stays within the stored line cap")

    # ---- the standing beat (g=5) ----
    s5 = clean_track({"g": 5, "id": DEV, "sh": SH, "t": T, "sc": 1234, "bat": 87, "chg": True, "src": "app"})
    check(s5 and s5["k"] == "still" and track_event(s5) == "still" and s5["sc"] == 1234 and abs(s5["bat"] - 0.87) < 1e-9
          and s5["chg"] is True, f"a standing beat is cleaned ({s5})")
    for label, m in (("sc = -1", dict(sc=-1)), ("sc = 200001", dict(sc=200_001)), ("sc float", dict(sc=1.5)),
                     ("bat = 101", dict(bat=101)), ("bat = -1", dict(bat=-1)), ("bat float", dict(bat=50.5)),
                     ("bat bool", dict(bat=True)), ("no sc", dict(sc=None)), ("bad t", dict(t=0)),
                     ("t beyond 2100", dict(t=4_200_000_000_000)), ("no shift", dict(sh=""))):
        c = {"g": 5, "id": DEV, "sh": SH, "t": T, "sc": 5, "bat": 50, "chg": False}
        c.update(m)
        c = {x: y for x, y in c.items() if y is not None}
        check(clean_track(c) is None, f"a standing beat is refused: {label}")
    check(clean_track({"g": 5, "id": DEV, "sh": SH, "t": T, "sc": 200_000, "bat": 100})["sc"] == 200_000, "sc = 200,000 is kept")
    check(clean_track({"g": 5, "id": DEV, "sh": SH, "t": T, "sc": 0, "bat": 0, "chg": "yes"})["chg"] is False,
          "chg is true only when it is the boolean true")

    # ---- the saver event ----
    e1 = clean_track({"g": 2, "id": DEV, "sh": SH, "t": T, "ev": "saver", "why": "battery"})
    e2 = clean_track({"g": 2, "id": DEV, "sh": SH, "t": T, "ev": "saveroff", "why": "user"})
    e3 = clean_track({"g": 2, "id": DEV, "sh": SH, "t": T, "ev": "saver", "why": "<x>"})
    check(e1 and e1["k"] == "shev" and e1["ev"] == "saver" and e1["why"] == "battery" and e2["ev"] == "saveroff"
          and e3["why"] == "user", "saver events are kept; an unknown reason becomes 'user'")
    check(clean_track({"g": 2, "id": DEV, "sh": SH, "t": T, "ev": "saverx"}) is None, "an unknown event is still refused")
    check(clean_track({"g": 2, "id": DEV, "t": T, "ev": "saver"}) is None, "a saver event needs a shift")

    # ---- hostile values: fuzz ----
    rng = random.Random(7)
    vals = [None, True, False, 0, 1, -1, 2 ** 70, 1e308, float("nan"), float("inf"), "", "x", "A" * 70000, [], [1, 2], [[1]],
            {"a": 1}, {}, "1", 0.5, -0.0, "\x00", "é" * 100]
    base = [good(), k.chunk(DEV, SH, 3, 2, 0, STEPS, T), {"g": 5, "id": DEV, "sh": SH, "t": T, "sc": 5, "bat": 50, "chg": False},
            {"g": 2, "id": DEV, "sh": SH, "t": T, "ev": "saver", "why": "battery"}]
    boom, kept, sizes = 0, 0, 0
    for _ in range(4000):
        m = dict(rng.choice(base))
        for _ in range(rng.randint(1, 4)):
            key = rng.choice(list(m) + ["a", "b", "z", "n", "h", "s", "d", "i", "c", "e", "t", "sh", "id"])
            if rng.random() < 0.2:
                m.pop(key, None)
            else:
                m[key] = rng.choice(vals)
        try:
            r = clean_track(m)
        except Exception:  # noqa: BLE001
            boom += 1
            continue
        if r is not None:
            kept += 1
            sizes = max(sizes, len(json.dumps(r)))
            assert r.get("k") in ("walk", "still", "shev", "pos", "gap", "beat"), r
    check(boom == 0, f"4,000 hostile chunks never raise ({boom} raised)")
    check(sizes < 2600, f"whatever is kept stays small ({sizes} bytes at most)")
    check(clean_walk("not a dict") is None and clean_still(None) is None and clean_walk([]) is None, "non-dicts are refused")
    deep = [1]
    for _ in range(500):
        deep = [deep]
    check(clean_track(good(a=deep)) is None, "a deeply nested fix is refused without a crash")

    # ---- old office, new app: g=4 and g=5 fall through to the position cleaner, which has nothing to keep ----
    check(clean_pos(good()) is None and clean_pos({"g": 5, "id": DEV, "sh": SH, "t": T, "sc": 5, "bat": 50}) is None,
          "an old office (clean_pos only) drops a walk chunk and a standing beat")

    # ---- old app, new office: today's stored lines, byte for byte ----
    old_items = [{"id": DEV, "lat": 24.7, "lon": 46.7, "acc": 5, "t": T, "sh": SH, "src": "app", "speed": 1.5, "bat": 0.8},
                 {"g": 1, "id": DEV, "sh": SH, "t": T + 60000, "dur": 30000, "why": "nofix", "src": "app"},
                 {"g": 2, "id": DEV, "sh": SH, "t": T + 61000, "ev": "pause", "why": "user", "src": "app"},
                 {"g": 3, "id": DEV, "sh": SH, "t": T + 90000, "bat": 0.77, "chg": False, "src": "app"}]
    expected = ('{"k":"p","t":1766000000000,"lat":24.7,"lon":46.7,"acc":5.0,"sh":"AbCd1234","src":"app"}\n'
                '{"k":"g","t":1766000060000,"dur":30000,"why":"nofix","sh":"AbCd1234","src":"app"}\n'
                '{"k":"e","t":1766000061000,"ev":"pause","why":"user","sh":"AbCd1234","src":"app"}\n'
                '{"k":"b","t":1766000090000,"st":"p","bat":0.77,"chg":false,"sh":"AbCd1234","src":"app"}\n')

    def store_into(folder, items):
        st = TrackStore(folder)
        add = {"pos": st.add_pos, "gap": st.add_gap, "shev": st.add_event, "beat": st.add_beat,
               "walk": st.add_walk, "still": st.add_still}
        for it in items:
            c = clean_track(it)
            if c is not None:
                add[track_event(c)](c)
        day = _day(T)
        with open(os.path.join(st.root, day, DEV + ".jsonl"), "rb") as f:
            return f.read().decode("utf-8")

    check(store_into(os.path.join(work, "oldapp"), old_items) == expected, "old app items are stored byte for byte as today")
    mixed = list(old_items)
    mixed.insert(2, good())
    mixed.insert(3, {"g": 5, "id": DEV, "sh": SH, "t": T + 62000, "sc": 9, "bat": 50, "chg": False})
    text = store_into(os.path.join(work, "mixedapp"), mixed)
    kept_lines = [ln for ln in text.splitlines(True) if json.loads(ln)["k"] in ("p", "g", "e", "b")]
    check("".join(kept_lines) == expected and len(text.splitlines()) == 6,
          "walk lines in the same file leave the other lines exactly as they were")

    # ---- the store: caps, dedup, chunk order ----
    st = TrackStore(os.path.join(work, "caps"))
    w0 = clean_track(good())
    check(st.add_walk(w0) and not st.add_walk(w0), "the same chunk is stored once")
    again = dict(w0, t=w0["t"] + 7000)       # the same chunk with a clock correction that changed
    check(not st.add_walk(again), "the same chunk with another time is stored once (by shift, segment and chunk)")
    other = clean_track(dict(good(), sh="OtherSh1"))
    check(st.add_walk(other), "another shift's chunk with the same numbers is a different chunk")
    n_ok = 0
    for i in range(MAX_WALKS_PER_DAY + 40):
        c = clean_track(k.chunk(DEV, SH, 1000 + i, 0, 1, STEPS, T + 10_000 + i, a=A, b=B))
        n_ok += bool(st.add_walk(c))
    check(n_ok == MAX_WALKS_PER_DAY - 2, f"at most {MAX_WALKS_PER_DAY} walk chunks per device per day ({n_ok + 2})")
    st2 = TrackStore(os.path.join(work, "caps"))
    check(not st2.add_walk(clean_track(k.chunk(DEV, SH, 60000, 0, 1, STEPS, T + 99_000, a=A, b=B))),
          "the walk limit holds after a restart")
    check(st2.add_pos({"id": DEV, "lat": 24.7, "lon": 46.7, "t": T + 5, "sh": SH}), "positions are kept past the walk limit")
    n_still = 0
    for i in range(MAX_STILLS_PER_DAY + 30):
        n_still += bool(st2.add_still(clean_track({"g": 5, "id": DEV, "sh": SH, "t": T + i * 1000, "sc": i, "bat": 50})))
    check(n_still == MAX_STILLS_PER_DAY, f"at most {MAX_STILLS_PER_DAY} standing beats per device per day ({n_still})")
    huge = dict(clean_track(good()))
    huge["h"] = "A" * 4000
    huge["c"] = 9
    check(not st2.add_walk(huge), "a chunk whose stored line would be over 2,400 bytes is refused by the store")

    # ---- through the ladder: batch cap, clock correction, resend ----
    key = b64u(secrets.token_bytes(32))
    lad = Ladder(key)
    now = int(time.time() * 1000)
    drift = 4 * 60_000
    items = [[1, dict(k.chunk(DEV, SH, 0, 0, 0, STEPS, now - drift - 5000, a=A), src="app")],
             [2, dict(k.chunk(DEV, SH, 0, 1, 1, STEPS, now - drift, b=B), src="app")],
             [3, {"g": 5, "id": DEV, "sh": SH, "t": now - drift, "sc": 40, "bat": 80, "chg": False, "src": "app"}]]
    env = {"t": "lpos", "v": 1, "d": DEV, "e": "ep1", "lo": 1, "bl": 3, "n": "n1", "ts": now - 2000, "sk": drift, "b": items}
    acc, ack = lad.take(lad.seal(env), "relay", clean_track, lambda x: dict(x))
    check([track_event(x) for x in acc] == ["walk", "walk", "still"] and ack is not None
          and all(x["ck"] == drift and type(x["seq"]) is int for x in acc), "walk items ride the ladder with their ck and seq")
    check(all(abs(x["t"] - (it[1]["t"] + drift)) < 1 for x, it in zip(acc, items)), "their times get the clock correction")
    flood = [[100 + i, k.chunk(DEV, SH, 5, i % 64, 0, STEPS, now - 1000)] for i in range(61)]
    acc_f, ack_f = lad.take(lad.seal({"t": "lpos", "v": 1, "d": DEV, "e": "ep1", "lo": 100, "bl": 61, "n": "n9", "ts": now - 1000,
                                      "b": flood}), "relay", clean_track, lambda x: dict(x))
    check(acc_f == [] and ack_f is None, "an envelope of 61 items is refused whole (60 at most on this route)")
    acc_r, _ = lad.take(lad.seal(dict(env, n="n2")), "relay", clean_track, lambda x: dict(x))
    check(acc_r == [], "a resent envelope adds nothing")
    # the stored copy of that delivery
    st3 = TrackStore(os.path.join(work, "lad"))
    for x in acc:
        {"walk": st3.add_walk, "still": st3.add_still}[track_event(x)](x)
    recs = st3.read(DEV, _day(acc[0]["t"]))
    check(len(recs) == 3 and all(r.get("ck") == drift for r in recs) and {r["k"] for r in recs} == {"w", "s"},
          f"the stored lines carry ck and seq ({[(r['k'], r.get('seq'), r.get('ck')) for r in recs]})")

    # ---- chunk order: chunks that arrive in any order draw the same segment; a missing chunk draws what is there ----
    B2 = [24.7 + 1.72e-4, 46.7 + 1.588e-4, 6.0]      # 25 m from A at 50 degrees: 36 steps of 0.69 m fit it
    def drawn(order, kinds=("walk", "walk_open")):
        folder = os.path.join(work, "order%s" % "".join(map(str, order)))
        s = TrackStore(folder)
        s.add_pos({"id": DEV, "lat": A[0], "lon": A[1], "acc": 5, "t": T, "sh": SH, "src": "app"})
        s.add_pos({"id": DEV, "lat": B2[0], "lon": B2[1], "acc": 6, "t": T + 60_000, "sh": SH, "src": "app"})
        for idx in order:
            c = {0: k.chunk(DEV, SH, 0, 0, 0, k.straight_steps(12, 50), T + 20_000, a=A),
                 1: k.chunk(DEV, SH, 0, 1, 0, k.straight_steps(12, 50), T + 40_000),
                 2: k.chunk(DEV, SH, 0, 2, 1, k.straight_steps(12, 50), T + 60_000, b=B2)}[idx]
            s.add_walk(clean_track(c))
        recs = s.read(DEV, _day(T))
        return [(g["kind"], g["n_pts"], [tuple(round(v, 7) for v in p) for p in g["coords"]]) for g in build_segments(recs)
                if g["kind"] in kinds]

    full = drawn([0, 1, 2])
    check(len(full) == 1 and full[0][0] == "walk" and full[0][1] == 2, f"three chunks make one closed walk segment, straight, so drawn as a line between its two ends ({[x[:2] for x in full]})")
    check(drawn([2, 0, 1]) == full and drawn([1, 2, 0]) == full, "chunks arriving in another order draw the same segment")
    part = drawn([0, 1])
    check(len(part) == 1 and part[0][0] == "walk_open" or part == [], f"without its last chunk a segment is open or not drawn ({[x[:2] for x in part]})")
    gap = drawn([0, 2], kinds=("walk", "walk_open"))
    check(all(g[1] <= 13 for g in gap), "a missing middle chunk is never joined across the hole")
    check(drawn([1, 2]) == [], "chunks with no first chunk draw nothing")
    dup = drawn([0, 1, 2, 2, 1, 0])
    check(dup == full, "a repeated chunk changes nothing")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED", flush=True)
os._exit(1 if FAILS else 0)
