"""Smart table import: turn a spreadsheet or CSV into points without asking the
user which column is which.

Understands decimal degrees, degrees-minutes-seconds in all the usual spellings
(30°02'15"N, 30 2 15.5, N 30-02-15, ٣٠°٢'…), Arabic-Indic digits and
separators, map links (Google Maps / WhatsApp locations), "lat, lon" in one
column, WKT, and projected coordinates (UTM and local grids). Pure Python
except the reading of .xls/.ods files (GDAL) - testable headless.
"""
import csv
import io
import math
import os
import re
from dataclasses import dataclass, field

from . import read_values as rv

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

LON_NAMES = ("lon", "long", "lng", "longitude", "longtitude", "x", "easting", "east", "e", "x_coord", "xcoord",
             "coord_x", "point_x", "خط الطول", "الطول", "طول", "شرقيات", "شرقي", "الشرقيات", "س", "اكس",
             "الاحداثي السيني", "إحداثي س")
LAT_NAMES = ("lat", "latitude", "y", "northing", "north", "n", "y_coord", "ycoord", "coord_y", "point_y",
             "خط العرض", "العرض", "عرض", "شماليات", "شمالي", "الشماليات", "ص", "واي", "الاحداثي الصادي", "إحداثي ص")
PAIR_NAMES = ("coordinates", "coordinate", "coords", "location", "latlon", "latlng", "lat_lon", "lat/lon", "position",
              "gps", "link", "map", "maps", "url", "الموقع", "الإحداثيات", "الاحداثيات", "اللوكيشن", "رابط", "الرابط")
WKT_RE = re.compile(r"^\s*(MULTI)?(POINT|LINESTRING|POLYGON)\s*(Z|M|ZM)?\s*\(", re.I)
LINK_3D4D_RE = re.compile(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)")
LINK_RE = re.compile(r"(?:[?&](?:q|query|ll|daddr|destination)=(?:loc:)?|@|/place/|geo:)(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")
PAIR_RE = re.compile(r"^\s*\(?\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*\)?\s*$")
MAX_CLIPBOARD_BYTES = 20 * 1024 * 1024
MAX_CLIPBOARD_ROWS = 200_000


def normalise_text(value):
    if value is None:
        return ""
    s = str(value).translate(ARABIC_DIGITS)
    return s.replace("٫", ".").replace("٬", ",").replace("،", ",").replace("−", "-").strip()


def parse_number(value):
    """A float from numbers and number-like text; None when it isn't one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    s = normalise_text(value)
    if re.search(r"[\s']", s):
        if re.fullmatch(r"[+-]?[\d\s.,']+", s):       # thousands written apart, in threes: «30 30 0» is not 30300
            return rv.parse_number(value)
        return None
    if not s:
        return None
    s = _plain_number_text(s)
    if s is None:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


_GROUPS_COMMA = re.compile(r"\d{1,3}(?:,\d{3})+")
_GROUPS_DOT = re.compile(r"\d{1,3}(?:\.\d{3})+")


def _plain_number_text(s):
    """Number text with thousands separators and decimal commas turned into what float() reads, or None when the
    separators are ambiguous ('1,234' may be 1234 or 1.234) or make no sense."""
    sign = ""
    if s[:1] in "+-":
        sign, s = s[0], s[1:]
    has_comma, has_dot = "," in s, "." in s
    if has_comma and has_dot:                       # the last separator is the decimal one: 1,234.5 and 1.234,5
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thou = "." if dec == "," else ","
        head, _, tail = s.rpartition(dec)
        if dec in head or thou in tail:
            return None
        return sign + head.replace(thou, "") + "." + tail
    if has_comma:
        if s.count(",") > 1:                        # 1,234,567: grouping
            return sign + s.replace(",", "") if _GROUPS_COMMA.fullmatch(s) else None
        head, tail = s.split(",")
        if len(tail) == 3 and not head.startswith("0") and head:
            return None                             # 1,234: thousands or decimals? not guessed
        return sign + head + "." + tail             # decimal comma: 12,5 and 0,123
    if s.count(".") > 1:                            # 1.234.567: grouping the European way
        return sign + s.replace(".", "") if _GROUPS_DOT.fullmatch(s) else None
    return sign + s


_HEMI = {"n": 1, "s": -1, "e": 1, "w": -1, "ش": 1, "ج": -1, "ق": 1, "غ": -1}
_HEMI_WORDS = {"شمال": "n", "جنوب": "s", "شرق": "e", "غرب": "w"}


def parse_angle(value):
    """Decimal degrees from 30.5, '30°30\\'00"N', '30 30 0', 'N 30-30-00', 'W12d5m'…
    Returns (degrees, hemisphere letter or '') or (None, '')."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (float(value), "") if math.isfinite(value) else (None, "")
    s = normalise_text(value)
    if not s:
        return None, ""
    if re.fullmatch(r"-?[\d.,]+", s):
        plain = parse_number(s)
        return (plain, "") if plain is not None else (None, "")
    plain = rv.parse_number(value)          # «500 000» is half a million, not 500 degrees
    if plain is not None:
        return plain, ""
    low = s.lower()
    had_minutes = re.search(r"\d\s*m\s*\d", low) is not None
    low = re.sub(r"(\d)\s*[dm]\s*(?=\d)", r"\1 ", low)          # 12d30m5s -> 12 30 5s
    if had_minutes:
        low = re.sub(r"(\d)\s*s(?=\s*[nsew]?\s*$)", r"\1 ", low)  # trailing seconds unit
    for word, letter in _HEMI_WORDS.items():
        low = low.replace(word, letter)
    hemi = ""
    m = re.search(r"(?<![a-z])([nsew])(?![a-z])|([شجقغ])", low)
    if m:
        hemi = (m.group(1) or m.group(2))
        low = low[:m.start()] + " " + low[m.end():]
    sign = -1 if re.match(r"^\s*-", low) else 1
    hemi_key = hemi if hemi in _HEMI else ""
    letter = {"ش": "n", "ج": "s", "ق": "e", "غ": "w"}.get(hemi_key, hemi_key)
    grouped = rv.parse_number(low)          # «500 000 E»
    if grouped is not None and re.search(r"\d \d{3}", low):
        return (abs(grouped) * _HEMI[hemi_key] if hemi_key else grouped), letter
    nums = re.findall(r"\d+(?:\.\d+)?", low)
    if not nums or len(nums) > 3:
        return None, ""
    d = float(nums[0])
    mnt = float(nums[1]) if len(nums) > 1 else 0.0
    sec = float(nums[2]) if len(nums) > 2 else 0.0
    if mnt >= 60 or sec >= 60:
        return None, ""
    deg = d + mnt / 60 + sec / 3600
    if hemi_key:
        deg *= _HEMI[hemi_key]
    else:
        deg *= sign
    return deg, letter


def parse_pair(value):
    """(lat, lon) from a map link (coordinates in the URL only, no network), 'lat, lon' text, or None."""
    s = normalise_text(value)
    if not s:
        return None
    m = LINK_3D4D_RE.search(s) or LINK_RE.search(s)
    if m is None:
        m = PAIR_RE.match(s)
    if m is None:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if abs(a) <= 90 and abs(b) <= 180:
        return a, b
    if abs(b) <= 90 and abs(a) <= 180:
        return b, a
    return None


# ---- reading -------------------------------------------------------------
def list_sheets(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()
    if ext in (".xls", ".ods"):
        from osgeo import ogr

        ds = ogr.Open(path)
        return [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())] if ds else []
    return [""]


def _read_csv_text(text, limit=None):
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = max(",;\t|", key=sample.count)
    rows = []
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=delim):
        rows.append(row)
        if limit and len(rows) >= limit:
            break
    return rows


def _read_csv(path):
    with open(path, "rb") as f:
        decoded = rv.decode_text(f.read())
    if decoded.text is None:
        raise ValueError(f"not a text file: {os.path.basename(path)}")
    return _read_csv_text(decoded.text)


def read_text_rows(text, limit=MAX_CLIPBOARD_ROWS):
    """Parse pasted clipboard text into rows (lists of cell values).

    Handles cells copied from Excel/Sheets (tab-separated), plain WKT lines,
    'lat, lon' lines, Google Maps links (coordinates inside the URL only, no
    network), and delimited CSV/text. Raises ValueError if text exceeds size limits.
    """
    if not text or not str(text).strip():
        return []
    text = str(text)
    if len(text.encode("utf-8", "ignore")) > MAX_CLIPBOARD_BYTES:
        raise ValueError("Clipboard text is too large (over 20 MB).")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    sample = lines[:50]

    # 1. Tab-separated cells (Excel / Google Sheets copy)
    if sum(1 for ln in sample if "\t" in ln) >= max(1, 0.5 * len(sample)):
        rows = []
        for row in csv.reader(io.StringIO(text, newline=""), delimiter="\t"):
            rows.append(row)
            if limit and len(rows) >= limit:
                break
        return rows

    # 2. Pure WKT lines (protect commas inside WKT geometries from CSV splitting)
    wkt_hits = sum(1 for ln in sample if WKT_RE.match(normalise_text(ln)))
    if wkt_hits >= max(1, 0.6 * len(sample)):
        body = lines[:limit] if limit else lines
        if WKT_RE.match(normalise_text(body[0])):
            return [["wkt"]] + [[ln] for ln in body]
        return [[body[0]]] + [[ln] for ln in body[1:]]

    # 3. Map links or plain 'lat, lon' lines (protect commas in URLs and preserve lat, lon order)
    def _is_link_line(ln):
        n = normalise_text(ln)
        return bool(LINK_3D4D_RE.search(n) or LINK_RE.search(n) or re.search(r"https?://", n, re.I))

    link_hits = sum(1 for ln in sample if _is_link_line(ln))
    pair_hits = sum(1 for ln in sample if PAIR_RE.match(normalise_text(ln)))
    if link_hits >= max(1, 0.6 * len(sample)) or pair_hits >= max(1, 0.6 * len(sample)):
        body = lines[:limit] if limit else lines
        # Check if lines are "label  https://..."
        labeled = [re.match(r"^(.*?)\s+(https?://\S+)$", ln) for ln in body]
        if link_hits and sum(1 for m in labeled if m and m.group(1).strip()) >= max(1, 0.5 * len(body)):
            rows = [["label", "location"]]
            for ln, m in zip(body, labeled):
                rows.append([m.group(1).strip(), m.group(2).strip()] if m and m.group(1).strip() else ["", ln])
            return rows
        first_is_data = _is_link_line(body[0]) or bool(PAIR_RE.match(normalise_text(body[0])))
        if first_is_data:
            return [["location"]] + [[ln] for ln in body]
        return [[body[0]]] + [[ln] for ln in body[1:]]

    # 4. General delimited CSV/text
    return _read_csv_text(text, limit=limit)


def read_rows(path, sheet=None, limit=None):
    """All rows (lists of raw values) of a sheet / CSV, header row included."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb[sheet] if sheet else wb.worksheets[0]
            rows = []
            for r in ws.iter_rows(values_only=True):
                rows.append(list(r))
                if limit and len(rows) >= limit:
                    break
            return rows
        finally:
            wb.close()
    if ext in (".xls", ".ods"):
        from osgeo import gdal, ogr

        # for this thread and this read only: left set, every later open of such a file loses its column names
        with gdal.config_options({"OGR_XLS_HEADERS": "DISABLE", "OGR_ODS_HEADERS": "DISABLE"}):
            ds = ogr.Open(path)
            lyr = None if ds is None else ds.GetLayerByName(sheet) if sheet else ds.GetLayer(0)
            if lyr is None:
                raise ValueError(f"cannot read {os.path.basename(path)}")
            rows = []
            for f in lyr:       # the driver reads the sheet lazily: still inside the options
                rows.append([f.GetField(i) for i in range(f.GetFieldCount())])
                if limit and len(rows) >= limit:
                    break
            lyr = ds = None
        return rows
    rows = _read_csv(path)
    return rows[:limit] if limit else rows


def _is_header(first):
    texty = sum(1 for c in first if normalise_text(c) and parse_number(c) is None)
    return texty >= max(1, len([c for c in first if normalise_text(c)]) // 2)


def row_numbers(rows):
    """The number in the file (1 = first line) of every data row that split_header returns for ``rows``."""
    full = [(n, r) for n, r in enumerate(rows, 1) if any(normalise_text(c) for c in r)]
    return [n for n, _r in full[1 if full and _is_header(full[0][1]) else 0:]]


def split_header(rows):
    """(headers, data rows): the header is the first non-empty row that is mostly text."""
    rows = [r for r in rows if any(normalise_text(c) for c in r)]
    if not rows:
        return [], []
    width = max(len(r) for r in rows)
    rows = [list(r) + [None] * (width - len(r)) for r in rows]
    first = rows[0]
    if _is_header(first):
        headers = [normalise_text(c) or f"column_{i + 1}" for i, c in enumerate(first)]
        data = rows[1:]
    else:
        headers = [f"column_{i + 1}" for i in range(width)]
        data = rows
    seen = {}
    unique = []
    for h in headers:
        k = seen.get(h.lower(), 0)
        seen[h.lower()] = k + 1
        unique.append(h if k == 0 else f"{h}_{k + 1}")
    return unique, fix_number_grouping(data)


_NUMBER_SHAPE = re.compile(r"[+-]?\d{1,3}(?:[,.]\d{3})*(?:[.,]\d+)?|[+-]?\d+(?:[.,]\d+)?")


def _separator_style(s):
    """'thousands' / 'decimal' when this number text shows how its column writes numbers, else ''."""
    s = s.lstrip("+-")
    if "," in s and "." in s:
        return "thousands" if s.rfind(",") < s.rfind(".") else "decimal"
    if s.count(",") > 1:
        return "thousands" if _GROUPS_COMMA.fullmatch(s) else ""
    if s.count(",") == 1:
        head, tail = s.split(",")
        return "decimal" if len(tail) != 3 or head.startswith("0") else ""
    return "decimal" if s.count(".") > 1 and _GROUPS_DOT.fullmatch(s) else ""


def fix_number_grouping(data):
    """A single comma with three digits after it ('500,123', '31,234') could be thousands or decimals. When the other
    numbers of the same column show which it is (1,234,567 or 1,234.5: thousands; 12,5: decimal comma), those
    cells are read the same way. A column without such evidence is left as it is (the cells then have no number)."""
    if not data:
        return data
    rows = [list(r) for r in data]
    for i in range(max(len(r) for r in rows)):
        cells = [(r, normalise_text(r[i]).replace(" ", "")) for r in rows if i < len(r) and isinstance(r[i], str)]
        cells = [(r, s) for r, s in cells if _NUMBER_SHAPE.fullmatch(s)]
        styles = {_separator_style(s) for _r, s in cells} - {""}
        if len(styles) != 1:
            continue
        style = styles.pop()
        for r, s in cells:
            if _separator_style(s) == "" and s.count(",") == 1 and "." not in s:   # the ambiguous ones
                r[i] = s.replace(",", "") if style == "thousands" else s.replace(",", ".")
    return rows


# ---- detection ------------------------------------------------------------
GEOGRAPHIC, PROJECTED, PAIR, WKT = "geographic", "projected", "pair", "wkt"


@dataclass
class Detection:
    mode: str = ""            # geographic | projected | pair | wkt | "" (nothing found)
    x: int = -1               # column index of lon / easting (or the pair / WKT column)
    y: int = -1               # column index of lat / northing
    swapped: bool = False     # the columns were named the other way round
    dms: bool = False         # values are written as degrees-minutes-seconds
    sure: bool = True         # False: which column is x and which is y must be checked by the user
    notes: list = field(default_factory=list)


def _norm_header(h):
    return re.sub(r"[\s_\-\.()\[\]]+", " ", normalise_text(h).lower()).strip()


def _name_score(header, names):
    h = _norm_header(header)
    if h in names:
        return 3
    words = set(h.split())
    if words & {n for n in names if " " not in n and len(n) > 1}:
        return 2
    return 1 if any(len(n) > 2 and n in h for n in names) else 0


def _column(data, i, n=200):
    return [r[i] for r in data[:n] if i < len(r) and normalise_text(r[i])]


def _angles(values):
    out = [parse_angle(v) for v in values]
    return [a for a, _ in out if a is not None], [h for _, h in out if h]


def _is_dms(values):
    return any(re.search(r"[°'\"dmsº′″]|\d\s+\d", normalise_text(v)) for v in values[:20] if isinstance(v, str))


def _filled(data, i):
    return sum(1 for r in data[:200] if i < len(r) and normalise_text(r[i]))


def _from_xy(det, data, xy):
    det.mode = GEOGRAPHIC if xy.kind == "geographic" else PROJECTED
    det.x, det.y, det.swapped, det.sure = xy.x, xy.y, xy.swapped, xy.sure
    det.dms = _is_dms(_column(data, xy.x)) or _is_dms(_column(data, xy.y))
    if xy.swapped:
        det.notes.append("swapped")
    return det


def _by_values_alone(xy):
    # two unnamed six-figure columns may be prices or areas: not offered as places on their own
    return xy is not None and (xy.sure or xy.kind == "geographic")


def detect(headers, data):
    det = Detection()
    if not headers or not data:
        return det
    xy = rv.xy_columns(headers, data)
    # named coordinate columns come before "lat, lon" in one column: «30,044» under «lat» is not a pair
    named_xy = xy if xy is not None and xy.by == "header" else None
    # 1. a single column holding links, "lat, lon" pairs or WKT
    for i, h in sorted(enumerate(headers), key=lambda t: -_name_score(t[1], PAIR_NAMES)):
        vals = _column(data, i, 60)
        if not vals:
            continue
        if sum(1 for v in vals if WKT_RE.match(normalise_text(v))) >= 0.8 * len(vals):
            det.mode, det.x = WKT, i
            return det
        if named_xy and min(_filled(data, named_xy.x), _filled(data, named_xy.y)) >= 0.5 * _filled(data, i):
            continue
        if not _name_score(h, PAIR_NAMES) and all(re.fullmatch(r"-?\d+,\d+", normalise_text(v)) for v in vals):
            continue        # decimal commas, not "lat,lon"
        pair_thresh = 0.5 if _name_score(h, PAIR_NAMES) > 0 else 0.8
        if sum(1 for v in vals if parse_pair(v)) >= max(1, pair_thresh * len(vals)) and not all(
                parse_number(v) is not None for v in vals):
            det.mode, det.x = PAIR, i
            return det

    # 2. two columns, by header names then by values
    if named_xy:
        return _from_xy(det, data, named_xy)
    lon_c = max(range(len(headers)), key=lambda i: _name_score(headers[i], LON_NAMES))
    lat_c = max(range(len(headers)), key=lambda i: _name_score(headers[i], LAT_NAMES))
    named = _name_score(headers[lon_c], LON_NAMES) > 0 and _name_score(headers[lat_c], LAT_NAMES) > 0 \
        and lon_c != lat_c
    if not named:
        numeric = [i for i in range(len(headers))
                   if len(_angles(_column(data, i))[0]) >= max(1, 0.8 * len(_column(data, i)))
                   and _column(data, i)]
        pair = _pick_by_values(data, numeric)
        if pair is None:
            return _from_xy(det, data, xy) if _by_values_alone(xy) else det
        lon_c, lat_c = pair
    xs, hx = _angles(_column(data, lon_c))
    ys, hy = _angles(_column(data, lat_c))
    if not xs or not ys:
        return _from_xy(det, data, xy) if _by_values_alone(xy) else det
    det.dms = _is_dms(_column(data, lon_c)) or _is_dms(_column(data, lat_c))
    geo = max(map(abs, xs)) <= 180 and max(map(abs, ys)) <= 180
    if geo:
        det.mode = GEOGRAPHIC
        # names say lat/lon but the values say otherwise -> swap
        if (max(map(abs, ys)) > 90 >= max(map(abs, xs))) or ({"e", "w"} & set(hy) and {"n", "s"} & set(hx)):
            lon_c, lat_c = lat_c, lon_c
            det.swapped = True
            det.notes.append("swapped")
    else:
        det.mode = PROJECTED
        if _looks_northing(xs) and _looks_easting(ys) and not (_looks_northing(ys) and _looks_easting(xs)):
            lon_c, lat_c = lat_c, lon_c
            det.swapped = True
            det.notes.append("swapped")
    det.x, det.y = lon_c, lat_c
    if not named:       # a guess from the values: sure only when the two ways of guessing agree
        det.sure = xy is not None and xy.sure and (xy.x, xy.y) == (det.x, det.y)
    elif det.swapped:
        det.sure = False
    return det


def _looks_easting(vals):
    return all(100000 <= v <= 900000 for v in vals)


def _looks_northing(vals):
    return all(1000000 < v <= 10000000 for v in vals)


def _pick_by_values(data, numeric):
    """Two numeric columns that look like a coordinate pair: geographic first,
    then easting/northing. Preference goes to adjacent columns."""
    best = None
    for a in numeric:
        for b in numeric:
            if a == b:
                continue
            va, _ = _angles(_column(data, a))
            vb, _ = _angles(_column(data, b))
            if not va or not vb or len(set(va)) < 2 and len(va) > 3:
                continue
            score = 0
            if max(map(abs, va)) <= 180 and max(map(abs, vb)) <= 90 and any(v != int(v) for v in va + vb):
                score = 3
            elif _looks_easting(va) and _looks_northing(vb):
                score = 2
            if score:
                score += 0.5 if abs(a - b) == 1 else 0
                score += 0.25 if a < b else 0   # x usually comes first
                if best is None or score > best[0]:
                    best = (score, a, b)
    return (best[1], best[2]) if best else None


def utm_epsg(lon, lat):
    zone = int((lon + 180) // 6) + 1
    return (32600 if lat >= 0 else 32700) + max(1, min(60, zone))


# ---- building points ------------------------------------------------------------
@dataclass
class Located:
    rows: list            # (row index, x, y, wkt or None)
    failed: list          # row indexes without a usable location
    others: list = field(default_factory=list)   # further layers: the other kinds of shape of a WKT column


def locate(data, det):
    ok, bad = [], []
    if not det.mode:
        return Located([], list(range(len(data))))
    comma = set()
    if det.mode in (GEOGRAPHIC, PROJECTED):
        comma = {i for i in (det.x, det.y)
                 if rv.coordinate_decimal([r[i] for r in data[:200] if i < len(r)]) == ","}

    def coordinate(r, i):
        v = r[i]
        if i in comma and isinstance(v, str) and "." not in v:
            n = rv.parse_number(v, ",")
            if n is not None:
                return n
        return parse_angle(v)[0]

    for k, r in enumerate(data):
        try:
            if det.mode == WKT:
                s = normalise_text(r[det.x])
                if WKT_RE.match(s):
                    ok.append((k, None, None, s))
                else:
                    bad.append(k)
                continue
            if det.mode == PAIR:
                p = parse_pair(r[det.x])
                if p is None:
                    bad.append(k)
                else:
                    ok.append((k, p[1], p[0], None))
                continue
            x, y = coordinate(r, det.x), coordinate(r, det.y)
            if x is None or y is None or (det.mode == GEOGRAPHIC and (abs(y) > 90 or abs(x) > 180)) \
                    or (x == 0 and y == 0):
                bad.append(k)
            else:
                ok.append((k, x, y, None))
        except (IndexError, TypeError):
            bad.append(k)
    return Located(ok, bad)


def column_type(values):
    """'int' | 'double' | 'date' | 'string' for a column's raw values."""
    import datetime as dt

    vals = [v for v in values if normalise_text(v)]
    if not vals:
        return "string"
    if all(isinstance(v, (dt.date, dt.datetime)) for v in vals):
        return "date"
    nums = [parse_number(v) for v in vals]
    if all(n is not None for n in nums) and not any(
            isinstance(v, str) and (re.match(r"^0\d", v.strip()) or rv.is_identifier(v)) for v in vals):
        return "int" if all(float(n).is_integer() and abs(n) < 2 ** 53 for n in nums) else "double"
    return "string"


def build_layer(headers, data, det, crs, name):
    """Memory point (or WKT geometry) layer with every column, typed.
    Returns (layer, Located). A WKT column holding several kinds of shape gives one layer per kind: the first is
    returned, the rest are in Located.others."""
    from qgis.core import QgsGeometry, QgsWkbTypes

    located = locate(data, det)
    types = [column_type([r[i] for r in data if i < len(r)]) for i in range(len(headers))]
    if det.mode != WKT:
        rows = [(k, _point(x, y)) for k, x, y, _w in located.rows]
        return _memory_layer("Point", headers, types, data, rows, crs, name), located
    groups = {}             # kind of shape -> [(row, geometry)]
    for k, _x, _y, wkt in located.rows:
        g = QgsGeometry.fromWkt(wkt)
        if g.isNull():
            located.failed.append(k)
        else:
            groups.setdefault(g.type(), []).append((k, g))
    located.failed.sort()
    layers = []
    for rows in groups.values():
        first = next((g for _k, g in rows if QgsWkbTypes.hasZ(g.wkbType())), rows[0][1])
        geom_type = QgsWkbTypes.displayString(QgsWkbTypes.multiType(first.wkbType()))
        for _k, g in rows:
            g.convertToMultiType()
        layer_name = f"{name} ({geom_type})" if len(groups) > 1 else name
        layers.append(_memory_layer(geom_type, headers, types, data, rows, crs, layer_name))
    if not layers:
        layers = [_memory_layer("Point", headers, types, data, [], crs, name)]
    located.others = layers[1:]
    return layers[0], located


def _point(x, y):
    from qgis.core import QgsGeometry, QgsPointXY

    return QgsGeometry.fromPointXY(QgsPointXY(x, y))


def _memory_layer(geom_type, headers, types, data, rows, crs, name):
    from qgis.core import QgsFeature, QgsField, QgsVectorLayer
    from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType

    layer = QgsVectorLayer(f"{geom_type}?crs={crs.authid() or 'EPSG:4326'}", name, "memory")
    if not crs.authid():
        layer.setCrs(crs)
    qtypes = {"int": QMetaType.Type.LongLong, "double": QMetaType.Type.Double, "date": QMetaType.Type.QDateTime,
              "string": QMetaType.Type.QString}
    layer.dataProvider().addAttributes([QgsField(h, qtypes[t]) for h, t in zip(headers, types)])
    layer.updateFields()
    feats = []
    for k, geometry in rows:
        r = data[k]
        f = QgsFeature(layer.fields())
        f.setGeometry(geometry)
        attrs = []
        for i, t in enumerate(types):
            v = r[i] if i < len(r) else None
            if not normalise_text(v):
                attrs.append(None)
            elif t == "int":
                attrs.append(int(parse_number(v)))
            elif t == "double":
                attrs.append(parse_number(v))
            elif t == "date":
                attrs.append(QDateTime(v) if hasattr(v, "hour") else QDateTime(QDate(v.year, v.month, v.day)))
            else:
                attrs.append(str(v).strip() if not isinstance(v, float) or not v.is_integer() else str(int(v)))
        f.setAttributes(attrs)
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    return layer
