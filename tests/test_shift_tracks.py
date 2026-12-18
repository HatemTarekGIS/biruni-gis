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
from biruni.field_photos.shift_tracks import MAX_MARKERS_PER_DAY, POOR_FIX_ACC, TrackStore, build_segments  # noqa: E402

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
    check(all(x["t"] == it[1]["t"] and "ck" not in x for x, it in zip(acc, items)),
          "an envelope with no sk and a ts 5 min behind: the phone's own times are kept (no positive drift is added)")
    sk_items = [[4, {"id": DEV, "lat": 30.0, "lon": 31.0, "t": now - drift - 60_000, "sh": SH, "src": "app"}],
                [5, {"g": 1, "id": DEV, "sh": SH, "t": now - drift, "dur": 30_000, "why": "nofix", "src": "app"}],
                [6, {"g": 2, "id": DEV, "sh": SH, "t": now - drift, "ev": "end", "why": "user", "src": "app"}]]
    sk_env = {"t": "lpos", "v": 1, "d": DEV, "e": "ep1", "lo": 4, "bl": 3, "n": "n3", "ts": now - 2000, "sk": drift,
              "b": sk_items}
    acc3, _ = lad.take(lad.seal(sk_env), "relay", clean_track, lambda x: dict(x))
    check([track_event(x) for x in acc3] == ["pos", "gap", "shev"]
          and all(abs(x["t"] - (it[1]["t"] + drift)) < 1 and x["ck"] == drift for x, it in zip(acc3, sk_items)),
          "a fresh envelope with sk: positions AND markers get raw + sk, and ck says how much")
    ck_store = TrackStore(os.path.join(work, "ck"))
    ck_store.add_pos(acc3[0])
    ck_store.add_gap(acc3[1])
    ck_store.add_event(acc3[2])
    ck_recs = ck_store.read(DEV, __import__("biruni.field_photos.shift_tracks", fromlist=["_day"])._day(acc3[0]["t"]))
    check(len(ck_recs) == 3 and all(r.get("ck") == drift and type(r.get("seq")) is int for r in ck_recs),
          f"ck and seq are stored on position, gap and event lines ({[(r['k'], r.get('seq'), r.get('ck')) for r in ck_recs]})")
    check(all(len(json.dumps(r, separators=(",", ":")).encode()) < 600 for r in ck_recs), "the lines stay inside the line cap")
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

    # ---- one shift at a time: interleaved stamps, events and gaps of another shift ----
    OT = "Other123"
    inter = [P(0, 30.0), P(10000, 30.0001), P(20000, 30.0002), P(30000, 30.0003),
             P(5000, 30.2, OT), P(15000, 30.2001, OT), P(25000, 30.2002, OT),
             {"k": "e", "t": 12000, "ev": "pause", "why": "user", "sh": OT},
             {"k": "g", "t": 24000, "dur": 20000, "why": "hidden", "sh": OT}]
    gi = build_segments(inter)
    a_segs = [s for s in gi if s["sh"] == SH]
    b_segs = [s for s in gi if s["sh"] == OT]
    check(len(a_segs) == 1 and a_segs[0]["kind"] == "rec" and a_segs[0]["n_pts"] == 4,
          f"interleaved stamps: shift A stays one line, B's pause and gap do not cut it ({[(s['kind'], s['n_pts']) for s in a_segs]})")
    check([s["kind"] for s in b_segs] == ["gap"],
          f"shift B is drawn on its own ({[(s['kind'], s['n_pts']) for s in b_segs]})")
    check(all(abs(c[1] - 30.2) < 0.01 for s in b_segs for c in s["coords"])
          and all(abs(c[1] - 30.0) < 0.01 for s in a_segs for c in s["coords"]),
          "no line carries a point of the other shift")
    check([s["t0"] for s in gi] == sorted(s["t0"] for s in gi), "segments come out in time order")

    # ---- a poor fix is not joined into the line ----
    def Q(t, lat, acc):
        return dict(P(t, lat), acc=acc)

    check(POOR_FIX_ACC == 50.0, "the poor-fix limit is the named constant, 50 m")
    pf = build_segments([Q(0, 30.0, 5), Q(5000, 31.0, 80), Q(10000, 30.0002, 5), Q(15000, 30.0003, None)])
    check(len(pf) == 1 and pf[0]["kind"] == "rec" and pf[0]["n_pts"] == 3
          and all(abs(c[1] - 30.0) < 0.01 for c in pf[0]["coords"]),
          f"a fix with accuracy 80 m is left out: the line runs from the last good fix to the next ({pf and pf[0]['coords']})")
    edge = build_segments([Q(0, 30.0, 50), Q(5000, 30.0001, 50.1), Q(10000, 30.0002, 0)])
    check(len(edge) == 1 and edge[0]["n_pts"] == 2, "exactly 50 m is still good, 50.1 m is poor, 0 counts as good")
    first = build_segments([Q(0, 31.0, 200), Q(5000, 30.0, 5), Q(10000, 30.0001, 5)])
    check(len(first) == 1 and first[0]["n_pts"] == 2 and abs(first[0]["coords"][0][1] - 30.0) < 0.01,
          "a poor first fix does not start the line")
    long_poor = build_segments([Q(0, 30.0, 5), Q(5000, 30.0001, 5), Q(60000, 31.0, 90), Q(120000, 31.0, 90),
                                Q(300000, 30.01, 5)])
    check([s["kind"] for s in long_poor] == ["rec", "gap"] and long_poor[1]["why"] == "silent",
          "poor fixes over a long time: the hop between good fixes passes the gap rule and is dashed")
    allpoor = build_segments([Q(0, 30.0, 90), Q(5000, 30.0001, 90)])
    check(allpoor == [], "only poor fixes: nothing is drawn")

    # ---- a re-delivered item is not stored twice when only its time differs ----
    dd = TrackStore(os.path.join(work, "dedup"))
    t1 = 1_800_000_000_000
    base = {"id": DEV, "lat": 30.0, "lon": 31.0, "acc": 5, "sh": SH, "src": "app", "seq": 7}
    check(dd.add_pos(dict(base, t=t1)), "first delivery is stored")
    check(not dd.add_pos(dict(base, t=t1 + 14_400_000, ck=14_400_000)), "same shift and seq, only t differs: refused")
    check(dd.add_pos(dict(base, t=t1 + 5000, seq=8)), "another seq is stored")
    check(dd.add_pos(dict(base, t=t1 + 6000, lat=30.5)), "the same seq with other coordinates (another epoch) is stored")
    check(dd.add_pos(dict(base, t=t1 + 7000, sh="Other123")), "the same seq in another shift is stored")
    nos = {"id": DEV, "lat": 30.0, "lon": 31.0, "acc": 5, "sh": SH, "src": "web"}
    check(dd.add_pos(dict(nos, t=t1 + 20000)) and not dd.add_pos(dict(nos, t=t1 + 20000)), "no seq: the old rule (same time) still refuses")
    check(dd.add_pos(dict(nos, t=t1 + 21000)), "no seq: another time is stored")
    dd2 = TrackStore(os.path.join(work, "dedup"))      # the office restarted: the state is read back from the file
    check(not dd2.add_pos(dict(base, t=t1 + 99_000)), "after a restart the same shift+seq is still refused")
    dg = {"id": DEV, "sh": SH, "t": t1 + 30000, "dur": 5000, "why": "nofix", "src": "app", "seq": 9}
    check(dd.add_gap(dg) and not dd.add_gap(dict(dg, t=t1 + 30000 + 3_600_000)), "a re-delivered gap is refused too")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
