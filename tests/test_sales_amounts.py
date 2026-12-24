"""Plot sales map: prices and areas written as people write them, unreadable ones listed and never published as a
wrong number, and the right columns of a statuses sheet.

Run:  engine\\bin\\python-qgis.bat tests\\test_sales_amounts.py
"""
import csv
import json
import os
import re
import shutil
import sys
import tempfile
import time

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsVectorLayer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QgsApplication([], True)
app.initQgis()
from biruni.share import sales_map as sm  # noqa: E402

failures = []
TMP = tempfile.mkdtemp(prefix="biruni_sales_amounts_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - one broken part must not hide the others
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


def plots(rows):
    """rows: (number, price text, area text)."""
    lyr = QgsVectorLayer("Polygon?crs=EPSG:3857&field=plot_no:string&field=price:string&field=area:string"
                         "&field=status:string", "plots", "memory")
    feats = []
    for i, (no, price, area) in enumerate(rows):
        f = QgsFeature(lyr.fields())
        x = 5200000 + 40 * i
        f.setGeometry(QgsGeometry.fromWkt(
            f"POLYGON(({x} 2800000, {x + 30} 2800000, {x + 30} 2800030, {x} 2800030, {x} 2800000))"))
        f.setAttributes([no, price, area, None])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def sheet(name, rows):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return path


def written_prices():
    for text, want in (("ر.س 1,250,000", 1250000), ("450 م2", 450), ("450 m2", 450), ("450,5", 450.5),
                       ("1,250.50 ر.س", 1250.5), ("1.250.000", 1250000), ("1,250,000 SAR", 1250000),
                       ("١٬٢٥٠٬٠٠٠ ريال", 1250000), ("1,250", 1250)):
        got = sm.parse_price(text)
        check(got == want, f"{text!r} -> {got} (wanted {want})")
    for text in ("1.2M", "450 - 500", "call us", "-5"):
        check(sm.parse_price(text) is None, f"{text!r} is not guessed")


def unreadable_is_listed():
    lyr = plots([("1", "ر.س 1,250,000", "900 م2"), ("2", "على السوم", "about 900"), ("3", "", "")])
    data = sm.collect(lyr, "plot_no", price_field="price", area_field="area")
    by = {p["n"]: p for p in data.plots}
    check(by["1"]["p"] == 1250000 and by["1"]["a"] == 900, f"plot 1: {by['1']['p']} / {by['1']['a']}")
    measured = by["3"]["a"]
    check(by["2"]["p"] is None and by["2"]["a"] == measured and 600 < measured < 900,
          f"plot 2: no price, the measured ground area ({by['2']['p']} / {by['2']['a']})")
    res = sm.export_sales_map(lyr, os.path.join(TMP, "m.html"), "plot_no", price_field="price", area_field="area")
    text = res.summary()
    check("على السوم" in text and "about 900" in text, "the summary lists the plot and what was written")
    with open(res.path, encoding="utf-8") as fh:
        page = json.loads(re.search(r'id="biruni-data">(.*?)</script>', fh.read(), re.S).group(1))
    check([p["p"] for p in page["plots"]] == [1250000, None, None], "no 0 and no invented price on the page")
    # a sheet cell that cannot be read is not replaced by the layer's older price
    table = sheet("s.csv", [["plot no", "status", "price"], ["1", "sold", "TBD"]])
    data = sm.collect(lyr, "plot_no", price_field="price", table=table)
    check(data.plots[0]["p"] is None and data.unread[0][:2] == ("1", "price"), "the sheet's unreadable price is listed")


def sheet_columns():
    table = sheet("c.csv", [
        ["رقم الهوية", "رقم الجوال", "Phone number", "رقم القطعة", "حالة الوحدة", "سعر المتر", "السعر (ريال)",
         "المساحة بالمتر المربع"],
        ["1010101010", "0501234567", "0501234567", "5", "مباع", "2,000", "1,800,000", "900"]])
    rows, headers, _problems = sm.read_status_table(table)
    check(list(rows) == ["5"], f"the plot column is the plot number, not a phone or ID ({list(rows)})")
    r = rows.get("5", {})
    check(r.get("price") == 1800000 and r.get("status") == "sold" and r.get("area") == 900,
          f"price is not the price per metre; status and area read ({r.get('price')}, {r.get('area')})")
    check(headers.get("no") == "رقم القطعة" and headers.get("price") == "السعر (ريال)", f"columns {headers}")
    table = sheet("d.csv", [["رقم", "Price SAR", "Status"], ["7", "500", "sold"]])
    rows, headers, _p = sm.read_status_table(table)
    check(rows["7"]["price"] == 500, "a plain number column and a price with its currency")


def bring_back():
    lyr = plots([("1", "100", ""), ("2", "200", "")])
    table = sheet("b.csv", [["plot no", "status", "price"], ["1", "sold", "1,234,567"], ["2", "sold", "soon"]])
    res = sm.import_sales_status(lyr, table, "plot_no", "status", "price")
    got = {f["plot_no"]: f["price"] for f in lyr.getFeatures()}
    check(got == {"1": "1234567", "2": "200"}, f"written in full, the unreadable one not changed ({got})")
    check(any("soon" in w for w in res.warnings) and "plot no" in res.summary(), "listed, and the columns are shown")


def many():
    lyr = plots([(str(i), "1,250,000 ر.س", "450 م2") for i in range(20000)])
    t = time.time()
    data = sm.collect(lyr, "plot_no", price_field="price", area_field="area")
    check(len(data.plots) == 20000, f"20,000 plots in {time.time() - t:.1f} s")


for part in (written_prices, unreadable_is_listed, sheet_columns, bring_back, many):
    section(part)
shutil.rmtree(TMP, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.stdout.flush()
os._exit(1 if failures else 0)
