r"""Hostile and broken returned files (plan section 6, proofs 9 and 10): every one is refused or becomes a question,
and the main file's bytes do not change. Also: every driver of the format list opens with allowed_drivers, and the
Excel reader's numbers, dates, texts and formula cells.

Run:  engine\bin\python-qgis.bat tests\test_merge3_intake_fuzz.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, diwan_file, edit_copy, section, sha, square_wkt, work, gpkg  # noqa

import json  # noqa: E402
import random  # noqa: E402
import shutil  # noqa: E402
import sqlite3  # noqa: E402
import zipfile  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402

from biruni import merge3  # noqa: E402
from biruni.merge3 import intake  # noqa: E402
from biruni.merge3.roads import diwan_road as road, qfield_road, xlsx  # noqa: E402
from biruni.merge3 import model  # noqa: E402

FIELDS = (("owner", ogr.OFTString), ("n", ogr.OFTInteger))
main = diwan_file("main", ogr.wkbPolygon, [(square_wkt(500000 + 20 * i, 2700000), {"owner": f"o{i}", "n": i})
                                           for i in range(6)], FIELDS)
before = sha(main)


def refused(path, why, table="t"):
    try:
        plan = road.plan_return(main, table, path, work)
        plan.close()
        check(False, f"{why}: not refused")
    except merge3.Refused:
        check(True, f"{why}: refused")


def made(ext, name=None):
    out = os.path.join(work, (name or "c" + ext[1:]) + ext)
    road.export(main, "t", out)
    return out


def hostile():
    other = diwan_file("other", ogr.wkbPoint, [("POINT(1 1)", {})], ())
    vrt = os.path.join(work, "evil.vrt")
    with open(vrt, "w") as fh:
        fh.write(f'<OGRVRTDataSource><OGRVRTLayer name="t"><SrcDataSource>{other}</SrcDataSource></OGRVRTLayer>'
                 '</OGRVRTDataSource>')
    refused(vrt, "a .vrt (G2)")
    c = made(".geojson")
    os.remove(c)
    shutil.copy(vrt, c)
    refused(c, "a .vrt under the copy's name")
    for address in ("/vsicurl/http://example.org/a.gpkg", "http://example.org/a.gpkg", "\\\\.\\PhysicalDrive0",
                    "/vsizip/" + main, "PG:dbname=x"):
        try:
            intake.refuse_address(address)
            check(False, f"address {address}")
        except merge3.Refused:
            check(True, f"address refused: {address[:30]}")
    view = made(".gpkg", "view")
    con = sqlite3.connect(view)
    con.execute("ALTER TABLE t RENAME TO t_real")
    con.execute("CREATE VIEW t AS SELECT * FROM t_real")
    con.commit()
    con.close()
    refused(view, "a table that is a view")
    virtual = made(".gpkg", "virtual")
    con = sqlite3.connect(virtual)
    con.execute("CREATE VIRTUAL TABLE v USING fts4(a)")
    con.commit()
    con.close()
    refused(virtual, "a virtual table that is not a spatial index")
    wrong = made(".shp", "wrong")
    shutil.copy(main, os.path.splitext(wrong)[0] + ".gpkg")
    side = json.load(open(wrong + ".diwan.json", encoding="utf-8"))
    json.dump(side, open(os.path.splitext(wrong)[0] + ".gpkg.diwan.json", "w", encoding="utf-8"))
    refused(os.path.splitext(wrong)[0] + ".gpkg", "another kind of file than was sent")
    big = made(".geojson", "bigside")
    with open(big + ".diwan.json", "w") as fh:
        fh.write('{"a":"' + "x" * (17 * 1024 * 1024) + '"}')
    refused(big, "a sidecar over the limit")
    for text in ("[1]", "{", "null", '"x"'):
        with open(big + ".diwan.json", "w") as fh:
            fh.write(text)
        refused(big, f"a sidecar holding {text}")
    tab = os.path.join(work, "s.tab")
    open(tab, "w").write("!table\n!version 300\nDefinition Table\nTYPE NATIVE\nReadOnly\n\nIsSeamless = \"TRUE\"\n")
    refused(tab, "a seamless MapInfo table")


def limits():
    c = made(".geojson", "rows")
    data = json.load(open(c, encoding="utf-8"))
    data["features"] = data["features"] * 20
    json.dump(data, open(c, "w", encoding="utf-8"))
    try:
        r = intake.open_copy(c, "GeoJSON", [{"name": "t", "rows": 6}], dict(intake.LIMITS, rows_extra=10))
        list(r.rows("t"))
        check(False, "rows limit")
    except merge3.Refused:
        check(True, "far more rows than were sent: refused")
    try:
        intake.open_copy(c, "GeoJSON", [{"name": "t"}], dict(intake.LIMITS, bytes=100))
        check(False, "bytes limit")
    except merge3.Refused:
        check(True, "a file over the size limit: refused")
    try:
        r = intake.open_copy(c, "GeoJSON", [{"name": "t"}], dict(intake.LIMITS, columns=1))
        r.fields("t")
        check(False, "columns limit")
    except merge3.Refused:
        check(True, "too many columns: refused")
    r = intake.open_copy(c, "GeoJSON", [{"name": "t"}], dict(intake.LIMITS, text=3, shape_bytes=10))
    first = next(iter(r.rows("t")))
    check(first[2].a["owner"] == "o0" or first[2].a["owner"] is None, "a text")
    check(first[2].g is None and any(n == "" for n, _w in r.bad[first[0]]), "a shape over the limit is listed")
    r.close()
    c = made(".gpkg", "longtext")

    def longer(lyr):
        f = next(iter(lyr))
        f.SetField("owner", "x" * (1024 * 1024 + 5))
        lyr.SetFeature(f)

    edit_copy(c, longer, "t")
    plan = road.plan_return(main, "t", c, work)
    kinds = [g.kind for g in plan.groups()]
    check(kinds == ["UNREADABLE"] and not plan.patch().sets, f"a text over 1 MiB is a question ({kinds})")
    plan.close()
    bomb = os.path.join(work, "bomb.xlsx")
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/big.xml", b"0" * (50 * 1024 * 1024))
    try:
        intake.open_copy(bomb, "XLSX", [])
        check(False, "zip bomb")
    except merge3.Refused:
        check(True, "a ZIP bomb: refused")


def project_bomb():
    from qgis.core import QgsProject

    bomb = os.path.join(work, "field.zip")
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("biruni_field.json", "{}")
        z.writestr("a.bin", b"0" * (80 * 1024 * 1024))
    try:
        qfield_road.plan_return(QgsProject.instance(), bomb, work)
        check(False, "a field ZIP bomb")
    except merge3.Refused:
        check(True, "a field ZIP bomb: refused")


def damaged():
    rng = random.Random(7)
    survived = {"refused": 0, "planned": 0, "other": 0}
    for ext in (".gpkg", ".geojson", ".shp", ".fgb", ".csv", ".kml", ".xlsx"):
        c = made(ext, "fz" + ext[1:])
        data = open(c, "rb").read()
        for i in range(12):
            broken = bytearray(data)
            if i % 2:
                broken = broken[:rng.randrange(len(broken))]
            else:
                for _ in range(1 + i * 3):
                    broken[rng.randrange(len(broken))] = rng.randrange(256)
            open(c, "wb").write(bytes(broken))
            try:
                plan = road.plan_return(main, "t", c, work)
                patch = plan.patch()
                survived["planned"] += 1
                if patch.dels:
                    check(False, f"{ext} {i}: a broken copy deletes by itself ({len(patch.dels)})")
                plan.close()
            except merge3.Refused:
                survived["refused"] += 1
            except Exception as e:  # noqa: BLE001
                survived["other"] += 1
                print(f"   other: {ext} {i} (seed 7): {type(e).__name__}: {str(e)[:120]}")
        open(c, "wb").write(data)
    check(survived["other"] == 0, f"broken copies are refused or planned, never an error that falls back: {survived}")


def names():
    c = made(".gpkg", "names")
    ds = gdal.OpenEx(c, gdal.OF_VECTOR | gdal.OF_UPDATE)
    lyr = ds.GetLayer(0)
    for n in ("diwan_x", "gpkg_y", "ok column", "OWNER2", "a‮b"):
        lyr.CreateField(ogr.FieldDefn(n, ogr.OFTString))
    for f in lyr:
        for n in ("diwan_x", "gpkg_y", "ok column", "OWNER2", "a‮b"):
            f.SetField(n, "v")
        lyr.SetFeature(f)
    lyr = ds = None
    plan = road.plan_return(main, "t", c, work)
    offered = sorted(g.field for g in plan.groups() if g.kind == "NEW_COLUMN")
    check(offered == ["OWNER2", "ok column"], f"hostile column names are not offered ({offered})")
    plan.close()


def drivers():
    for driver, exts in intake.DRIVERS.items():
        if driver == "XLSX":
            continue
        c = os.path.join(work, "drv" + driver.replace(" ", "") + exts[0])
        try:
            if driver in ("SQLite", "MapInfo File", "OpenFileGDB", "GML"):
                ds = ogr.GetDriverByName(driver).CreateDataSource(c)
                lyr = ds.CreateLayer("t", None, ogr.wkbPoint)
                lyr.CreateField(ogr.FieldDefn("n", ogr.OFTInteger))
                f = ogr.Feature(lyr.GetLayerDefn())
                f.SetField("n", 5)
                f.SetGeometry(ogr.CreateGeometryFromWkt("POINT(1 2)"))
                lyr.CreateFeature(f)
                f = lyr = ds = None
            else:
                road.export(main, "t", c)
            names_before = sorted(os.listdir(work))
            r = intake.open_copy(c, driver, [{"name": "t"}])
            got = list(r.rows("t"))
            r.close()
            check(bool(got), f"{driver}: opens with only that driver ({len(got)} rows)")
            check(sorted(os.listdir(work)) == names_before, f"{driver}: nothing written beside the file")
        except Exception as e:  # noqa: BLE001
            check(False, f"{driver}: {type(e).__name__}: {e}")


def excel():
    import openpyxl

    path = os.path.join(work, "cells.xlsx")
    xlsx.write(path, ["a", "b", "c", "d"], [("u1", {"a": "=1+1", "b": 5, "c": model.Stamp("date", "2026-12-01"),
                                                   "d": 2.5}),
                                            ("u2", {"a": "+x", "b": 10 ** 17, "c": None, "d": None})])
    book = openpyxl.load_workbook(path)
    ws = book.active
    check(ws["A2"].data_type == "s" and ws["A2"].value == "=1+1", "a text beginning with = is written as text")
    ws["B3"] = "=SUM(B2)"
    book.save(path)
    r = intake.open_copy(path, "XLSX", [{"name": None}])
    rows = list(r.rows(None))
    a = rows[0][2].a
    check(a["a"] == "=1+1" and a["b"] == 5 and a["c"] == model.Stamp("date", "2026-12-01") and a["d"] == 2.5
          and rows[0][1] == "u1", f"numbers, dates and texts come back ({a})")
    check(r.bad[3] == [("b", "a formula")] and rows[1][2].a["b"] is None, f"a formula cell is listed ({r.bad})")
    r.close()


for part in (hostile, limits, project_bomb, damaged, names, drivers, excel):
    section(part)
check(sha(main) == before, "after all of it the main file has the same bytes")
done()
