"""The office's twin of each tracked vehicle: what it was last told, where to draw it now, how sure that is, and its status.

Pure Python, no Qt. The phone sends a position only when the truth leaves the stated bound (gps/trackpolicy.py), so
between two items the office extrapolates the last one with the same predict() the phone uses. What is drawn is
labelled "measured" (the last item itself) or "predicted" (extrapolated along its course, frozen at the horizon),
with the seconds since the vehicle last confirmed it. Nothing here guesses beyond that.

Times are milliseconds on the phone's clock `t` (not every item has a GNSS time, and two clocks would be mixed); the
office clock comes from the arrival times given to feed(). The offset between the two is estimated with a minimum
filter: arrival - item time = offset + delay, and the delay is never negative, so the smallest value over a recent
window is the best estimate; what is left over is the shortest network delay.
"""
import math
import re
from collections import deque

from ..gps import trackpolicy as tp

DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

SILENT_MOVING_MS = 210_000          # moving and nothing heard for this long (beat 60 s + batch 60 to 120 s)
SILENT_SAVING_MS = 600_000          # the same with a low battery: the phone then looks every 5 minutes only
SILENT_STOPPED_MS = 300_000         # stopped should turn parked within ~3 minutes; beyond this the phone is gone
SILENT_PARKED_MS = 35 * 60_000      # parked and no beat for this long (a beat comes every 15 minutes)
OFFSET_WINDOW_MS = 30 * 60_000      # arrivals older than this do not count for the clock offset
OFFSET_SAMPLES = 64
SEEN_KEEP = 512                     # recent items remembered, so a resent item changes nothing
MAX_VEHICLES = 5000
MEASURED_MS = 1000                  # a moving item younger than this is drawn where it was measured
OFF_SHIFT_EVENTS = ("end", "pause")
ON_SHIFT_EVENTS = ("start", "resume")

MOVING, STOPPED, PARKED, SILENT, OFF_SHIFT = "moving", "stopped", "parked", "silent", "off_shift"


def _num(v, lo=None, hi=None):
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        return None
    return float(v)


def _kind(item):
    """'pos', 'beat', 'gap', 'event' or None, for the cleaned items of server.py and the phone's own shapes."""
    k, g = item.get("k"), item.get("g")
    if k in ("beat", "b") or g == 3:
        return "beat"
    if k in ("gap", "g") or g == 1:
        return "gap"
    if k in ("shev", "e") or g == 2:
        return "event"
    if _num(item.get("lat"), -90, 90) is not None and _num(item.get("lon"), -180, 180) is not None:
        return "pos"
    return None


class VehicleTwin:
    """One vehicle. feed() takes what arrived; view() answers for a moment on the office clock."""

    def __init__(self, dev, name=""):
        self.dev, self.name = dev, name
        self.pos = None               # the newest position item
        self.state, self.state_tp = "", None    # m / s / p of the newest item that carries one (a beat is p), its phone time
        self.bat, self.chg = None, False
        self.off_tp = None            # phone time of the newest end/pause event; None once a later item shows it works again
        self.conf_ms = None           # office clock: the newest moment the vehicle confirmed itself (a position or a beat)
        self.alive_at = None          # office clock: when anything last arrived
        self._samples = deque(maxlen=OFFSET_SAMPLES)   # (arrival, arrival - item time)
        self._seen, self._seen_order = set(), deque()
        self._offset = None

    # ---- intake
    def feed(self, item, arrival_ms):
        """Take one item (a cleaned one from the server). Returns True when it was new and understood."""
        arrival = _num(arrival_ms, 0)
        if not isinstance(item, dict) or arrival is None:
            return False
        kind = _kind(item)
        tp_ms = _num(item.get("t"), 1)
        if kind is None or tp_ms is None:
            return False
        key = (kind, tp_ms, item.get("ev") if kind == "event" else item.get("dur") if kind == "gap" else None)
        if key in self._seen:
            return False
        self._remember(key)
        self.alive_at = arrival if self.alive_at is None else max(self.alive_at, arrival)
        if kind == "pos":
            self._take_pos(item, tp_ms, arrival)
        elif kind == "beat":
            self._take_beat(item, tp_ms, arrival)
        elif kind == "event":
            ev = item.get("ev")
            if ev in OFF_SHIFT_EVENTS and (self.off_tp is None or tp_ms >= self.off_tp):
                self.off_tp = tp_ms
            elif ev in ON_SHIFT_EVENTS and self.off_tp is not None and tp_ms >= self.off_tp:
                self.off_tp = None
        return True

    def _remember(self, key):
        self._seen.add(key)
        self._seen_order.append(key)
        if len(self._seen_order) > SEEN_KEEP:
            self._seen.discard(self._seen_order.popleft())

    def _take_pos(self, item, tp_ms, arrival):
        t = tp_ms
        self._samples.append((arrival, arrival - t))
        fresh = [d for a, d in self._samples if arrival - a <= OFFSET_WINDOW_MS]
        self._offset = min(fresh) if fresh else None
        if self.pos is not None and t < self.pos["t"]:
            return                    # an older fix arriving late never moves the vehicle back
        st = item.get("st") if item.get("st") in (tp.MOVING, tp.STOPPED, tp.PARKED) else None
        self.pos = {"lat": float(item["lat"]), "lon": float(item["lon"]), "t": t, "st": st,
                    "speed": _num(item.get("speed"), 0, 200) or 0.0, "cog": _num(item.get("cog"), 0, 360),
                    "pe": _num(item.get("pe"), 0, 1000)}
        if st is not None and (self.state_tp is None or tp_ms >= self.state_tp):
            self.state, self.state_tp = st, tp_ms
        self._works_again(tp_ms)
        self.conf_ms = max(self.conf_ms or 0.0, t + (self._offset or 0.0))
        if not self.name and isinstance(item.get("name"), str):
            self.name = item["name"][:40]

    def _take_beat(self, item, tp_ms, arrival):
        if self.state_tp is None or tp_ms >= self.state_tp:
            self.state, self.state_tp = tp.PARKED, tp_ms
        bat = _num(item.get("bat"), 0, 1)
        if bat is not None:
            self.bat, self.chg = bat, item.get("chg") is True
        self._works_again(tp_ms)
        self.conf_ms = max(self.conf_ms or 0.0, arrival)     # a beat has no coordinates: its arrival is its time

    def _works_again(self, tp_ms):
        if self.off_tp is not None and tp_ms > self.off_tp:
            self.off_tp = None

    # ---- the clock
    @property
    def offset_ms(self):
        """Office clock minus item clock, from the smallest arrival delay seen lately; None before any position."""
        return self._offset

    # ---- output
    def view(self, now_ms):
        """What to draw and say at `now_ms` (office clock). Keys: dev, name, status (moving, stopped, parked, silent,
        off_shift, or None when nothing says what the vehicle does), lat, lon, source ('measured' | 'predicted' | None),
        frozen (predicted and past the horizon), since_s (seconds since the last confirmed item), confirmed_ms (that
        moment on the office clock), heard_s (seconds since anything arrived), state (m/s/p), speed, cog, pe (the
        bound in metres at the last item), bat, chg, offset_ms."""
        now = _num(now_ms, 0)
        out = {"dev": self.dev, "name": self.name, "status": None, "lat": None, "lon": None, "source": None,
               "frozen": False, "since_s": None, "confirmed_ms": None, "heard_s": None, "state": self.state,
               "speed": None, "cog": None, "pe": None, "bat": self.bat, "chg": self.chg, "offset_ms": self._offset}
        if now is None or self.alive_at is None:
            return out
        out["heard_s"] = max(0.0, (now - self.alive_at) / 1000.0)
        if self.conf_ms is not None:
            out["confirmed_ms"] = int(self.conf_ms)
            out["since_s"] = max(0.0, (now - self.conf_ms) / 1000.0)
        p = self.pos
        if p is not None:
            clock = now - (self._offset or 0.0)         # `now` on the clock the position's time is on
            age = clock - p["t"]
            predicted = p["st"] == tp.MOVING and p["cog"] is not None and age > MEASURED_MS
            lat, lon = tp.predict(p, clock) if predicted else (p["lat"], p["lon"])   # measured: exactly the fix
            out.update(lat=lat, lon=lon, source="predicted" if predicted else "measured",
                       frozen=bool(predicted and age > tp.P["HORIZON_MS"]), speed=p["speed"], cog=p["cog"], pe=p["pe"])
        out["status"] = self._status(now)
        return out

    def _status(self, now):
        if self.off_tp is not None:
            return OFF_SHIFT
        quiet = now - self.alive_at
        s = self.state
        if s == tp.PARKED:
            return SILENT if quiet > SILENT_PARKED_MS else PARKED
        if s == tp.STOPPED:
            return SILENT if quiet > SILENT_STOPPED_MS else STOPPED
        if s == tp.MOVING:
            saving = self.pos is not None and (self.pos["pe"] or 0) >= tp.P["BOUND_LOW_M"]
            return SILENT if quiet > (SILENT_SAVING_MS if saving else SILENT_MOVING_MS) else MOVING
        if self.pos is None:
            return None
        # no state from the phone (an older app): judge by the last speed
        moving = self.pos["speed"] >= tp.P["GO_MS"]
        if quiet > (SILENT_MOVING_MS if moving else SILENT_PARKED_MS):
            return SILENT
        return MOVING if moving else STOPPED


class FleetTwin:
    """Every vehicle of a room, by device id; hostile input cannot make it grow past MAX_VEHICLES."""

    def __init__(self, max_vehicles=MAX_VEHICLES):
        self.max = max_vehicles
        self.twins = {}

    def feed(self, item, arrival_ms):
        dev = item.get("id") if isinstance(item, dict) else None
        if not isinstance(dev, str) or not DEV_RE.match(dev):
            return False
        tw = self.twins.get(dev)
        if tw is None:
            if len(self.twins) >= self.max:
                return False
            tw = self.twins[dev] = VehicleTwin(dev, item.get("name") if isinstance(item.get("name"), str) else "")
        return tw.feed(item, arrival_ms)

    def view(self, dev, now_ms):
        tw = self.twins.get(dev)
        return tw.view(now_ms) if tw is not None else None

    def snapshot(self, now_ms):
        """Every vehicle's view, sorted by name then device id."""
        views = [tw.view(now_ms) for tw in self.twins.values()]
        return sorted(views, key=lambda v: (str(v["name"]).lower(), v["dev"]))
