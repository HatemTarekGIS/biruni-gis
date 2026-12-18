"""Shift mode on the office computer: gap and event markers through the intake, the day track store, and the
segments drawn from it (recorded = solid, gap = dashed)."""
import json
import math
import os
import secrets
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "python"))
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))

from biruni.field_photos.ladder import Ladder, b64u  # noqa: E402
from biruni.field_photos.server import clean_track, track_event  # noqa: E402
from biruni.field_photos.shift_tracks import MAX_MARKERS_PER_DAY, POOR_FIX_ACC, TrackStore, _day, build_segments  # noqa: E402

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

    # ---- a shift without walk items gives exactly the segments it gave before the walk traverse ----
    # (OLD_EXPECTED was made by the code of the day before the walk change, from these scenarios)
    OLD_T0 = 1_766_000_000_000


    def OP(t, lat, lon, sh="ShAAAA01", acc=5, **kw):
        r = {"k": "p", "t": OLD_T0 + t * 1000, "lat": lat, "lon": lon, "acc": acc, "sh": sh, "src": "app"}
        r.update(kw)
        return r


    def OE(t, ev, sh="ShAAAA01"):
        return {"k": "e", "t": OLD_T0 + t * 1000, "ev": ev, "why": "user", "sh": sh, "src": "app"}


    def OG(t, dur, why="nofix", sh="ShAAAA01"):
        return {"k": "g", "t": OLD_T0 + t * 1000, "dur": dur * 1000, "why": why, "sh": sh, "src": "app"}


    def OB(t, sh="ShAAAA01"):
        return {"k": "b", "t": OLD_T0 + t * 1000, "st": "p", "bat": 0.8, "chg": False, "sh": sh, "src": "app"}


    def old_scenarios():
        s = {}
        s["plain"] = [OE(0, "start"), OP(10, 24.7000, 46.7000), OP(70, 24.7005, 46.7003), OP(130, 24.7010, 46.7006), OE(140, "end")]
        s["gapmarker"] = [OE(0, "start"), OP(10, 24.7, 46.7), OP(70, 24.7005, 46.7003), OG(200, 120), OP(200, 24.7020, 46.7010),
                          OP(260, 24.7025, 46.7012)]
        s["silent"] = [OE(0, "start"), OP(10, 24.7, 46.7), OP(70, 24.7005, 46.7003), OP(1000, 24.701, 46.702), OP(1060, 24.7012, 46.7022)]
        s["pause"] = [OE(0, "start"), OP(10, 24.7, 46.7), OP(70, 24.7005, 46.7003), OE(100, "pause"), OE(500, "resume"),
                      OP(520, 24.7011, 46.7010), OP(580, 24.7015, 46.7012)]
        s["parked"] = [OE(0, "start"), OP(10, 24.7, 46.7), OP(70, 24.7005, 46.7003, st="p"), OB(400), OB(700), OB(1000),
                       OP(1100, 24.7005, 46.7003), OP(1160, 24.7009, 46.7006)]
        s["poor"] = [OE(0, "start"), OP(10, 24.7, 46.7), OP(40, 24.7002, 46.7001, acc=120), OP(70, 24.7005, 46.7003),
                     OP(130, 24.7010, 46.7006)]
        s["two"] = [OE(0, "start"), OP(10, 24.7, 46.7), OP(70, 24.7005, 46.7003), OE(80, "end"),
                    OE(90, "start", "ShBBBB02"), OP(100, 24.71, 46.71, "ShBBBB02"), OP(160, 24.7104, 46.7103, "ShBBBB02")]
        s["noshift"] = [{"k": "p", "t": OLD_T0, "lat": 24.7, "lon": 46.7, "acc": 5, "sh": "", "src": ""},
                        {"k": "p", "t": OLD_T0 + 60000, "lat": 24.701, "lon": 46.701, "acc": 5, "sh": "", "src": ""}]
        return s


    OLD_ANCHORS = [{"t": OLD_T0 + 500_000, "lat": 24.7015, "lon": 46.7008, "acc": 6, "fix_age": 3}]

    OLD_EXPECTED = json.loads(r'''{"gapmarker":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005]],"kind":"rec","len_m":63.3,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766000070000,"why":""},{"anchors":0,"coords":[[46.7003,24.7005],[46.701,24.702]],"kind":"gap","len_m":181.2,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000070000,"t1":1766000200000,"why":"nofix"},{"anchors":0,"coords":[[46.701,24.702],[46.7012,24.7025]],"kind":"rec","len_m":59.2,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000200000,"t1":1766000260000,"why":""}],"noshift":[{"anchors":0,"coords":[[46.7,24.7],[46.701,24.701]],"kind":"rec","len_m":150.2,"n_pts":2,"sh":"","src":"","t0":1766000000000,"t1":1766000060000,"why":""}],"parked":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005],[46.7003,24.7005],[46.7006,24.7009]],"kind":"rec","len_m":117.1,"n_pts":4,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766001160000,"why":""}],"pause":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005]],"kind":"rec","len_m":63.3,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766000070000,"why":""},{"anchors":0,"coords":[[46.701,24.7011],[46.7012,24.7015]],"kind":"rec","len_m":48.9,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000520000,"t1":1766000580000,"why":""}],"plain":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005],[46.7006,24.701]],"kind":"rec","len_m":126.6,"n_pts":3,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766000130000,"why":""}],"poor":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005],[46.7006,24.701]],"kind":"rec","len_m":126.6,"n_pts":3,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766000130000,"why":""}],"silent":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005]],"kind":"rec","len_m":63.3,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766000070000,"why":""},{"anchors":1,"coords":[[46.7003,24.7005],[46.7008,24.7015],[46.702,24.701]],"kind":"gap","len_m":255.5,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000070000,"t1":1766001000000,"why":"silent"},{"anchors":0,"coords":[[46.702,24.701],[46.7022,24.7012]],"kind":"rec","len_m":30.0,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766001000000,"t1":1766001060000,"why":""}],"two":[{"anchors":0,"coords":[[46.7,24.7],[46.7003,24.7005]],"kind":"rec","len_m":63.3,"n_pts":2,"sh":"ShAAAA01","src":"app","t0":1766000010000,"t1":1766000070000,"why":""},{"anchors":0,"coords":[[46.71,24.71],[46.7103,24.7104]],"kind":"rec","len_m":53.8,"n_pts":2,"sh":"ShBBBB02","src":"app","t0":1766000100000,"t1":1766000160000,"why":""}]}''')
    for name, recs in old_scenarios().items():
        anchors_ = OLD_ANCHORS if name in ("silent", "gapmarker") else ()
        got = json.loads(json.dumps(build_segments(recs, anchors_)))
        check(got == OLD_EXPECTED[name], f"no walk items: the '{name}' shift draws exactly what it drew before")

    # ---- walk segments ----
    from biruni.field_photos.shift_tracks import MAX_WALK_LINE  # noqa: E402
    import walk_testkit as wk  # noqa: E402

    WA = [24.7, 46.7, 5.0]
    WB = [24.7 + 1.72e-4, 46.7 + 1.588e-4, 6.0]      # 25 m from WA at 50 degrees
    WT = 1_766_100_000_000
    WSH = "WalkSh01"

    def wp_(t, lat, lon, acc=5, sh=WSH):
        return {"k": "p", "t": WT + t * 1000, "lat": lat, "lon": lon, "acc": acc, "sh": sh, "src": "app"}

    def wc(c, e, n, t, a=None, b=None, z=None, f=1, i=0, why=None, head=50.0, sh=WSH):
        ch = wk.chunk("dev-walk-0001", sh, i, c, e, wk.straight_steps(n, head), WT + t * 1000, a=a, b=b, z=z, f=f, why=why)
        rec = {"k": "w", "t": ch["t"], "d": ch["d"], "i": i, "c": c, "e": e, "n": n, "h": ch["h"], "s": ch["s"], "lost": 0,
               "f": f, "sh": sh, "src": "app"}
        for key in ("a", "b", "z", "why"):
            if ch.get(key) is not None:
                rec[key] = ch[key]
        return rec

    def ws_(t, sc=10, sh=WSH):
        return {"k": "s", "t": WT + t * 1000, "sc": sc, "bat": 0.8, "chg": False, "sh": sh, "src": "app"}

    from biruni.gps import walkadjust as wa  # noqa: E402
    from biruni.gps import walkfit as wfit  # noqa: E402
    from biruni.field_photos import shift_tracks as st_mod  # noqa: E402

    def m_(c, fix):
        """Metres from a drawn vertex (lon, lat) to a fix [lat, lon, acc]."""
        return wfit.dist_m(c[1], c[0], fix[0], fix[1])

    def steps_of(groups):
        """[(count, heading in degrees)] -> the steps of wk.chunk (heading bytes and time bytes)."""
        out = []
        for n, h in groups:
            out += wk.straight_steps(n, h)
        return out

    def end_fix(a, groups, acc=5.0, step=0.69):
        """The fix a walker with a true step length of `step` ends on."""
        z = sum(n * step * complex(math.cos(math.radians(h)), math.sin(math.radians(h))) for n, h in groups)
        la, lo = wfit.from_plane(a[0], a[1], z.real, z.imag)
        return [la, lo, acc]

    def wc2(c, e, groups, t, a=None, b=None, i=0, why=None, sh=WSH, lost=0):
        """A stored walk record (like wc) of steps given as [(count, heading degrees)] groups."""
        st_ = steps_of(groups)
        ch = wk.chunk("dev-walk-0001", sh, i, c, e, st_, WT + t * 1000, a=a, b=b, why=why, lost=lost)
        rec = {"k": "w", "t": ch["t"], "d": ch["d"], "i": i, "c": c, "e": e, "n": len(st_), "h": ch["h"], "s": ch["s"], "lost": lost,
               "f": 1, "sh": sh, "src": "app"}
        for key in ("a", "b", "why"):
            if ch.get(key) is not None:
                rec[key] = ch[key]
        return rec

    TURN = [(18, 50.0), (18, 90.0)]                      # a stretch that turns 40 degrees
    WB_CUR = end_fix(WA, TURN, acc=6.0)

    base = [wp_(0, WA[0], WA[1]), wp_(60, WB[0], WB[1])]
    closed = build_segments(base + [wc(0, 1, 36, 60, a=WA, b=WB)])
    check([s["kind"] for s in closed] == ["walk"] and closed[0]["n_pts"] == 2 and closed[0]["est"]["f"] == 1
          and closed[0]["est"]["state"] == "closed" and closed[0]["est"]["m"] == "l",
          f"a straight closed segment replaces the hop, drawn as a line between its two adjusted ends ({[(s['kind'], s['n_pts']) for s in closed]})")
    c0, c1 = closed[0]["coords"][0], closed[0]["coords"][-1]
    check(m_(c0, WA) < 2 * 5.0 and m_(c1, WB) < 2 * 5.0, f"its ends are near the two fixes ({m_(c0, WA):.1f} m, {m_(c1, WB):.1f} m)")
    check(closed[0]["est"]["k"] == 2 and closed[0]["est"]["r"] is None and closed[0]["why"] == "" and closed[0]["est"]["warn"] is False,
          "two anchors: no radius, no warning")
    cur = build_segments([wp_(0, WA[0], WA[1]), wp_(60, WB_CUR[0], WB_CUR[1]), wc2(0, 1, TURN, 60, a=WA, b=WB_CUR)])
    check([s["kind"] for s in cur] == ["walk"] and cur[0]["n_pts"] == 37 and cur[0]["est"]["m"] == "s",
          f"a segment that turns 40 degrees is drawn from its smoothed steps ({[(s['kind'], s['n_pts'], s['est']['m']) for s in cur]})")
    check(closed[0]["t0"] == WT and closed[0]["t1"] == WT + 60_000 and 20 < closed[0]["len_m"] < 40
          and closed[0]["sh"] == WSH and closed[0]["src"] == "app", "its times, length and shift come from the hop")
    two = build_segments(base + [wp_(120, WB[0] + 1e-4, WB[1] + 1e-4), wc(0, 1, 36, 60, a=WA, b=WB)])
    check([s["kind"] for s in two] == ["walk", "rec"], f"only the covered hop is a walk part ({[s['kind'] for s in two]})")
    unf = build_segments(base + [wc(0, 1, 5, 60, a=WA, b=WB, f=0)])
    check([s["kind"] for s in unf] == ["rec"] and unf[0]["n_pts"] == 2, "an unfitted segment stays the plain straight part")
    gapm = build_segments(base + [wc(0, 1, 36, 60, a=WA, b=WB), {"k": "g", "t": WT + 60_000, "dur": 50_000, "why": "nofix", "sh": WSH, "src": "app"}])
    check([s["kind"] for s in gapm] == ["walk"], "the steps fill a hop the phone marked as a gap")
    # an open segment alone has one anchor: nothing can orient its steps, so nothing is drawn (an old phone's z is ignored)
    wc_open = build_segments([wp_(0, WA[0], WA[1]), wc(0, 0, 20, 30, a=WA, z=[0.7, 0.0], f=2, head=50.0)])
    wc_open2 = build_segments([wp_(0, WA[0], WA[1]), wc(0, 0, 20, 30, a=WA)])
    check(wc_open == [] and wc_open2 == [], "an open segment alone (one fix) draws nothing, with or without an old phone's learned z")
    old_z = build_segments(base + [wc(0, 1, 36, 60, a=WA, b=WB, z=[0.5, 77.0], f=2)])
    check(old_z == closed, "a z and f = 2 from an older phone are read and ignored: the same part as without them")
    # a run: three chained segments, the last one still open
    P1 = end_fix(WA, TURN, acc=5.0)
    P2 = end_fix(P1, TURN, acc=5.0)
    run_recs = [wp_(0, WA[0], WA[1]), wp_(60, P1[0], P1[1]), wp_(120, P2[0], P2[1]),
                wc2(0, 1, TURN, 60, a=WA, b=P1, i=0), wc2(0, 1, TURN, 120, a=P1, b=P2, i=1),
                wc2(0, 0, [(20, 90.0)], 150, a=P2, i=2)]
    runb = build_segments(run_recs)
    check([s["kind"] for s in runb] == ["walk", "walk", "walk_open"] and runb[2]["n_pts"] == 21,
          f"an open tail is drawn when its run has two fixes ({[(s['kind'], s['n_pts']) for s in runb]})")
    check(runb[0]["est"]["k"] == 3 and runb[1]["est"]["k"] == 3 and runb[0]["est"]["r"] is not None,
          f"three anchors give a printed radius ({[s['est']['r'] for s in runb]})")
    check(abs(runb[0]["coords"][-1][0] - runb[1]["coords"][0][0]) < 1e-12 and abs(runb[0]["coords"][-1][1] - runb[1]["coords"][0][1]) < 1e-12
          and abs(runb[1]["coords"][-1][0] - runb[2]["coords"][0][0]) < 1e-12,
          "neighbouring stretches meet at the same adjusted point")
    # a segment closed with a reason and no fix (an older phone's stand) and the fix after the stand
    P3 = [P2[0] + 1.0e-5, P2[1] + 1.0e-5, 5.0]
    after = build_segments(run_recs[:5] + [wc2(0, 1, [(20, 90.0)], 150, a=P2, i=2, why="pause"), wp_(600, P3[0], P3[1])])
    check([s["kind"] for s in after][-1] == "walk" and after[-1]["coords"][-1] == (P3[1], P3[0]),
          f"after a stand, the steps up to it join the next fix ({[s['kind'] for s in after]})")
    ride = build_segments(run_recs[:5] + [wc2(0, 1, [(20, 90.0)], 150, a=P2, i=2, why="ride"), wp_(170, P2[0] + 0.01, P2[1])])
    check(sorted(s["kind"] for s in ride) == ["rec", "walk", "walk", "walk_open"],
          f"a ride after the steps is a measured line, not a stretch of steps ({[s['kind'] for s in ride]})")
    # a pause event in the hop cuts the measured line, the steps are still drawn from their own two ends
    pz = build_segments(base + [{"k": "e", "t": WT + 30_000, "ev": "pause", "why": "user", "sh": WSH, "src": "app"},
                                wc(0, 1, 36, 60, a=WA, b=WB)])
    check([s["kind"] for s in pz] == ["walk"], "a pause inside a closed segment: its steps are drawn alone")
    # standing covered by still beats is not a gap
    near = [wp_(i * 60, WA[0] + i * 1e-5, WA[1]) for i in range(5)]      # a minute apart, walking, then it stands still
    far = near + [wp_(1500, WA[0] + 5e-5, WA[1])]                        # and the next fix comes 21 minutes later
    kinds_far = [s["kind"] for s in build_segments(far)]
    check(kinds_far == ["rec", "gap"], f"twenty quiet minutes with no beats is a gap ({kinds_far})")
    cover = build_segments(far + [ws_(500), ws_(800), ws_(1100), ws_(1400)])
    check([s["kind"] for s in cover] == ["rec"] and cover[0]["n_pts"] == 6,
          f"the same quiet covered by standing beats is not a gap ({[s['kind'] for s in cover]})")
    holes = build_segments(near + [wp_(4000, WA[0] + 5e-5, WA[1]), ws_(500), ws_(3500)])    # 50 minutes between two beats
    check([s["kind"] for s in holes] == ["rec", "gap"], "a standing stretch with a beat missing for too long is a gap")
    moved = build_segments(near + [wp_(1500, WA[0] + 5e-3, WA[1])] + [ws_(500), ws_(800), ws_(1100), ws_(1400)])
    check([s["kind"] for s in moved] == ["rec", "gap"], "beats do not cover a quiet stretch that ended far from where it began")
    # another shift's steps never touch this one
    mix = build_segments(base + [wc(0, 1, 36, 60, a=WA, b=WB, sh="OtherSh2")])
    check(sorted(s["kind"] for s in mix) == ["rec", "walk"] and {s["sh"] for s in mix} == {WSH, "OtherSh2"},
          "a segment belongs to its own shift: it does not replace another shift's hop")
    # chunks out of order or incomplete
    chunks3 = [wc(0, 0, 12, 20, a=WA), wc(1, 0, 12, 40), wc(2, 1, 12, 60, b=WB)]
    ref3 = build_segments(base + chunks3)
    check([s["kind"] for s in ref3] == ["walk"] and ref3[0]["est"]["n"] == 36, "chunks of one segment are joined (36 steps)")
    check(build_segments(base + chunks3[::-1]) == ref3, "the order the chunks were stored in does not matter")
    check(build_segments(base + [chunks3[0], chunks3[2]])[0]["kind"] == "rec", "a missing middle chunk: the plain hop")
    check(build_segments(base + [wc(0, 1, 36, 60, a=[91, 0, 1], b=WB)]) == build_segments(base)
          or [s["kind"] for s in build_segments(base + [wc(0, 1, 36, 60, a=[91, 0, 1], b=WB)])] == ["rec"],
          "a stored chunk with a bad fix is ignored, the plain hop stays")
    junk = [dict(chunks3[0], h="!!!"), wc(0, 1, 3, 60, a=WA, b=WB)]
    check(isinstance(build_segments(base + junk), list), "a damaged stored chunk never raises")
    # the line cap of a stored chunk holds
    big = wc(0, 1, 600, 60, a=WA, b=WB, z=[0.7, 10.0], why="end")
    check(len(json.dumps(big, separators=(",", ":")).encode()) < MAX_WALK_LINE, "a 600-step chunk fits the stored line cap")
    # ---- runs: what chains and what does not ----
    def runs_of(recs_):
        return [[it["i"] for it in run] for run in wa.chain_runs(st_mod._walk_segments([r for r in recs_ if r["k"] == "w"]))]

    Q1 = end_fix(WA, TURN)
    Q2 = end_fix(Q1, TURN)
    s1 = wc2(0, 1, TURN, 60, a=WA, b=Q1, i=0)
    check(runs_of([s1, wc2(0, 1, TURN, 120, a=Q1, b=Q2, i=1)]) == [[0, 1]], "consecutive numbers and the closing fix as the next opening fix: one run")
    check(runs_of([wc2(0, 1, TURN, 60, a=WA, b=Q1, i=0, why="carry"), wc2(0, 1, TURN, 120, a=Q1, b=Q2, i=1)]) == [[0], [1]],
          "a reason between two segments with consecutive numbers: two runs")
    Q1b = [Q1[0] + 3e-5, Q1[1], 5.0]
    check(runs_of([s1, wc2(0, 1, TURN, 120, a=Q1b, b=Q2, i=1)]) == [[0], [1]], "an opening fix that is not the previous closing fix (3 m off): two runs")
    check(runs_of([s1, wc2(0, 1, TURN, 120, a=Q1, b=Q2, i=2)]) == [[0], [2]], "a missing segment number: two runs")
    check(runs_of([wc2(0, 1, TURN, 60, a=WA, b=Q1, i=65535), wc2(0, 1, TURN, 120, a=Q1, b=Q2, i=0)]) == [[65535, 0]],
          "the number wraps from 65535 to 0 inside one run")
    check(runs_of([wc2(0, 0, TURN, 60, a=WA, i=0), wc2(0, 1, TURN, 120, a=Q1, b=Q2, i=1)]) == [[0], [1]], "a segment with no closing fix ends its run")
    # after a restart of the phone's walk service the numbers start at 0 again inside the same shift
    restart = [s1, wc2(0, 1, TURN, 120, a=Q1, b=Q2, i=1), wc2(0, 1, TURN, 900, a=Q2, b=end_fix(Q2, TURN), i=0, why="end")]
    check(runs_of(restart) == [[0, 1], [0]], f"a second segment 0 after a restart is a segment of its own ({runs_of(restart)})")
    rs = TrackStore(os.path.join(work, "restart"))
    first = dict(wc2(0, 1, TURN, 60, a=WA, b=Q1, i=0), id="dev-walk-0001")
    second = dict(wc2(0, 1, [(36, 170.0)], 900, a=Q2, b=Q1, i=0), id="dev-walk-0001")
    check(rs.add_walk(first) and rs.add_walk(second) and not rs.add_walk(first),
          "the same shift, number and chunk with other steps (a restart) is stored; the very same chunk again is not")
    inc_a = [wc2(0, 0, TURN, 60, a=WA, i=0), wc2(1, 1, [(18, 10.0), (18, 120.0)], 80, b=Q1, i=0)]
    inc_b = [wc2(0, 0, [(36, 170.0)], 900, a=Q2, i=0), wc2(1, 1, [(36, 200.0)], 920, b=Q1, i=0)]
    segs_inc = st_mod._walk_segments(inc_a + inc_b)
    check(sorted(it["seg"]["n"] for it in segs_inc) == [72, 72] and all(it["closed"] for it in segs_inc),
          "the later chunks of two segments with one number go to the segment that began just before them")

    # ---- the warning: a closing fix the counted steps do not explain ----
    far = [WA[0] + 1.8e-3, WA[1], 6.0]
    wrn = build_segments([wp_(0, WA[0], WA[1]), wp_(60, far[0], far[1]), wc2(0, 1, TURN, 60, a=WA, b=far)])
    check([s["kind"] for s in wrn] == ["walk", "gap"] and wrn[0]["why"] == "bound" and wrn[0]["est"]["warn"] is True,
          f"a fix 200 m from the last one with 36 steps between them is drawn and warned ({[(s['kind'], s['why']) for s in wrn]})")
    # the steps stop far short of that fix: a dashed part joins their end to it, so the track has no hole
    con = wrn[1] if len(wrn) > 1 else {"coords": [(0, 0), (0, 0)], "why": "", "t0": 0, "t1": 1}
    check(con["why"] == "bound" and con["t0"] == con["t1"] == wrn[0]["t1"] and con["coords"][0] == wrn[0]["coords"][-1]
          and abs(con["coords"][1][1] - far[0]) < 1e-9 and abs(con["coords"][1][0] - far[1]) < 1e-9 and con["len_m"] > 100,
          f"the dashed part runs from the last adjusted step to the fix and has no duration ({con.get('len_m')} m)")
    check(all(s["kind"] != "gap" for s in runb), "an honest run gets no dashed part")
    check(all(s["why"] == "" and s["est"]["warn"] is False for s in runb), "an honest run has no warning")

    # ---- the compute bound ----
    calls = []
    real_smooth = wa.smooth_run

    def counting(*a, **kw):
        calls.append(len(a[0]))
        return real_smooth(*a, **kw)

    def reset_caches():
        st_mod._RUN_CACHE.clear()
        st_mod._RES_CACHE.clear()
        del calls[:]

    def run_of(sh, a, i0=0):
        b1 = end_fix(a, TURN)
        b2 = end_fix(b1, TURN)
        return [wp_(0, a[0], a[1], sh=sh), wp_(60, b1[0], b1[1], sh=sh), wp_(120, b2[0], b2[1], sh=sh),
                wc2(0, 1, TURN, 60, a=a, b=b1, i=i0, sh=sh), wc2(0, 1, TURN, 120, a=b1, b=b2, i=i0 + 1, sh=sh)]

    wa.smooth_run = counting
    try:
        reset_caches()
        r1 = build_segments(run_recs)
        n1 = len(calls)
        r2 = build_segments(list(reversed(run_recs)))
        check(n1 == 1 and len(calls) == 1 and r1 == r2, f"a second call on unchanged records smooths nothing ({n1}, {len(calls)} calls)")
        old_budget, old_runs, old_verts = st_mod.SMOOTH_BUDGET_STEPS, st_mod.RUN_CACHE_RUNS, st_mod.RUN_CACHE_VERTS
        st_mod.SMOOTH_BUDGET_STEPS = 100
        reset_caches()
        two_runs = run_of("ShiftAA1", WA) + run_of("ShiftBB2", [WA[0] + 1e-3, WA[1], 5.0])
        d1 = build_segments(two_runs)
        m1 = sorted(s["est"]["m"] for s in d1)
        check(len(calls) == 1 and m1.count("2") == 2, f"with a budget for one run, the other is drawn by the two-fix fit ({calls}, {m1})")
        d2 = build_segments(two_runs)
        m2 = sorted(s["est"]["m"] for s in d2)
        check(len(calls) == 2 and "2" not in m2, f"the next call smooths it, and the first is not smoothed again ({calls}, {m2})")
        check(len([s for s in d1 if s['kind'] == 'walk']) == 4, "every closed segment is drawn within the budget, smoothed or not")
        st_mod.SMOOTH_BUDGET_STEPS = old_budget
        st_mod.RUN_CACHE_RUNS = 2
        reset_caches()
        for q in range(4):
            build_segments(run_of("Shift%02d%02d" % (q, q), [WA[0] + q * 1e-3, WA[1], 5.0]))
        check(len(st_mod._RUN_CACHE) == 2 and len(calls) == 4, f"the run cache holds at most RUN_CACHE_RUNS runs ({len(st_mod._RUN_CACHE)})")
        st_mod.RUN_CACHE_RUNS = old_runs
        st_mod.RUN_CACHE_VERTS = 100
        reset_caches()
        for q in range(3):
            build_segments(run_of("Shift%02d%02d" % (q, q), [WA[0] + q * 1e-3, WA[1], 5.0]))
        check(sum(v["verts"] for v in st_mod._RUN_CACHE.values()) <= 100 + 80 and len(st_mod._RUN_CACHE) < 3,
              f"and at most RUN_CACHE_VERTS vertices ({sum(v['verts'] for v in st_mod._RUN_CACHE.values())})")
        st_mod.RUN_CACHE_VERTS = old_verts
        # a hostile day: 3,000 chunks of 600 steps, all chained into one run
        reset_caches()
        h600 = wk.chunk("dev-walk-0001", "HostileSh1", 0, 0, 0, wk.straight_steps(600, 20.0), WT)
        hostile, a_fix, t_h = [], [24.7, 46.7, 5.0], WT
        for seg_i in range(47):
            nxt = [a_fix[0] + 1e-3, a_fix[1] + 1e-3, 5.0]
            for c in range(64):
                if seg_i * 64 + c >= 3000:
                    break
                t_h += 1000
                rec = {"k": "w", "t": t_h, "d": 1000, "i": seg_i, "c": c, "e": 1 if c == 63 else 0, "n": 600, "h": h600["h"], "s": h600["s"],
                       "lost": 0, "f": 1, "sh": "HostileSh1", "src": "app"}
                if c == 0:
                    rec["a"] = a_fix
                if c == 63:
                    rec["b"] = nxt
                hostile.append(rec)
            a_fix = nxt
        t0_h = time.time()
        hs = build_segments(hostile)
        dt_h = time.time() - t0_h
        check(len(calls) == 0 and isinstance(hs, list) and len(st_mod._RUN_CACHE) == 0,
              f"3,000 chunks of 600 steps in one run are never smoothed or cached ({len(calls)} calls, {dt_h:.1f} s, nearly all of it decoding the steps)")
        t0_h = time.time()
        hs2 = build_segments(hostile)
        check(len(calls) == 0 and hs2 == hs, f"and a second call gives the same drawing ({time.time() - t0_h:.1f} s)")
    finally:
        wa.smooth_run = real_smooth
        reset_caches()

    # through the store
    ws_store = TrackStore(os.path.join(work, "walkstore"))
    DW = "dev-walk-0001"
    for r in base:
        ws_store.add_pos(dict(r, id=DW))
    from biruni.field_photos.server import clean_track as _ct  # noqa: E402
    for r in chunks3:
        ws_store.add_walk(_ct({"g": 4, "id": DW, "sh": WSH, "src": "app", "t": r["t"], "d": r["d"], "i": r["i"], "c": r["c"],
                               "e": r["e"], "n": r["n"], "h": r["h"], "s": r["s"], **{x: r[x] for x in ("a", "b") if x in r}}))
    ws_store.add_still(_ct({"g": 5, "id": DW, "sh": WSH, "t": WT + 70_000, "sc": 20, "bat": 90}))
    seen = ws_store.read(DW, _day(WT))
    check(sorted({r["k"] for r in seen}) == ["p", "s", "w"] and [s["kind"] for s in build_segments(seen)] == ["walk"],
          "stored walk lines read back and draw the same")

finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
