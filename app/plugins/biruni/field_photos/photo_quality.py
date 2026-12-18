"""The picture-quality record a phone sends with a photo (`pq`), checked on the office side.

The page module is page_quality.py: it measures the picture on the phone and sends the verdict with the numbers behind
it. The office never trusts them: `clean_pq` keeps the record only when every field is inside its bounds, and drops
all of it otherwise (never half of it), so a hostile phone cannot put an odd number into the layer or the report.
Unknown keys are dropped, so an older office ignores what a newer phone adds.
"""
import math

# the seven verdicts, in the order the page decides them (page_quality.py pqVerdict)
CODES = ("cov", "dark", "bright", "flat", "blur", "soft", "ok")

# key -> (lowest, highest, decimals kept); the numbers a phone measures. T is the sharpness threshold in force.
_NUMBERS = (("s", 0.0, 20.0, 3), ("d", 0.0, 1.0, 4), ("m", 0.0, 255.0, 1), ("p", 0.0, 255.0, 1), ("c", 0.0, 1.0, 4),
            ("T", 0.02, 0.15, 3))


def _number(v, lo, hi):
    """v as a float inside [lo, hi], or None (a bool, a text, NaN, infinity and anything out of range all fail)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) and lo <= f <= hi else None


def _whole(v, lo, hi):
    """v as an int inside [lo, hi] when it is a whole number, else None."""
    f = _number(v, lo, hi)
    return int(f) if f is not None and f == int(f) else None


def clean_pq(v):
    """The checked `pq` record of a photo, or None when it is missing or fails any bound (never half of it).

    Keys: v (exactly 1), r (a verdict code), s, d, m, p, c, T (numbers within the bounds above), cal (0 or 1),
    a ("k" when the surveyor kept a picture the covered-lens sheet had stopped), re (0-9). Only v and r are required;
    a key that is present must be valid."""
    if not isinstance(v, dict) or isinstance(v.get("v"), bool) or v.get("v") != 1:
        return None
    r = v.get("r")
    if not isinstance(r, str) or r not in CODES:
        return None
    out = {"v": 1, "r": r}
    for key, lo, hi, nd in _NUMBERS:
        if key in v:
            f = _number(v[key], lo, hi)
            if f is None:
                return None
            out[key] = round(f, nd)
    if "cal" in v:
        cal = _whole(v["cal"], 0, 1)
        if cal is None:
            return None
        out["cal"] = cal
    if "re" in v:
        re_ = _whole(v["re"], 0, 9)
        if re_ is None:
            return None
        out["re"] = re_
    if "a" in v:
        if v["a"] != "k":
            return None
        out["a"] = "k"
    return out


def label(code, tr):
    """The words for a verdict code, translated with `tr`; "" for a code that is not known."""
    if code == "ok":
        return tr("sharp")
    if code == "blur":
        return tr("blurred")
    if code == "soft":
        return tr("slightly blurred")
    if code == "dark":
        return tr("too dark")
    if code == "bright":
        return tr("too bright")
    if code == "flat":
        return tr("plain scene")
    if code == "cov":
        return tr("lens covered")
    return ""
