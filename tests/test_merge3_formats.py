r"""Proofs 6 to 8 and 12: the image read back equals a later read (shapefile with Arabic names, 254 bytes, dates,
64-bit integers, reals, a blob left out), also after another program rewrote the file; a stored conversion and its
inverse for Ain el Abd and Egypt 1907; arcs sent as a shapefile; GeoPackage row numbers are not used again.

Run:  engine\bin\python-qgis.bat tests\test_merge3_formats.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, diwan_file, edit_copy, section, square_wkt, work, srs, main_rows  # noqa

import json  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402

from biruni.merge3 import intake, model, ticket  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

ARABIC = (("اسم المالك الكامل", ogr.OFTString), ("ملاحظات", ogr.OFTString), ("تاريخ", ogr.OFTDate),
          ("رقم", ogr.OFTInteger64), ("مساحة", ogr.OFTReal), ("مرفق", ogr.OFTBinary), ("n", ogr.OFTInteger))


def made(name, count=5, epsg=32637, x=500000, y=2700000):
    rows = []
    for i in range(count):
        rows.append((square_wkt(x + 20 * i, y), {
            "اسم المالك الكامل": f"مالك {i} " + "ا" * 200, "ملاحظات": "  نص ", "تاريخ": "2026/12/0%d" % (i + 1),
            "رقم": 12345678901234 + i, "مساحة": 100.123456789 + i, "n": i}))
    return diwan_file(name, ogr.wkbPolygon, rows, ARABIC, epsg=epsg)


def image_of(p, c):
    side = json.load(open(c + ".diwan.json", encoding="utf-8"))
    t = ticket.find(p, side["ticket"])
    n, info = t.table("t")
    return t, n, info


def later(c, info):
    r = intake.open_copy(c, info["driver"], [{"name": "t"}])
    out = {}
    for _fid, uid, state in r.rows("t"):
        out[uid] = (state.g, {info["cmap"][k]: v for k, v in state.a.items() if k in info["cmap"]})
    r.close()
    return out


def proof6():
    p = made("shp")
    c = os.path.join(work, "shp_copy.shp")
    road.export(p, "t", c, leave_out=["مرفق"])     # today's export cannot write a blob to a shapefile at all
    t, n, info = image_of(p, c)
    now = later(c, info)
    check(len(now) == 5 and all((t.image(n, u).g, t.image(n, u).a) == now[u] for u in now),
          "the image equals a later read of the same files")
    check("مرفق" not in info["sent"] and len(info["sent"]) == 6, f"the left-out blob is not sent ({info['sent']})")

    def program(lyr):
        lyr.CreateField(ogr.FieldDefn("Shape_Leng", ogr.OFTReal))
        fs = list(lyr)
        lyr.DeleteFeature(fs[1].GetFID())
        ds = lyr.GetDataset() if hasattr(lyr, "GetDataset") else None
        if ds is not None:
            ds.ExecuteSQL("REPACK " + lyr.GetName())

    edit_copy(c, program)
    now = later(c, info)
    check(len(now) == 4 and all((t.image(n, u).g, t.image(n, u).a) == now[u] for u in now),
          "after a repack, a deleted row and an added column the other rows are equal to their image")
    t.shut()
    plan = road.plan_return(p, "t", c, work)
    check(plan.counts["theirs"] == 0 and plan.open() == 0 and len(plan.patch().dels) == 1 and not plan.patch().sets
          and not plan.patch().adds, f"only the deleted row shows ({plan.counts})")
    plan.close()


def proof7():
    from biruni.merge3 import values  # noqa: F401

    for epsg, x, y in ((22992, 615000, 810000), (20438, 500000, 2700000)):
        main_wkt = srs(epsg).ExportToWkt(["FORMAT=WKT2_2019"])
        pipeline = road.default_pipeline(main_wkt, x, y)
        print(f"   EPSG:{epsg} default operation: {pipeline}")
        forward, back = road.converter(main_wkt, pipeline, False), road.converter(main_wkt, pipeline, True)
        wgs = forward([(x, y)])[0]
        rt = back([wgs])[0]
        check(abs(rt[0] - x) < 0.001 and abs(rt[1] - y) < 0.001, f"EPSG:{epsg} there and back within 1 mm ({rt})")
        p = made(f"kml{epsg}", 3, epsg, x, y)
        c = os.path.join(work, f"kml{epsg}.kml")
        road.export(p, "t", c)
        t, n, info = image_of(p, c)
        stored = t.meta["pipeline"]
        t.shut()
        check(stored == pipeline or stored.startswith("+proj"), "the operation is stored in the ticket")
        plan = road.plan_return(p, "t", c, work)
        check(plan.open() == 0 and not plan.patch().sets and not plan.patch().adds, f"untouched KML ({plan.counts})")
        plan.close()
        # move one vertex by exactly the conversion of a known point
        target = (x + 20 + 10 + 3, y + 10 + 4)
        lonlat = forward([target])[0]
        old = forward([(x + 20 + 10, y + 10)])[0]
        text = open(c, encoding="utf-8").read()
        import re

        def moved(match):
            pts = []
            for pair in match.group(1).split():
                a, b = (float(v) for v in pair.split(",")[:2])
                if abs(a - old[0]) < 1e-7 and abs(b - old[1]) < 1e-7:
                    a, b = lonlat
                pts.append(f"{a:.15g},{b:.15g}")
            return "<coordinates>" + " ".join(pts) + "</coordinates>"

        open(c, "w", encoding="utf-8").write(re.sub(r"<coordinates>(.*?)</coordinates>", moved, text))
        plan = road.plan_return(p, "t", c, work)
        patch = plan.patch()
        check(len(patch.sets) == 1 and plan.open() == 0, f"one shape changed ({len(patch.sets)}, {plan.open()})")
        if patch.sets:
            g = ogr.CreateGeometryFromWkb(patch.sets[0][3].g).GetGeometryRef(0)
            pts = [(g.GetX(i), g.GetY(i)) for i in range(g.GetPointCount())]
            near = min(pts, key=lambda q: (q[0] - target[0]) ** 2 + (q[1] - target[1]) ** 2)
            same = sum(1 for q in pts if q in ((x + 20, y), (x + 30, y), (x + 20, y + 10)))
            check(abs(near[0] - target[0]) < 0.001 and abs(near[1] - target[1]) < 0.001 and same >= 3,
                  f"the moved vertex lands within 1 mm and the others are the base's bit for bit ({near}, {same})")
        plan.close()


def proof8():
    wkt = ("CURVEPOLYGON(COMPOUNDCURVE((500000 2700000,500010 2700000),CIRCULARSTRING(500010 2700000,500015 "
           "2700005,500010 2700010),(500010 2700010,500000 2700010,500000 2700000)))")
    p = diwan_file("arcs", ogr.wkbCurvePolygon, [(wkt, {"n": 1})], (("n", ogr.OFTInteger),))
    c = os.path.join(work, "arcs.shp")
    road.export(p, "t", c)
    plan = road.plan_return(p, "t", c, work)
    check(plan.open() == 0 and not plan.patch().sets, f"arcs sent as short lines and untouched: no change "
                                                      f"({plan.counts})")
    plan.close()

    def move(lyr):
        f = lyr.GetNextFeature()
        g = f.GetGeometryRef()
        ring = g.GetGeometryRef(0) if g.GetGeometryCount() else g
        for i in range(ring.GetPointCount()):
            if abs(ring.GetX(i) - 500000) < 1e-6 and abs(ring.GetY(i) - 2700010) < 1e-6:
                ring.SetPoint_2D(i, 499999, 2700012)
        f.SetGeometry(g)
        lyr.SetFeature(f)

    edit_copy(c, move)
    plan = road.plan_return(p, "t", c, work)
    kinds = [g.kind for g in plan.groups()]
    check(kinds == ["ARCS"] and not plan.patch().sets, f"one vertex moved gives the arcs question ({kinds})")
    plan.close()
    check("CURVE" in main_rows(p, wkt=True)[1], "the main file keeps its arcs")


def proof12():
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer

    mem = QgsVectorLayer("Point?crs=EPSG:32637&field=n:integer", "m", "memory")
    for i in range(3):
        f = QgsFeature(mem.fields())
        f.setGeometry(QgsGeometry.fromWkt("POINT(1 1)"))
        mem.dataProvider().addFeatures([f])
    path = os.path.join(work, "writer.gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName, opts.layerName = "GPKG", "w"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsProject.instance().transformContext(), opts)
    lyr = QgsVectorLayer(path + "|layername=w", "w", "ogr")
    top = max(f.id() for f in lyr.getFeatures())
    lyr.dataProvider().deleteFeatures([top])
    f = QgsFeature(lyr.fields())
    f.setGeometry(QgsGeometry.fromWkt("POINT(2 2)"))
    lyr.dataProvider().addFeatures([f])
    ids = sorted(x.id() for x in lyr.getFeatures())
    check(top not in ids, f"a deleted row number is not given again ({top} -> {ids})")


for part in (proof6, proof7, proof8, proof12):
    section(part)
done()
