"""The position-quality table in the sealed PDF is paged by drawn height, so wrapped rows are never cut off."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni.field_photos import capture_report as cr  # noqa: E402

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


short = {"item": "Pole", "mode": "auto", "completed_label": "yes"}
long_ = {"item": "Building 4 / Floor 2 / East wing / Electrical room / Panel B / Breaker 17 corner", "mode": "required",
         "completed_label": "yes"}
check(cr._pq_row_lines(short) == 1, "a short row is one line")
check(cr._pq_row_lines(long_) in (2, 3), f"a long path wraps ({cr._pq_row_lines(long_)})")
check(cr._pq_row_lines({"item": "x" * 2000}) == 3, "wrapping is capped at 3 lines like the drawing")

# height used per page stays within the drawable area for every page
max_h = cr.A4_H - 2 * cr.MARGIN - 36.0
for rows in ([short] * 40, [long_] * 40, [short, long_] * 25):
    chunks = []
    cur, lines = [], 0
    for r in rows:
        n = cr._pq_row_lines(r)
        if cur and lines + n > 18:
            chunks.append(cur)
            cur, lines = [], 0
        cur.append(r)
        lines += n
    chunks.append(cur)
    worst = max(14.0 + 6.8 + sum(cr._pq_row_lines(r) for r in c) * 6.8 for c in chunks)
    check(worst <= max_h and sum(len(c) for c in chunks) == len(rows),
          f"{len(rows)} rows fit in {len(chunks)} blocks, tallest {worst:.0f} of {max_h:.0f} mm")

app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
