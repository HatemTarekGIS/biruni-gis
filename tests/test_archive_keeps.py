r"""The office archive never loses what is already in it (review 12-24: L04-01, L04-02, L03-16, L04-04, L04-05).

  1. two jobs of one number and title: each has its own folder, workbook, report, index row and Drive copy;
     an archive from before the marker stays in place with its owner; a different photo is never overwritten
  2. an index that is damaged, open in Excel or rearranged by the user is never replaced; the user's sheets, columns
     and notes stay
  3. an original damaged after it was received does not replace the good copy
  4. photos and answers of a removed repeat item are in the report, the workbook and the archive, marked as removed
  5. characters a workbook cannot hold do not stop the archive

Run:  engine\bin\python-qgis.bat tests\test_archive_keeps.py
"""
import hashlib
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from openpyxl import Workbook, load_workbook  # noqa: E402
from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.field_photos import archive as arch  # noqa: E402
from biruni.field_photos import archive_drive as ad  # noqa: E402
from biruni.field_photos import archive_search as asearch  # noqa: E402
from biruni.field_photos import archive_xlsx as ax  # noqa: E402
from biruni.field_photos import capture  # noqa: E402
from biruni.field_photos import capture_report as cr  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from biruni.field_photos.capture_progress import ProgressDialog  # noqa: E402

failures = []
MARKERS = (".biruni-job.json", ".biruni-files.json")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def jpeg(n):
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(QColor(n * 37 % 256, n * 91 % 256, n * 53 % 256))
    img.setPixelColor(n % 64, n // 64 % 48, QColor("white"))
    fd, p = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    img.save(p, "JPG", 90)
    with open(p, "rb") as f:
        data = f.read()
    os.remove(p)
    return data + b"%d" % n


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    with open(path, "rb") as f:
        return f.read()


def content(folder):
    """{hash: [relative names]} of every picture below a folder"""
    out = {}
    for d, _s, names in os.walk(folder):
        for n in names:
            if n.endswith(".jpg"):
                out.setdefault(sha(read(os.path.join(d, n))), []).append(os.path.relpath(os.path.join(d, n), folder))
    return out


SCHEMA = {
    "biruni_capture": 1, "id": "visit", "rev": 1, "title": "Visit",
    "job": [{"name": "job_no", "label": "No", "type": "text"}, {"name": "client", "label": "Client", "type": "text"}],
    "nodes": [
        {"id": "front", "label": "Front", "photos": [0, 9], "q": [{"name": "memo", "label": "Memo", "type": "text"}]},
        {"id": "wall1", "label": "North elevation wall A", "photos": [0, 9]},
        {"id": "sect", "label": "Walls", "photos": [0, 0], "nodes": [
            {"id": "w1", "label": "North elevation part one", "photos": [0, 9]},
            {"id": "w2", "label": "North elevation part two", "photos": [0, 9]}]},
        {"id": "bld", "label": "Building", "repeat": {"min": 0, "max": 9}, "photos": [0, 9],
         "q": [{"name": "use", "label": "Use", "type": "text"}],
         "nodes": [{"id": "door", "label": "Door", "photos": [0, 9]}]},
    ],
}
work = tempfile.mkdtemp(prefix="biruni_keeps_")
count = [0]


class Office:
    def __init__(self, name):
        self.store = fs.PhotoStore(os.path.join(work, name))
        self.jobs = self.store.jobs
        self.root = os.path.join(work, name + "-archive")

    def job(self, jid, title="Ahmed", no="B-1", **data):
        data = dict({"job_no": no, "client": "C " + jid}, **data)
        return self.jobs.create(SCHEMA, data=data, title=title, job_id=jid)

    def photo(self, jid, k=":front", ch=(), pl="Front", **more):
        count[0] += 1
        data = jpeg(count[0])
        pid = f"photo-{count[0]:04d}"
        rec, _ = self.store.save(dict({"id": pid, "lat": 24.7, "lon": 46.6, "acc": 3,
                                      "t": 1763620000000 + count[0] * 1000,
                                       "surveyor": "S", "by": "S", "device_id": "dev_0001",
                                       "cap": {"j": jid, "k": k, "pl": pl, "ch": list(ch)}}, **more), data)
        return pid, sha(data), rec

    def build(self, jid, **kw):
        kw.setdefault("records", list(self.store.records.values()))
        return arch.build_job_archive(self.jobs, jid, archive_root=self.root, ledger=self.store.ledger, **kw)

    @property
    def index(self):
        return os.path.join(self.root, arch.INDEX_FILENAME)


def legacy(root):
    """The archive as versions before the marker left it."""
    for d, _s, names in os.walk(root):
        for n in names:
            if n in MARKERS:
                os.remove(os.path.join(d, n))


try:
    i18n.init("en_US")

    # ---- 1. two jobs of one name ------------------------------------------------------------------------------------
    o = Office("two")
    o.job("JOBAAAA1")
    o.job("JOBBBBB2")
    p1, h1, _r = o.photo("JOBAAAA1")
    p2, h2, _r = o.photo("JOBBBBB2")
    r1 = o.build("JOBAAAA1")
    r2 = o.build("JOBBBBB2")
    check(os.path.isfile(r1["photos"][0]["archive_path"]) and sha(read(r1["photos"][0]["archive_path"])) == h1,
          "the first job's archived photo is still its own after a job of the same name was archived")
    check(sha(read(r2["photos"][0]["archive_path"])) == h2, "... and the second job has its own")
    check(r1["job_dir"] != r2["job_dir"] and r1["pdf_path"] != r2["pdf_path"] and r1["xlsx_path"] != r2["xlsx_path"],
          f"each job has its own folder: {os.path.basename(r1['job_dir'])!r}, {os.path.basename(r2['job_dir'])!r}")
    rows = ax.read_global_index(o.index)
    check(sorted(r["job_id"] for r in rows) == ["JOBAAAA1", "JOBBBBB2"],
          f"the index has a row for each: {[r['job_id'] for r in rows]}")
    folders = {r["job_id"]: r["folder"] for r in rows}
    check(len(set(folders.values())) == 2, "... and each row opens its own folder")
    again1, again2 = o.build("JOBAAAA1"), o.build("JOBBBBB2")
    check(again1["job_dir"] == r1["job_dir"] and again2["job_dir"] == r2["job_dir"]
          and again1["copied_count"] == again2["copied_count"] == 0, "a second build of both changes nothing")
    check(len([n for n in os.listdir(o.root) if os.path.isdir(os.path.join(o.root, n))]) == 2, "no third folder")

    # an archive from before the marker
    for proof in ("workbook", "index", "photos"):
        o = Office("old-" + proof)
        o.job("JOBAAAA1")
        p1, h1, _r = o.photo("JOBAAAA1")
        first = o.build("JOBAAAA1")
        legacy(o.root)
        if proof != "workbook":
            with open(first["xlsx_path"], "wb") as f:
                f.write(b"broken")
        if proof == "photos":
            os.remove(o.index)
        before = content(o.root)
        o.job("JOBBBBB2")
        p2, h2, _r = o.photo("JOBBBBB2")
        if proof != "photos":                 # the newcomer first: it must not take the folder
            r2 = o.build("JOBBBBB2")
            check(r2["job_dir"] != first["job_dir"], f"old archive ({proof}): another job does not move into it")
        r1 = o.build("JOBAAAA1")
        now = content(first["job_dir"])
        check(r1["job_dir"] == first["job_dir"] and r1["copied_count"] == 0
              and now[h1] == [os.path.relpath(p, os.path.basename(first["job_dir"])) for p in before[h1]],
              f"old archive ({proof}): the owner goes on in the same folder with the same files")
        r2 = o.build("JOBBBBB2")
        check(r2["job_dir"] != first["job_dir"] and h2 not in content(first["job_dir"]),
              f"old archive ({proof}): the other job is beside it")

    # a folder of the user's with that very name
    o = Office("foreign")
    o.job("JOBAAAA1")
    o.photo("JOBAAAA1")
    mine = os.path.join(o.root, "B-1 - Ahmed")
    os.makedirs(os.path.join(mine, "01 Front"))
    for rel in ("B-1.pdf", "B-1.xlsx", os.path.join("01 Front", "B-1_Front_01.jpg")):
        with open(os.path.join(mine, rel), "wb") as f:
            f.write(b"the user's " + rel.encode())
    r = o.build("JOBAAAA1")
    check(r["job_dir"] != mine and all(read(os.path.join(mine, rel)) == b"the user's " + rel.encode() for rel in (
        "B-1.pdf", "B-1.xlsx", os.path.join("01 Front", "B-1_Front_01.jpg"))),
        "files of the user's are never overwritten")

    # inside one job
    o = Office("inside")
    o.job("JOBAAAA1")
    ids = {}
    for k, pl in ((":w1", "a"), (":w2", "b"), (":w1", "a"), (":w2", "b")):
        pid, h, _r = o.photo("JOBAAAA1", k, pl=pl)
        ids[pid] = h
    r = o.build("JOBAAAA1")
    check(set(content(r["job_dir"])) == set(ids.values()), f"two items whose names begin alike keep all their photos "
          f"({len(content(r['job_dir']))} of 4)")
    names = {p["id"]: p["archive_name"] for p in r["photos"]}
    legacy(o.root)
    back = o.build("JOBAAAA1", records=list(reversed(list(o.store.records.values()))))
    check({p["id"]: p["archive_name"] for p in back["photos"]} == names and back["copied_count"] == 0,
          "a photo keeps its file when the photos come in another order")
    one = back["photos"][0]
    with open(one["archive_path"], "wb") as f:
        f.write(b"somebody's work on this picture")
    r = o.build("JOBAAAA1")
    check(read(one["archive_path"]) == b"somebody's work on this picture"
          and ids[one["id"]] in content(r["job_dir"]),
          "a file changed by somebody is kept, and the photo is there again")

    # a preview is not a copy of the photo
    pid, h, rec = o.photo("JOBAAAA1", preview=True)
    r = o.build("JOBAAAA1")
    check(not (o.store.ledger.get(pid) or {}).get("places", {}).get("archive"),
          "a preview in the archive does not count as an archived photo")

    # Google Drive: two projects, two archives, one Drive folder
    drive = os.path.join(work, "drive")
    for fmt in ("folder", "zip", "aes"):
        target = os.path.join(drive, fmt)
        out = {}
        for jid in ("JOBAAAA1", "JOBBBBB2"):
            o = Office(f"drive-{fmt}-{jid}")
            o.job(jid)
            _p, h, _r = o.photo(jid)
            res = o.build(jid)
            d = [ad.archive_job_to_drive(o.jobs, jid, res, target=target, fmt=fmt, level="original",
                                         ledger=o.store.ledger, password="pw") for _n in range(2)]
            out[jid] = (d[0]["target_path"], h, sha(read(d[0]["target_path"])) if fmt != "folder" else "",
                        d[1]["target_path"] == d[0]["target_path"] and d[1]["written"] == 0)
        a, b = out.values()
        kept = (sha(read(a[0])) == a[2]) if fmt != "folder" else (a[1] in content(a[0]) and b[1] not in content(a[0]))
        check(a[0] != b[0] and kept and a[3] and b[3],
              f"Drive, {fmt}: each job has its own copy, and it stays the same next time")
    real, dst = ad._write_atomic, os.path.join(work, "older.bin")
    with open(dst, "wb") as f:
        f.write(b"older copy")

    def full_disk(_src, _dst):
        raise OSError("disk full")

    ad._write_atomic = full_disk
    ok = ad._put_verified(dst, dst, "0" * 64)
    ad._write_atomic = real
    check(not ok and os.path.isfile(dst), "a Drive write that fails leaves the older copy")

    # ---- 2. the index -----------------------------------------------------------------------------------------------
    o = Office("index")
    for i, jid in enumerate(("JOBAAAA1", "JOBBBBB2", "JOBCCCC3")):
        o.job(jid, title=f"T{i}", no=f"N-{i}")
        o.photo(jid)
        o.build(jid)
    good = read(o.index)

    def jobs_in(path):
        return sorted(r["job_id"] for r in ax.read_global_index(path))

    with open(o.index, "wb") as f:              # half synced
        f.write(good[:len(good) // 2])
    r = o.build("JOBAAAA1")
    check(read(o.index) == good[:len(good) // 2], "a damaged index is not replaced")
    check(jobs_in(o.index) == ["JOBAAAA1", "JOBBBBB2", "JOBCCCC3"],
          f"... and the search still finds every job: {jobs_in(o.index)}")
    notes = getattr(arch, "archive_notes", lambda _r: [])(r)
    check(any(w and "could not be read" in t for t, w in notes), f"... and the office is told: {notes}")
    with open(o.index, "wb") as f:              # it came back
        f.write(good)
    r = o.build("JOBBBBB2")
    check(jobs_in(o.index) == ["JOBAAAA1", "JOBBBBB2", "JOBCCCC3"] and len([n for n in os.listdir(o.root)
          if n.endswith(".xlsx")]) == 1,
          f"a repaired index takes the waiting rows: {[n for n in os.listdir(o.root) if n.endswith('.xlsx')]}")

    # the user's own work in the file
    wb = load_workbook(o.index)
    ws = wb.active
    ws.insert_cols(1)
    ws.insert_cols(5)
    ws.insert_rows(1, 2)
    ws["A1"] = "Archive of our office"
    ws["A3"], ws["E3"] = "My notes", "Paid"
    for row in range(4, 7):
        ws.cell(row, 1, f"note {ws.cell(row, 13).value}")
        ws.cell(row, 5, row * 100)
    extra = wb.create_sheet("Contacts", 0)
    extra["A1"], extra["A2"] = "Job ID", "phone 0500"
    wb.active = 0
    wb.save(o.index)
    o.job("JOBDDDD4", title="T4", no="N-4")
    o.photo("JOBDDDD4")
    o.build("JOBBBBB2")
    o.build("JOBDDDD4")
    wb = load_workbook(o.index)
    check("Contacts" in wb.sheetnames and wb["Contacts"]["A2"].value == "phone 0500",
          f"the user's sheet stays: {wb.sheetnames}")
    ws = wb[wb.sheetnames[-1]]
    got = {ws.cell(r, 13).value: (ws.cell(r, 1).value, ws.cell(r, 2).value, ws.cell(r, 5).value)
           for r in range(4, ws.max_row + 1)}
    check(got == {"JOBAAAA1": ("note JOBAAAA1", "N-0", 400), "JOBBBBB2": ("note JOBBBBB2", "N-1", 500),
                  "JOBCCCC3": ("note JOBCCCC3", "N-2", 600), "JOBDDDD4": (None, "N-4", None)},
          f"the user's columns stay beside their jobs and the new job is below: {got}")
    check(jobs_in(o.index) == ["JOBAAAA1", "JOBBBBB2", "JOBCCCC3", "JOBDDDD4"], "every job is still read from it")
    i18n.init("ar")
    o.build("JOBAAAA1")
    check(len(jobs_in(o.index)) == 4 and len([n for n in os.listdir(o.root) if n.endswith(".xlsx")]) == 1,
          "an index written in one language goes on in another")
    i18n.init("en_US")

    # not an index at all
    wb = Workbook()
    wb.active["A1"] = "something else"
    wb.save(o.index)
    other = read(o.index)
    o.build("JOBAAAA1")
    check(read(o.index) == other and "JOBAAAA1" in jobs_in(o.index), "a workbook without our columns is not replaced")

    # open in another program
    o = Office("locked")
    o.job("JOBAAAA1")
    o.photo("JOBAAAA1")
    o.build("JOBAAAA1")
    before = read(o.index)
    o.job("JOBBBBB2", title="B", no="N-2")
    o.photo("JOBBBBB2")
    with open(o.index, "rb"):
        r = None
        try:
            r = o.build("JOBBBBB2")
        except OSError as e:
            print("   ", repr(e)[:150])
    check(r is not None and read(o.index) == before and jobs_in(o.index) == ["JOBAAAA1", "JOBBBBB2"],
          "an index open in Excel does not stop the archive, and the row waits beside it")
    found = asearch.search_archive(o.root)
    check(sorted(e["job_id"] for e in found) == ["JOBAAAA1", "JOBBBBB2"]
          and all(os.path.isdir(e["folder_path"]) for e in found),
          "the archive search finds the waiting job")
    o.build("JOBAAAA1")
    check(len(jobs_in(o.index)) == 2 and len([n for n in os.listdir(o.root) if n.endswith(".xlsx")]) == 1
          and not [n for n in os.listdir(o.root) if ".tmp" in n], "... and moves into the index next time")

    # ---- 3. a damaged original --------------------------------------------------------------------------------------
    for restarted in (False, True):
        o = Office(f"damaged-{restarted}")
        o.job("JOBAAAA1")
        pid, h, rec = o.photo("JOBAAAA1")
        lost, h_lost, rec_lost = o.photo("JOBAAAA1")
        r = o.build("JOBAAAA1")
        with open(rec["photo"], "r+b") as f:
            f.truncate(200)
        os.remove(rec_lost["photo"])
        if restarted:                            # the log has no hash: it comes from the copy ledger
            o.store = fs.PhotoStore(o.store.folder)
            r = o.build("JOBAAAA1", records=None)
        else:
            r = o.build("JOBAAAA1")
        have = content(r["job_dir"])
        check(h in have and len(have) == 2,
              f"a damaged original does not replace the good copy (restarted: {restarted})")
        check(h_lost in have and lost in [p["id"] for p in r["photos"]],
              "a missing original: its archive copy stays in the lists")
        check((o.store.ledger.get(pid) or {}).get("sha") == h,
              "the ledger still has the hash the photo was received with")
        check(sorted(r.get("kept_ids") or ()) == sorted([pid, lost]) and any(w for _t, w in arch.archive_notes(r)),
              "... and the office is told")

    # ---- 4. a removed item ------------------------------------------------------------------------------------------
    o = Office("removed")
    o.job("JOBAAAA1")
    keep, h_keep, _r = o.photo("JOBAAAA1", "bldaaa1:bld", [["bld", "bldaaa1", 1]], "Building 1")
    gone, h_gone, _r = o.photo("JOBAAAA1", "bldaaa2:bld", [["bld", "bldaaa2", 2]], "Building 2")
    door, h_door, _r = o.photo("JOBAAAA1", "bldaaa2:door", [["bld", "bldaaa2", 2]], "Building 2 > Door")
    star, h_star, _r = o.photo("JOBAAAA1", "*", pl="*")
    job = o.jobs.get("JOBAAAA1")
    state = {"v": 1, "job": "JOBAAAA1", "dev": "dev_0001", "by": "S", "rev": 3, "t": 1763620000000, "s": job["s"],
             "inst": {"bldaaa1": {"n": "bld", "p": "", "o": 1, "t": 100, "del": 0},
                      "bldaaa2": {"n": "bld", "p": "", "o": 2, "t": 100, "del": 200}},
             "ans": {"bldaaa2:bld": {"use": ["Shop", 100]}}, "note": {"bldaaa2:door": ["broken lock", 100]},
             "ph": {"bldaaa1:bld": [keep], "bldaaa2:bld": [gone], "bldaaa2:door": [door], "*": [star]}, "skip": {},
             "closed": None}
    o.jobs.take_state("JOBAAAA1", "dev_0001", state, item_id="js3-keeps")
    recs = list(o.store.records.values())
    t = capture.tree(job["schema"], o.jobs.merged_state("JOBAAAA1"), recs)
    check([len(x["records"]) for x in t["roots"][3]["instances"]] == [1] and sorted(r["id"] for r in t["extra_records"])
          == sorted([gone, door, star]), "the photos of a removed item are extra photos of the job")
    model = cr.report_model(job, o.jobs.merged_state("JOBAAAA1"), recs, folder=o.store.folder)
    marked = {p["id"]: p["path_label"] for p in model["extra_photos"]}
    check(marked.get(gone) == "Removed item: Building 2" and marked.get(door) == "Removed item: Building 2 › Door"
          and "Removed" not in marked.get(star, "Removed"), f"the report marks them as removed: {marked}")
    check(model["stats"]["total_photos"] == 4 and len(model["points"]) == 4, "the report counts them")
    said = [(r["path_label"], r["label"], r["value"]) for r in model["stats"].get("removed_rows") or ()]
    check(("Building 2", "Use", "Shop") in said and ("Building 2 › Door", "Note", "broken lock") in said,
          f"their answers and notes are in the report: {said}")
    dlg = ProgressDialog(o.jobs, "JOBAAAA1", recs, None)
    tops = [dlg.tree.topLevelItem(i) for i in range(dlg.tree.topLevelItemCount())]
    bucket = [it for it in tops if it.text(0) == "Removed items (2)"]
    check(len(bucket) == 1 and bucket[0].text(2) == "2" and bucket[0].child(0).text(0) == "Building 2"
          and "Shop" in bucket[0].child(0).text(3), "the progress page lists them")
    check([it.text(2) for it in tops if it.text(0) == "Extra photo for this job"] == ["1"],
          "... apart from the extra photos")
    dlg.deleteLater()
    r = o.build("JOBAAAA1")
    have = content(r["job_dir"])
    check(all(h in have for h in (h_keep, h_gone, h_door, h_star)), "the archive has every photo")
    check(all("99 " in have[h][0] and "removed" in have[h][0] for h in (h_gone, h_door) if h in have)
          and "extra_01" in have[h_star][0], f"... marked in the file name: {sorted(n[0] for n in have.values())}")
    wb = load_workbook(r["xlsx_path"])
    text = "\n".join(str(c.value) for w in wb.worksheets for row in w.iter_rows() for c in row if c.value)
    check("Removed item: Building 2" in text and "broken lock" in text,
          "the workbook has the photos, answers and notes")
    pdf = os.path.join(work, "removed.pdf")
    check(cr.write_report(pdf, model)["pages"] >= 4 and os.path.getsize(pdf) > 1000, "the report is written")

    # ---- 5. characters a workbook cannot hold ------------------------------------------------------------------------
    o = Office("chars")
    o.job("JOBAAAA1", title="A\x0bB", client="x\x01y\ud800z\uffff")
    _p, h, rec = o.photo("JOBAAAA1")
    recs = [dict(rec, note="pasted\x0btext\x02")]
    o.jobs.merged_state = lambda _jid: {
        "job": "JOBAAAA1", "inst": {}, "ans": {":front": {"memo": ["bar\x1dcode\ud800", 5]}},
        "note": {":front": ["n\x0c", 5]},
        "ph": {}, "skip": {}, "closed": None}
    r = None
    try:
        r = o.build("JOBAAAA1", records=recs)
    except Exception as e:  # noqa: BLE001
        print("   ", repr(e)[:200])
    check(r is not None and h in content(r["job_dir"]), "control characters in answers do not stop the archive")
    if r:
        wb = load_workbook(r["xlsx_path"])
        text = "\n".join(str(c.value) for w in wb.worksheets for row in w.iter_rows() for c in row if c.value)
        check("barcode" in text and "pastedtext" in text and len(ax.read_global_index(o.index)) == 1,
              "the text is there without them, and so is the index row")
finally:
    i18n.init("en_US")
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
app.exitQgis()
sys.exit(1 if failures else 0)
