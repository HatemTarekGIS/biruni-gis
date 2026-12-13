"""Shift mode on the office computer: gap and event markers through the intake, the day track store, and the
segments drawn from it (recorded = solid, gap = dashed)."""
import json
import os
import secrets
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "python"))

from biruni.field_photos.ladder import Ladder, b64u  # noqa: E402
from biruni.field_photos.server import clean_track, track_event  # noqa: E402
from biruni.field_photos.shift_tracks import MAX_MARKERS_PER_DAY, TrackStore, build_segments  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


DEV = "dev-aaaa-1111"
SH = "AbCd1234"
now = int(time.time() * 1000)
work = tempfile.mkdtemp(prefix="biruni_shift_")
try:
    # ---- intake cleaning ----
    g = clean_track({"g": 1, "id": DEV, "sh": SH, "t": now, "dur": 90_000, "why": "hidden", "src": "web"})
    check(g and g["k"] == "gap" and g["dur"] == 90_000 and g["why"] == "hidden" and track_event(g) == "gap",
          f"a gap marker is cleaned ({g})")
    e = clean_track({"g": 2, "id": DEV, "sh": SH, "t": now, "ev": "start", "why": "user"})
    check(e and e["k"] == "shev" and track_event(e) == "shev", f"a shift event is cleaned ({e})")
    p = clean_track({"id": DEV, "lat": 30.1, "lon": 31.2, "acc": 4, "t": now, "sh": SH, "src": "web"})
    check(p and p["sh"] == SH and p["src"] == "web" and track_event(p) == "pos", f"a shift position keeps sh/src ({p})")
    p2 = clean_track({"id": DEV, "lat": 30.1, "lon": 31.2, "t": now, "sh": "bad id!", "src": "evil"})
    check(p2 and p2["sh"] == "" and p2["src"] == "", "a bad shift id or source is dropped, the position kept")
    check(clean_track({"g": 1, "id": DEV, "sh": SH, "t": now, "dur": 14 * 3600 * 1000}) is None,
          "a gap longer than 13 h is refused")
    check(clean_track({"g": 1, "id": DEV, "sh": SH, "t": now, "dur": 0}) is None, "a zero gap is refused")
    check(clean_track({"g": 1, "id": DEV, "t": now, "dur": 5000}) is None, "a gap without a shift id is refused")
    check(clean_track({"g": 2, "id": DEV, "sh": SH, "t": now, "ev": "erase"}) is None, "an unknown event is refused")
    w = clean_track({"g": 1, "id": DEV, "sh": SH, "t": now, "dur": 5000, "why": "<script>"})
    check(w and w["why"] == "silent", "an unknown gap reason becomes 'silent'")
    check(clean_track({"g": 1, "id": "x", "sh": SH, "t": now, "dur": 5000}) is None, "a bad device id is refused")

    # ---- through the ladder, with clock drift ----
    key = b64u(secrets.token_bytes(32))
    lad = Ladder(key)
    drift = 5 * 60_000      # the phone's clock is 5 minutes behind
    items = [[1, {"id": DEV, "lat": 30.0, "lon": 31.0, "t": now - drift - 60_000, "sh": SH, "src": "web"}],
             [2, {"g": 1, "id": DEV, "sh": SH, "t": now - drift, "dur": 30_000, "why": "nofix", "src": "web"}],
             [3, {"g": 2, "id": DEV, "sh": SH, "t": now - drift, "ev": "end", "why": "user", "src": "web"}]]
    env = {"t": "lpos", "v": 1, "d": DEV, "e": "ep1", "lo": 1, "bl": 3, "n": "n1", "ts": now - drift, "b": items}
    acc, ack = lad.take(lad.seal(env), "relay", clean_track, lambda x: dict(x))
    kinds = [track_event(x) for x in acc]
    check(kinds == ["pos", "gap", "shev"] and ack is not None, f"markers ride the ladder with positions ({kinds})")
    check(all(abs(x["t"] - (it[1]["t"] + drift)) < 5000 for x, it in zip(acc, items)),
          "marker times get the same clock correction as positions")
    acc2, _ = lad.take(lad.seal(dict(env, n="n2")), "relay", clean_track, lambda x: dict(x))
    check(acc2 == [], "a resent envelope adds nothing (no duplicate markers)")

    # ---- resolve_pos binds markers like positions ----
    from biruni.field_photos.server import PhotoStore  # noqa: E402
    store = PhotoStore(os.path.join(work, "photos"))
    key_info = store.issue_surveyor_key("Ziad")
    sec = key_info.get("secret") if isinstance(key_info, dict) else None
    if sec:
        r = store.resolve_pos(clean_track({"g": 1, "id": DEV, "sk": sec, "sh": SH, "t": now, "dur": 5000}))
        check(r and r["id"].startswith("srv_") and "sk" not in r, f"a marker with a surveyor key is bound to it ({r})")
        check(store.resolve_pos(clean_track({"g": 1, "id": DEV, "sk": "wrong" * 4, "sh": SH, "t": now,
                                             "dur": 5000})) is None, "a marker with a wrong key is refused")
    else:
        check(False, f"could not issue a surveyor key ({key_info})")

    # ---- the store ----
    ts = TrackStore(os.path.join(work, "photos"))
    t0 = 1_765_000_000_000
    for i in range(5):
        ts.add_pos({"id": DEV, "lat": 30 + i * 1e-4, "lon": 31.0, "acc": 5, "t": t0 + i * 5000, "sh": SH, "src": "web"})
    check(not ts.add_pos({"id": DEV, "lat": 30, "lon": 31, "t": t0}), "a position outside a shift is not stored")
    check(not ts.add_pos({"id": "../../x", "lat": 30, "lon": 31, "t": t0, "sh": SH}), "a path-like device id is refused")
    ts.add_gap({"id": DEV, "t": t0 + 100_000, "dur": 60_000, "why": "hidden", "sh": SH})
    day = ts.days()[0] if ts.days() else ""
    recs = ts.read(DEV, day)
    check(len(recs) == 6 and ts.devices(day) == [DEV], f"positions and markers are kept per device and day ({len(recs)})")
    with open(os.path.join(ts.root, day, DEV + ".jsonl"), "a", encoding="utf-8") as f:
        f.write('{"k":"p","t":12')    # a torn last line (power cut)
    check(len(ts.read(DEV, day)) == 6, "a torn last line is skipped")
    n_ok = sum(ts.add_event({"id": DEV, "t": t0 + i, "ev": "pause", "why": "user", "sh": SH})
               for i in range(MAX_MARKERS_PER_DAY + 20))
    check(n_ok == MAX_MARKERS_PER_DAY - 1, f"at most {MAX_MARKERS_PER_DAY} markers per device per day ({n_ok + 1})")
    ts2 = TrackStore(os.path.join(work, "photos"))
    check(not ts2.add_event({"id": DEV, "t": t0, "ev": "end", "why": "user", "sh": SH}),
          "the marker limit holds after a restart")
    check(ts.add_pos({"id": DEV, "lat": 30, "lon": 31, "t": t0 + 1, "sh": SH}), "positions are still kept past the limit")
    old = TrackStore(os.path.join(work, "old"))
    old.add_pos({"id": DEV, "lat": 30, "lon": 31, "t": t0, "sh": SH})
    old.add_pos({"id": DEV, "lat": 30, "lon": 31, "t": t0 + 40 * 86400_000, "sh": SH})
    removed = old.purge(30, now=(t0 + 40 * 86400_000) / 1000)
    check(removed == 1 and len(old.days()) == 1, f"purge removes days older than the setting ({removed})")

    # ---- segments ----
    def P(t, lat, sh=SH):
        return {"k": "p", "t": t, "lat": lat, "lon": 31.0, "sh": sh, "src": "web"}

    plain = build_segments([P(0, 30.0), P(5000, 30.0001), P(10000, 30.0002)])
    check(len(plain) == 1 and plain[0]["kind"] == "rec" and plain[0]["n_pts"] == 3 and 20 < plain[0]["len_m"] < 25,
          f"plain: one recorded segment ({plain})")
    mk = build_segments([P(0, 30.0), P(5000, 30.0001), P(95000, 30.001), P(100000, 30.0011),
                         {"k": "g", "t": 95000, "dur": 88000, "why": "hidden", "sh": SH}])
    check([s["kind"] for s in mk] == ["rec", "gap", "rec"] and mk[1]["why"] == "hidden",
          f"a gap marker cuts a dashed part ({[(s['kind'], s['why']) for s in mk]})")
    sil = build_segments([P(0, 30.0), P(5000, 30.0001), P(300000, 30.01)])
    check([s["kind"] for s in sil] == ["rec", "gap"] and sil[1]["why"] == "silent", "a long silence becomes a gap")
    anchors = [{"t": 200000, "lat": 30.008, "lon": 31.0, "acc": 5, "fix_age": 3},
               {"t": 100000, "lat": 30.004, "lon": 31.0, "acc": 5, "fix_age": 3},
               {"t": 150000, "lat": 30.9, "lon": 31.0, "acc": 5, "fix_age": 300},     # stale
               {"t": 160000, "lat": 30.9, "lon": 31.0, "acc": 400, "fix_age": 1}]     # inaccurate
    an = build_segments([P(0, 30.0), P(5000, 30.0001), P(300000, 30.01)], anchors)
    check(an[1]["anchors"] == 2 and [c[1] for c in an[1]["coords"]] == [30.0001, 30.004, 30.008, 30.01],
          f"fresh photo anchors in time order shape the gap, stale ones do not ({an[1]['coords']})")
    pz = build_segments([P(0, 30.0), P(5000, 30.0001), P(60000, 30.01), P(65000, 30.0101),
                         {"k": "e", "t": 10000, "ev": "pause", "why": "hours", "sh": SH}])
    check(len(pz) == 2 and all(s["kind"] == "rec" for s in pz), "nothing is drawn across a pause")
    two = build_segments([P(0, 30.0), P(5000, 30.0001), P(10000, 30.1, "Other123"), P(15000, 30.1001, "Other123")])
    check(len(two) == 2 and {s["sh"] for s in two} == {SH, "Other123"}, "two shifts are never joined")
    shuffled = build_segments([P(10000, 30.0002), P(0, 30.0), P(5000, 30.0001), P(5000, 30.0001)])
    check(len(shuffled) == 1 and shuffled[0]["n_pts"] == 3, "out-of-order and duplicate points are handled")
    check(build_segments([]) == [] and build_segments([P(0, 30.0)]) == [], "empty or single point: nothing to draw")
    json.dumps(an)
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
