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


def model_with(rows):
    stats = {"repeat_rows": [], "choice_rows": [], "number_rows": [], "section_photo_rows": [], "extra_photos": 0,
             "total_photos": 0, "position_quality_rows": rows, "missing_and_skipped": []}
    return {"stats": stats}


def row(n, item):
    return {"item": f"{item} {n}", "mode": "required", "completed_label": "yes", "readings": 8, "spread": 0.5,
            "best_accuracy": 2.0, "duration": 12.0}


short = "Pole"
long_ = "Building 4 / Floor 2 / East wing / Electrical room / Panel B / Breaker 17 corner"
endless = "word " * 400

# every row is on a page, whole, and no page is taller than the drawable area
for name, items in (("short", [short] * 80), ("long", [long_] * 80), ("endless", [short, endless] * 5)):
    rows = [row(i, item) for i, item in enumerate(items)]
    pages = cr._build_stats_pages(model_with(rows), rtl=False)
    parts = [part for page in pages for kind, part in page if kind == "position_quality"]
    got = " ".join(line for part in parts for cells, _h, _s in part for line, _d in cells[0]).split()
    check(got == " ".join(r["item"] for r in rows).split(), f"{name}: every word of every row is laid out once")
    worst = max(sum(h for _k, part in page for _c, h, _s in part) for page in pages)
    check(worst <= cr._BOTTOM - cr._TOP, f"{name}: {len(pages)} pages, tallest rows {worst:.0f} mm")

app.exitQgis()
print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
