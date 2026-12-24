r"""Two plots with the same number: both are on the sales page, and a status goes to the one it was set on.

Run:  engine\bin\python-qgis.bat tests\test_sales_duplicates.py
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsVectorLayer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QgsApplication([], True)
app.initQgis()
from biruni.share import sales_map as sm  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_sales_dup_")
NODE = shutil.which("node") or next((p for p in [r"C:\Program Files\nodejs\node.exe"] if os.path.exists(p)), None)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def plots(rows):
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32637&field=plot_no:string&field=blk:string&field=status:string", "p",
                         "memory")
    feats = []
    for i, (no, blk) in enumerate(rows):
        f = QgsFeature(lyr.fields())
        x = 500000 + 40 * i
        f.setGeometry(QgsGeometry.fromWkt(
            f"POLYGON(({x} 2700000, {x + 30} 2700000, {x + 30} 2700030, {x} 2700030, {x} 2700000))"))
        f.setAttributes([no, blk, None])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def data_of(path):
    text = open(path, encoding="utf-8").read()
    return json.loads(re.search(r'<script type="application/json" id="biruni-data">(.*?)</script>', text, re.S).group(1))


def run_page(path, **ask):
    out = subprocess.run([NODE, os.path.join(HERE, "fixtures", "sales_page_run.js"), path, json.dumps(ask)],
                         capture_output=True, encoding="utf-8", timeout=60)
    if out.returncode:
        raise RuntimeError(out.stderr[-600:])
    return json.loads(out.stdout)


def statuses(lyr):
    return [f["status"] if isinstance(f["status"], str) else "" for f in lyr.getFeatures()]


def back(items, map_id=""):
    path = os.path.join(TMP, "back.biruni-sales.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sm.status_file_payload(items, map_id), f, ensure_ascii=False)
    return path


SOLD = sm.status_labels()["sold"]
ROWS = [("5", "A"), ("5", "B"), ("6", "A"), ("7", "C"), ("7", "C")]

# no block field: all five are drawn and told apart by where they are
lyr = plots(ROWS)
page = os.path.join(TMP, "p.html")
res = sm.export_sales_map(lyr, page, "plot_no", status_field="status", editor=True)
data = data_of(page)
ids = [p.get("u", p["k"]) for p in data["plots"]]
check(len(set(ids)) == 5 and ids[2] == "6", f"five plots, five ids, a single number keeps its old id ({ids})")
check(res.data.duplicates == ["5", "7"] and "5, 7" in res.summary(), f"duplicates are named: {res.data.duplicates}")
if NODE:
    seen = run_page(page)
    check(seen["drawn"] == 5, f"all five plots are drawn ({seen['drawn']})")
    check("2" in run_page(page, find="5")["msg"], "searching a repeated number says how many")
    first = data["plots"][0]
    edit = json.dumps({first["u"]: {"s": "sold", "p": None, "t": ""}})
    got = run_page(res.editor_path, store={"biruni-sales:" + res.map_id: edit})["json"]["plots"]
    check([p["s"] for p in got] == ["sold", "unknown", "unknown", "unknown", "unknown"],
          f"a change in the editor copy is on one plot only ({[p['s'] for p in got]})")
    reopened = run_page(res.editor_path, open=json.dumps(sm.status_file_payload(got, res.map_id)))["json"]["plots"]
    check([p["s"] for p in reopened] == [p["s"] for p in got], "the downloaded file opens in the editor copy again")
    items = got
else:
    print("     node is not installed: the page script was not run")
    items = [dict({"n": p["n"], "s": "sold" if i == 0 else "unknown"}, at=p.get("at", "")) for i, p in
             enumerate(data["plots"])]
r = sm.import_sales_status(lyr, back(items, res.map_id), "plot_no", "status", expected_map_id=res.map_id)
check(statuses(lyr) == [SOLD, "", "", "", ""], f"brought back to that plot only: {statuses(lyr)}")

# a file from a page published before (number only): never one status for two plots
lyr = plots(ROWS)
r = sm.import_sales_status(lyr, back([{"n": "5", "s": "sold"}, {"n": "6", "s": "sold"}]), "plot_no", "status")
check(statuses(lyr) == ["", "", SOLD, "", ""] and r.ambiguous == ["5"] and r.updated == 1,
      f"number only: the single plot is written, the repeated number is named ({statuses(lyr)}, {r.ambiguous})")
check("5" in r.summary(), "and the message says so")

# with a block field
lyr = plots(ROWS)
res = sm.export_sales_map(lyr, page, "plot_no", status_field="status", block_field="blk")
ids = [p.get("u", p["k"]) for p in data_of(page)["plots"]]
check(ids[:3] == ["5|a", "5|b", "6"] and len(set(ids)) == 5 and res.data.duplicates == ["7 (C)"],
      f"block and number name a plot ({ids}, {res.data.duplicates})")
r = sm.import_sales_status(lyr, back([{"n": "5", "s": "sold", "b": "B"}]), "plot_no", "status", block_field="blk")
check(statuses(lyr) == ["", SOLD, "", "", ""], f"the block picks the plot: {statuses(lyr)}")


def sheet(rows):
    path = os.path.join(TMP, "s.csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return path


lyr = plots(ROWS)
res = sm.export_sales_map(lyr, page, "plot_no", block_field="blk",
                          table=sheet([["رقم القطعة", "البلك", "الحالة"], ["5", "B", "مباعة"], ["5", "A", "متاحة"],
                                       ["6", "Z", "مباعة"]]))
got = [p["s"] for p in data_of(page)["plots"]]
check(got[:3] == ["available", "sold", "unknown"] and res.data.unmatched == ["6 (z)"],
      f"a sheet with blocks: {got}, unmatched {res.data.unmatched}")
res = sm.export_sales_map(plots(ROWS), page, "plot_no", table=sheet([["plot", "status"], ["5", "sold"],
                                                                     ["6", "sold"]]))
got = [p["s"] for p in data_of(page)["plots"]]
check(got == ["unknown", "unknown", "sold", "unknown", "unknown"] and res.data.ambiguous == ["5"]
      and "5" in res.summary(), f"a sheet without blocks never marks two plots: {got}, {res.data.ambiguous}")

# 20,000 plots
big = plots([(str(i % 10000), "") for i in range(20000)])
import time  # noqa: E402

t0 = time.perf_counter()
res = sm.export_sales_map(big, page, "plot_no", status_field="status")
took = time.perf_counter() - t0
check(len(res.data.duplicates) == 10000 and took < 40, f"20,000 plots with repeated numbers in {took:.1f} s")
app.exitQgis()
print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
