"""Phone-typed text must never turn into a spreadsheet formula in the photo exports.

Covers the "Export photos" index (CSV and XLSX) and the shared CSV cell guard used by the
dock's "Export surveyor work" CSV fallback.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni.algorithms.export_photos import ExportPhotos  # noqa: E402
from biruni.field_photos.archive_xlsx import guard_csv_cell  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


check(guard_csv_cell("=HYPERLINK(\"http://x\")") == "'=HYPERLINK(\"http://x\")", "= is guarded")
check(guard_csv_cell("@SUM(A1)") == "'@SUM(A1)", "@ is guarded")
check(guard_csv_cell("+1+cmd") == "'+1+cmd", "+ text is guarded")
check(guard_csv_cell("  =1+1") == "'  =1+1", "leading spaces do not hide a formula")
check(guard_csv_cell("-0.1246") == "-0.1246", "a negative number stays a number")
check(guard_csv_cell("1.5e3") == "1.5e3", "a plain number stays")
check(guard_csv_cell(-5.5) == -5.5 and guard_csv_cell(None) is None, "non-strings pass through")
check(guard_csv_cell("pole 7") == "pole 7", "ordinary text is unchanged")

tmp = tempfile.mkdtemp(prefix="biruni_guard_")
header = ["file", "fid", "note"]
rows = [["a.jpg", 1, "=HYPERLINK(\"http://evil\",\"x\")"], ["b.jpg", 2, "-12.5"], ["c.jpg", 3, "@cmd"]]

csv_path = os.path.join(tmp, "index.csv")
ExportPhotos._write_index(csv_path, header, rows)
with open(csv_path, encoding="utf-8-sig") as f:
    body = f.read()
check("'=HYPERLINK" in body and "'@cmd" in body and ",-12.5" in body, f"CSV index guards formulas only ({body!r})")

xlsx_path = os.path.join(tmp, "index.xlsx")
ExportPhotos._write_index(xlsx_path, header, rows)
from openpyxl import load_workbook  # noqa: E402

ws = load_workbook(xlsx_path).active
cells = {(c.row, c.column): c for row in ws.iter_rows() for c in row}
c = cells[(2, 3)]
check(c.data_type == "s" and c.value.startswith("=HYPERLINK"), f"XLSX keeps the text but not as a formula ({c.data_type}, {c.value!r})")
check(cells[(4, 3)].data_type == "s", "XLSX @ text is a string cell")
with open(xlsx_path, "rb") as f:
    import zipfile

    sheet = zipfile.ZipFile(f).read("xl/worksheets/sheet1.xml").decode("utf-8")
check("<f>" not in sheet, "no formula element in the written sheet")

app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
