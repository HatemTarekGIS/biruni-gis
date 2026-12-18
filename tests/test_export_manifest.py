r"""The office side of the export set manifest (export_manifest.py, bundle.import_bundle, the dock's import):

- clean() accepts a good manifest and refuses every malformed, oversized, non-finite or inconsistent one;
- take() records a manifest under <folder>\exports, checks the sender and the part against the file's own index,
  caps and prunes the state, and never touches a file that is not its own;
- import_bundle reads the manifest out of a part before any item is saved, does not count it as a photo, and reports the
  set: which parts arrived, which are missing, how many items are at the office, how many the phone could not read;
- a manifest posted over the live link (PhotoStore.save) is refused like any item that is not a photo;
- the dock's import adds the set lines for the office and counts a set that came as several files once.

No browser: the parts are built with handover.seal and bundle.pack_one the way the phone page does.

Run:  engine\bin\python-qgis.bat tests\test_export_manifest.py
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import bundle, export_manifest as xm, handover, server  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


NOW = int(time.time() * 1000)
SET = "abcdefgh1234"
DEV = "devaaaaaaaaaa01"
JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


def jpg(k):
    return JPG + bytes([k, k + 1, k + 2]) + b"\xff\xd9"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def doc(**kw):
    d = {"v": 1, "set": SET, "part": [1, 2], "made": NOW, "dev": DEV,
         "items": [["photo-aaaaaaaa", sha(b"a"), 1200, 1], ["photo-bbbbbbbb", sha(b"b"), 1300, 2]],
         "left": [["photo-cccccccc", "read"]]}
    d.update(kw)
    return d


def pl(d):
    return b"BXM1" + json.dumps(d, allow_nan=True).encode("utf-8")


print("=== Export set manifest, office side ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_xm_")
try:
    # ---- 1. clean(): what it accepts and what it refuses -----------------------------------------------------
    got = xm.clean(pl(doc()))
    check(got is not None and got["set"] == SET and got["part"] == [1, 2] and len(got["items"]) == 2
          and got["left"] == [["photo-cccccccc", "read"]] and got["dev"] == DEV, f"a good manifest is accepted ({got and got['set']})")
    check(xm.clean(bytearray(pl(doc()))) is not None, "a bytearray payload is accepted too")
    check(xm.clean(pl(doc(left=[], dev=""))) is not None, "no left rows and no device id are fine")
    d0 = doc()
    del d0["left"], d0["dev"]
    check(xm.clean(pl(d0)) is not None, "left and dev are optional")

    def bad(label, payload):
        check(xm.clean(payload) is None, f"refused: {label}")

    bad("not bytes", pl(doc()).decode("utf-8"))
    bad("no BXM1 magic", b"BXM2" + json.dumps(doc()).encode())
    bad("empty after the magic", b"BXM1")
    bad("not JSON", b"BXM1{nope")
    bad("not UTF-8", b"BXM1\xff\xfe{}")
    bad("a list, not an object", b"BXM1[1,2]")
    bad("deeply nested", b"BXM1" + b"[" * 200000)
    big = pl(doc()) + b" " * (xm.MAX_PAYLOAD)
    bad("over 1 MiB", big)
    bad("an unknown key", pl(doc(extra=1)))
    d1 = doc()
    del d1["items"]
    bad("a missing key", pl(d1))
    bad("version 2", pl(doc(v=2)))
    bad("version as text", pl(doc(v="1")))
    bad("version true", pl(doc(v=True)))
    for s in ("ABCDEFGH1234", "short", "x" * 17, "abc-defgh123", "", 5, None):
        bad(f"set id {s!r}", pl(doc(set=s)))
    for p in ([0, 2], [3, 2], [1, 65], [1, 0], [1], [1, 2, 3], "1/2", [1.5, 2], [True, 2], [None, 2]):
        bad(f"part {p!r}", pl(doc(part=p)))
    check(xm.clean(pl(doc(part=[64, 64], items=[["photo-aaaaaaaa", sha(b"a"), 5, 64]]))) is not None, "part 64 of 64 is the limit")
    for m in (float("nan"), float("inf"), -float("inf"), True, "now", None, 0, 1000, NOW + 10 * 86400000):
        bad(f"made {m!r}", pl(doc(made=m)))
    for dv in (5, "x" * 65, "bad dev!", "short"):
        bad(f"dev {dv!r}", pl(doc(dev=dv)))
    bad("no items", pl(doc(items=[])))
    bad("items not a list", pl(doc(items="x")))
    many = [[f"photo-{i:08d}", sha(b"x"), 10, 1] for i in range(xm.MAX_ITEMS + 1)]
    bad("5,001 items", pl(doc(part=[1, 1], items=many)))
    check(xm.clean(pl(doc(part=[1, 1], items=many[:xm.MAX_ITEMS], left=[]))) is not None, "5,000 items are the limit")
    row = ["photo-aaaaaaaa", sha(b"a"), 1200, 1]
    for label, r in (("3 columns", row[:3]), ("5 columns", row + [1]), ("not a list", "photo-aaaaaaaa"),
                     ("a bad id", ["a b", row[1], 10, 1]), ("a short id", ["abc", row[1], 10, 1]),
                     ("an id with a slash", ["photo/../x1", row[1], 10, 1]), ("a long id", ["x" * 65, row[1], 10, 1]),
                     ("an id that is a number", [12345678, row[1], 10, 1]),
                     ("an uppercase sha", [row[0], row[1].upper(), 10, 1]), ("a short sha", [row[0], "ab", 10, 1]),
                     ("size 0", [row[0], row[1], 0, 1]), ("a negative size", [row[0], row[1], -5, 1]),
                     ("a huge size", [row[0], row[1], bundle.MAX_ITEM_BYTES + 1, 1]),
                     ("a fractional size", [row[0], row[1], 10.5, 1]), ("a size as text", [row[0], row[1], "10", 1]),
                     ("a NaN size", [row[0], row[1], float("nan"), 1]), ("a boolean size", [row[0], row[1], True, 1]),
                     ("a row part over n", [row[0], row[1], 10, 3]), ("a row part 0", [row[0], row[1], 10, 0])):
        bad(f"an items row with {label}", pl(doc(items=[r])))
    bad("a repeated item id", pl(doc(items=[row, list(row)])))
    check(xm.clean(pl(doc(items=[[row[0], row[1], 10.0, 1]]))) is not None, "a whole-number float size is read as that integer")
    bad("501 left rows", pl(doc(left=[[f"left-{i:08d}", "read"] for i in range(501)])))
    check(xm.clean(pl(doc(left=[[f"left-{i:08d}", "seal"] for i in range(500)]))) is not None, "500 left rows are the limit")
    for label, r in (("a bad reason", ["photo-cccccccc", "other"]), ("no reason", ["photo-cccccccc"]),
                     ("a bad id", ["no", "read"]), ("an id that is also an item", [row[0], "read"]),
                     ("a number reason", ["photo-cccccccc", 1])):
        bad(f"a left row with {label}", pl(doc(left=[r])))
    bad("a repeated left id", pl(doc(left=[["photo-cccccccc", "read"], ["photo-cccccccc", "seal"]])))
    for k in ("items", "left"):
        bad(f"{k} as an object", pl(doc(**{k: {"a": 1}})))

    # ---- 2. a store, three photos, two parts ------------------------------------------------------------------
    hk = handover.HandoverKey(os.path.join(work, "cert"))
    ids = ["photo-aaaaaaaa", "photo-bbbbbbbb", "photo-cccccccc"]

    def sealed_photo(i, k):
        meta = {"id": ids[i], "lat": 30.04 + k / 1e4, "lon": 31.23, "acc": 4.0, "t": NOW - 5000 * (k + 1),
                "device_id": DEV, "by": "Tester"}
        return handover.seal(hk.public, meta, jpg(k))

    photos = [sealed_photo(0, 1), sealed_photo(1, 2), sealed_photo(2, 3)]
    shas = [sha(p) for p in photos]
    sizes = [len(p) for p in photos]

    def man_doc(part, n=2, rows=None, left=None, set_id=SET, **kw):
        rows = rows if rows is not None else [[ids[0], shas[0], sizes[0], 1], [ids[1], shas[1], sizes[1], 1],
                                              [ids[2], shas[2], sizes[2], 2]]
        d = {"v": 1, "set": set_id, "part": [part, n], "made": NOW, "dev": DEV, "items": rows,
             "left": left if left is not None else [["photo-leftleft", "read"]]}
        d.update(kw)
        return d

    def sealed_man(d, **meta_kw):
        meta = {"id": "xm-" + d["set"], "t": NOW, "device_id": DEV, "by": "Tester", "xm": 1}
        meta.update(meta_kw)
        return handover.seal(hk.public, meta, pl(d)), meta["id"]

    def part_file(part_items, d):
        man, mid = sealed_man(d)
        return bundle.pack_one([(mid, man, 0)] + [(ids[i], photos[i], 0) for i in part_items])

    part1 = part_file([0, 1], man_doc(1))
    part2 = part_file([2], man_doc(2))

    store = server.PhotoStore(os.path.join(work, "store"))
    folder = store.folder
    res1 = bundle.import_bundle(part1, store, hk)
    s1 = (res1["sets"] or [{}])[0]
    check(res1["total"] == 2 and res1["imported"] == 2 and res1["refused"] == [] and "xm-" + SET not in store.records,
          f"the manifest is not counted as a photo and is never saved as one ({res1['total']}, {res1['imported']})")
    check(s1.get("set") == SET and s1.get("seen") == [1] and s1.get("parts") == 2 and s1.get("missing") == [2]
          and s1.get("items") == 3 and s1.get("here") == 2 and s1.get("left") == 1 and s1.get("dev") == DEV
          and s1.get("by") == "Tester",
          f"part 1 alone: part 2 is missing, 2 of 3 items are here, 1 unreadable ({s1})")
    check(os.path.isfile(os.path.join(folder, "exports", f"{DEV}-{SET}.json")), "the state is one file under <folder>\\exports")
    with open(os.path.join(folder, "exports", f"{DEV}-{SET}.json"), "rb") as f:
        raw_state = f.read()
    check(raw_state.startswith(b'{"kind":"biruni-xm"') and len(raw_state) < xm.MAX_STATE_BYTES,
          "the state starts with its marker and is far under its cap")

    res2 = bundle.import_bundle(part2, store, hk)
    s2 = (res2["sets"] or [{}])[0]
    check(res2["total"] == 1 and res2["imported"] == 1 and s2.get("seen") == [1, 2] and s2.get("missing") == []
          and s2.get("here") == 3 and s2.get("items") == 3,
          f"part 2 completes the set: nothing missing, 3 of 3 here ({s2})")
    again = bundle.import_bundle(part1, store, hk)
    check(again["imported"] == 0 and again["skipped"] == 2 and again["sets"][0]["seen"] == [1, 2],
          "importing a part again changes nothing (the same parts are still the only ones seen)")
    check(xm.status(store, folder, [SET]) == [s2] and xm.status(store, folder, ["zzzzzzzz9999"]) == []
          and xm.status(store, folder, []) == [] and xm.status(store, folder, ["BAD ID", 5, None]) == []
          and xm.status(store, os.path.join(work, "no-such-folder"), [SET]) == [],
          "status() answers for known sets and gives [] for unknown, bad or empty asks and a missing folder")

    # the same helper decides "already here" in both places
    st_ids = xm.state_id_set(store)
    check(all(xm.present(store, i, st_ids) for i in ids) and not xm.present(store, "photo-zzzzzzzz", st_ids),
          "present() says an imported photo is here and an unknown id is not")

    # ---- 3. a hostile or damaged manifest never reaches the disk ---------------------------------------------
    store2 = server.PhotoStore(os.path.join(work, "store2"))
    before = set(os.listdir(store2.folder))

    def refuse_in_file(label, man_blob, man_id, items=(0, 1), expect_unverified=True):
        data = bundle.pack_one([(man_id, man_blob, 0)] + [(ids[i], photos[i], 0) for i in items])
        r = bundle.import_bundle(data, store2, hk)
        ok = (r["imported"] == len(items) and r["total"] == len(items) and r["refused"] == []
              and [s.get("unverified") for s in r["sets"]] == [True] and not os.path.isdir(os.path.join(store2.folder, "exports")))
        check(ok, f"{label}: the photos still import, the set is reported as unverified, nothing is written ({r['sets']})")
        for i in items:   # forget the photos so the next case imports them again
            rec = store2.records.pop(ids[i], None)
            if rec and rec.get("photo") and os.path.isfile(rec["photo"]):
                os.remove(rec["photo"])
        return r

    wrong_rows = man_doc(1, rows=[[ids[0], shas[0], sizes[0], 1], [ids[1], "f" * 64, sizes[1], 1], [ids[2], shas[2], sizes[2], 2]])
    m, mid = sealed_man(wrong_rows)
    refuse_in_file("a part whose rows disagree with the file's own index", m, mid)
    not_all = man_doc(1, rows=[[ids[0], shas[0], sizes[0], 1], [ids[2], shas[2], sizes[2], 2]])
    m, mid = sealed_man(not_all)
    refuse_in_file("a part whose rows leave out an item the file holds", m, mid)
    odd = handover.seal(hk.public, {"id": "xm-" + SET, "t": NOW, "xm": 1, "device_id": DEV}, pl(man_doc(1, set_id="zyxwvuts9876")))
    refuse_in_file("a manifest whose sealed id is not its set's", odd, "xm-" + SET)
    m, mid = sealed_man(man_doc(1), xm=0)
    refuse_in_file("a manifest without xm:1 in its meta", m, mid)
    m, mid = sealed_man(man_doc(1), device_id="not the same device")
    refuse_in_file("a device id that is not a device id", m, mid)
    m, mid = sealed_man(man_doc(1), device_id="devbbbbbbbbbb02")
    refuse_in_file("a device id that disagrees with the one inside", m, mid)
    garbage = handover.seal(hk.public, {"id": "xm-" + SET, "t": NOW, "xm": 1, "device_id": DEV}, b"BXM1" + b"{" * 5000)
    refuse_in_file("a malformed payload", garbage, "xm-" + SET)
    two_in_one = bundle.pack_one([("xm-" + SET, sealed_man(man_doc(1))[0], 0), ("xm-zyxwvuts9876", sealed_man(man_doc(1, set_id="zyxwvuts9876"))[0], 0),
                                  (ids[0], photos[0], 0), (ids[1], photos[1], 0)])
    r = bundle.import_bundle(two_in_one, store2, hk)
    check(r["imported"] == 2 and r["total"] == 2 and [s.get("unverified") for s in r["sets"]].count(True) == 1
          and len(r["sets"]) == 2, f"two manifests in one file: the first is read, the second is not believed ({r['sets']})")
    shutil.rmtree(os.path.join(store2.folder, "exports"), ignore_errors=True)

    # a blocked device's manifest is not trusted either
    store3 = server.PhotoStore(os.path.join(work, "store3"))
    store3.block_device(DEV, "test")
    m, mid = sealed_man(man_doc(1, rows=[[ids[0], shas[0], sizes[0], 1]]), )
    got = xm.take(store3, {"id": mid, "xm": 1, "device_id": DEV, "by": "T", "t": NOW}, pl(man_doc(1, rows=[[ids[0], shas[0], sizes[0], 1]])), store3.folder)
    check(got.get("taken") is False and got.get("why") == "unverified" and not os.path.isdir(os.path.join(store3.folder, "exports")),
          f"take() refuses a blocked device and writes nothing ({got})")

    # another list under a set id already on file: the first stays
    store4 = server.PhotoStore(os.path.join(work, "store4"))
    meta = {"id": "xm-" + SET, "xm": 1, "device_id": DEV, "by": "T", "t": NOW}
    a = xm.take(store4, meta, pl(man_doc(1)), store4.folder)
    b = xm.take(store4, meta, pl(man_doc(2, rows=[[ids[0], shas[0], sizes[0], 2]], left=[])), store4.folder)
    c = xm.take(store4, meta, pl(man_doc(2)), store4.folder)
    check(a.get("taken") and b.get("taken") is False and b.get("why") == "conflict" and c.get("taken"),
          f"a second part with another item list is a conflict; the matching one is taken ({b.get('why')})")
    check(xm.status(store4, store4.folder, [SET])[0]["seen"] == [1, 2], "the conflicting part was not recorded")
    n_other = man_doc(1, n=3)
    d = xm.take(store4, meta, pl(n_other), store4.folder)
    check(d.get("taken") is False, "a part count that disagrees with the first one is refused too")

    # a full disk: nothing written
    class NoRoom(server.PhotoStore):
        def has_room(self, need):
            return False

    store5 = NoRoom(os.path.join(work, "store5"))
    got = xm.take(store5, meta, pl(man_doc(1)), store5.folder)
    check(got.get("why") == "space" and not os.path.isdir(os.path.join(store5.folder, "exports")),
          f"no room on the disk: the manifest is not written ({got})")

    # ---- 4. caps and pruning ----------------------------------------------------------------------------------
    store6 = server.PhotoStore(os.path.join(work, "store6"))
    exp = os.path.join(store6.folder, "exports")
    keep_cap = (xm.MAX_SETS_PER_DEVICE, xm.MAX_FILES)
    xm.MAX_SETS_PER_DEVICE, xm.MAX_FILES = 3, 5
    try:
        base = time.time() - 10000
        os.makedirs(exp, exist_ok=True)
        foreign = os.path.join(exp, "report-final2024.json")     # looks like a state file's name, is not one
        with open(foreign, "w", encoding="utf-8") as f:
            f.write('{"hello": 1}')
        os.utime(foreign, (base - 500, base - 500))

        def put_set(dev, n, set_id):
            md = {"id": "xm-" + set_id, "xm": 1, "device_id": dev, "by": "T", "t": NOW}
            r = xm.take(store6, md, pl(man_doc(1, n=1, rows=[[ids[0], shas[0], sizes[0], 1]], left=[], set_id=set_id, dev=dev)), store6.folder)
            p = os.path.join(exp, f"{dev}-{set_id}.json")
            if os.path.isfile(p):
                os.utime(p, (base + put_set.k, base + put_set.k))
            put_set.k += 1
            return r

        put_set.k = 0
        for i in range(5):
            put_set("devaaaaaaaaaa01", 1, f"seta0000{i}xx")
        names = sorted(os.listdir(exp))
        mine = [n for n in names if n.startswith("devaaaaaaaaaa01-")]
        check(len(mine) == 3 and mine == [f"devaaaaaaaaaa01-seta0000{i}xx.json" for i in (2, 3, 4)],
              f"one device keeps its newest 3 sets, the oldest are pruned ({mine})")
        check(os.path.isfile(foreign), "a file that only looks like a state file is never pruned")
        for dv in ("devbbbbbbbbbb02", "devcccccccccc03"):
            for i in range(2):
                put_set(dv, 1, f"set{dv[3]}0000{i}xx")
        names = [n for n in os.listdir(exp) if n != "report-final2024.json"]
        check(len(names) <= 5, f"the folder keeps at most the total cap of files ({len(names)})")
        check("devaaaaaaaaaa01-seta00002xx.json" not in names and "devcccccccccc03-setc00001xx.json" in names,
              "the oldest files across devices went first, the newest stayed")
        check(not any(n.endswith(".part") for n in os.listdir(exp)), "no half-written file is left behind")
    finally:
        xm.MAX_SETS_PER_DEVICE, xm.MAX_FILES = keep_cap

    # ---- 5. a manifest over the live link stays refused --------------------------------------------------------
    store7 = server.PhotoStore(os.path.join(work, "store7"))
    err = ""
    try:
        store7.save({"id": "xm-" + SET, "xm": 1, "device_id": DEV, "by": "T", "t": NOW, "lat": 1, "lon": 2}, pl(man_doc(1)))
    except ValueError as e:
        err = str(e)
    check(err == "not a photo" and not os.path.isdir(os.path.join(store7.folder, "exports")) and not store7.records,
          f"PhotoStore.save refuses a manifest as 'not a photo' and writes no state ({err!r})")

    # ---- 6. the dock's import: one set from several files, the lines for the office ------------------------------
    from biruni.field_photos import dock as fd  # noqa: E402

    store8 = server.PhotoStore(os.path.join(work, "store8"))
    p1, p2 = os.path.join(work, "p1.bfx"), os.path.join(work, "p2.bfx")
    with open(p1, "wb") as f:
        f.write(part1)
    with open(p2, "wb") as f:
        f.write(part2)
    bad_part = os.path.join(work, "p3.bfx")
    with open(bad_part, "wb") as f:
        f.write(bundle.pack_one([("xm-" + SET, handover.seal(hk.public, {"id": "xm-" + SET, "t": NOW, "xm": 1, "device_id": DEV}, b"BXM1{{"), 0),
                                 ("photo-dddddddd", handover.seal(hk.public, {"id": "photo-dddddddd", "lat": 30.0, "lon": 31.0, "t": NOW - 1000}, jpg(9)), 0)]))
    said, boxes = [], []

    class FakeBox:
        @staticmethod
        def warning(parent, title, text):
            boxes.append(text)

    fake = types.SimpleNamespace(server=types.SimpleNamespace(store=store8, handover=hk), _on_photos=lambda r: None,
                                 _refresh_jobs_views=lambda: None, _show_team=lambda **k: None,
                                 _active_folder=lambda: work, _say=lambda m, k, s: said.append(m))
    fake.import_bundle_files = lambda paths: fd.FieldPhotosDock.import_bundle_files(fake, paths)
    res = fd.FieldPhotosDock.import_bundle_files(fake, [p1])
    check(res["imported"] == 2 and len(res["sets"]) == 1 and res["sets"][0]["missing"] == [2] and res["sets_unverified"] == 0,
          f"the dock's import returns the set after one of two files ({res['sets']})")
    res = fd.FieldPhotosDock.import_bundle_files(fake, [p2, bad_part])
    check(res["imported"] == 2 and len(res["sets"]) == 1 and res["sets"][0]["missing"] == [] and res["sets"][0]["seen"] == [1, 2]
          and res["sets_unverified"] == 1 and res["total"] == 2,
          f"two files at once: the set counted once (complete), the damaged manifest counted as unverified ({res['sets']}, {res['sets_unverified']})")

    from biruni.field_photos import dock as fdock

    orig = (fdock.QFileDialog.getOpenFileNames, fdock.QMessageBox)
    store9 = server.PhotoStore(os.path.join(work, "store9"))
    fake.server.store = store9
    fdock.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([p1], ""))
    fdock.QMessageBox = FakeBox
    try:
        fd.FieldPhotosDock._import_bundle_dialog(fake)
        msg_missing = boxes[-1] if boxes else ""
        check("Export set from Tester: 1 of 2 file(s) imported; 2 of 3 items are now at the office." in msg_missing
              and "Still missing: part(s) 2." in msg_missing and "1 item(s) could not be read on the phone and are not in the file." in msg_missing,
              f"the dialog says what is missing and what the phone could not read ({msg_missing!r})")
        boxes.clear()
        fdock.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([p2], ""))
        fd.FieldPhotosDock._import_bundle_dialog(fake)
        check("2 of 2 file(s) imported; 3 of 3 items are now at the office." in said[-1] + (boxes[-1] if boxes else ""),
              f"the second file completes the set in the line ({said[-1]!r})")
        fdock.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([bad_part], ""))
        boxes.clear()
        fd.FieldPhotosDock._import_bundle_dialog(fake)
        check(boxes and "The set list could not be verified." in boxes[-1], f"an unverified manifest is said so ({boxes[-1:] })")
    finally:
        fdock.QFileDialog.getOpenFileNames, fdock.QMessageBox = orig

    # ---- 7. the import stays as it was for a file with no manifest ------------------------------------------------
    plain = bundle.pack_one([(ids[0], photos[0], 0), (ids[1], photos[1], 0)])
    store10 = server.PhotoStore(os.path.join(work, "store10"))
    r = bundle.import_bundle(plain, store10, hk)
    check(r["total"] == 2 and r["imported"] == 2 and r["sets"] == [] and not os.path.isdir(os.path.join(store10.folder, "exports")),
          f"a file with no manifest imports as before and leaves no state ({r['sets']})")

finally:
    shutil.rmtree(work, ignore_errors=True)

print()
if failures:
    print(f"{len(failures)} FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("ALL PASS")
