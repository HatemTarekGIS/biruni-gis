"""Tables, chats and dates read as they are written (review 12-24, L27-1..3 and 6..9, L16-01..03, L18-06/07/09,
L25-01/05). References: hand calculation, the published Umm al-Qura date 1445/09/01 = 2024-03-11, pyproj from the
engine's Python for UTM.

Run:  engine\\bin\\python-qgis.bat tests\\test_tables_read_right.py
"""
import datetime as dt
import os
import sys
import tempfile
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from biruni import arabic_text, calendars, smart_table as st, text_encoding as te  # noqa: E402

TMP = tempfile.mkdtemp(prefix="biruni_read_")
WGS = QgsCoordinateReferenceSystem("EPSG:4326")
failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def part(fn):
    print(f"--- {fn.__name__}")
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        check(False, f"{fn.__name__} raised {e!r}")


def write(name, text, enc="utf-8"):
    path = os.path.join(TMP, name)
    with open(path, "wb") as f:
        f.write(text.encode(enc))
    return path


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) <= tol


def table(rows):
    h, d = st.split_header(rows)
    return h, d, st.detect(h, d)


def points(rows):
    h, d, det = table(rows)
    return h, det, [(x, y) for _k, x, y, _w in st.locate(d, det).rows]


# ---- L27-1
def spaced_thousands():
    for text, want in (("500 000", 500000), ("345 030", 345030), ("3 000 000", 3000000), ("500\u00a0000", 500000),
                       ("1 234 567.8", 1234567.8), ("500 000 E", 500000), ("-500 000", -500000)):
        check(near(st.parse_angle(text)[0], want), f"parse_angle({text!r}) = {want} ({st.parse_angle(text)[0]})")
    check(near(st.parse_angle("30 30 0")[0], 30.5) and near(st.parse_angle("30 30")[0], 30.5),
          "degrees and minutes written apart are still angles")
    check(st.parse_number("30 30 0") is None and near(st.parse_number("1 234,5"), 1234.5),
          "spaces are only thousands in groups of three")
    _h, det, p = points([["x", "y"], ["500 000", "3 000 000"], ["500 100", "3 000 200"]])
    check(det.mode == "projected" and p and p[0] == (500000, 3000000), f"grouped x/y table ({p[:1]})")


# ---- L27-2
def decimal_comma():
    rows = [["name", "lat", "lon"], ["a", "30,044", "31,235"], ["b", "30,051", "31,236"]]
    h, det, p = points(rows)
    check(det.mode == "geographic" and h[det.x] == "lon" and h[det.y] == "lat", f"lat/lon, not a pair ({det.mode})")
    check(p and near(p[0][0], 31.235) and near(p[0][1], 30.044), f"at 31.235, 30.044 ({p[:1]})")
    _h, det, p = points([["c1", "c2"], ["30,044", "31,235"], ["30,051", "31,236"]])
    check(det.mode != "pair", f"unnamed decimal commas are not 'lat,lon' ({det.mode})")
    check(det.mode == "" or not det.sure, "and are never taken as sure")
    _h, det, p = points([["location"], ["30,044"], ["30,051"]])
    check(det.mode == "pair", "a column called location is still a pair")


def which_is_which():
    _h, _d, det = table([["name", "lat", "lon"], ["A", 30.04, 31.23]])
    check(det.sure, "named columns that agree with their values are sure")
    _h, _d, det = table([["name", "lat", "lon"], ["A", 46.67, 24.71], ["B", 120.5, 24.8]])
    check(det.swapped and not det.sure, "swapped against the names: not sure")
    h, d, det = table([["a", "b"], [31.2357, 30.0444], [31.2401, 30.0501]])
    check(det.mode == "geographic" and h[det.x] == "a" and not det.sure, "unnamed Egyptian degrees: not sure")


# ---- L27-3
def gdal_options():
    from osgeo import gdal, ogr

    path = os.path.join(TMP, "s.ods")
    ds = ogr.GetDriverByName("ODS").CreateDataSource(path)
    lyr = ds.CreateLayer("Sheet1")
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    lyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
    for i in range(3):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("name", f"n{i}")
        f.SetField("val", i)
        lyr.CreateFeature(f)
    ds = None

    def names():
        d = ogr.Open(path)
        layer = d.GetLayer(0)
        d0 = layer.GetLayerDefn()
        return [d0.GetFieldDefn(i).GetName() for i in range(d0.GetFieldCount())], layer.GetFeatureCount()

    before = names()
    rows = st.read_rows(path)
    check(rows[0][:2] == ["name", "val"] and len(rows) == 4, f"the header row is read as a row ({rows[:2]})")
    check(names() == before, f"other reads of the file are unchanged ({before} -> {names()})")
    check(gdal.GetConfigOption("OGR_ODS_HEADERS") is None and gdal.GetConfigOption("OGR_XLS_HEADERS") is None,
          "no engine-wide option is left set")
    try:
        st.read_rows(path, sheet="no such sheet")
    except Exception:  # noqa: BLE001
        pass
    check(gdal.GetConfigOption("OGR_ODS_HEADERS") is None, "also after a failed read")
    seen = []

    def other():
        for _ in range(30):
            seen.append(st.read_rows(path)[0][:2])

    threads = [threading.Thread(target=other) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check(len(seen) == 60 and all(r == ["name", "val"] for r in seen) and names() == before,
          "two threads reading at once")


# ---- L27-6
def mixed_wkt():
    h, d, det = table([["wkt"], ["POINT(31 30)"], ["LINESTRING(31 30,32 31)"], ["POINT(31.1 30.1)"],
                       ["POLYGON((0 0,1 0,1 1,0 0))"], ["POINT(oops)"]])
    layer, located = st.build_layer(h, d, det, WGS, "mixed")
    layers = [layer] + located.others
    check(sorted(x.featureCount() for x in layers) == [1, 1, 2],
          f"one layer per kind of shape ({[x.featureCount() for x in layers]})")
    check(located.failed == [4], f"the unreadable row is counted ({located.failed})")
    check(len({x.name() for x in layers}) == 3, "the layers have their own names")


# ---- L27-7, L16 and row numbers
def utf16_and_western():
    path = write("u16.csv", "الاسم\tlat\tlon\nمدرسة\t30.04\t31.23\n", "utf-16")
    rows = st.read_rows(path)
    check(rows[0] == ["الاسم", "lat", "lon"] and rows[1][0] == "مدرسة", f"Excel Unicode text ({rows[:2]})")
    path = write("west.csv", "name;lat;lon\n" + "Müller Straße à côté;48,1;11,5\n" * 30, "cp1252")
    check(st.read_rows(path)[1][0] == "Müller Straße à côté", f"Western European ({st.read_rows(path)[1][0]})")
    check(st.row_numbers([["a", "b"], [], ["1", "2"], ["", ""], ["x", "y"]]) == [3, 5], "row numbers of the file")


# ---- L27-9
def identifiers():
    h, d, det = table([["id", "phone", "n", "lat", "lon"],
                       ["29801011234567890", "+201001234567", "12", "30.1", "31.2"]])
    layer, _located = st.build_layer(h, d, det, WGS, "ids")
    f = next(layer.getFeatures())
    check(f["id"] == "29801011234567890" and f["phone"] == "+201001234567" and f["n"] == 12,
          f"long ids and phone numbers stay text ({f.attributes()[:3]})")
    from biruni.algorithms import clean_table

    kind = clean_table.detect_kind(["+201001234567", "+966501234567"])[0]
    check(kind == "code", f"Clean my table keeps the + too ({kind})")


# ---- L27-8
def one_cut_value():
    good = [f"حي الروضة {i}".encode("utf-8") for i in range(200)]
    cut = "شارع الملك".encode("utf-8")[:-1]
    ranked = te.rank_encodings(good + [cut])
    check(ranked and ranked[0][0] == "utf-8", f"one value cut inside a letter keeps UTF-8 ({ranked[:2]})")
    check(te.rank_encodings(["شارع".encode("cp1256")] * 20)[0][0] == "cp1256", "cp1256 is still cp1256")
    check(all(e != "utf-8" for e, _s, _c in te.rank_encodings([b"Caf\xe9"])), "a lone last byte is no UTF-8")
    te.repair_mojibake("Ã©tÃ© Ã")


# ---- L16-01
def large_utf8():
    from biruni.add_data import detect

    head = "الاسم,lon,lat\n"
    row = "حي الروضة,31.2,30.1\n"
    for pad in range(4):     # whatever byte the cut lands on
        path = write(f"big{pad}.csv", head + "x" * pad + ",31,30\n" + row * 12000)
        info = detect.sniff_table(path)
        check(info["encoding"] == "UTF-8" and info["header"][0] == "الاسم", f"large Arabic CSV, pad {pad} "
              f"({info['encoding']})")


# ---- L16-03
def arabic_digit_csv():
    from biruni.add_data import detect, dialog

    path = write("ar.csv", "الاسم,lon,lat\nمدرسة ٥,٣١٫٢٣,٣٠٫٠٤\nمسجد,31.25,30.05\nخطأ,abc,30\n"
                 + "بيت,31.26,30.06\n" * 4)
    item = detect.detect(path, "EPSG:4326")[0]
    check(item["xy"] == ("lon", "lat"), "columns")
    layer = dialog.make_layer(item)
    pts = [f.geometry().asPoint() for f in layer.getFeatures() if not f.geometry().isNull()]
    check(len(pts) == 6 and near(pts[0].x(), 31.23) and near(pts[0].y(), 30.04), f"Arabic digits add ({len(pts)})")
    check(next(layer.getFeatures())["الاسم"] == "مدرسة ٥", "other columns are as written")
    said = " · ".join(dialog.facts(item))
    check("4" in said and "lon" in said, f"the card says which row is left out ({said})")
    path = write("u16b.csv", "name\tlon\tlat\na\t31.2\t30.1\n", "utf-16")
    items = detect.detect(path, "EPSG:4326")
    layer = dialog.make_layer(items[0])
    check(layer is not None and layer.featureCount() == 1, "a UTF-16 table adds")


# ---- L16-02
def field_to_finish():
    from biruni.algorithms import field_to_finish as ftf

    e, n = 500000.0, 2400000.0
    for head in ("النقطة,شرقيات,شماليات,المنسوب,الكود", "Name,Easting,Northing,Z,Code"):
        pts, order = ftf.read_delimited(f"{head}\n1,{e},{n},5,A\n")
        check(order == "EN" and pts[0].e == e and pts[0].n == n, f"{head}: {order}")
    pts, order = ftf.read_delimited("point,lon,lat,h,code\n1,46.7,24.7,600,A\n")
    check(order == "EN" and pts[0].e == 46.7, f"lon,lat header: {order}")
    pts, order = ftf.read_delimited(f"رقم,أ,ب,ج,د\n1,{e},{n},5,A\n")
    check(order == "EN" and pts[0].e == e, f"unknown header: the values decide ({order})")
    info = {}
    pts, order = ftf.read_delimited("Point,North,East,Z,Code\n1,500 000,x,5,A\n2,2400000,500000,5,A\n"
                                    "3,2400100,abc,5,A\n4,9\n", report=info)
    check(len(pts) == 1 and info["unread"] == [2, 4, 5], f"rows not read are listed by line ({info.get('unread')})")
    check(info["sure"], "a header that names the columns is sure")
    info = {}
    ftf.read_delimited("1,500000,600000,5,A\n", report=info)
    check(not info["sure"], "no header and alike values: not sure")


# ---- L18-06
def text_dates():
    from biruni.algorithms import ss_autocorr as ss

    info = {}
    got = ss._times(["03/04/2026", "05/04/2026", "25/04/2026", "٠٧/٠٤/٢٠٢٦ 14:30", "31/02/2026", "", None], info)
    days = [str(v)[:10] for v in got]
    check(days[:4] == ["2026-04-03", "2026-04-05", "2026-04-25", "2026-04-07"], f"day first ({days[:4]})")
    check(str(got[3]) == "2026-04-07T14:30:00", f"the time is kept ({got[3]})")
    check(days[4:] == ["NaT"] * 3 and info["order"] == "dmy", f"an impossible date is not read ({days[4:]})")
    got = ss._times(["04/25/2026", "04/03/2026"], info)
    check(str(got[1])[:10] == "2026-04-03" and info["order"] == "mdy", "month first when the column proves it")
    got = ss._times(["2026-04-03", "2026-04-03T10:20:30Z", "2024", 2023, "1445/09/01", "3 April 2026"], info)
    check([str(v)[:10] for v in got] == ["2026-04-03", "2026-04-03", "2024-01-01", "2023-01-01", "2024-03-11",
                                         "2026-04-03"], f"other forms ({[str(v)[:10] for v in got]})")


# ---- L18-09
def utm_band_s():
    from pyproj import Transformer

    from biruni.algorithms import whatsapp_locations as wa

    lon, lat = Transformer.from_crs("EPSG:32638", "EPSG:4326", always_xy=True).transform(440000, 3690000)
    got = wa.parse_utm_text("38S 440000 3690000")
    check(got and near(got[0], lat) and near(got[1], lon), f"band S near Baghdad ({got})")
    got = wa.parse_utm_text("38S 440000 3690000", area_lat=-55.0)
    check(got and got[0] < 0, "a southern project keeps S as South")
    got = wa.parse_utm_text("23S 330000 7400000")
    check(got and got[0] < 0, "S with a northing outside band S is South")
    got = wa.parse_utm_text("38R 670000 2730000")
    check(got and 24 < got[0] < 25, "band R is unchanged")


# ---- L25-01, L25-05
def dates_and_signs():
    for text, want in (("١١/٠٣/٢٠٢٤", "gregorian"), ("٢٠٢٤-٠٣-١١", "gregorian"), ("١٤٤٥/٠٩/٠١", "hijri"),
                       ("2024/03/11 م", "gregorian"), ("١٤٤٥/٠٩/٠١ هـ", "hijri")):
        check(calendars.detect_calendar(text) == want, f"{text}: {calendars.detect_calendar(text)}")
    g = calendars.convert("١١/٠٣/٢٠٢٤", "gregorian")
    check(g and g[0] == dt.date(2024, 3, 11), f"converts to itself ({g})")
    g = calendars.convert("١٤٤٥/٠٩/٠١", "gregorian")
    check(g and g[0] == dt.date(2024, 3, 11), f"Hijri still converts ({g})")
    for text, want in (("-12.5", -12.5), ("−5", -5), ("-٥", -5), ("5-", -5), ("\u200f-7", -7), ("- 7", -7),
                       ("قطعة-5", 5), ("قطعة - 5", 5), ("5-7", 5), ("درجة -3", -3), ("12.5", 12.5)):
        got = arabic_text.parse_number(text)
        check(got == want, f"parse_number({text!r}) = {want} ({got})")


def dialog_says():
    from qgis.core import QgsProject

    from biruni.smart_table_dialog import SmartTableDialog

    dlg = SmartTableDialog(None)
    dlg.load_text("a\tb\n31.2357\t30.0444\n\n31.2401\t30.0501\nx\t30\n" + "31.25\t30.06\n" * 5)
    said = dlg.summary.text()
    check("«a»" in said and "«b»" in said, f"an unsure choice of columns is said before adding ({said[:200]})")
    check("Rows without a location: 5" in said, "the unread row has its number in the pasted text")
    dlg._swap()
    check("«a»" not in dlg.summary.text(), "after the user swaps, it is the user's choice")
    dlg.load_text("wkt\nPOINT(31 30)\nLINESTRING(31 30,32 31)\n")
    dlg.into_project.setChecked(False)
    QgsProject.instance().clear()
    dlg._add()
    check(len(QgsProject.instance().mapLayers()) == 2, "both kinds of shape are added")
    QgsProject.instance().clear()


def prices_are_not_places():
    _h, _d, det = table([["price", "area"], ["250000", "120000"], ["300000", "150000"]])
    check(det.mode == "", f"two six-figure columns without names are not coordinates ({det.mode})")


def speed():
    import time

    rows = [["name", "lat", "lon"]] + [[f"n{i}", f"{30 + i * 1e-6:.6f}", f"{31 + i * 1e-6:.6f}"]
                                       for i in range(200000)]
    path = write("big.csv", "\n".join(",".join(r) for r in rows))
    t = time.time()
    h, d = st.split_header(st.read_rows(path))
    det = st.detect(h, d)
    loc = st.locate(d, det)
    took = time.time() - t
    check(len(loc.rows) == 200000 and took < 30, f"200,000 rows in {took:.1f} s")


for fn in (spaced_thousands, decimal_comma, which_is_which, gdal_options, mixed_wkt, utf16_and_western, identifiers,
           one_cut_value, large_utf8, arabic_digit_csv, field_to_finish, text_dates, utm_band_s, dates_and_signs,
           dialog_says, prices_are_not_places, speed):
    part(fn)
print("ALL PASS" if not failures else f"{len(failures)} FAILED")
app.exitQgis()
sys.exit(1 if failures else 0)
