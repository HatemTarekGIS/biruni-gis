r"""The parcel survey report never draws off the page: many corners, long boundaries and long notes go on further
sheets, and nothing is left out.

Run:  engine\bin\python-qgis.bat tests\test_parcel_report_pages.py
"""
import math
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from pypdf import PdfReader  # noqa: E402

from biruni.survey import report_pdf as rp  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def parcel(n, per_side=1, notes=""):
    pts = [(500000 + 80 * math.cos(2 * math.pi * i / n), 2700000 + 80 * math.sin(2 * math.pi * i / n))
           for i in range(n)]
    return rp.ReportPage(
        office="مكتب البيروني", crs="EPSG:32638", date="2026-12-24", engineer="م. أحمد", notes=notes,
        info=[("رقم القطعة", "117"), ("المالك", "محمد عبد الله"), ("رقم المخطط", "3112"), ("المدينة", "الرياض")],
        pts=pts, corners=[(i + 1, x, y) for i, (x, y) in enumerate(pts)],
        boundaries=[(side, " + ".join(f"{10 + k}.25" for k in range(per_side)),
                     " + ".join(f"قطعة NB{d}x{k:02d}" for k in range(per_side)))
                    for d, side in enumerate(("شمالاً", "جنوباً", "شرقاً", "غرباً"))],
        area=20000.0, area_words="عشرون ألف متر مربع")


work = tempfile.mkdtemp(prefix="biruni_parcel_pages_")
drawn = []
orig = rp._Pen.text


def rec(self, x, y, w, h, s, *a, **k):
    drawn.append((y + h, str(s)))
    return orig(self, x, y, w, h, s, *a, **k)


rp._Pen.text = rec
long_notes = "\n".join(f"LINE{i:02d} " + "ملاحظة مطولة عن حدود القطعة " * 3 for i in range(12)) + " LASTNOTE"
for name, page, sheets_wanted in (("4 corners", parcel(4), 1), ("20 corners", parcel(20), 1),
                                  ("60 corners", parcel(60), 2), ("400 corners", parcel(400), None),
                                  ("curved sides and long notes", parcel(60, 40, long_notes), None)):
    drawn.clear()
    pdf = rp.write_pdf(os.path.join(work, "p.pdf"), [page])
    reader = PdfReader(pdf)
    text = "".join("".join((p.extract_text() or "").split()) for p in reader.pages)
    worst = max(b for b, _ in drawn)
    check(worst <= rp.A4_H - rp.MARGIN + 0.1, f"{name}: nothing below the page (lowest text ends at {worst:.1f} mm)")
    lost = [n for n, x, y in page.corners if f"{x:,.3f}" not in text]
    check(not lost, f"{name}: every corner is in the PDF ({len(lost)} lost)")
    if sheets_wanted:
        check(len(reader.pages) == sheets_wanted, f"{name}: {len(reader.pages)} sheet(s)")
    if page.notes:
        check("LASTNOTE" in text and "LINE11" in text, f"{name}: the whole note is in the PDF")
        lost = [f"NB{d}x{k:02d}" for d in range(4) for k in range(40) if f"NB{d}x{k:02d}" not in text]
        check(not lost, f"{name}: every neighbour is in the PDF ({len(lost)} lost)")
rp._Pen.text = orig
sample = os.environ.get("BIRUNI_REPORT_SAMPLE")
if sample:
    rp.write_pdf(sample, [parcel(60), parcel(60, 40, long_notes)])
app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
