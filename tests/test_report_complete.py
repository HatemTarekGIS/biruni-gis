"""The sealed job report holds every answer, note and row of the job, on the page, and is never reported as saved when
it was not written.

Run:  engine\\bin\\python-qgis.bat tests\\test_report_complete.py
"""
import ctypes
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture as cap  # noqa: E402
from biruni.field_photos import capture_report as cr  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


work = tempfile.mkdtemp(prefix="biruni_report_full_")
i18n.init("ar")

N = 60
LONG_AR = "تمت المعاينة ولوحظ شرخ رأسي في الجدار الشرقي يحتاج إلى متابعة من المهندس المشرف. " * 6
schema = cap.clean_schema({
    "biruni_capture": 1, "id": "survey", "rev": 1, "title": "معاينة الأعمدة Poles",
    "job": [{"name": f"jq{i}", "label": f"سؤال المهمة {i} Job question", "type": "text"} for i in range(14)],
    "nodes": [{"id": "pole", "label": "عمود إنارة Pole", "photos": [0, 4], "repeat": {"min": 1, "max": 200},
               "q": [{"name": "serial", "label": "الرقم التسلسلي للعمود Serial number", "type": "text", "req": True},
                     {"name": "lamp", "label": "نوع وحدة الإنارة المركبة Lamp type", "type": "text", "req": True},
                     {"name": "owner", "label": "المالك Owner", "type": "text"},
                     {"name": "desc", "label": "الوصف Description", "type": "text"},
                     {"name": "count", "label": "العدد Count", "type": "integer"}]}],
})
job = cap.new_job(schema, data={f"jq{i}": f"JOBANS{i:02d} " + "إجابة طويلة long answer " * 6 for i in range(14)},
                  job_id="JREPORT2", title="مهمة المعاينة الكبرى")
inst, ans, note = {}, {}, {}
for i in range(N):
    iid = f"p{i:03d}x"
    inst[iid] = {"n": "pole", "p": "", "o": i + 1, "t": 1, "del": 0}
    k = f"{iid}:pole"
    ans[k] = {"owner": [f"OWNER{i:03d} محمد عبد الله", 1], "desc": [f"BEGIN{i:03d} {LONG_AR[:200]} long Latin END{i:03d}", 1],
              "count": [i, 1]}
    note[k] = [f"NOTE{i:03d} ملاحظة على العمود", 1]
# items 0 to 9 stay without any answer: they are the "missing" rows
for i in range(10):
    ans[f"p{i:03d}x:pole"] = {"desc": [f"BEGIN{i:03d} short END{i:03d}", 1], "owner": [f"OWNER{i:03d}", 1]}
merged = cap.merge_states([{"v": 1, "job": job["id"], "dev": "d1", "rev": 1, "t": 1, "s": job["s"], "inst": inst,
                            "ans": ans, "note": note, "ph": {}, "skip": {}}], job["schema"])
from qgis.PyQt.QtGui import QImage, QColor  # noqa: E402

photo = os.path.join(work, "a.jpg")
img = QImage(400, 300, QImage.Format.Format_RGB32)
img.fill(QColor("#2cc5b4"))
img.save(photo, "JPG")
records = [
    {"id": "ph-1", "photo": photo, "lat": 30.05, "lon": 31.24, "acc": 3, "note": "PHOTONOTE1 " + LONG_AR + "PHOTOEND1",
     "taken": "2026-11-20T09:00:00+03:00", "cap": {"j": job["id"], "k": "p000x:pole", "pl": "Pole 1", "ch": []}},
    {"id": "ph-2", "photo": photo, "lat": 30.05, "lon": 31.24, "acc": 3, "note": "EXTRANOTE1 " + LONG_AR + "EXTRAEND1",
     "taken": "2026-11-20T09:05:00+03:00", "cap": {"j": job["id"], "k": "*", "pl": "*", "ch": []}},
]
model = cr.report_model(job, merged, records, folder=work)

drawn, page = [], [0]
orig_text, orig_page = cr._Pen.text, cr.draw_report_page


def rec_text(self, x, y, w, h, s, *a, **k):
    drawn.append((page[0], x, y, w, h, str(s)))
    return orig_text(self, x, y, w, h, s, *a, **k)


def rec_page(painter, dpmm, model, spec, page_no=1, total_pages=1, rtl=None):
    page[0] = page_no
    return orig_page(painter, dpmm, model, spec, page_no, total_pages, rtl=rtl)


cr._Pen.text, cr.draw_report_page = rec_text, rec_page
pdf = os.path.join(work, "full.pdf")
res = cr.write_report(pdf, model, lang="ar")
cr._Pen.text, cr.draw_report_page = orig_text, orig_page

low = [d for d in drawn if d[2] + d[4] > cr.A4_H - cr.MARGIN + 0.5 or d[1] < 0 or d[1] + d[3] > cr.A4_W]
check(not low, f"nothing is drawn below the page or beside it ({len(low)} texts, e.g. {low[:2]})")

from pypdf import PdfReader  # noqa: E402

reader = PdfReader(pdf)
text = "\n".join(p.extract_text() or "" for p in reader.pages)
flat = "".join(text.split())
check(len(reader.pages) == res["pages"], f"pypdf reads {len(reader.pages)} pages, the writer says {res['pages']}")
for token, what in (("OWNER", "owner answers"), ("BEGIN", "starts of long answers"), ("END", "ends of long answers"),
                    ("NOTE", "item notes")):
    idx = range(10, N) if token == "NOTE" else range(N)
    lost = [i for i in idx if f"{token}{i:03d}" not in flat]
    check(not lost, f"every one of the {what} is in the PDF (lost {len(lost)}: {lost[:5]})")
lost = [i for i in range(14) if f"JOBANS{i:02d}" not in flat]
check(not lost, f"every job question answer is in the PDF (lost {lost})")
for token in ("PHOTONOTE1", "PHOTOEND1", "EXTRANOTE1", "EXTRAEND1"):
    check(token in flat, f"the whole photo note is in the PDF ({token})")
# the page numbers: each page says its own number and the true total
for i, p in enumerate(reader.pages, 1):
    if f"{i}/{len(reader.pages)}" not in "".join((p.extract_text() or "").split()):
        check(False, f"page {i} carries its number")
        break
else:
    check(True, "every page carries its number and the total")
# the missing table: every missing item is drawn on a page
paths = [r["path_label"] for r in model["stats"]["missing_and_skipped"]]
check(len(paths) == N, f"the job has {len(paths)} missing rows")
words = "".join(d[5] for d in drawn if d[2] + d[4] <= cr.A4_H).replace(" ", "")
lost = [p for p in paths if p.replace(" ", "") not in words]
check(not lost, f"every missing row is on a page ({len(paths)} rows, lost {len(lost)})")

# an answer taller than a whole page is split, not cut
tall = dict(model, items=[{"path_label": "Tall", "note": "", "photos": [],
                           "answers": [("Q", " ".join(f"W{i:04d}" for i in range(2500)))]}], extra_photos=[])
pages = cr._build_answer_pages(tall, True)
got = " ".join(line for pg in pages for _k, part in pg for cells, _h, _s in part for line, _d in cells[1])
check(len(pages) > 1 and got.split() == [f"W{i:04d}" for i in range(2500)],
      f"an answer longer than a page goes over {len(pages)} pages, every word once")

# a report another program holds open is not reported as saved
if os.name == "nt":
    held = os.path.join(work, "held.pdf")
    cr.write_report(held, model, lang="ar")
    before = open(held, "rb").read()
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    handle = k32.CreateFileW(held, 0x80000000, 1, None, 3, 0, None)     # others may read, not write or rename
    try:
        said = ""
        try:
            cr.write_report(held, cr.report_model(dict(job, title="SECOND"), merged, records, folder=work), lang="en_US")
        except OSError as e:
            said = str(e)
        check("held.pdf" in said, f"an export over an open PDF says so ({said!r})")
        check(open(held, "rb").read() == before, "the report that was open is as it was")
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))
res = cr.write_report(held, model, lang="en_US", progress=lambda i, n: i < 2)
check(res["cancelled"] and open(held, "rb").read() == before, "a cancelled export leaves the earlier report")
check(not [n for n in os.listdir(work) if n.startswith(".biruni_tmp_")], "no temporary folder is left")

# speed: 2,000 items with answers
big = dict(model, items=[{"path_label": f"Pole {i}", "note": "n", "photos": [],
                          "answers": [("Owner", f"name {i}"), ("Description", f"{i} " + LONG_AR)]}
                         for i in range(2000)])
t0 = time.perf_counter()
n_pages = len(cr._build_answer_pages(big, True))
took = time.perf_counter() - t0
check(took < 20, f"2,000 items are laid out in {took:.1f} s on {n_pages} pages")

out = os.environ.get("BIRUNI_REPORT_SAMPLE")
if out:
    import shutil

    shutil.copyfile(pdf, out)
app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
