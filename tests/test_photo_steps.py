r"""A photo placed by steps under a poor sky (walk traverse, part 3): the `ws` record is checked with caps; the record gains
pos_src / est_r / est_state / lat0 / lon0; the office moves the photo when the segment's closing chunk arrives, in either
order, and rewrites photos.jsonl atomically; only photos carrying `ws` are ever moved; the copy ledger and the mirror
folder do not change; the layer, the Excel archive and the report caption follow; hostile `ws` values are dropped.

Run:  engine\bin\python-qgis.bat tests\test_photo_steps.py
"""
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import walk_testkit as k  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
from qgis.core import QgsApplication  # noqa: E402

qapp = QgsApplication([], False)
qapp.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import archive_xlsx as ax  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_report as cr  # noqa: E402
from biruni.field_photos import dock as fd  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from biruni.field_photos.server import clean_meta, clean_track  # noqa: E402
from biruni.field_photos.shift_tracks import TrackStore, reconcile_photos  # noqa: E402
from biruni.gps import walkfit as wf  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


i18n.init("en_US")
DEV, SH = "dev-aaaa-1111", "AbCd1234"
T = 1_766_000_000_000
A = [24.7, 46.7, 5.0]
B2 = [24.7 + 1.72e-4, 46.7 + 1.588e-4, 6.0]      # 25 m from A at 50 degrees: 36 steps of 0.69 m fit it
JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF\x00" + os.urandom(1500) + b"\xff\xd9"
N_AT = 18                                        # the photo is taken half way along the segment


def seg_chunk(c, z=None):
    return k.chunk(DEV, SH, 0, c, 1 if c == 2 else 0, k.straight_steps(12, 50), T + 20_000 * (c + 1),
                   a=A if c == 0 else None, b=B2 if c == 2 else None, z=z if c == 2 else None)


def phone_estimate():
    """Where a phone with a step length of 0.6 m (not the true 0.69 m) would have put itself after N_AT steps."""
    d = 0.6 * N_AT
    th = math.radians(50)
    return (A[0] + d * math.sin(th) / 110540.0, A[1] + d * math.cos(th) / (111320.0 * math.cos(math.radians(A[0]))))


def meta(pid, ws="default", lat=None, lon=None, **over):
    la, lo = phone_estimate()
    m = {"id": pid, "lat": la if lat is None else lat, "lon": lo if lon is None else lon, "acc": 3.5, "fix_age": 12,
         "t": T + 30_000, "kind": "pole", "device": "phone", "device_id": DEV, "surveyor": "Sami", "by": "Sami"}
    if ws == "default":
        ws = {"v": 1, "sh": SH, "i": 0, "n": N_AT, "r": 3.5, "age": 12.0, "raw": [24.70001, 46.7, 80.0]}
    if ws is not None:
        m["ws"] = ws
    m.update(over)
    return m


def expected_point(z=None):
    chunks = [clean_track(seg_chunk(c, z)) for c in range(3)]
    seg = wf.join_chunks(chunks)
    return wf.point_at(seg, N_AT)


def log_rec(folder, pid):
    for r in fs.read_log(folder):
        if r["id"] == pid:
            return r
    return None


def snap_files(folder):
    out = {}
    for root, _dirs, files in os.walk(folder):
        for fn in files:
            p = os.path.join(root, fn)
            if fn == "photos.jsonl" or fn.endswith(".jpg"):
                out[os.path.relpath(p, folder)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


work = tempfile.mkdtemp(prefix="biruni_photo_steps_")
try:
    # ---- 1. the record the office keeps ----
    good_ws = {"v": 1, "sh": SH, "i": 0, "n": N_AT, "r": 3.5, "age": 12.0, "raw": [24.70001, 46.7, 80.0], "extra": "x" * 5000}
    rec = clean_meta(meta("photo-id-p1", good_ws))
    check(rec.get("pos_src") == "steps" and rec["est_r"] == 3.5 and rec["est_state"] == "open" and rec["ws"]["n"] == N_AT
          and rec["ws"]["raw"] == [24.70001, 46.7, 80.0] and "extra" not in rec["ws"], f"a step photo is recorded as one ({rec.get('ws')})")
    la, lo = phone_estimate()
    check(rec["lat0"] == rec["lat"] == la and rec["lon0"] == rec["lon"] == lo, "the position the phone sent is kept in lat0 and lon0")
    nr = clean_meta(meta("photo-id-p1b", {"v": 1, "sh": SH, "i": None, "n": 0, "r": None}))
    check(nr["pos_src"] == "steps" and nr["est_r"] is None and nr["est_state"] == "unfitted" and nr["ws"]["i"] is None,
          "no open segment, no radius: unfitted, and the radius stays empty (never invented)")
    plain = clean_meta(meta("photo-id-p2", None))
    check(not any(x in plain for x in ("ws", "pos_src", "est_r", "est_state", "lat0", "lon0")),
          "a photo without ws has none of the new keys: the record is as it always was")
    same = clean_meta(meta("photo-id-p2", None))
    check(plain == same, "and cleaning is deterministic")

    # ---- 2. hostile ws ----
    hostile = [
        "x", 5, [1, 2], True, {}, {"v": 2, "sh": SH, "i": 0, "n": 1}, {"v": True, "sh": SH, "i": 0, "n": 1},
        {"v": 1, "sh": "../../etc", "i": 0, "n": 1}, {"v": 1, "sh": "ab", "i": 0, "n": 1}, {"v": 1, "sh": 5, "i": 0, "n": 1},
        {"v": 1, "sh": SH, "i": -1, "n": 1}, {"v": 1, "sh": SH, "i": 70000, "n": 1}, {"v": 1, "sh": SH, "i": 1.5, "n": 1},
        {"v": 1, "sh": SH, "i": "0", "n": 1}, {"v": 1, "sh": SH, "i": True, "n": 1},
        {"v": 1, "sh": SH, "i": 0, "n": -1}, {"v": 1, "sh": SH, "i": 0, "n": 38401}, {"v": 1, "sh": SH, "i": 0, "n": 1.5},
        {"v": 1, "sh": SH, "i": 0, "n": "9"}, {"v": 1, "sh": SH, "i": 0, "n": True}, {"v": 1, "sh": SH, "i": 0},
        {"v": 1, "sh": SH, "i": 0, "n": float("inf")}, {"v": 1, "sh": SH, "i": 0, "n": float("nan")},
    ]
    bad = [h for h in hostile if "pos_src" in clean_meta(meta("photo-id-h", h))]
    check(not bad, f"{len(hostile)} hostile ws records are dropped whole, the photo is still kept as an ordinary one ({bad[:2]})")
    odd = [{"v": 1, "sh": SH, "i": 0, "n": 3, "r": v} for v in (-1, 1e9, float("nan"), float("inf"), "5", [], True)]
    rr = [clean_meta(meta("photo-id-h", o)) for o in odd]
    check(all(r["est_r"] is None for r in rr), "a radius that is negative, huge, not a number or not a number type is dropped")
    raws = [[1], [1, 2, 3, 4], "ab", [91, 0, 1], [0, 181, 1], ["a", "b"], [float("nan"), 1, 1], [24.7, 46.7, -5], [24.7, 46.7, float("inf")]]
    wr = [clean_meta(meta("photo-id-h", {"v": 1, "sh": SH, "i": 0, "n": 3, "raw": v}))["ws"] for v in raws]
    check(all(("raw" not in w) or (len(w["raw"]) in (2, 3) and abs(w["raw"][0]) <= 90) for w in wr)
          and "raw" not in wr[0] and "raw" not in wr[3] and "raw" not in wr[4] and "raw" not in wr[5], "a bad raw fix is dropped")
    big = clean_meta(meta("photo-id-h", {"v": 1, "sh": SH, "i": 0, "n": 3, "age": 1e12}))
    check("age" not in big["ws"], "an absurd age is dropped")
    huge = {"v": 1, "sh": SH, "i": 0, "n": 3, "junk": ["x" * 100000] * 50, "raw": [24.7, 46.7, 5] + [0] * 1000}
    check(len(json.dumps(clean_meta(meta("photo-id-h", huge)))) < 2000, "unknown or oversized parts of ws never reach the record")

    # ---- 3. the closing chunk arrives after the photo ----
    folder1 = os.path.join(work, "one")
    mirror1 = os.path.join(work, "mirror1")
    store = fs.PhotoStore(folder1, mirror_folder=mirror1)
    tracks = TrackStore(folder1)
    tracks.add_pos({"id": DEV, "lat": A[0], "lon": A[1], "acc": 5, "t": T, "sh": SH, "src": "app"})
    tracks.add_pos({"id": DEV, "lat": B2[0], "lon": B2[1], "acc": 6, "t": T + 70_000, "sh": SH, "src": "app"})
    r1, new = store.save(meta("photo-id-ph-step"), JPEG)
    r0, _ = store.save(meta("photo-id-ph-good", None, fix_age=3, acc=4.0), JPEG)
    r_other, _ = store.save(meta("photo-id-ph-ws-other", {"v": 1, "sh": "ZzZz9999", "i": 0, "n": N_AT, "r": 3.0}), JPEG)
    check(new and r1["pos_src"] == "steps" and r1["est_state"] == "open", "the step photo is stored as open")
    snap_good = json.dumps(store.records["photo-id-ph-good"], sort_keys=True)
    ledger_before = json.dumps(store.ledger.get("photo-id-ph-step"), sort_keys=True, default=str)
    mirror_before = snap_files(mirror1)
    files_before = snap_files(folder1)
    for c in (0, 1):
        tracks.add_walk(clean_track(seg_chunk(c)))
    check(reconcile_photos(tracks, store, DEV, SH) == [] and store.records["photo-id-ph-step"]["est_state"] == "open",
          "the segment is still open: the photo stays where the phone put it")
    check(snap_files(folder1) == files_before, "and nothing is rewritten")
    tracks.add_walk(clean_track(seg_chunk(2)))
    moved = reconcile_photos(tracks, store, DEV, SH)
    exp = expected_point()
    rec = store.records["photo-id-ph-step"]
    check([r["id"] for r in moved] == ["photo-id-ph-step"], f"the closing chunk moves exactly the photo that has a closed segment ({[r['id'] for r in moved]})")
    check(rec["est_state"] == "closed" and abs(rec["lat"] - exp["lat"]) < 1e-9 and abs(rec["lon"] - exp["lon"]) < 1e-9,
          f"it is now the point after {N_AT} steps of the fitted segment ({rec['lat']:.7f}, {rec['lon']:.7f})")
    moved_m = wf.to_plane(rec["lat0"], rec["lon0"], rec["lat"], rec["lon"])
    check(math.hypot(*moved_m) > 0.2 and rec["lat0"] == la and rec["lon0"] == lo, f"it moved ({math.hypot(*moved_m):.2f} m) and lat0 and lon0 still hold the first position")
    check(rec["est_r"] is None and rec["ws"]["r"] == 3.5, "the radius is empty: the segment carries no learned step length, and none is invented")
    check(json.dumps(store.records["photo-id-ph-good"], sort_keys=True) == snap_good and store.records["photo-id-ph-ws-other"]["est_state"] == "open",
          "a photo without ws is untouched, and one whose shift has no segment stays open")
    disk = log_rec(folder1, "photo-id-ph-step")
    check(disk and abs(disk["lat"] - exp["lat"]) < 1e-9 and disk["est_state"] == "closed" and disk["lat0"] == la,
          "photos.jsonl was rewritten with it")
    check(not os.path.exists(os.path.join(folder1, "photos.jsonl.part")), "no half-written file is left behind")
    check(len(fs.read_log(folder1)) == 3, "every record is still in the log")
    check(json.dumps(store.ledger.get("photo-id-ph-step"), sort_keys=True, default=str) == ledger_before,
          "the copy ledger (hashes and places) is exactly as it was")
    ms = snap_files(mirror1)
    check(ms == mirror_before and len(ms) >= 1, f"the mirror folder holds the same photo files ({len(ms)} files, unchanged)")
    after = snap_files(folder1)
    check({p: h for p, h in after.items() if p.endswith(".jpg")} == {p: h for p, h in files_before.items() if p.endswith(".jpg")},
          "the photo files themselves are byte for byte the same")
    check(reconcile_photos(tracks, store, DEV, SH) == [] and snap_files(folder1) == after,
          "running it again changes nothing and rewrites nothing")
    store2 = fs.PhotoStore(folder1)
    check(abs(store2.records["photo-id-ph-step"]["lat"] - exp["lat"]) < 1e-9 and store2.records["photo-id-ph-step"].get("ws"),
          "a restart reads the moved position back")

    # ---- 4. the photo arrives after the closing chunk ----
    folder2 = os.path.join(work, "two")
    store_b = fs.PhotoStore(folder2)
    tracks_b = TrackStore(folder2)
    for c in (2, 0, 1):      # chunks in any order
        tracks_b.add_walk(clean_track(seg_chunk(c)))
    r, _ = store_b.save(meta("photo-id-late"), JPEG)
    check(r["est_state"] == "open", "the late photo first arrives as the phone placed it")
    moved_b = reconcile_photos(tracks_b, store_b, DEV, ids={"photo-id-late"})
    check([x["id"] for x in moved_b] == ["photo-id-late"] and abs(store_b.records["photo-id-late"]["lat"] - exp["lat"]) < 1e-9
          and abs(store_b.records["photo-id-late"]["lon"] - exp["lon"]) < 1e-9 and store_b.records["photo-id-late"]["est_state"] == "closed",
          "the other order gives the very same point")
    check(abs(store_b.records["photo-id-late"]["lat"] - store.records["photo-id-ph-step"]["lat"]) < 1e-12, "both arrival orders agree to the last digit")

    # ---- 5. a segment that cannot be fitted, a radius from a learned step length, hostile numbers ----
    folder3 = os.path.join(work, "three")
    store_c = fs.PhotoStore(folder3)
    tracks_c = TrackStore(folder3)
    far = [A[0] + 5e-4, A[1] + 5e-4, 6.0]          # 70 m from A with 36 steps: no step length fits (f = 0)
    tracks_c.add_walk(clean_track(k.chunk(DEV, SH, 4, 0, 1, k.straight_steps(36, 50), T + 40_000, a=A, b=far, f=0)))
    store_c.save(meta("photo-id-unf", {"v": 1, "sh": SH, "i": 4, "n": 10, "r": None}), JPEG)
    before = (store_c.records["photo-id-unf"]["lat"], store_c.records["photo-id-unf"]["lon"])
    mv = reconcile_photos(tracks_c, store_c, DEV, SH)
    check(store_c.records["photo-id-unf"]["est_state"] in ("unfitted", "closed") and mv, f"a closed segment gives a settled state ({store_c.records['photo-id-unf']['est_state']})")
    if store_c.records["photo-id-unf"]["est_state"] == "unfitted":
        check((store_c.records["photo-id-unf"]["lat"], store_c.records["photo-id-unf"]["lon"]) == before, "an unfitted segment leaves the position as the phone put it")
    folder4 = os.path.join(work, "four")
    store_d = fs.PhotoStore(folder4)
    tracks_d = TrackStore(folder4)
    for c in range(3):
        tracks_d.add_walk(clean_track(seg_chunk(c, z=[0.69, 0.0])))
    store_d.save(meta("photo-id-cal", {"v": 1, "sh": SH, "i": 0, "n": N_AT, "r": 9.0}), JPEG)
    reconcile_photos(tracks_d, store_d, DEV, SH)
    rc = store_d.records["photo-id-cal"]
    check(rc["est_state"] == "closed" and isinstance(rc["est_r"], float) and 0 < rc["est_r"] < 30 and rc["acc"] == rc["est_r"],
          f"with a learned step length the closed point has a radius ({rc['est_r']}) and the accuracy column follows it")
    store_d.save(meta("photo-id-over", {"v": 1, "sh": SH, "i": 0, "n": 38400, "r": 9.0}), JPEG)
    reconcile_photos(tracks_d, store_d, DEV, SH)
    ro = store_d.records["photo-id-over"]
    d_end = math.hypot(*wf.to_plane(ro["lat"], ro["lon"], B2[0], B2[1]))
    check(ro["est_state"] == "closed" and d_end < 1.0, f"a photo that claims more steps than the segment has is put at its end ({d_end:.2f} m from the closing fix)")
    # hostile adjust_pos
    check(not store_d.adjust_pos("photo-id-cal", float("nan"), 1, 1, "closed") and not store_d.adjust_pos("photo-id-cal", 24.7, 46.7, 1, "evil")
          and not store_d.adjust_pos("nope", 24.7, 46.7, 1, "closed") and not store_d.adjust_pos("photo-id-cal", 91, 46.7, 1, "closed"),
          "adjust_pos refuses bad numbers, an unknown state and an unknown photo")
    ordinary, _ = store_d.save(meta("photo-id-plain", None), JPEG)
    snap = json.dumps(store_d.records["photo-id-plain"], sort_keys=True)
    check(store_d.adjust_pos("photo-id-plain", 1.0, 1.0, 1.0, "closed") is False and json.dumps(store_d.records["photo-id-plain"], sort_keys=True) == snap,
          "adjust_pos never moves a photo that has no ws")
    other_dev = fs.PhotoStore(os.path.join(work, "five"))
    t5 = TrackStore(os.path.join(work, "five"))
    for c in range(3):
        t5.add_walk(clean_track(dict(seg_chunk(c), id="dev-bbbb-2222")))
    other_dev.save(meta("photo-id-mine"), JPEG)
    check(reconcile_photos(t5, other_dev, DEV, SH) == [] and other_dev.records["photo-id-mine"]["est_state"] == "open",
          "another phone's chunks never move this phone's photo")

    # ---- 6. the map layer follows ----
    lf = os.path.join(work, "layer")
    lyr = fd.open_layer(lf, add=False)
    recs = [dict(store.records["photo-id-ph-step"], est_state="open", lat=la, lon=lo), dict(store.records["photo-id-ph-good"])]
    for r in recs:
        r["photo"] = r.get("photo") or "x.jpg"
    fd.add_records(lyr, recs)
    f0 = {f["photo_id"]: f for f in lyr.getFeatures()}
    check(f0["photo-id-ph-step"]["pos_source"] == "steps" and f0["photo-id-ph-step"]["est_state"] == "open" and f0["photo-id-ph-good"]["pos_source"] in (None, "")
          and abs(f0["photo-id-ph-step"].geometry().asPoint().y() - la) < 1e-9, "the layer has the three new columns, filled for the step photo only")
    n = fd.update_photo_positions(lyr, [store.records["photo-id-ph-step"], store.records["photo-id-ph-good"]])
    f1 = {f["photo_id"]: f for f in lyr.getFeatures()}
    p1 = f1["photo-id-ph-step"].geometry().asPoint()
    check(n == 1 and abs(p1.y() - exp["lat"]) < 1e-9 and abs(p1.x() - exp["lon"]) < 1e-9 and f1["photo-id-ph-step"]["est_state"] == "closed",
          "the feature moved and says closed")
    g0, g1 = f0["photo-id-ph-good"].geometry().asPoint(), f1["photo-id-ph-good"].geometry().asPoint()
    check((g0.x(), g0.y()) == (g1.x(), g1.y()) and f1["photo-id-ph-good"]["accuracy_m"] == f0["photo-id-ph-good"]["accuracy_m"],
          "the photo with a good fix did not move")
    check(fd.update_photo_positions(lyr, [store.records["photo-id-ph-step"]]) == 0, "nothing changes the second time")
    from biruni.field_photos.shift_layer import photo_anchors  # noqa: E402

    from biruni.field_photos.shift_tracks import _day  # noqa: E402

    anchors = photo_anchors(lyr, DEV, _day(T + 30_000))
    check(len(anchors) == 1 and abs(anchors[0]["lat"] - exp["lat"]) > 1e-7, f"only the good-fix photo anchors a gap in a track, the step-placed one does not ({len(anchors)})")

    # ---- 7. the dock's hook, with a stub standing in for the panel ----
    folder6 = os.path.join(work, "six")
    store6 = fs.PhotoStore(folder6)
    tracks6 = TrackStore(folder6)
    lyr6 = fd.open_layer(os.path.join(work, "layer6"), add=False)
    rec6, _ = store6.save(meta("photo-id-hook"), JPEG)
    fd.add_records(lyr6, [rec6])
    stub = types.SimpleNamespace(server=types.SimpleNamespace(store=store6), _tracks=tracks6, _live_layer=lambda: lyr6,
                                 _photo_records={"photo-id-hook": rec6})
    for c in (0, 1):
        tracks6.add_walk(clean_track(seg_chunk(c)))
    check(fd.FieldPhotosDock._reconcile_steps(stub, DEV, SH) == [], "the dock: an open segment moves nothing")
    tracks6.add_walk(clean_track(seg_chunk(2)))
    mv6 = fd.FieldPhotosDock._reconcile_steps(stub, DEV, SH)
    f6 = next(iter(lyr6.getFeatures()))
    check(len(mv6) == 1 and abs(f6.geometry().asPoint().y() - exp["lat"]) < 1e-9 and f6["est_state"] == "closed",
          "the dock: the closing chunk moves the photo on the map")

    # ---- 8. the report caption, the Excel archive ----
    check(cr._format_step_caption({"pos_src": "steps", "est_r": 4.26}) == "Position estimated from steps, radius about 4.3 m",
          "the caption of a step photo with a radius")
    check(cr._format_step_caption({"pos_src": "steps", "est_r": None}) == "Position estimated from steps (radius not calibrated)",
          "the caption without a radius says not calibrated, no figure")
    check(cr._format_step_caption({"est_r": 5}) == "" and cr._format_step_caption({"pos_src": "steps", "est_r": float("nan")}).endswith("not calibrated)"),
          "no caption for an ordinary photo; a bad radius is not shown")
    schema = cap.clean_schema({"id": "t1", "rev": 1, "title": "T", "job": [{"name": "job_no", "label": "Job number", "type": "text"}],
                               "nodes": [{"id": "site", "label": "Site", "req": True, "photos": [1, 5], "q": []}]})
    job = cap.new_job(schema, data={"job_no": "S-1"}, title="Steps", job_id="JSTEPS01")
    pa = os.path.join(work, "pa.jpg")
    pb = os.path.join(work, "pb.jpg")
    for fp in (pa, pb):
        with open(fp, "wb") as fh:
            fh.write(JPEG)
    recs_r = [
        {"id": "photo-id-ra", "photo": pa, "lat": 24.7, "lon": 46.7, "acc": 4.0, "taken": "2026-12-13T10:15:00+03:00", "surveyor": "Sami",
         "pos_src": "steps", "est_r": 4.0, "est_state": "closed", "cap": {"j": job["id"], "k": ":site", "pl": "Site", "ch": []}},
        {"id": "photo-id-rb", "photo": pb, "lat": 24.71, "lon": 46.71, "acc": 3.0, "taken": "2026-12-13T10:16:00+03:00", "surveyor": "Sami",
         "cap": {"j": job["id"], "k": ":site", "pl": "Site", "ch": []}},
    ]
    st = cap.merge_states([{"v": 1, "job": job["id"], "dev": "d1", "by": "Sami", "rev": 2, "t": 2000, "s": job["s"], "inst": {}, "ans": {},
                            "note": {}, "ph": {":site": ["photo-id-ra", "photo-id-rb"]}, "skip": {}, "closed": 2000}], schema)
    model = cr.report_model(job, st, recs_r, folder=work)
    by = {p["id"]: p for p in model["photos"]}
    check("Position estimated from steps, radius about 4.0 m" in by["photo-id-ra"]["caption"] and by["photo-id-ra"]["pos_src"] == "steps"
          and by["photo-id-rb"]["step_caption"] == "" and by["photo-id-rb"]["pos_src"] is None, "the report model captions only the step photo")
    from openpyxl import load_workbook  # noqa: E402

    def photo_sheet(rows, name):
        path = os.path.join(work, name)
        ax.write_job_xlsx(path, job, model, rows, rtl=False)
        wb = load_workbook(path)
        ws = wb[wb.sheetnames[2]]
        return [[c.value for c in r] for r in ws.iter_rows()]

    base = [{"archive_name": "ra.jpg", "path_label": "Site", "lat": 24.7, "lon": 46.7, "acc": 4.0, "time": "t", "orig_sha": "a"},
            {"archive_name": "rb.jpg", "path_label": "Site", "lat": 24.71, "lon": 46.71, "acc": 3.0, "time": "t", "orig_sha": "b"}]
    rows_plain = photo_sheet(base, "plain.xlsx")
    with_steps = [dict(base[0], pos_src="steps", est_r=4.0), dict(base[1])]
    rows_steps = photo_sheet(with_steps, "steps.xlsx")
    uncal = photo_sheet([dict(base[0], pos_src="steps", est_r=None)], "uncal.xlsx")
    check(len(rows_plain[0]) == 13 and "Position source" not in rows_plain[0], "an archive with no step photos has the same 13 columns as before")
    check(len(rows_steps[0]) == 15 and rows_steps[0][:13] == rows_plain[0] and rows_steps[0][13:] == ["Position source", "Estimated error radius (m)"],
          f"with a step photo two columns are appended last ({rows_steps[0][12:]})")
    check(rows_steps[1][13:] == ["Steps (estimated)", 4.0] and rows_steps[2][13:] == ["", ""] or rows_steps[2][13:] == [None, None],
          "the step photo says so with its radius; the others are empty")
    check(uncal[1][13:] == ["Steps (estimated)", "not calibrated"], "a step photo whose phone gave no radius says not calibrated")
finally:
    shutil.rmtree(work, ignore_errors=True)
    qapp.exitQgis()

print("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS), flush=True)
os._exit(1 if FAILS else 0)
