"""Comparing, converting and hashing single values. Pure Python."""
import datetime as dt
import decimal
import hashlib
import math
import struct
import unicodedata

from . import model
from .model import Stamp

INT64 = 2 ** 63


def empty(v):
    return v is None or (isinstance(v, str) and v == "")


def nfc(s):
    return s if s.isascii() else unicodedata.normalize("NFC", s)


def same(a, b, kind=model.TEXT, rel=1e-12):
    """True when the two values say the same: NULL and empty text are one; text after Unicode NFC; integers and
    integral reals exactly; other reals within ``rel`` of the larger one (0: exactly)."""
    if empty(a) or empty(b):
        return empty(a) and empty(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if a == b:
            return True
        if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
            return True
        if kind == model.INT or not rel:
            return False
        for v in (a, b):
            if isinstance(v, int) or not math.isfinite(v) or v.is_integer():
                return False           # an identifier or a count: every unit matters
        return abs(a - b) <= rel * max(abs(a), abs(b))
    if isinstance(a, str) and isinstance(b, str):
        return a == b or nfc(a) == nfc(b)
    if type(a) is not type(b):
        return False
    return a == b


def _iso(kind, v):
    """``v`` (a str) as the ISO text of a date, time or date-time, or None."""
    s = v.strip()
    try:
        if kind == model.DATE:
            return dt.date.fromisoformat(s.replace("/", "-")).isoformat()
        if kind == model.TIME:
            return dt.time.fromisoformat(s).isoformat()
        head = s.replace("/", "-", 2)
        return dt.datetime.fromisoformat(head[:-1] + "+00:00" if head.endswith(("Z", "z")) else head).isoformat()
    except ValueError:
        return None


def _number(s):
    """A str as an exact Decimal, or None."""
    s = s.strip()
    if not s or "_" in s:
        return None
    try:
        d = decimal.Decimal(s)
    except (decimal.InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def convert(v, field):
    """(True, the value as ``field``'s kind) or (False, v) when the column cannot hold it without losing something.
    ``field``: a model.Field. NOT NULL and value lists are checked by ``allowed``, not here."""
    kind = field.kind
    if v is None:
        return True, None
    if kind == model.TEXT:
        if isinstance(v, str):
            out = v
        elif isinstance(v, bool):
            out = "1" if v else "0"
        elif isinstance(v, int):
            out = str(v)
        elif isinstance(v, float):
            if not math.isfinite(v):
                return False, v
            out = str(int(v)) if v.is_integer() and abs(v) < 2 ** 53 else repr(v)
        elif isinstance(v, Stamp):
            out = v.text
        else:
            return False, v
        if field.length and len(out) > field.length:
            return False, v
        return True, out
    if kind == model.BLOB:
        return (True, bytes(v)) if isinstance(v, (bytes, bytearray)) else (False, v)
    if isinstance(v, str) and not v.strip():
        return True, None
    if kind == model.INT:
        if isinstance(v, bool):
            return True, int(v)
        if isinstance(v, int):
            out = v
        elif isinstance(v, float):
            if not (math.isfinite(v) and v.is_integer() and abs(v) < 2 ** 63):
                return False, v
            out = int(v)
        elif isinstance(v, str):
            d = _number(v)
            if d is None or d.adjusted() > 19 or d != d.to_integral_value():
                return False, v
            out = int(d)
        else:
            return False, v
        return (True, out) if -INT64 <= out < INT64 else (False, v)
    if kind == model.REAL:
        if isinstance(v, float):
            return True, v
        if isinstance(v, int):
            try:
                out = float(v)
            except OverflowError:
                return False, v
            return (True, out) if out == v else (False, v)
        if isinstance(v, str):
            d = _number(v)
            if d is None:
                return False, v
            out = float(d)
            return (True, out) if math.isfinite(out) and (out != 0 or d == 0) else (False, v)
        return False, v
    if kind == model.BOOL:
        if isinstance(v, bool):
            return True, v
        if isinstance(v, (int, float)) and v in (0, 1):
            return True, bool(v)
        if isinstance(v, str) and v.strip().lower() in ("0", "1", "true", "false"):
            return True, v.strip().lower() in ("1", "true")
        return False, v
    if kind in (model.DATE, model.TIME, model.DATETIME):
        want = {model.DATE: "date", model.TIME: "time", model.DATETIME: "datetime"}[kind]
        if isinstance(v, Stamp):
            if v.kind == want:
                return True, v
            if v.kind == "datetime" and kind == model.DATE and v.text[10:] in ("T00:00:00", "T00:00:00.000"):
                return True, Stamp("date", v.text[:10])
            if v.kind == "date" and kind == model.DATETIME:
                return True, Stamp("datetime", v.text + "T00:00:00")
            return False, v
        if isinstance(v, str):
            iso = _iso(kind, v)
            return (True, Stamp(want, iso)) if iso else (False, v)
        return False, v
    return False, v


def allowed(v, field):
    """True when ``field`` accepts the converted value ``v``: NOT NULL and the list of allowed values."""
    if v is None:
        return not field.not_null
    return field.allowed is None or any(same(v, x, field.kind, 0) for x in field.allowed)


def canon(v):
    """``v`` in one form, so that equal values are identical: empty is None, text is NFC, integral reals are
    integers, NaN is one NaN."""
    if empty(v):
        return None
    if isinstance(v, str):
        return nfc(v)
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        if math.isnan(v):
            return math.nan
        if v.is_integer() and abs(v) < 2 ** 63:
            return int(v)
    return v


def _token(v):
    v = canon(v)
    if v is None:
        tag, body = b"n", b""
    elif isinstance(v, bool):
        tag, body = b"o", b"1" if v else b"0"
    elif isinstance(v, int):
        tag, body = b"i", b"%d" % v
    elif isinstance(v, float):
        tag, body = b"f", struct.pack("<d", v)
    elif isinstance(v, str):
        tag, body = b"s", v.encode("utf-8", "surrogatepass")
    elif isinstance(v, Stamp):
        tag, body = b"t", f"{v.kind}|{v.text}".encode("utf-8", "surrogatepass")
    elif isinstance(v, (bytes, bytearray, memoryview)):
        tag, body = b"b", bytes(v)
    else:
        raise TypeError(f"not a value of the model: {type(v).__name__}")
    return tag + struct.pack("<I", len(body)) + body


def digest(state, names):
    """32 bytes that are equal exactly when the shape bytes and the canonical values of ``names`` are equal. A
    column that the state does not carry differs from an empty one."""
    h = hashlib.sha256()
    g = state.g
    h.update(b"-" if g is None else b"g" + struct.pack("<Q", len(g)) + g)
    a = state.a
    for name in names:
        h.update(_token(a[name]) if name in a else b"?")
    return h.digest()
