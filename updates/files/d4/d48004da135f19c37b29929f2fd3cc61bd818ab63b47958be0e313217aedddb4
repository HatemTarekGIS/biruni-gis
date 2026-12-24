"""Reading numbers, dates, bytes and coordinate columns as people in the region write them (review 12-24,
PARSE-NUMBERS and ENCODING).

The rule: what cannot be read is returned as unread, so it can be counted and shown. It is never guessed.

Pure Python (no qgis import).
"""
import codecs
import datetime as dt
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MARKS = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\u061c\u202a\u202b\u202c\u202d\u202e"
                                "\u2066\u2067\u2068\u2069\ufeff"))
_CLEAN = {**DIGITS, **_MARKS, **dict.fromkeys(map(ord, "\u00a0\u202f\u2009\u2007\t"), " "),
          **dict.fromkeys(map(ord, "\u2212\ufe63\uff0d\u2013"), "-"), ord("،"): ",", ord("’"): "'"}


def clean(text):
    """Latin digits, one kind of space and minus sign, no direction marks, trimmed. Separators stay."""
    return str("" if text is None else text).translate(_CLEAN).strip()


# ---- numbers ------------------------------------------------------------------------------------------------
_THREE_DECIMAL_MONEY = r"KWD|BHD|OMR|JOD|IQD|LYD|TND|دينار|د\.ك|ر\.ع"
_MONEY = (r"ريال سعودي|ريالا?ً?|ر\.\s?س|SAR|SR|﷼|جنيه مصري|جنيها?ً?|ج\.\s?م|EGP|L\.?E|US\$|USD|\$|€|EUR|£|GBP|"
          r"درهم|د\.إ|AED|" + _THREE_DECIMAL_MONEY)
_UNIT = (r"متر مربع|متر طولي|متر|[أا]متار|م\.ط|(?:م|كم|سم|مم)(?:\s?\^?[23²³])?|هكتار|فدان|درجة|"
         r"sq\.?\s?(?:m|ft)|sqm|sqft|(?:km|cm|mm|ft|m)(?:\s?\^?[23²³])?|feet|ha|%|°")
_TOKENS = f"(?P<money>{_MONEY})|(?P<unit>{_UNIT})"
# only money is written before a number: «م-5» is a code, not minus five metres
_LEAD = re.compile(rf"^(?P<money>{_MONEY})(?P<unit>)[.:]?(?![^\W\d_])\s*", re.I)
_TAIL = re.compile(rf"\s*(?<![^\W\d_])(?:{_TOKENS})\.?$", re.I)
_THREE = re.compile(_THREE_DECIMAL_MONEY, re.I)
_PLAIN = re.compile(r"-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]+)?\Z")
_SCI = re.compile(r"(?:\d+(?:\.\d+)?|\.\d+)[eE][+-]?\d{1,3}")


def _strip(s):
    """(number part, sign, money word or '', unit word or '', two signs seen) of a cleaned cell."""
    sign, money, unit, twice = "", "", "", False
    while s:
        if s[0] in "+-" or s[-1] in "+-":
            at = 0 if s[0] in "+-" else -1
            twice = twice or bool(sign)
            sign = s[at]
            s = (s[1:] if at == 0 else s[:-1]).strip()
            continue
        m = _LEAD.match(s) or _TAIL.search(s)
        if not m:
            break
        money = m.group("money") or money
        unit = m.group("unit") or unit
        s = (s[:m.start()] + s[m.end():]).strip()
    return s, sign, money, unit, twice


def _grouped(s, sep):
    return re.fullmatch(rf"[1-9]\d{{0,2}}(?:{re.escape(sep)}\d{{3}})+", s) is not None


def _separators(s, decimal, money):
    """(text float() reads, "") or (None, why) from digits with separators."""
    if " " in s or "'" in s or "٬" in s:                        # thousands written apart: 1 234 567,8
        m = re.fullmatch(r"([1-9]\d{0,2}(?:[ '٬]\d{3})+)(?:[.,٫](\d+))?", s)
        if not m:
            return None, "text"
        return re.sub(r"[ '٬]", "", m.group(1)) + ("." + m.group(2) if m.group(2) else ""), ""
    if "٫" in s:                                                # the Arabic decimal mark says it all
        head, _, tail = s.partition("٫")
        if "," in head:
            head = head.replace(",", "") if _grouped(head, ",") else ""
        return (head + "." + tail, "") if re.fullmatch(r"\d+", head) and tail.isdigit() else (None, "text")
    commas, dots = s.count(","), s.count(".")
    if not commas and not dots:
        return (s, "") if s.isdigit() else (None, "text")
    if not re.fullmatch(r"\d*(?:[.,]\d+)+|\d+[.,]", s):
        return None, "text"
    if commas and dots:                                         # the one written last is the decimal mark
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        head, _, tail = s.rpartition(dec)
        thou = "." if dec == "," else ","
        if dec in head or not _grouped(head, thou):
            return None, "text"
        return head.replace(thou, "") + "." + tail, ""
    sep = "," if commas else "."
    if commas + dots > 1:
        return (s.replace(sep, ""), "") if _grouped(s, sep) else (None, "text")
    head, _, tail = s.partition(sep)
    if len(tail) != 3 or not _grouped(s, sep):                  # 12,5  0,123  1234,567: only a decimal mark
        return (head or "0") + "." + tail, ""
    if decimal:
        return (head + "." + tail if sep == decimal else head + tail), ""
    if sep == ".":
        return s, ""                                            # 31.235 is a decimal here unless the column says no
    if money:
        return head + tail, ""                                  # 1,250 ريال
    return None, "ambiguous"                                    # 1,250: 1250 or 1.25


@lru_cache(maxsize=1 << 17)
def _read_number(raw, decimal, money):
    s = clean(raw)
    if not s:
        return None, "empty"
    s, sign, coin, unit, twice = _strip(s)
    if unit in ("M", "K") or (coin and unit.lower() == "m"):
        return None, "multiplier"                               # SAR 1.2M: million or metres
    if twice or not s:
        return None, "text"
    digits = re.sub(r"[ '٬]", "", s)
    if digits.isdigit() and (len(digits) > 15 or (len(digits) > 1 and digits[0] == "0")
                             or (sign == "+" and len(digits) >= 8)):
        return None, "identifier"                               # a phone or ID number: it stays text
    if _SCI.fullmatch(s):
        text, why = s, ""
    else:
        if coin and _THREE.fullmatch(coin):
            as_money = False
        else:
            as_money = money or bool(coin)
        text, why = _separators(s, decimal, as_money)
    if text is None:
        return None, why
    v = float(("-" if sign == "-" else "") + text)
    return (v, "") if math.isfinite(v) else (None, "text")


def _number(value, decimal, money):
    if value is None:
        return None, "empty"
    if isinstance(value, bool):
        return None, "text"
    if isinstance(value, (int, float)):
        return (float(value), "") if math.isfinite(value) else (None, "text")
    s = str(value)
    if _PLAIN.match(s) and decimal != ",":
        return float(s), ""
    return _read_number(s, decimal, money)


def parse_number(value, decimal=None, money=False):
    """The number a whole cell says, or None. Reads ١٬٢٥٠٫٥, 1 234 567, 1.234,5, 12,5, -5, 5-, «1,250 ريال»,
    «٤٥٠ م²». Words other than a currency or a unit, two numbers, identifiers and ambiguous text give None.

    ``decimal``: "." or "," when the column or the user says which mark is the decimal one (see read_numbers);
    ``money``: a price column, where 1,250 is one thousand two hundred and fifty."""
    return _number(value, decimal, money)[0]


def unread_reason(value, decimal=None, money=False):
    """"" when parse_number reads it, else "empty" | "text" | "ambiguous" | "identifier" | "multiplier"."""
    return _number(value, decimal, money)[1]


def is_identifier(value):
    """A number written as text that must stay text: leading zero, +phone, more than 15 digits."""
    return isinstance(value, str) and _number(value, None, False)[1] == "identifier"


def column_decimal(values):
    """"." or "," when the cells of a column show which mark is the decimal one, else None (also when they
    disagree)."""
    seen = set()
    for v in values:
        if not isinstance(v, str) or ("," not in v and "." not in v):
            continue
        s = _strip(clean(v))[0]
        if "," in s and "." in s:
            seen.add("," if s.rfind(",") > s.rfind(".") else ".")
        elif " " in s:
            seen.add("," if "," in s else ".")
        elif s.count(",") > 1:
            seen.add(".")
        elif s.count(".") > 1:
            seen.add(",")
        elif "," in s or "." in s:
            sep = "," if "," in s else "."
            head, _, tail = s.partition(sep)
            if len(tail) != 3 or head in ("", "0"):
                seen.add(sep)
        if len(seen) > 1:
            return None
    return seen.pop() if seen else None


@dataclass
class Column:
    values: list                                     # one float or None per cell
    unread: list = field(default_factory=list)       # (index, text, reason) of cells with text that was not read
    empty: int = 0
    decimal: str = None


def read_numbers(values, decimal=None, money=False):
    """A whole column at once: the decimal mark is decided from all of it, and unread cells are listed."""
    values = list(values)
    decimal = decimal or column_decimal(values)
    out = Column([], decimal=decimal)
    for i, v in enumerate(values):
        n, why = _number(v, decimal, money)
        out.values.append(n)
        if why == "empty":
            out.empty += 1
        elif why:
            out.unread.append((i, str(v), why))
    return out


def sort_key(value):
    """Numbers in number order ("2" before "10"), then text, then empty cells. Never raises on NULL."""
    text = "" if value is None or str(value) == "NULL" else clean(value)
    if not text:
        return (2, 0.0, "")
    n = parse_number(value)
    if n is None and text.isdigit():
        n = float(text)
    if n is not None:
        return (0, n, text)
    parts = re.split(r"(\d+)", text.lower())
    return (1, 0.0, "".join(p.zfill(20) if p.isdigit() else p for p in parts))


# ---- dates --------------------------------------------------------------------------------------------------
HIJRI, GREGORIAN = "hijri", "gregorian"


@dataclass(frozen=True)
class Date:
    calendar: str
    year: int
    month: int
    day: int


def calendar_of(year, mark=""):
    """"hijri" for years 1300-1500, "gregorian" for 1800-2300, else None. ``mark`` is what is written beside the
    date: هـ / AH says Hijri, م / AD says Gregorian; a mark that contradicts the year gives None."""
    by_year = HIJRI if 1300 <= year <= 1500 else GREGORIAN if 1800 <= year <= 2300 else None
    mark = mark.strip(" .ـ").lower()
    said = HIJRI if mark in ("ه", "هجري", "هجرية", "ah", "h") else \
        GREGORIAN if mark in ("م", "ميلادي", "ميلادية", "ad", "ce") else None
    return None if said and by_year != said else by_year


_MONTH_NAMES = {}
for _names in (("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
                "نوفمبر", "ديسمبر"),
               ("كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول",
                "تشرين الأول", "تشرين الثاني", "كانون الأول"),
               ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december"),
               ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")):
    for _i, _n in enumerate(_names, 1):
        _MONTH_NAMES[_n] = _i
_MONTH_NAMES.update({"ابريل": 4, "إبريل": 4, "اغسطس": 8, "اكتوبر": 10, "sept": 9})

_TIME = r"(?:(?:\s+|T)\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:[AaPp][Mm]|ص|م)?\s*(?:Z|[+-]\d{2}:?\d{2})?)?"
_ERA = r"(?:\s*(هـ|ه|هجرية|هجري|AH|H|ميلادية|ميلادي|م|AD|CE))?"
_NUMERIC_DATE = re.compile(rf"(\d{{1,4}})\s*([/\-.])\s*(\d{{1,2}})\s*\2\s*(\d{{1,4}}){_ERA}\.?{_TIME}$", re.I)
_NAMED_DATE = re.compile(rf"(\d{{1,2}})[\s\-/]+([^\d]+?)[\s\-/,،]+(\d{{4}}){_ERA}\.?{_TIME}$", re.I)


@lru_cache(maxsize=1 << 16)
def _date_parts(text):
    """(first, second, third, width of first, width of third, era mark, month was a name) or None."""
    s = clean(text).replace("؍", "/")
    m = _NUMERIC_DATE.match(s)
    if m:
        return (int(m.group(1)), int(m.group(3)), int(m.group(4)), len(m.group(1)), len(m.group(4)),
                m.group(5) or "", False)
    m = _NAMED_DATE.match(s)
    if m:
        month = _MONTH_NAMES.get(m.group(2).strip(" .,،").lower())
        if month:
            return int(m.group(1)), month, int(m.group(3)), len(m.group(1)), 4, m.group(4) or "", True
    return None


@dataclass(frozen=True)
class Order:
    order: str                     # "dmy" | "mdy"  (year-first dates need no choice)
    proven: bool                   # some date of the column can only be read this way
    conflict: bool = False         # dates of both orders: those of the other one are unread


def date_order(values):
    """Day first or month first, decided once for a whole column; day first unless the column proves otherwise."""
    day = month = 0
    for v in values:
        p = _date_parts(v) if isinstance(v, str) else None
        if p is None or p[6] or p[3] > 2 or p[4] not in (2, 4):
            continue
        day += p[0] > 12 >= p[1]
        month += p[1] > 12 >= p[0]
    if month > day:
        return Order("mdy", True, bool(day))
    return Order("dmy", bool(day), bool(month))


def parse_date(value, order="dmy", two_digit_years=False):
    """Date(calendar, year, month, day) of a date text or object, or None. Year first or last; with the year last
    ``order`` says which of the two others is the day. A two-digit year is unread unless ``two_digit_years``
    (then 00-49 is 20xx and the rest 19xx)."""
    if isinstance(value, dt.date):
        return Date(GREGORIAN, value.year, value.month, value.day)
    p = _date_parts(value) if isinstance(value, str) else None
    if p is None:
        return None
    a, b, c, wa, wc, mark, named = p
    if wa == 4:
        y, mo, d = a, b, c
    elif wc == 4 or (wc == 2 and two_digit_years and wa <= 2):
        y = c if wc == 4 else c + (2000 if c < 50 else 1900)
        d, mo = (b, a) if order == "mdy" and not named else (a, b)
    else:
        return None
    cal = calendar_of(y, mark)
    if cal is None or not 1 <= mo <= 12 or d < 1:
        return None
    if cal == HIJRI:
        return Date(cal, y, mo, d) if d <= 30 else None
    try:
        dt.date(y, mo, d)
    except ValueError:
        return None
    return Date(cal, y, mo, d)


@dataclass
class Dates:
    values: list                                    # one Date or None per cell
    order: Order = None
    unread: list = field(default_factory=list)      # (index, text)
    empty: int = 0


def read_dates(values, two_digit_years=False):
    """A whole column: one day/month order for all of it, unread cells listed."""
    values = list(values)
    order = date_order(values)
    out = Dates([], order)
    for i, v in enumerate(values):
        d = parse_date(v, order.order, two_digit_years)
        out.values.append(d)
        if d is None:
            if v is None or not clean(v):
                out.empty += 1
            else:
                out.unread.append((i, str(v)))
    return out


# ---- bytes --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Decoded:
    text: str                  # None for a binary file
    encoding: str              # "utf-8" | "utf-16" | "utf-32" | "cp1256" | "cp1252" | ""
    replaced: int = 0          # damaged UTF-8 characters shown as \ufffd


_QT_NAMES = {"utf-8": "UTF-8", "utf-16": "UTF-16", "utf-32": "UTF-32", "cp1256": "windows-1256",
             "cp1252": "windows-1252"}


def encoding_label(encoding):
    """The name the engine's providers know."""
    return _QT_NAMES.get(encoding, encoding)


def _cut(text):
    at = max(text.rfind("\n"), text.rfind("\r"))
    return text[:at + 1] if at >= 0 else text


def decode_text(raw, truncated=False):
    """Text of a file's bytes: BOM first, then UTF-8, then Windows Arabic (Western European when it clearly is).
    ``truncated``: these are only the first bytes of a longer file; the cut last line is left out."""
    for bom, enc in ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
                     (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if raw.startswith(bom):
            unit = 4 if enc == "utf-32" else 2
            text = raw[:len(raw) - len(raw) % unit].decode(enc, "replace")
            return Decoded(_cut(text) if truncated else text, enc)
    if raw.startswith(codecs.BOM_UTF8):
        raw = raw[len(codecs.BOM_UTF8):]
    if b"\0" in raw[:4096]:
        return Decoded(None, "")
    if truncated:                                          # before decoding: the cut may be inside a letter
        at = max(raw.rfind(b"\n"), raw.rfind(b"\r"))
        if at >= 0:
            raw = raw[:at + 1]
    try:
        return Decoded(codecs.getincrementaldecoder("utf-8")().decode(raw, not truncated), "utf-8")
    except UnicodeDecodeError:
        pass
    loose = raw.decode("utf-8", "replace")
    bad = loose.count("\ufffd")
    good = sum(1 for c in loose if ord(c) > 0x7F) - bad
    if good >= 20 and bad * 50 <= good:                    # UTF-8 with a damaged letter here and there
        return Decoded(loose, "utf-8", bad)
    from .text_encoding import rank_encodings

    samples = [ln for ln in raw[:200000].split(b"\n") if not ln.isascii()][:200]
    scores = {e: s for e, s, _script in rank_encodings(samples, ["cp1256", "cp1252"])}
    enc = "cp1252" if scores.get("cp1252", 0) > scores.get("cp1256", 0) + 0.1 else "cp1256"
    return Decoded(raw.decode(enc, "replace"), enc)


def decode_value(raw, encoding):
    """One field of fixed width (DBF): the text, or None when it is not in this encoding. A UTF-8 letter cut at
    the end of the field is left out instead of failing the whole value."""
    try:
        if codecs.lookup(encoding).name == "utf-8":
            return codecs.getincrementaldecoder("utf-8")().decode(raw, False)
        return raw.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return None


# ---- headers and coordinate columns -------------------------------------------------------------------------
_HEADER_FOLD = str.maketrans("أإآىة", "ااايه")


def norm_header(text):
    """A column name ready to compare: lower case, no units in brackets, no marks, Arabic letters folded, no "ال"."""
    s = clean(text).lower()
    s = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", s)
    s = re.sub(r"[\u064b-\u065f\u0640]", "", s).translate(_HEADER_FOLD)
    s = re.sub(r"[\s_\-./:]+", " ", s).strip()
    return " ".join(w[2:] if w.startswith("ال") and len(w) > 3 else w for w in s.split())


def _names(*words):
    return {norm_header(w) for w in words}


# strong names say what they are; weak ones (length/width, one letter) need the values to agree
_AXES = {
    "lon": (_names("lon", "long", "lng", "longitude", "longtitude", "longitud", "lon dd", "longitude dd", "x lon",
                   "خط الطول", "خط طول", "خطوط الطول", "طول جغرافي", "دائرة الطول"),
            _names("طول")),
    "lat": (_names("lat", "latitude", "latitud", "lat dd", "latitude dd", "y lat", "خط العرض", "خط عرض",
                   "دائرة العرض", "دوائر العرض", "عرض جغرافي"),
            _names("عرض")),
    "x": (_names("x", "xcoord", "x coord", "x coordinate", "coord x", "point x", "pointx", "easting", "eastings",
                 "east", "utm x", "utm e", "utme", "x m", "x utm", "شرقيات", "شرقي", "شرقية", "شرقيه",
                 "الاحداثي الشرقي", "احداثي شرقي", "الاحداثي السيني", "احداثي سيني", "سيني", "احداثي س", "اكس"),
          _names("e", "س")),
    "y": (_names("y", "ycoord", "y coord", "y coordinate", "coord y", "point y", "pointy", "northing",
                 "northings", "north", "utm y", "utm n", "utmn", "y m", "y utm", "شماليات", "شمالي", "شمالية",
                 "الاحداثي الشمالي", "احداثي شمالي", "الاحداثي الصادي", "احداثي صادي", "صادي", "احداثي ص", "واي"),
          _names("n", "ص")),
}


def axis_of(header):
    """("lon" | "lat" | "x" | "y", strong) of a column name, or (None, False)."""
    h = norm_header(header)
    for axis, (strong, weak) in _AXES.items():
        if h in strong:
            return axis, True
        if h in weak:
            return axis, False
    words = h.split()
    for axis, (strong, _weak) in _AXES.items():          # "Point Easting", "احداثي شرقي للنقطة"
        if any(len(n) > 2 and re.search(rf"(?:^| ){re.escape(n)}(?: |$)", h) for n in strong) and len(words) <= 4:
            return axis, False
    return None, False


def find_header(headers, names):
    """The index of the column named one of ``names``: a whole-name match anywhere in the row wins over a partial
    one ("رقم القطعة" is the plot number, "رقم الجوال" is not). None when nothing matches."""
    wanted = _names(*names)
    normed = [norm_header(h) if isinstance(h, str) else "" for h in headers]
    for i, h in enumerate(normed):
        if h in wanted:
            return i
    for i, h in enumerate(normed):
        if any(" " in n and n in h for n in wanted):
            return i
    return None


def looks_like_header(cells):
    """A row with two or more numbers is data, whatever its other cells say (a point code "C" or "N")."""
    return sum(1 for c in cells if parse_number(c) is not None) < 2 and any(clean(c) for c in cells)


# lon, lat boxes, used only when no header says which column is which
_PLACES = ((34.4, 55.8, 16.0, 32.3), (24.6, 37.0, 21.9, 31.8))        # Saudi Arabia, Egypt


@dataclass(frozen=True)
class XY:
    x: int                        # column of longitude / easting
    y: int                        # column of latitude / northing
    kind: str                     # "geographic" | "projected"
    by: str                       # "header" | "values"
    sure: bool                    # False: show which column was taken as what, and let the user change it
    swapped: bool = False         # the values contradict the names (or the usual x-then-y order)
    decimal: str = None           # decimal mark to read both columns with


def _coords(sample, i):
    """(numbers, decimal mark) of one column, or (None, None) when fewer than 8 in 10 filled cells are numbers."""
    cells = [r[i] for r in sample if i < len(r) and clean(r[i])]
    if not cells:
        return None, None
    dec = column_decimal(cells)
    got = [parse_number(c, dec) for c in cells]
    if dec is None:
        # 30,044 in every cell: as a decimal it is a place on earth, as a thousand it is not
        as_comma = [parse_number(c, ",") for c in cells]
        if any(n is None for n in got) and all(n is not None and abs(n) <= 180 for n in as_comma):
            got, dec = as_comma, ","
    nums = [n for n in got if n is not None]
    return (nums, dec) if len(nums) >= 0.8 * len(cells) else (None, None)


def coordinate_decimal(values):
    """The decimal mark to read one column of coordinates with ("30,044" in every cell is 30.044), or None."""
    return _coords([[v] for v in values], 0)[1]


def _inside(vals, lo, hi):
    return all(lo <= v <= hi for v in vals)


def _geographic(xs, ys):
    return _inside(xs, -180, 180) and _inside(ys, -90, 90)


def _easting(v):
    return _inside(v, 100000, 900000)


def _northing(v):
    return all(1000000 < n <= 10000000 for n in v)


def _fine(nums):
    return any(abs(n * 100 - round(n * 100)) > 1e-7 for n in nums)        # three decimals or more


def xy_columns(headers, sample):
    """Which columns are x and y, by header names first and values second. ``sample`` is data rows (200 are
    looked at). None when no pair is found."""
    sample = list(sample[:200])
    width = max([len(headers)] + [len(r) for r in sample]) if sample else len(headers)
    cols = [_coords(sample, i) for i in range(width)]
    named = {}
    for i, h in enumerate(headers):
        axis, strong = axis_of(h)
        if axis and cols[i][0] and (axis not in named or strong > named[axis][1]):
            named[axis] = (i, strong)
    for xa, ya in (("lon", "lat"), ("x", "y")):
        if xa not in named or ya not in named:
            continue
        (i, si), (j, sj) = named[xa], named[ya]
        (xs, dx), (ys, dy) = cols[i], cols[j]
        strong = si and sj
        geo = _geographic(xs, ys)
        swapped = False
        if not geo and _geographic(ys, xs):
            i, j, xs, ys, geo, swapped = j, i, ys, xs, True, True
        elif not geo and _northing(xs) and _easting(ys):
            i, j, xs, ys, swapped = j, i, ys, xs, True
        if not strong and geo and not (_fine(xs) and _fine(ys)):
            continue                              # «الطول» and «العرض» of a building, not of the earth
        if xa == "lon" and not geo:
            continue
        kind = "geographic" if geo else "projected"
        return XY(i, j, kind, "header", not swapped, swapped, dx or dy)
    return _by_values(cols)


def _by_values(cols):
    numeric = [(i, c[0], c[1]) for i, c in enumerate(cols) if c[0]]
    found = []                                     # (rank, XY)
    for i, xs, dx in numeric:
        for j, ys, dy in numeric:
            if i == j:
                continue
            near = 1.0 / (1 + abs(i - j))
            dec = dx or dy
            if _geographic(xs, ys) and any(v != int(v) for v in xs + ys):
                home = any(_inside(xs, a, b) and _inside(ys, c, d) for a, b, c, d in _PLACES)
                back = any(_inside(ys, a, b) and _inside(xs, c, d) for a, b, c, d in _PLACES)
                beyond = not _inside(xs, -90, 90)          # only a longitude goes past 90
                sure = _fine(xs) and _fine(ys) and (beyond or (home and not back))
                rank = (3 if sure else 2) + near + (0.01 if i < j else 0)
                found.append((rank, XY(i, j, "geographic", "values", sure, i > j, dec)))
            elif _easting(xs) and _northing(ys):
                found.append((1 + near, XY(i, j, "projected", "values", True, i > j, dec)))
            elif i < j and _inside(xs, 100000, 1500000) and _inside(ys, 100000, 1500000):
                # national grids like Egypt's Red Belt: both are six figures, only a header can tell them apart
                found.append((0.5 + near, XY(i, j, "projected", "values", False, False, dec)))
    return max(found, key=lambda f: f[0])[1] if found else None
