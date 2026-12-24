r"""read_values.py: numbers, dates, bytes and coordinate columns as people write them (review 12-24, C6).

Every expected value is written by hand from what a reader of the cell would understand.

Run:  engine\bin\python-qgis.bat tests\test_read_values.py
"""
import datetime as dt
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins", "biruni"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

try:
    from biruni import read_values as rv
except ImportError:                      # outside the engine the package's __init__ cannot be imported
    import read_values as rv

failures = []


def check(cond, msg):
    if not cond:
        print("FAIL " + msg)
        failures.append(msg)


# cell -> the number it says, or why it is not read
CELLS = [
    ("0", 0), ("25.4", 25.4), ("-3", -3), ("+12.5", 12.5), ("5-", -5), ("−12.5", -12.5), ("–7", -7),
    ("12,5", 12.5), ("0,123", 0.123), ("1234,567", 1234.567), ("31.235", 31.235), ("1,234,567", 1234567),
    ("1.234.567", 1234567), ("1,234.5", 1234.5), ("1.234,5", 1234.5), ("1 234 567.8", 1234567.8),
    ("500 000", 500000), ("500\u00a0000", 500000), ("3\u202f000\u202f000", 3000000), ("1 234,567", 1234.567),
    ("345 030", 345030), ("1'250'000", 1250000),
    ("١٢٫٥", 12.5), ("۱۲۵٫۵۰", 125.5), ("١٬٢٥٠", 1250), ("١٬٢٥٠٬٠٠٠٫٧٥", 1250000.75), ("٤٥٠", 450),
    ("-١٢", -12), ("١٢-", -12), ("\u200f٤٥٠\u200f", 450), ("2500000.00", 2500000),
    ("1,250 ريال", 1250), ("ر.س 1,250,000", 1250000), ("ر.س 950,000", 950000), ("1,250.50 ر.س", 1250.5),
    ("SAR 1,200", 1200), ("١٬٢٥٠٬٠٠٠ ريال", 1250000), ("1.250.000 ج.م", 1250000), ("$ 75", 75),
    ("750000 ريال سعودي", 750000), ("٤٥٠ م²", 450), ("450 م2", 450), ("450 m2", 450), ("450m²", 450),
    ("450,5", 450.5), ("12.5 m", 12.5), ("25 متر مربع", 25), ("3 km", 3), ("12%", 12), ("30°", 30),
    ("1.5e3", 1500), ("2,500 m2", "ambiguous"),
    ("1,250", "ambiguous"), ("30,044", "ambiguous"), ("1,250 KWD", "ambiguous"),
    ("SAR 1.2M", "multiplier"), ("SAR 1.2m", "multiplier"), ("1.2M", "multiplier"), ("1.2 مليون", "text"),
    ("0501234567", "identifier"), ("050 123 4567", "identifier"), ("+966501234567", "identifier"),
    ("+966 50 123 4567", "identifier"), ("007", "identifier"), ("12345678901234567", "identifier"),
    ("", "empty"), ("   ", "empty"), (None, "empty"), ("abc", "text"), ("قطعة-5", "text"), ("م-5", "text"), ("5-10", "text"),
    ("12/03", "text"), ("30 15 20", "text"), ("-5-", "text"), ("12 34", "text"), ("1,23,4", "text"),
    ("١٢ أو ١٣", "text"), ("30°15'", "text"), ("nan", "text"), ("inf", "text"), ("-", "text"),
]
for cell, want in CELLS:
    got, why = rv.parse_number(cell), rv.unread_reason(cell)
    if isinstance(want, str):
        check(got is None and why == want, f"{cell!r}: wanted unread ({want}), got {got} {why}")
    else:
        check(got is not None and abs(got - want) < 1e-9 and why == "", f"{cell!r}: wanted {want}, got {got} {why}")
check(len(CELLS) >= 60, "the table holds at least 60 cells")

# the column decides what one cell cannot
check(rv.read_numbers(["950,000", "1,200,000"]).values == [950000, 1200000], "grouping shown by another cell")
check(rv.read_numbers(["30,044", "30,05"]).values == [30.044, 30.05], "decimal comma shown by another cell")
col = rv.read_numbers(["1,250", "950", "مجانا", ""])
check(col.values == [None, 950, None, None] and col.empty == 1
      and [(i, w) for i, _t, w in col.unread] == [(0, "ambiguous"), (2, "text")], f"unread rows are listed: {col}")
check(rv.read_numbers(["1,250", "950,000"], money=True).values == [1250, 950000], "a price column")
check(rv.read_numbers(["1,250", "3,5"], money=True).values == [1.25, 3.5], "a price column with decimal commas")
check(rv.parse_number("1,250", decimal=",") == 1.25 and rv.parse_number("1,250", decimal=".") == 1250, "told")
check(rv.parse_number("1.250", decimal=",") == 1250, "a dot is the group mark in a decimal-comma column")
check(rv.parse_number(True) is None and rv.parse_number(float("nan")) is None and rv.parse_number(7) == 7, "types")
check(rv.is_identifier("+201001234567") and not rv.is_identifier("250") and not rv.is_identifier(5), "identifiers")

check(sorted(["10", "2", None, "١", "b2", "b10", "NULL"], key=rv.sort_key)
      == ["١", "2", "10", "b2", "b10", None, "NULL"], "order field: numbers in number order, empty last")

# dates
D = rv.Date
DATES = [
    ("١٤٤٦/٠٣/١٢", D("hijri", 1446, 3, 12)), ("١١/٠٣/٢٠٢٤", D("gregorian", 2024, 3, 11)),
    ("٢٠٢٤-٠٣-١١", D("gregorian", 2024, 3, 11)), ("12/03/1446 هـ", D("hijri", 1446, 3, 12)),
    ("١٢/٠٣/٢٠٢٦م", D("gregorian", 2026, 3, 12)), ("2026/03/12 م", D("gregorian", 2026, 3, 12)),
    ("03/04/2026", D("gregorian", 2026, 4, 3)), ("25.04.2026", D("gregorian", 2026, 4, 25)),
    ("2026-03-12T14:05:00Z", D("gregorian", 2026, 3, 12)), ("12/03/2026 ٠٢:٠٥ م", D("gregorian", 2026, 3, 12)),
    ("12 مارس 2026", D("gregorian", 2026, 3, 12)), ("5-Apr-2026", D("gregorian", 2026, 4, 5)),
    (dt.date(2026, 3, 12), D("gregorian", 2026, 3, 12)), ("30/09/1447", D("hijri", 1447, 9, 30)),
    ("31/02/2026", None), ("12/03/26", None), ("2026/03/12 هـ", None), ("12/13/2026", None),
    ("12/03/1700", None), ("مارس", None), ("", None), ("12-03/2026", None), ("31/09/1447", None),
]
for text, want in DATES:
    got = rv.parse_date(text)
    check(got == want, f"date {text!r}: wanted {want}, got {got}")
check(rv.parse_date("12/03/26", two_digit_years=True) == D("gregorian", 2026, 3, 12), "two-digit year when allowed")
check(rv.date_order(["03/04/2026", "25/04/2026"]) == rv.Order("dmy", True), "day first proven")
check(rv.date_order(["04/25/2026", "03/04/2026"]) == rv.Order("mdy", True), "month first proven")
check(rv.date_order(["03/04/2026"]) == rv.Order("dmy", False), "day first by default, and said")
got = rv.read_dates(["03/04/2026", "05/04/2026", "25/04/2026", "", "x"])
check([d and d.month for d in got.values] == [4, 4, 4, None, None] and got.unread == [(4, "x")] and got.empty == 1,
      f"one order for the column: {got}")
got = rv.read_dates(["25/04/2026", "04/26/2026"])
check(got.order.conflict and got.values[1] is None and got.unread == [(1, "04/26/2026")], "mixed orders")
check([rv.calendar_of(y) for y in (1446, 2026, 1600, 26)] == ["hijri", "gregorian", None, None], "calendar_of")
check(rv.calendar_of(2026, "م") == "gregorian" and rv.calendar_of(1446, "م") is None, "the م mark")

# bytes
arabic = "الاسم,lon,lat\n" + "حي الروضة,46.71,24.69\n" * 20000
raw = arabic.encode("utf-8")
check(len(raw) > 262144, "longer than the sniffed part")
for cut in range(262144, 262144 + 30):                    # every position inside a line, letters cut in two
    d = rv.decode_text(raw[:cut], truncated=True)
    if d.encoding != "utf-8" or not d.text.startswith("الاسم") or d.replaced or not d.text.endswith("\n"):
        check(False, f"UTF-8 cut at {cut}: {d.encoding} {d.text[:12]!r}")
        break
d = rv.decode_text("حي الروضة".encode("utf-8")[:-1], truncated=True)     # no line break at all
check(d.encoding == "utf-8" and d.text == "حي الروض", f"a single cut line: {d}")
for enc in ("utf-16", "utf-32"):
    d = rv.decode_text("lat\tlon\r\n24.7\t46.7\r\n".encode(enc))
    check(d.encoding == enc and d.text.startswith("lat\tlon"), f"{enc} with BOM: {d}")
check(rv.decode_text("lat\tlon\r\n1\t2".encode("utf-16")[:-1], truncated=True).text == "lat\tlon\r\n", "cut UTF-16")
d = rv.decode_text("\ufeffالاسم".encode("utf-8"))
check(d == rv.Decoded("الاسم", "utf-8"), f"UTF-8 BOM: {d}")
table = "الاسم,المدينة\nمحمد عبد الله,الرياض\nقطعة أرض سكنية,جدة\n"
d = rv.decode_text(table.encode("cp1256"))
check(d.encoding == "cp1256" and d.text == table, f"cp1256: {d.encoding}")
french = "Ville;Propriétaire\nOrléans;Hélène Lefèvre\nÉvry;André Périgné\n"
d = rv.decode_text(french.encode("cp1252"))
check(d.encoding == "cp1252" and d.text == french, f"cp1252: {d.encoding}")
damaged = ("الرياض وجدة والدمام\n" * 5).encode("utf-8") + "ال".encode("utf-8")[:-1] + b"\n"
d = rv.decode_text(damaged)
check(d.encoding == "utf-8" and d.replaced == 1, f"one damaged letter: {d.encoding} {d.replaced}")
check(rv.decode_text(b"\x89PNG\0\0\0").text is None, "binary")
check(rv.encoding_label("cp1256") == "windows-1256", "label")
value = "الرياض".encode("utf-8")[:-1]
check(rv.decode_value(value, "utf-8") == "الريا" and rv.decode_value(b"\xff\xfeab", "utf-8") is None, "DBF field")


# coordinate columns
def cols(headers, *rows):
    g = rv.xy_columns(headers, [list(r) for r in rows])
    return g and (g.x, g.y, g.kind, g.by, g.sure, g.swapped, g.decimal)


def expect(got, want, msg):
    check(got == want, f"{msg}: wanted {want}, got {got}")


expect(cols(["lat", "lon"], ["30,044", "31,235"], ["30,051", "31,229"]), (1, 0, "geographic", "header", True, False,
                                                                           ","), "decimal comma, 3 decimals")
expect(cols(["النقطة", "شرقيات", "شماليات", "المنسوب"], ["1", "500000", "2400000", "612"]),
       (1, 2, "projected", "header", True, False, None), "Arabic easting/northing")
expect(cols(["point", "lat", "lon"], ["1", "24.7136", "46.6753"]), (2, 1, "geographic", "header", True, False, "."),
       "lat lon")
expect(cols(["خط العرض", "خط الطول"], ["٢٤٫٧١٣٦", "٤٦٫٦٧٥٣"]), (1, 0, "geographic", "header", True, False, None),
       "Arabic headers and digits")
expect(cols(["N", "E"], ["2734567.21", "668123.40"]), (1, 0, "projected", "header", True, False, "."), "N, E")
expect(cols(["Easting (m)", "Northing (m)"], ["2734567", "668123"]), (1, 0, "projected", "header", False, True, None),
       "names say one thing, values the other")
expect(cols(["الطول", "العرض"], ["12", "8"], ["15", "9"]), None, "length and width of a building")
expect(cols(["الطول", "العرض"], ["46.6753", "24.7136"]), (0, 1, "geographic", "header", True, False, "."),
       "طول / عرض with degrees")
expect(cols(["", ""], ["24.7136", "46.6753"]), (1, 0, "geographic", "values", True, True, "."), "Saudi, no header")
expect(cols(["", ""], ["46.6753", "24.7136"]), (0, 1, "geographic", "values", True, False, "."), "Saudi, x first")
expect(cols(["a", "b"], ["30.0444", "31.2357"])[4], False, "Cairo, no header: cannot be sure")
expect(cols(["a", "b"], ["25.5123", "30.2217"])[4], False, "western Egypt: cannot be sure")
expect(cols(["a", "b"], ["500000", "2400000"]), (0, 1, "projected", "values", True, False, None), "UTM by values")
expect(cols(["a", "b"], ["615432", "812345"])[2:5], ("projected", "values", False), "Egypt Red Belt, no header")
expect(cols(["name", "phone"], ["x", "0501234567"]), None, "no coordinates")
check(rv.axis_of("Point Easting")[0] == "x" and rv.axis_of("النقطة") == (None, False), "axis_of")
check(rv.find_header(["رقم الجوال", "رقم الهوية", "رقم القطعة"], ["رقم القطعة", "no", "رقم"]) == 2, "exact first")
check(rv.find_header(["Phone number", "Plot"], ["no", "plot"]) == 1, "no substring match for short names")
check(not rv.looks_like_header(["1", "500000", "2500000", "10", "C"]) and
      rv.looks_like_header(["Point", "E", "N", "Z"]), "a data row with a letter code")

# speed: 200,000 cells
cells = [f"{i},5" if i % 4 == 0 else f"{500000 + i}.25" if i % 4 == 1 else f"١٬{i % 900 + 100}" if i % 4 == 2
         else f"{i} ريال" for i in range(200000)]
start = time.perf_counter()
col = rv.read_numbers(cells)
took = time.perf_counter() - start
print(f"200,000 cells in {took:.2f} s, unread {len(col.unread)}")
check(took < 8, "fast enough")
start = time.perf_counter()
got = rv.read_dates([f"{i % 28 + 1:02d}/{i % 12 + 1:02d}/{2000 + i % 25}" for i in range(200000)])
took = time.perf_counter() - start
print(f"200,000 dates in {took:.2f} s")
check(took < 8 and not got.unread, "dates fast enough")

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
