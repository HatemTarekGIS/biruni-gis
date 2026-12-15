"""Track statistics: distance (on the ellipsoid), durations, speeds, climb/descent, stops,
and optional simplification / smoothing."""
import math
from dataclasses import dataclass, field

from qgis.core import QgsCoordinateReferenceSystem, QgsDistanceArea, QgsPointXY, QgsProject

STOP_RADIUS_M = 25.0      # positions within this distance count as "not moving"
STOP_MIN_SECONDS = 60     # ... for at least this long = a stop
MOVING_KMH = 1.5          # below this speed a point does not count as moving
ELE_THRESHOLD_M = 3.0     # ignore elevation jitter smaller than this when summing climb / descent


@dataclass
class Stop:
    start: object
    end: object
    lat: float
    lon: float

    @property
    def minutes(self):
        return round((self.end - self.start).total_seconds() / 60, 1)


@dataclass
class TrackStats:
    points: int = 0
    distance_m: float = 0.0
    duration_s: float = 0.0
    moving_s: float = 0.0
    max_kmh: float = 0.0
    climb_m: float = 0.0
    descent_m: float = 0.0
    has_elevation: bool = False
    start: object = None
    end: object = None
    stops: list = field(default_factory=list)
    speeds: list = field(default_factory=list)   # km/h per point (computed when missing)

    @property
    def avg_kmh(self):
        return round(self.distance_m / self.duration_s * 3.6, 2) if self.duration_s else 0.0

    @property
    def moving_avg_kmh(self):
        return round(self.distance_m / self.moving_s * 3.6, 2) if self.moving_s else 0.0


def distance_area():
    da = QgsDistanceArea()
    da.setSourceCrs(QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance().transformContext())
    da.setEllipsoid("EPSG:7030")  # WGS 84
    return da


def elevation_gain_loss(alts, threshold_m=ELE_THRESHOLD_M):
    """Total climb and descent (metres) with a hysteresis noise threshold -> (climb_m, descent_m, has_ele).
    Oscillations smaller than ``threshold_m`` do not accumulate false climb or descent."""
    vals = [float(a) for a in alts if a is not None and math.isfinite(float(a))]
    if len(vals) < 2:
        return 0.0, 0.0, bool(vals)
    thr = max(0.0, float(threshold_m))
    ref = vals[0]
    climb = descent = 0.0
    for z in vals[1:]:
        diff = z - ref
        if diff >= thr and diff > 0:
            climb += diff
            ref = z
        elif -diff >= thr and diff < 0:
            descent += -diff
            ref = z
    return round(climb, 1), round(descent, 1), True


def _xy_m(lat, lon, lat0):
    """Local planar coordinates in metres around ``lat0`` for geometry simplification."""
    cos_lat = max(math.cos(math.radians(lat0)), 1e-6)
    return lon * 111320.0 * cos_lat, lat * 110540.0


def _perp_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0.0 and dy == 0.0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def simplify_points(points, tolerance_m):
    """Douglas-Peucker simplification of track points [(time, lat, lon, ...)] in metres.
    Keeps endpoints and preserves all tuple fields."""
    tol = float(tolerance_m or 0.0)
    if tol <= 0.0 or len(points) <= 2:
        return list(points)
    lat0 = sum(p[1] for p in points) / len(points)
    xy = [_xy_m(p[1], p[2], lat0) for p in points]
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 - i0 <= 1:
            continue
        a, b = xy[i0], xy[i1]
        best_d, best_i = -1.0, -1
        for i in range(i0 + 1, i1):
            d = _perp_dist(xy[i], a, b)
            if d > best_d:
                best_d, best_i = d, i
        if best_d > tol and best_i > 0:
            keep[best_i] = True
            stack.append((i0, best_i))
            stack.append((best_i, i1))
    return [p for p, k in zip(points, keep) if k]


def smooth_points(points, window=3):
    """Moving-average smoothing over ``window`` points (odd >= 3). Endpoints stay fixed."""
    w = int(window or 0)
    if w < 3 or len(points) <= 2:
        return list(points)
    if w % 2 == 0:
        w += 1
    half = w // 2
    out = [points[0]]
    n = len(points)
    for i in range(1, n - 1):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        grp = points[lo:hi]
        lat = sum(p[1] for p in grp) / len(grp)
        lon = sum(p[2] for p in grp) / len(grp)
        p = points[i]
        if len(p) >= 5:
            alts = [float(q[4]) for q in grp if q[4] is not None and math.isfinite(float(q[4]))]
            alt = (sum(alts) / len(alts)) if alts else p[4]
            out.append((p[0], lat, lon, p[3], alt) + tuple(p[5:]))
        else:
            out.append((p[0], lat, lon, p[3]))
    out.append(points[-1])
    return out


def analyse(points, da=None, ele_threshold_m=ELE_THRESHOLD_M):
    """points: list of (time: datetime, lat, lon, speed_kmh or None[, alt or None]), time-ordered."""
    da = da or distance_area()
    st = TrackStats(points=len(points))
    if not points:
        return st
    st.start, st.end = points[0][0], points[-1][0]
    st.duration_s = max((st.end - st.start).total_seconds(), 0.0)
    st.speeds = [points[0][3] or 0.0]
    for p0, p1 in zip(points, points[1:]):
        t0, la0, lo0 = p0[0], p0[1], p0[2]
        t1, la1, lo1, v1 = p1[0], p1[1], p1[2], p1[3]
        d = da.measureLine(QgsPointXY(lo0, la0), QgsPointXY(lo1, la1))
        dt_s = (t1 - t0).total_seconds()
        st.distance_m += d
        v = v1 if v1 is not None else (d / dt_s * 3.6 if dt_s > 0 else 0.0)
        st.speeds.append(round(v, 2))
        st.max_kmh = max(st.max_kmh, v)
        if v >= MOVING_KMH and dt_s > 0:
            st.moving_s += dt_s

    alts = [p[4] if len(p) >= 5 else None for p in points]
    st.climb_m, st.descent_m, st.has_elevation = elevation_gain_loss(alts, ele_threshold_m)

    anchor = 0
    for i in range(1, len(points) + 1):
        far = i == len(points) or da.measureLine(
            QgsPointXY(points[anchor][2], points[anchor][1]), QgsPointXY(points[i][2], points[i][1])) > STOP_RADIUS_M
        if far:
            # the stop itself = the slow part of the cluster (not the approach / departure)
            slow = [j for j in range(anchor, i) if st.speeds[j] < MOVING_KMH]
            if slow:
                j0, j1 = max(slow[0] - 1, anchor), slow[-1]
                t_start, t_end = points[j0][0], points[j1][0]
                if (t_end - t_start).total_seconds() >= STOP_MIN_SECONDS:
                    group = points[j0:j1 + 1]
                    st.stops.append(Stop(t_start, t_end, sum(p[1] for p in group) / len(group),
                                         sum(p[2] for p in group) / len(group)))
            anchor = i
    st.max_kmh = round(st.max_kmh, 2)
    return st
