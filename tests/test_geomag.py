r"""gps/geomag.py: the World Magnetic Model WMM2025 (declination for the true direction of a photo).

Checks: the twelve official NOAA test values (tests/vectors/wmm2025.json, within 0.01 degrees), six cities from a research
note (within 0.05), the decimal year, the year outside 2025.0-2030.0 (run at the clamped year and flagged), hostile
input (None, never an exception), and that heading.fields adds the declination the way the layer and reports expect.

Run:  engine\bin\python-qgis.bat tests\test_geomag.py
"""
import datetime as dt
import json
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))

from biruni.field_photos import heading  # noqa: E402
from biruni.gps import geomag  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


with open(os.path.join(ROOT, "tests", "vectors", "wmm2025.json"), encoding="utf-8") as f:
    VEC = json.load(f)

print("=== geomag: WMM2025 ===", flush=True)
check(geomag.MODEL == "WMM2025" and geomag.VALID == (2025.0, 2030.0) and geomag.EPOCH == 2025.0, "model name and years")
check(len(geomag._COEF) == 90 and max(c[0] for c in geomag._COEF) == 12, "90 coefficient rows, degree and order 12")

# 1. the twelve official values
tol = VEC["official"]["tolerance_deg"]
for c in VEC["official"]["cases"]:
    r = geomag.compute(c["lat"], c["lon"], c["height_km"], c["year"])
    ok = r is not None and abs(r["decl"] - c["declination"]) <= tol and abs(r["h"] - c["h_nt"]) <= 0.5 and not r["clamped"]
    check(ok, f"official {c['year']} h={c['height_km']} lat={c['lat']} lon={c['lon']}: D {c['declination']} "
              f"got {None if r is None else round(r['decl'], 3)}")
    d = geomag.declination(c["lat"], c["lon"], c["height_km"], c["year"])
    check(d is not None and d == (r["decl"], r["h"]), "declination() is (decl, h) of compute()")

# 2. six cities, a second check (the official twelve decide)
tol = VEC["cities"]["tolerance_deg"]
for c in VEC["cities"]["cases"]:
    for yr, key in ((2027.0, "d2027"), (2029.0, "d2029")):
        r = geomag.compute(c["lat"], c["lon"], 0, yr)
        check(r is not None and abs(r["decl"] - c[key]) <= tol, f"{c['city']} {yr}: {c[key]} got {None if r is None else round(r['decl'], 3)}")

# 3. the decimal year
ms = lambda *a: dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp() * 1000   # noqa: E731
check(geomag.decimal_year(ms(2025, 1, 1)) == 2025.0, "1 January 2025 is 2025.0")
check(abs(geomag.decimal_year(ms(2027, 7, 2, 12)) - 2027.5) < 0.002, "the middle of 2027 is 2027.5")
check(abs(geomag.decimal_year(ms(2028, 7, 1, 12)) - 2028.5) < 0.002, "a leap year too")
check(2026.99 < geomag.decimal_year(ms(2026, 12, 31, 23)) < 2027.0, "the end of a year stays below the next")
for bad in (None, float("nan"), float("inf"), -1, "1800000000000", True, 1e30, [1]):
    check(geomag.decimal_year(bad) is None, f"decimal_year({bad!r}) is None")

# 4. the year outside the model's life: computed at the clamped year, and flagged
late = geomag.compute(30.0, 31.0, 0, 2034.0)
edge = geomag.compute(30.0, 31.0, 0, 2030.0)
check(late["clamped"] is True and late["year"] == 2030.0 and late["decl"] == edge["decl"] and edge["clamped"] is False,
      "2034 is run at 2030.0 and flagged; 2030.0 itself is not")
early = geomag.compute(30.0, 31.0, 0, 2020.0)
check(early["clamped"] is True and early["year"] == 2025.0 and early["decl"] == geomag.compute(30.0, 31.0, 0, 2025.0)["decl"],
      "2020 is run at 2025.0 and flagged")
check(geomag.compute(30.0, 31.0, 0, 2027.0)["clamped"] is False, "a year inside the model is not flagged")

# 5. hostile and out-of-range input gives None, never an exception
nan, inf = float("nan"), float("inf")
for args in ((nan, 31, 0, 2027), (30, nan, 0, 2027), (30, 31, nan, 2027), (30, 31, 0, nan), (inf, 31, 0, 2027),
             (30, -inf, 0, 2027), (91, 31, 0, 2027), (-91, 31, 0, 2027), (30, 400, 0, 2027), (30, -181, 0, 2027),
             (30, 31, 5000, 2027), (30, 31, -50, 2027), (30, 31, 0, 1800), (30, 31, 0, 3000), (None, 31, 0, 2027),
             ("30", 31, 0, 2027), (True, 31, 0, 2027), (30, 31, None, 2027), ([30], 31, 0, 2027), ({}, 31, 0, 2027)):
    try:
        got = geomag.compute(*args)
    except Exception as e:      # noqa: BLE001
        got = f"raised {e!r}"
    check(got is None, f"compute{args} is None ({got if got is not None else 'None'})")
check(geomag.declination(nan, 0, 0, 2027) is None, "declination of nothing is None")
# near the geographic pole the horizontal field is too weak for a compass, or the value is finite: never a crash
for la in (90, -90, 89.99, -89.99):
    r = geomag.compute(la, 10, 0, 2027)
    check(r is None or math.isfinite(r["decl"]), f"lat {la}: None or a finite number")

# 6. the same place by two longitudes, height and the date line
a, b = geomag.compute(10, -120, 0, 2027.0), geomag.compute(10, 240, 0, 2027.0)
check(abs(a["decl"] - b["decl"]) < 1e-9, "longitude -120 and 240 are the same place")
check(abs(geomag.compute(30.0444, 31.2357, 3, 2027.0)["decl"] - geomag.compute(30.0444, 31.2357, 0, 2027.0)["decl"]) < 0.01,
      "3 km of height moves the declination by less than 0.01 degrees at Cairo")

# 7. heading.fields: the true direction is the magnetic one plus the declination, wrapped
T_MS = ms(2027, 3, 1)
hd = {"v": 1, "m": 100.0, "k": "c", "src": "a", "e": -5.0, "sp": 1.5, "ac": 9.0, "n": 12, "lag": 2}
f = heading.fields(hd, 30.0444, 31.2357, 12.0, T_MS)
want = geomag.compute(30.0444, 31.2357, 0.012, geomag.decimal_year(T_MS))["decl"]
check(set(f) <= set(heading.AZ_KEYS), f"fields returns only AZ_KEYS ({sorted(f)})")
check(abs(f["az_decl"] - want) < 0.006 and abs(f["az_true"] - (100.0 + want)) < 0.06 and f["az_mag"] == 100.0,
      f"az_true = az_mag + declination at Cairo in 2027 ({f.get('az_true')}, D {f.get('az_decl')})")
check(f["az_method"] == "camera" and f["az_tilt"] == 5 and f["az_acc"] == 9.0 and f["az_lag"] == 2 and f["az_model"] == "WMM2025",
      "method, tilt, accuracy, lag and model are carried")
f2 = heading.fields(dict(hd, m=358.0, k="u"), 30.0444, 31.2357, None, T_MS)
check(0 <= f2["az_true"] < 360 and abs(((f2["az_true"] - 358.0 - f2["az_decl"]) + 180) % 360 - 180) < 0.06,
      f"wrapped over north: {f2['az_true']}")
check(f2["az_method"] == "edge" and heading.fields(dict(hd, k="t"), 30, 31, None, T_MS)["az_method"] == "top",
      "the three methods are camera, edge and top")
f3 = heading.fields(hd, 30.0444, 31.2357, 12.0, ms(2033, 1, 1))
check(f3["az_model"] == "WMM2025 (past its last year)", f"a time after 2030 says so ({f3['az_model']})")
f4 = heading.fields({k: v for k, v in hd.items() if k != "lag"}, 30.0444, 31.2357, 12.0, T_MS)
check("az_lag" not in f4, "no lag, no az_lag")
# hostile position, time and height cost no exception and never stamp a true direction by guess
for args in ((nan, 31.0, 1.0, T_MS), (30.0, inf, 1.0, T_MS), (30.0, 31.0, nan, T_MS), (30.0, 31.0, "x", T_MS),
             (30.0, 31.0, 1.0, nan), (30.0, 31.0, 1.0, None), (95.0, 31.0, 1.0, T_MS), (30.0, 31.0, 1e12, T_MS)):
    try:
        g = heading.fields(hd, *args)
    except Exception as e:      # noqa: BLE001
        g = f"raised {e!r}"
    check(isinstance(g, dict) and set(g) <= set(heading.AZ_KEYS) and g.get("az_mag") == 100.0, f"fields{args[:3]} survives ({g})")
for args in ((nan, 31.0, 1.0, T_MS), (30.0, inf, 1.0, T_MS), (95.0, 31.0, 1.0, T_MS), (30.0, 31.0, 1.0, nan)):
    check("az_true" not in heading.fields(hd, *args), f"no true direction for {args[:3]}")
check(heading.fields(None, 30.0, 31.0, 1.0, T_MS) == {} and heading.fields({"v": 2}, 30.0, 31.0, 1.0, T_MS) == {},
      "no hd, or an invalid one, gives {}")

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
for m in failures:
    print(" -", m)
sys.exit(1 if failures else 0)
