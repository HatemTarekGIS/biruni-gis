"""Magnetic declination from the World Magnetic Model WMM2025 (standard library only, no network).

The model and its coefficients are published by NOAA NCEI and the British Geological Survey as a US government work in
the public domain. Epoch 2025.0, valid until 2030.0; the coefficients below are the file WMM.COF of that release
(degree and order 12, secular variation to 2030). The twelve official test values are in tests/vectors/wmm2025.json.

Used on the office side to turn the magnetic direction a phone read into a true one: true = magnetic + declination
(east positive). After 2030.0 the model is run at its last valid year and the result is flagged, so a stale model is
visible and never silent; the coefficients are then to be replaced with the next release.
"""
import datetime as _dt
import math

MODEL = "WMM2025"
EPOCH = 2025.0
VALID = (2025.0, 2030.0)
MIN_H_NT = 2000.0       # where the horizontal field is weaker than this a compass has no usable direction (near the poles)

_A = 6378.137                         # WGS84 semi-major axis, km
_F = 1.0 / 298.257223563
_E2 = _F * (2.0 - _F)
_RE = 6371.2                          # the model's reference radius, km
_NMAX = 12

# degree n, order m, g, h (nT), and their yearly change gdot, hdot (nT/yr)
_COEF = (
    (1, 0, -29351.8, 0.0, 12.0, 0.0), (1, 1, -1410.8, 4545.4, 9.7, -21.5), (2, 0, -2556.6, 0.0, -11.6, 0.0),
    (2, 1, 2951.1, -3133.6, -5.2, -27.7), (2, 2, 1649.3, -815.1, -8.0, -12.1), (3, 0, 1361.0, 0.0, -1.3, 0.0),
    (3, 1, -2404.1, -56.6, -4.2, 4.0), (3, 2, 1243.8, 237.5, 0.4, -0.3), (3, 3, 453.6, -549.5, -15.6, -4.1),
    (4, 0, 895.0, 0.0, -1.6, 0.0), (4, 1, 799.5, 278.6, -2.4, -1.1), (4, 2, 55.7, -133.9, -6.0, 4.1),
    (4, 3, -281.1, 212.0, 5.6, 1.6), (4, 4, 12.1, -375.6, -7.0, -4.4), (5, 0, -233.2, 0.0, 0.6, 0.0),
    (5, 1, 368.9, 45.4, 1.4, -0.5), (5, 2, 187.2, 220.2, 0.0, 2.2), (5, 3, -138.7, -122.9, 0.6, 0.4),
    (5, 4, -142.0, 43.0, 2.2, 1.7), (5, 5, 20.9, 106.1, 0.9, 1.9), (6, 0, 64.4, 0.0, -0.2, 0.0),
    (6, 1, 63.8, -18.4, -0.4, 0.3), (6, 2, 76.9, 16.8, 0.9, -1.6), (6, 3, -115.7, 48.8, 1.2, -0.4),
    (6, 4, -40.9, -59.8, -0.9, 0.9), (6, 5, 14.9, 10.9, 0.3, 0.7), (6, 6, -60.7, 72.7, 0.9, 0.9),
    (7, 0, 79.5, 0.0, -0.0, 0.0), (7, 1, -77.0, -48.9, -0.1, 0.6), (7, 2, -8.8, -14.4, -0.1, 0.5),
    (7, 3, 59.3, -1.0, 0.5, -0.8), (7, 4, 15.8, 23.4, -0.1, 0.0), (7, 5, 2.5, -7.4, -0.8, -1.0),
    (7, 6, -11.1, -25.1, -0.8, 0.6), (7, 7, 14.2, -2.3, 0.8, -0.2), (8, 0, 23.2, 0.0, -0.1, 0.0),
    (8, 1, 10.8, 7.1, 0.2, -0.2), (8, 2, -17.5, -12.6, 0.0, 0.5), (8, 3, 2.0, 11.4, 0.5, -0.4),
    (8, 4, -21.7, -9.7, -0.1, 0.4), (8, 5, 16.9, 12.7, 0.3, -0.5), (8, 6, 15.0, 0.7, 0.2, -0.6),
    (8, 7, -16.8, -5.2, -0.0, 0.3), (8, 8, 0.9, 3.9, 0.2, 0.2), (9, 0, 4.6, 0.0, -0.0, 0.0),
    (9, 1, 7.8, -24.8, -0.1, -0.3), (9, 2, 3.0, 12.2, 0.1, 0.3), (9, 3, -0.2, 8.3, 0.3, -0.3),
    (9, 4, -2.5, -3.3, -0.3, 0.3), (9, 5, -13.1, -5.2, 0.0, 0.2), (9, 6, 2.4, 7.2, 0.3, -0.1),
    (9, 7, 8.6, -0.6, -0.1, -0.2), (9, 8, -8.7, 0.8, 0.1, 0.4), (9, 9, -12.9, 10.0, -0.1, 0.1),
    (10, 0, -1.3, 0.0, 0.1, 0.0), (10, 1, -6.4, 3.3, 0.0, 0.0), (10, 2, 0.2, 0.0, 0.1, -0.0),
    (10, 3, 2.0, 2.4, 0.1, -0.2), (10, 4, -1.0, 5.3, -0.0, 0.1), (10, 5, -0.6, -9.1, -0.3, -0.1),
    (10, 6, -0.9, 0.4, 0.0, 0.1), (10, 7, 1.5, -4.2, -0.1, 0.0), (10, 8, 0.9, -3.8, -0.1, -0.1),
    (10, 9, -2.7, 0.9, -0.0, 0.2), (10, 10, -3.9, -9.1, -0.0, -0.0), (11, 0, 2.9, 0.0, 0.0, 0.0),
    (11, 1, -1.5, 0.0, -0.0, -0.0), (11, 2, -2.5, 2.9, 0.0, 0.1), (11, 3, 2.4, -0.6, 0.0, -0.0),
    (11, 4, -0.6, 0.2, 0.0, 0.1), (11, 5, -0.1, 0.5, -0.1, -0.0), (11, 6, -0.6, -0.3, 0.0, -0.0),
    (11, 7, -0.1, -1.2, -0.0, 0.1), (11, 8, 1.1, -1.7, -0.1, -0.0), (11, 9, -1.0, -2.9, -0.1, 0.0),
    (11, 10, -0.2, -1.8, -0.1, 0.0), (11, 11, 2.6, -2.3, -0.1, 0.0), (12, 0, -2.0, 0.0, 0.0, 0.0),
    (12, 1, -0.2, -1.3, 0.0, -0.0), (12, 2, 0.3, 0.7, -0.0, 0.0), (12, 3, 1.2, 1.0, -0.0, -0.1),
    (12, 4, -1.3, -1.4, -0.0, 0.1), (12, 5, 0.6, -0.0, -0.0, -0.0), (12, 6, 0.6, 0.6, 0.1, -0.0),
    (12, 7, 0.5, -0.1, -0.0, -0.0), (12, 8, -0.1, 0.8, 0.0, 0.0), (12, 9, -0.4, 0.1, 0.0, -0.0),
    (12, 10, -0.2, -1.0, -0.1, -0.0), (12, 11, -1.3, 0.1, -0.0, 0.0), (12, 12, -0.7, 0.2, -0.1, -0.1),
)


def _schmidt():
    """Factors turning the plain associated Legendre functions into Schmidt semi-normalised ones, per (n, m)."""
    s = [[0.0] * (_NMAX + 1) for _ in range(_NMAX + 1)]
    s[0][0] = 1.0
    for n in range(1, _NMAX + 1):
        s[n][0] = s[n - 1][0] * (2 * n - 1) / n
        j = 2.0
        for m in range(1, n + 1):
            s[n][m] = s[n][m - 1] * math.sqrt((n - m + 1) * j / (n + m))
            j = 1.0
    return s


_SCHMIDT = _schmidt()


def decimal_year(ms):
    """The year as a fraction (2027.5 is the middle of 2027) for a time in milliseconds since 1970 (UTC), or None for a
    value that is no finite number or is outside the years 1970-2200."""
    if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not math.isfinite(ms):
        return None
    if not (0 <= ms <= 7.3e12):
        return None
    when = _dt.datetime.fromtimestamp(ms / 1000.0, _dt.timezone.utc)
    start = _dt.datetime(when.year, 1, 1, tzinfo=_dt.timezone.utc)
    end = _dt.datetime(when.year + 1, 1, 1, tzinfo=_dt.timezone.utc)
    return when.year + (when - start).total_seconds() / (end - start).total_seconds()


def _num(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < lo or v > hi:
        return None
    return float(v)


def compute(lat, lon, alt_km, year):
    """The field at a place and time: {"decl": degrees east of true north, "h": horizontal intensity in nT,
    "year": the year the model was run at, "clamped": True when `year` lay outside VALID}, or None for any input
    that is not a finite number in range or a place where a compass is of no use (H below MIN_H_NT).
    `lat` and `lon` are geodetic degrees, `alt_km` the height above the WGS84 ellipsoid."""
    lat, lon = _num(lat, -90, 90), _num(lon, -180, 360)
    alt_km, year = _num(alt_km, -10, 1000), _num(year, 1900, 2300)
    if lat is None or lon is None or alt_km is None or year is None:
        return None
    used = min(max(year, VALID[0]), VALID[1])
    dt = used - EPOCH

    phi = math.radians(max(-89.999, min(89.999, lat)))   # the pole itself has no longitude
    lam = math.radians(lon)
    # geodetic to geocentric spherical coordinates
    rc = _A / math.sqrt(1.0 - _E2 * math.sin(phi) ** 2)
    p = (rc + alt_km) * math.cos(phi)
    z = (rc * (1.0 - _E2) + alt_km) * math.sin(phi)
    r = math.hypot(p, z)
    phi_c = math.asin(z / r)
    x, y = math.sin(phi_c), math.cos(phi_c)     # cos and sin of the colatitude

    # associated Legendre functions and their derivative in colatitude
    pl = [[0.0] * (_NMAX + 1) for _ in range(_NMAX + 1)]
    dp = [[0.0] * (_NMAX + 1) for _ in range(_NMAX + 1)]
    pl[0][0] = 1.0
    for n in range(1, _NMAX + 1):
        for m in range(n + 1):
            if n == m:
                pl[n][n] = y * pl[n - 1][n - 1]
                dp[n][n] = y * dp[n - 1][n - 1] + x * pl[n - 1][n - 1]
            elif n == 1 and m == 0:
                pl[1][0] = x
                dp[1][0] = -y
            elif n - 1 == m:
                pl[n][m] = x * pl[n - 1][m]
                dp[n][m] = x * dp[n - 1][m] - y * pl[n - 1][m]
            else:
                k = ((n - 1) ** 2 - m ** 2) / ((2 * n - 1) * (2 * n - 3))
                pl[n][m] = x * pl[n - 1][m] - k * pl[n - 2][m]
                dp[n][m] = x * dp[n - 1][m] - y * pl[n - 1][m] - k * dp[n - 2][m]

    cl = [math.cos(m * lam) for m in range(_NMAX + 1)]
    sl = [math.sin(m * lam) for m in range(_NMAX + 1)]
    br = bt = bp = 0.0           # radial, colatitude and east parts of the field
    ar = _RE / r
    for n, m, g, h, gd, hd in _COEF:
        s = _SCHMIDT[n][m]
        g, h = (g + dt * gd) * s, (h + dt * hd) * s
        f = ar ** (n + 2)
        t = g * cl[m] + h * sl[m]
        br += f * (n + 1) * t * pl[n][m]
        bt += f * t * dp[n][m]
        bp += f * m * (g * sl[m] - h * cl[m]) * pl[n][m]
    bp /= y
    x_c, y_c, z_c = bt, bp, -br   # north, east, down on the sphere (Legendre derivative taken in the colatitude)
    d = phi_c - phi
    xx = x_c * math.cos(d) - z_c * math.sin(d)
    h_nt = math.hypot(xx, y_c)
    if not h_nt >= MIN_H_NT:
        return None
    return {"decl": math.degrees(math.atan2(y_c, xx)), "h": h_nt, "year": used, "clamped": used != year}


def declination(lat, lon, alt_km, year):
    """(declination in degrees, east positive; horizontal intensity in nT), or None. See `compute`."""
    c = compute(lat, lon, alt_km, year)
    return None if c is None else (c["decl"], c["h"])
