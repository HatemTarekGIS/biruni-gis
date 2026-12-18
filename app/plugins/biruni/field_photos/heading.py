"""The camera direction a phone sends with a photo (`hd`), checked and turned into record fields on the office side.

The page module is page_heading.py. The phone reads the magnetic direction when the shutter button is pressed (not at the
exposure: a page that is in the background gets no sensor events); here the record is checked, and the true direction is
worked out with the magnetic declination of the place and the day (gps/geomag.py, WMM2025).

hd = {v: 1, m, k, src, e, sp, ac, n, [ia], [lag]}
    m    magnetic direction of the chosen axis, degrees 0-360 (1 decimal)
    k    method: "c" the camera's axis, "u" the picture's upper edge (the camera points steeply up or down),
         "t" the phone's top edge (the phone lies flat)
    src  "a" an absolute orientation event (Android), "i" an iPhone's compass heading
    e    elevation of the camera axis above the horizon, -90 to 90
    sp   spread of the samples, degrees 0-180
    ac   accuracy estimate, degrees 5-90
    n    samples used, 1-32
    ia   an iPhone's own accuracy figure, 0-180 (optional)
    lag  seconds from the button press to the file's modification time, 0-3600 (optional)
"""
import math

from ..gps import geomag

# the record fields fields() may return, so clean_meta takes nothing else from it
AZ_KEYS = ("az_mag", "az_decl", "az_true", "az_method", "az_tilt", "az_acc", "az_lag", "az_model")

METHODS = {"c": "camera", "u": "edge", "t": "top"}      # hd.k -> the az_method word the layer and the reports use
SOURCES = ("a", "i")


def _real(v, lo, hi):
    """A finite real number in [lo, hi] (a string, a flag or NaN is none), or None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < lo or v > hi:
        return None
    return float(v)


def _count(v, lo, hi):
    """A whole number in [lo, hi] (2 and 2.0 are the same), or None."""
    v = _real(v, lo, hi)
    return int(v) if v is not None and v == int(v) else None


def clean_hd(v):
    """The checked `hd` record of a photo, or None when it is missing or fails any bound (never half of it)."""
    if not isinstance(v, dict) or isinstance(v.get("v"), bool) or v.get("v") != 1:
        return None
    k, src = v.get("k"), v.get("src")
    if not isinstance(k, str) or k not in METHODS or not isinstance(src, str) or src not in SOURCES:
        return None
    m, e, sp, ac = _real(v.get("m"), 0, 360), _real(v.get("e"), -90, 90), _real(v.get("sp"), 0, 180), _real(v.get("ac"), 5, 90)
    n = _count(v.get("n"), 1, 32)
    if None in (m, e, sp, ac, n):
        return None
    out = {"v": 1, "m": round(m, 1), "k": k, "src": src, "e": round(e, 1), "sp": round(sp, 1), "ac": round(ac, 1), "n": n}
    if v.get("ia") is not None:
        ia = _real(v["ia"], 0, 180)
        if ia is None:
            return None
        out["ia"] = round(ia, 1)
    if v.get("lag") is not None:
        lag = _count(v["lag"], 0, 3600)
        if lag is None:
            return None
        out["lag"] = lag
    return out


def fields(hd, lat, lon, alt, t_ms):
    """The az_* record fields for a checked `hd`: {} when there is nothing to add. `alt` is metres or None, `t_ms` the
    time the photo was taken, in milliseconds. Without a declination (a place near a pole, a position or a time that is
    no number) the magnetic fields still come and az_true is left out, so nothing is ever stamped true by guess."""
    hd = clean_hd(hd)
    if hd is None:
        return {}
    out = {"az_mag": hd["m"] % 360.0, "az_method": METHODS[hd["k"]], "az_tilt": int(round(abs(hd["e"]))), "az_acc": hd["ac"]}
    if "lag" in hd:
        out["az_lag"] = hd["lag"]
    alt_km = (alt / 1000.0) if _real(alt, -1000, 30000) is not None else 0.0   # a bad height only moves D by ~0.002 deg per km
    year = geomag.decimal_year(t_ms)
    c = geomag.compute(lat, lon, alt_km, year) if year is not None else None
    if c is not None:
        true = round((hd["m"] + c["decl"]) % 360.0, 1)
        out["az_decl"] = round(c["decl"], 2)
        out["az_true"] = 0.0 if true >= 360.0 else true
        out["az_model"] = geomag.MODEL + (" (past its last year)" if c["clamped"] else "")
    return out
