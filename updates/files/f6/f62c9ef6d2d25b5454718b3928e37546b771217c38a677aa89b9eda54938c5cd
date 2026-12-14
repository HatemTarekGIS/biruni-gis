"""GNSS time and geodetic helpers (pure Python + numpy, no QGIS).

GPS time (GPST) is counted from 1980-01-06 00:00:00 UTC without leap seconds; GPST - UTC is 18 s since 2017.
"""
import datetime as _dt
import math

C_LIGHT = 299792458.0
WEEK_S = 604800
DAY_S = 86400
GPS_EPOCH = _dt.datetime(1980, 1, 6)
GPS_EPOCH_UNIX = 315964800
BDT_MINUS_GPST = -14.0          # BeiDou time runs 14 s behind GPS time
GLO_MINUS_UTC = 10800.0         # GLONASS time is UTC(SU) + 3 h

# GPST - UTC: (UTC date from which it holds, seconds)
_LEAPS = [
    (_dt.date(1981, 7, 1), 1), (_dt.date(1982, 7, 1), 2), (_dt.date(1983, 7, 1), 3), (_dt.date(1985, 7, 1), 4),
    (_dt.date(1988, 1, 1), 5), (_dt.date(1990, 1, 1), 6), (_dt.date(1991, 1, 1), 7), (_dt.date(1992, 7, 1), 8),
    (_dt.date(1993, 7, 1), 9), (_dt.date(1994, 7, 1), 10), (_dt.date(1996, 1, 1), 11), (_dt.date(1997, 7, 1), 12),
    (_dt.date(1999, 1, 1), 13), (_dt.date(2006, 1, 1), 14), (_dt.date(2009, 1, 1), 15), (_dt.date(2012, 7, 1), 16),
    (_dt.date(2015, 7, 1), 17), (_dt.date(2017, 1, 1), 18),
]


def gps_utc_offset(date):
    """GPST - UTC in seconds on a UTC date (a leap second added after 2017 would need a new row above)."""
    n = 0
    for d, s in _LEAPS:
        if date >= d:
            n = s
    return n


def gps_seconds_to_datetime(gps_s):
    """GPS seconds since 1980-01-06 as a calendar time in the GPS time scale (not UTC); a float keeps microseconds."""
    whole = math.floor(gps_s)
    return GPS_EPOCH + _dt.timedelta(seconds=int(whole), microseconds=int(round((gps_s - whole) * 1e6)))


def gps_seconds_to_utc_date(gps_s):
    return (gps_seconds_to_datetime(gps_s) - _dt.timedelta(seconds=gps_utc_offset(gps_seconds_to_datetime(gps_s).date()))).date()


def gps_seconds_to_utc_datetime(gps_s):
    d = gps_seconds_to_datetime(gps_s)
    return d - _dt.timedelta(seconds=gps_utc_offset(d.date()))


def datetime_to_gps_seconds(utc_dt):
    """UTC calendar time -> GPS seconds since 1980-01-06."""
    return (utc_dt - GPS_EPOCH).total_seconds() + gps_utc_offset(utc_dt.date())


def gps_week(date):
    """GPS week number of a calendar date."""
    if isinstance(date, _dt.datetime):
        date = date.date()
    return (date - GPS_EPOCH.date()).days // 7


def day_of_year(date):
    return date.timetuple().tm_yday


# ---- WGS84 -----------------------------------------------------------------------------------------------------------
WGS84_A = 6378137.0
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)


def llh_to_ecef(lat_deg, lon_deg, h):
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    n = WGS84_A / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
    return ((n + h) * math.cos(lat) * math.cos(lon), (n + h) * math.cos(lat) * math.sin(lon),
            (n * (1 - WGS84_E2) + h) * math.sin(lat))


def ecef_to_llh(x, y, z):
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - WGS84_E2))
    h = 0.0
    for _ in range(8):
        n = WGS84_A / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - WGS84_E2 * n / (n + h)))
    return math.degrees(lat), math.degrees(lon), h


def enu_matrix(lat_deg, lon_deg):
    """Rows e, n, u (ECEF components) at a point."""
    la, lo = math.radians(lat_deg), math.radians(lon_deg)
    return ((-math.sin(lo), math.cos(lo), 0.0),
            (-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)),
            (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)))


def ecef_to_enu(dx, dy, dz, lat_deg, lon_deg):
    m = enu_matrix(lat_deg, lon_deg)
    return tuple(r[0] * dx + r[1] * dy + r[2] * dz for r in m)


def horizontal_distance_m(lat1, lon1, lat2, lon2):
    """Metres between two points on the ellipsoid surface, from a local east/north offset (fine for a few km;
    still within ~1% for hundreds of km, which is all the agreement gate needs)."""
    la = math.radians((lat1 + lat2) / 2)
    n = WGS84_A / math.sqrt(1 - WGS84_E2 * math.sin(la) ** 2)
    m = WGS84_A * (1 - WGS84_E2) / (1 - WGS84_E2 * math.sin(la) ** 2) ** 1.5
    dn = math.radians(lat2 - lat1) * m
    de = math.radians(lon2 - lon1) * n * math.cos(la)
    return math.hypot(dn, de)
