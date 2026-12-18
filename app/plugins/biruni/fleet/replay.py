"""The replay of a day: where every vehicle was at any moment of a local day, from the track files. Pure Python, no Qt.

A ReplayDay holds one compact track per vehicle (the cleaned positions of trips.clean(), arrays instead of dicts, so a
million points stay small) and answers at(t) with one view per vehicle that already has a record, in the shape the
live layer takes (dev, label, lat, lon, status, source, cog, ...).

What at(t) says:
  * inside a hop of at most trips.HOP_MAX_MS between two positions that nothing breaks (no pause or end of the shift,
    no gap marker of the phone, no other shift, no impossible speed) the place is interpolated linearly and the course
    is the course of the hop. Track files keep no speed or course, so both come from the hops, as in model._hop_motion;
  * anywhere else the vehicle stays where it was last measured and says what it was then (parked, stopped) while the
    beats cover it, and "silent" when they do not; after a pause or the end of a shift it is "off_shift";
  * before its first record a vehicle is not on the map at all.
A vehicle standing still keeps the course it had when it stopped.

Caps (a hostile or enormous folder cannot use the memory): MAX_VEHICLES vehicles, MAX_POINTS points in all, and points
closer than MIN_STEP_MS to the one kept before are dropped (a change of state is always kept), so a day at one fix a
second is as small as one at one fix in ten seconds. When a cap is hit the vehicles that did not fit are counted in
`skipped`, and the panel says the choice of vehicles has to be narrowed.
"""
import bisect
import math
from array import array

from . import trips as T
from .alerts import plain
from .twin import SILENT_PARKED_MS, SILENT_STOPPED_MS
from .vehicle_types import clean_color, clean_type, default_color

MAX_VEHICLES = 5000
MAX_POINTS = 2_000_000
MIN_STEP_MS = 10_000
CONTEXT_MS = 2 * 3600_000       # records this far outside the day are kept, so the first and last hops of the day are whole
TURN_MIN_M = 3.0                # a hop shorter than this does not change the course
SPEEDS = (1, 10, 60, 300)       # the replay speeds the panel offers

ST_CODE = {None: 0, "m": 1, "s": 2, "p": 3}


class _Track:
    """One vehicle's day as arrays; index i describes position i and the hop from it to position i + 1."""
    __slots__ = ("t", "lat", "lon", "cog", "spd", "st", "mv", "cont", "alive", "ev_t", "ev_off", "g0", "gmx")


def _moving_flags(pos):
    n = len(pos)
    out = bytearray(n)
    for i, p in enumerate(pos):
        nxt = pos[i + 1] if i + 1 < n else None
        if p["st"]:
            m = p["st"] == "m"
        elif p["speed"] is not None:
            m = p["speed"] >= T.GO_MS
        elif nxt is not None:
            m = nxt["t"] - p["t"] <= T.HOP_MAX_MS and T.hop_moving(p, nxt)
        elif i > 0:
            m = p["t"] - pos[i - 1]["t"] <= T.HOP_MAX_MS and T.hop_moving(pos[i - 1], p)
        else:
            m = False
        out[i] = 1 if m else 0
    return out


def _bearing(lat0, lon0, lat1, lon1):
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dl = math.radians(lon1 - lon0)
    y = math.sin(dl) * math.cos(p1)
    x = math.cos(p0) * math.sin(p1) - math.sin(p0) * math.cos(p1) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _decimate(pos, min_step_ms):
    kept, last = [], None
    for p in pos:
        if last is None or p["t"] - last["t"] >= min_step_ms or p["st"] != last["st"]:
            kept.append(p)
            last = p
    if pos and kept[-1] is not pos[-1]:
        kept.append(pos[-1])            # the last position of the data is never lost
    return kept


def make_track(records, lo=None, hi=None, min_step_ms=MIN_STEP_MS):
    """The _Track of one vehicle's records, or None when no usable position is in them (lo, hi: the day in ms)."""
    if not isinstance(records, (list, tuple)):
        return None
    pos, alive, markers, evs = T.clean(records)
    if lo is not None and hi is not None:
        pos = [p for p in pos if lo - CONTEXT_MS <= p["t"] <= hi + CONTEXT_MS]
    if not pos:
        return None
    pos = _decimate(pos, min_step_ms)
    n = len(pos)
    mv = _moving_flags(pos)
    breaks = [e["t"] for e in evs if e["ev"] in ("pause", "end")]
    gaps = sorted((g["t0"], g["t1"]) for g in markers)
    g0 = [g[0] for g in gaps]
    gmx, top = [], 0
    for _a, b in gaps:
        top = max(top, b)
        gmx.append(top)

    def marked(a, b):
        k = bisect.bisect_left(g0, b)
        return k > 0 and gmx[k - 1] > a

    cont, cog, spd = bytearray(n), array("f", [0.0]) * n, array("f", [0.0]) * n
    course = None
    for i in range(n - 1):
        a, b = pos[i], pos[i + 1]
        dt_ms = b["t"] - a["t"]
        k = bisect.bisect_right(breaks, a["t"])
        ok = (0 < dt_ms <= T.HOP_MAX_MS and not (k < len(breaks) and breaks[k] <= b["t"])
              and not (a["sh"] and b["sh"] and a["sh"] != b["sh"]) and not marked(a["t"], b["t"]))
        d = T.metres(a["lat"], a["lon"], b["lat"], b["lon"]) if ok else 0.0
        if ok and d / (dt_ms / 1000.0) > T.MAX_SPEED_MS:
            ok = False
        cont[i] = 1 if ok else 0
        if ok and mv[i] and d >= TURN_MIN_M:
            course = _bearing(a["lat"], a["lon"], b["lat"], b["lon"])
            spd[i] = d / (dt_ms / 1000.0)
        cog[i] = course if course is not None else 0.0
    cog[n - 1] = course if course is not None else 0.0
    tr = _Track()
    tr.t = array("q", [p["t"] for p in pos])
    tr.lat = array("d", [p["lat"] for p in pos])
    tr.lon = array("d", [p["lon"] for p in pos])
    tr.cog, tr.spd, tr.cont, tr.mv = cog, spd, cont, mv
    tr.st = bytearray(ST_CODE[p["st"]] for p in pos)
    tr.alive = array("q", [x["t"] for x in alive])
    tr.ev_t = array("q", [e["t"] for e in evs])
    tr.ev_off = bytearray(1 if e["ev"] in ("pause", "end") else 0 for e in evs)
    tr.g0, tr.gmx = array("q", g0), array("q", gmx)
    return tr


class ReplayDay:
    def __init__(self, day, tz=None, names=None, max_vehicles=MAX_VEHICLES, max_points=MAX_POINTS,
                 min_step_ms=MIN_STEP_MS):
        self.day = day
        self.tz = tz
        self.lo, self.hi = T.day_bounds(day, tz)
        self.max_vehicles, self.max_points, self.min_step_ms = max_vehicles, max_points, min_step_ms
        self.tracks = {}
        self.names = {}
        self.types = {}
        self.colors = {}
        self.n_points = 0
        self.skipped = 0                # vehicles left out because a cap was reached
        self.paths = {}                 # [roads] dev -> roadmatch.PathSet: where a moving vehicle is along the matched roads
        self._first = self._last = None
        if names:
            self.set_names(names)

    # ---- what is known about the vehicles
    def set_names(self, names):
        self.names = {d: plain(n) for d, n in (names or {}).items() if isinstance(d, str) and isinstance(n, str)}

    def set_types(self, types):
        self.types = {d: clean_type(t) for d, t in (types or {}).items() if isinstance(d, str)}

    def set_colors(self, colors):
        self.colors = {d: clean_color(c) for d, c in (colors or {}).items() if isinstance(d, str) and clean_color(c)}

    def set_paths(self, dev, paths):
        """[roads] Inside a moving hop the place is taken along the roads of the matched trip when `paths` (anything with
        at(t_ms) -> (lat, lon, cog) or None) knows the moment; None removes them."""
        if paths is None:
            self.paths.pop(dev, None)
        elif isinstance(dev, str):
            self.paths[dev] = paths

    # ---- filling
    @property
    def full(self):
        return len(self.tracks) >= self.max_vehicles or self.n_points >= self.max_points

    def add(self, dev, records):
        """Add one vehicle. False when it has no usable position or a cap keeps it out (then `skipped` grows)."""
        if not isinstance(dev, str) or dev in self.tracks:
            return False
        if self.full:
            self.skipped += 1
            return False
        tr = make_track(records, self.lo, self.hi, self.min_step_ms)
        if tr is None:
            return False
        if self.n_points + len(tr.t) > self.max_points:
            self.skipped += 1
            return False
        self.tracks[dev] = tr
        self.n_points += len(tr.t)
        i0 = bisect.bisect_left(tr.t, self.lo)
        i1 = bisect.bisect_left(tr.t, self.hi) - 1
        if i0 < len(tr.t) and tr.t[i0] < self.hi:
            self._first = tr.t[i0] if self._first is None else min(self._first, tr.t[i0])
        if i1 >= 0 and tr.t[i1] >= self.lo:
            self._last = tr.t[i1] if self._last is None else max(self._last, tr.t[i1])
        return True

    @classmethod
    def from_records(cls, day, by_dev, tz=None, **kw):
        """A ReplayDay from {dev: records} (the records of the days around it, as TrackStore.read gives them)."""
        rd = cls(day, tz, **kw)
        for dev in sorted(by_dev, key=str):
            rd.add(dev, by_dev[dev])        # a full ReplayDay turns the rest away without reading it
        return rd

    # ---- reading
    @property
    def empty(self):
        return self._first is None

    @property
    def truncated(self):
        return self.skipped > 0

    def span(self):
        """(first, last) moment of the day with a record, in ms; the whole day when there is none."""
        if self._first is None:
            return self.lo, self.hi - 1
        return self._first, max(self._first, self._last)

    def devs(self):
        return sorted(self.tracks)

    def label(self, dev):
        return self.names.get(dev) or dev[:8]

    def at(self, t_ms, devs=None):
        """One view per vehicle that has a record at or before t_ms (ms since 1970), for the live layer. Keys: dev, name,
        label, status, lat, lon, source ('measured'), frozen, cog, speed (m/s), kmh, state (m/s/p or ''), since_s (seconds
        since the vehicle's last record), t (that record), vtype, color, open."""
        out = []
        t = int(t_ms)
        for dev in (self.tracks if devs is None else [d for d in devs if d in self.tracks]):
            v = self._one(dev, self.tracks[dev], t)
            if v is not None:
                out.append(v)
        return out

    def view_of(self, dev, t_ms):
        tr = self.tracks.get(dev)
        return self._one(dev, tr, int(t_ms)) if tr is not None else None

    def _one(self, dev, tr, t):
        i = bisect.bisect_right(tr.t, t) - 1
        if i < 0:
            return None
        n = len(tr.t)
        t_i = tr.t[i]
        code = tr.st[i]
        road_cog = None                                                                       # [roads]
        if i < n - 1 and tr.cont[i]:
            f = (t - t_i) / (tr.t[i + 1] - t_i)
            lat = tr.lat[i] + (tr.lat[i + 1] - tr.lat[i]) * f
            lon = tr.lon[i] + (tr.lon[i + 1] - tr.lon[i]) * f
            status = "moving" if tr.mv[i] else ("parked" if code == 3 else "stopped")
            road = self.paths.get(dev) if tr.mv[i] else None                                  # [roads]
            q = road.at(t) if road is not None else None                                     # [roads]
            if q is not None:                                                                 # [roads] along the matched roads
                lat, lon, road_cog = q
        else:
            lat, lon = tr.lat[i], tr.lon[i]
            status = self._hold(tr, i, t)
        name = self.label(dev)
        speed = float(tr.spd[i]) if status == "moving" else 0.0
        return {"dev": dev, "name": name, "label": name, "status": status, "lat": lat, "lon": lon, "source": "measured",
                "frozen": False, "cog": float(tr.cog[i]) if road_cog is None else road_cog, "speed": speed, "kmh": speed * 3.6 if status == "moving" else None,
                "state": {0: "", 1: "m", 2: "s", 3: "p"}[code], "since_s": max(0.0, (t - t_i) / 1000.0), "t": t_i,
                "vtype": self.types.get(dev, ""), "color": self.colors.get(dev) or default_color(dev), "open": 0}

    @staticmethod
    def _hold(tr, i, t):
        """The status of a vehicle that stays where it was last measured."""
        t_i = tr.t[i]
        k = bisect.bisect_right(tr.ev_t, t) - 1
        if k >= 0 and tr.ev_off[k] and tr.ev_t[k] >= t_i:
            return "off_shift"
        j = bisect.bisect_right(tr.g0, t)
        if j and tr.gmx[j - 1] > t:
            return "silent"             # the phone itself said it recorded nothing here
        m = bisect.bisect_right(tr.alive, t) - 1
        last = max(t_i, tr.alive[m]) if m >= 0 else t_i
        quiet = t - last
        code = tr.st[i]
        if code == 3:
            return "parked" if quiet <= SILENT_PARKED_MS else "silent"
        if code == 2:
            return "stopped" if quiet <= SILENT_STOPPED_MS else "silent"
        if tr.mv[i]:
            return "moving" if quiet <= T.HOP_MAX_MS else "silent"
        return "stopped" if quiet <= SILENT_PARKED_MS else "silent"


def load_day(store, day, tz=None, names=None, devs=None, types=None, colors=None, cancel=None, **caps):
    """The ReplayDay of a local day from a TrackStore (the stored days around it are read). devs: only these vehicles.
    cancel: a callable that says the work is no longer wanted. Runs in a thread: it touches no widget."""
    rd = ReplayDay(day, tz, names, **caps)
    rd.set_types(types)
    rd.set_colors(colors)
    days = T.utc_days_around(day, tz)
    found = set()
    for d in days:
        found.update(store.devices(d))
    if devs is not None:
        found &= set(devs)
    for dev in sorted(found):
        if cancel is not None and cancel():
            break
        if rd.full:
            rd.skipped += 1             # counted without reading: the cap is reached
            continue
        recs = []
        for d in days:
            recs.extend(store.read(dev, d))
        rd.add(dev, recs)
    return rd
