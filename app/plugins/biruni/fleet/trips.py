"""Trips, stops and gaps of a vehicle's day, from the records of the track store (field_photos/shift_tracks.py).

Pure Python, no Qt. Only measured positions count: a trip starts at the first moving item after a parked one and ends
when the vehicle parks, the shift ends (pause or end), or nothing is heard for longer than GAP_END_MS. A hop between two
positions is added to the distance only when the first one was moving and nothing unknown lies between them; a hop
across a gap (a marker from the phone, or silence longer than HOP_MAX_MS) is never added, and the trip says it is partial.
Distances are straight lines between measured positions, so they are a lower bound.

A phone that sends no `st` is judged by its speed, or by the speed between two positions. Records may come unordered,
twice, torn or hostile: everything is checked and nothing here raises.
"""
import datetime as dt
import math

from ..gps import trackpolicy as tp

GAP_END_MS = 15 * 60_000        # silence longer than this ends a trip
HOP_MAX_MS = 6 * 60_000         # a hop longer than this is across a gap (the slowest rhythm is one fix in 5 minutes)
PARK_RUN_MS = tp.P["PARK_AFTER_MS"]     # a not-moving stretch this long (or marked parked) ends the trip
SHORT_STOP_MS = 30_000          # a stop inside a trip shorter than this is not counted
ALIVE_COVER_MS = 35 * 60_000    # a parked stretch is covered while no beat is missing for longer than this
PARK_MAX_M = 300.0              # ... and the vehicle stayed within this distance (a tow or ferry is a gap)
MIN_TRIP_M = 50.0               # a trip shorter than this, with nothing unknown in it, is only noise
MAX_SPEED_MS = 70.0             # a speed above this (252 km/h) is a damaged record
MAX_RECORDS = 100_000
GO_MS = tp.P["GO_MS"]
WHY_END = {"break": "break", "long": "gap", "park": "park"}


def _num(v, lo=None, hi=None):
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        return None
    return float(v)


def metres(lat0, lon0, lat1, lon1):
    p0, p1 = math.radians(lat0), math.radians(lat1)
    h = math.sin((p1 - p0) / 2) ** 2 + math.cos(p0) * math.cos(p1) * math.sin(math.radians(lon1 - lon0) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(h)))


# ---- reading the records
def clean(records):
    """(positions, alive, gap markers, events), each sorted by time, damaged and repeated records left out. `alive` is
    every moment the phone showed it works without a position: parked beats and shift events."""
    pos, beats, gaps, evs = [], [], [], []
    seen = set()
    n = 0
    for r in records if records is not None else ():
        n += 1
        if n > MAX_RECORDS:
            break
        if not isinstance(r, dict):
            continue
        t = _num(r.get("t"), 1, 4.1e12)
        if t is None:
            continue
        t = int(t)
        k = r.get("k")
        if k in ("p", None):
            if _num(r.get("lat"), -90, 90) is None or _num(r.get("lon"), -180, 180) is None or ("p", t) in seen:
                continue
            seen.add(("p", t))
            sh = r.get("sh")
            pos.append({"t": t, "lat": float(r["lat"]), "lon": float(r["lon"]),
                        "st": r.get("st") if r.get("st") in ("m", "s", "p") else None,
                        "sh": sh if isinstance(sh, str) else "", "acc": _num(r.get("acc"), 0, 1e5),
                        "vm": _num(r.get("vm"), 0, 1e4), "speed": _num(r.get("speed"), 0, 1e4)})
        elif k == "b":
            if ("b", t) not in seen:
                seen.add(("b", t))
                beats.append({"t": t})
        elif k == "g":
            dur = _num(r.get("dur"), 1, 13 * 3600 * 1000)
            if dur is not None and ("g", t, int(dur)) not in seen:
                seen.add(("g", t, int(dur)))
                why = r.get("why")
                gaps.append({"t0": t - int(dur), "t1": t, "why": why if isinstance(why, str) else "silent"})
        elif k == "e" and r.get("ev") in ("start", "end", "pause", "resume") and ("e", t, r["ev"]) not in seen:
            seen.add(("e", t, r["ev"]))
            evs.append({"t": t, "ev": r["ev"]})
    pos.sort(key=lambda x: x["t"])
    gaps.sort(key=lambda x: x["t0"])
    evs.sort(key=lambda x: x["t"])
    alive = sorted(beats + [{"t": e["t"]} for e in evs], key=lambda x: x["t"])
    return pos, alive, gaps, evs


def _noise(a, b):
    return max(5.0, min((a["acc"] or 0) + (b["acc"] or 0), 30.0))


def hop_moving(a, b):
    """Was the vehicle moving at position a, judged for the hop a -> b (the phone's `st`, else its speed, else the hop)."""
    if a.get("st"):
        return a["st"] == "m"
    if a.get("speed") is not None:
        return a["speed"] >= GO_MS
    dt_s = (b["t"] - a["t"]) / 1000.0
    if dt_s < 1:
        return False
    d = metres(a["lat"], a["lon"], b["lat"], b["lon"])
    return d > _noise(a, b) and d / dt_s >= GO_MS


class DayMeter:
    """Distance driven since the first item it saw, item by item in arrival order, by the same hop rule as the trips.
    An item older than the newest one changes nothing (the next rebuild from the files puts it in)."""

    def __init__(self, metres_=0.0, last=None):
        self.m = float(metres_)
        self.last = last                # the newest position {"t", "lat", "lon", "st", "acc", "speed"}
        self._gaps = []                 # recent gap intervals
        self._break = 0

    def feed(self, item):
        if not isinstance(item, dict):
            return
        t = _num(item.get("t"), 1)
        k, g = item.get("k"), item.get("g")
        if t is None:
            return
        if k in ("gap", "g") or g == 1:
            dur = _num(item.get("dur"), 1, 13 * 3600 * 1000)
            if dur is not None:
                self._gaps = (self._gaps + [(t - dur, t)])[-8:]
            return
        if k in ("shev", "e") or g == 2:
            if item.get("ev") in ("end", "pause"):
                self._break = max(self._break, t)
            return
        if k in ("beat", "b") or g == 3:
            return
        if _num(item.get("lat"), -90, 90) is None or _num(item.get("lon"), -180, 180) is None:
            return
        b = {"t": t, "lat": float(item["lat"]), "lon": float(item["lon"]),
             "st": item.get("st") if item.get("st") in ("m", "s", "p") else None,
             "acc": _num(item.get("acc"), 0, 1e5), "speed": _num(item.get("speed"), 0, 1e4)}
        a = self.last
        if a is not None and b["t"] <= a["t"]:
            return
        if a is not None and b["t"] - a["t"] <= HOP_MAX_MS and not self._across(a, b) and hop_moving(a, b):
            d = metres(a["lat"], a["lon"], b["lat"], b["lon"])
            if d / ((b["t"] - a["t"]) / 1000.0) <= MAX_SPEED_MS:
                self.m += d
        self.last = b

    def _across(self, a, b):
        return self._break > a["t"] or any(g0 < b["t"] and g1 > a["t"] for g0, g1 in self._gaps)


# ---- the day
def _covered(a, b, alive):
    """The quiet between positions a and b was a parked stretch that beats cover, and the vehicle did not leave."""
    inside = [x["t"] for x in alive if a["t"] < x["t"] < b["t"]]
    if not inside and a.get("st") != "p":
        return False
    marks = [a["t"]] + inside + [b["t"]]
    if any(q - p > ALIVE_COVER_MS for p, q in zip(marks, marks[1:])):
        return False
    return metres(a["lat"], a["lon"], b["lat"], b["lon"]) <= PARK_MAX_M


def _last_heard(a_t, b_t, alive):
    """The last moment before b_t at which the vehicle was heard, going on from a_t through a chain of beats."""
    cur = a_t
    for x in alive:
        if x["t"] <= cur:
            continue
        if x["t"] >= b_t or x["t"] - cur > ALIVE_COVER_MS:
            break
        cur = x["t"]
    return cur


def _merge_gaps(gaps):
    out = []
    for g in sorted(gaps, key=lambda g: g["t0"]):
        if out and g["t0"] <= out[-1]["t1"]:
            out[-1]["t1"] = max(out[-1]["t1"], g["t1"])
        else:
            out.append(dict(g))
    for g in out:
        g["dur_s"] = round((g["t1"] - g["t0"]) / 1000.0)
    return out


def build_day(records, day=None, tz=None):
    """Trips, stops, gaps and totals from one device's records.

    day: "YYYY-MM-DD" on the clock of tz (default: this computer's); only what STARTS in that day is returned, but the
    records may come from the days around it, so a trip over midnight is whole. None: everything given.

    Returns {"trips": [...], "stops": [...], "gaps": [...], "totals": {...}}. A trip: t0, t1, dur_s, dist_m, dist_km,
    top_kmh, avg_kmh, lat0/lon0/lat1/lon1, n_pts, stops (inside the trip), stop_s, gaps, unknown_s, partial (some of
    the way is unknown, so dist_m is a lower bound), open (the data ends while it goes on), why (park, gap, break, data),
    segments [{"kind": "rec"|"gap", "coords": [(lon, lat), ...]}] (a "rec" one also carries, point by point, "ts" times in ms, "acc"
    accuracies in m or None, and "cnt" 1 for each hop counted in dist_m: the road matching reads them). A stop: t0, t1, dur_s, lat, lon.
    """
    pos, alive, markers, evs = clean(records)
    breaks = [e["t"] for e in evs if e["ev"] in ("pause", "end")]
    n = len(pos)
    mv = []
    for i, p in enumerate(pos):
        nxt = pos[i + 1] if i + 1 < n else None
        if p["st"]:
            m = p["st"] == "m"
        elif p["speed"] is not None:
            m = p["speed"] >= GO_MS
        elif nxt is not None:
            m = nxt["t"] - p["t"] <= HOP_MAX_MS and hop_moving(p, nxt)
        elif i > 0:
            m = p["t"] - pos[i - 1]["t"] <= HOP_MAX_MS and hop_moving(pos[i - 1], p)   # the last: by the hop that led to it
        else:
            m = False
        mv.append(m)

    def link(a, b):
        """How b follows a: 'cont', 'gap' (unknown way, short), 'long' (silence past GAP_END_MS), 'break' or 'park'."""
        if any(a["t"] < x <= b["t"] for x in breaks) or (a["sh"] and b["sh"] and a["sh"] != b["sh"]):
            return "break"
        gap_ms = b["t"] - a["t"]
        marked = any(g["t0"] < b["t"] and g["t1"] > a["t"] for g in markers)
        if gap_ms <= HOP_MAX_MS and not marked:
            return "cont"
        if not marked and _covered(a, b, alive):
            return "park"
        return "long" if gap_ms > GAP_END_MS else "gap"

    trips, stops, dropped, gaps_out = [], [], [], []
    cur = pend = stop = None        # the open trip; a not-moving stretch inside it {"i", "t0"}; the open stop

    def new_trip(i):
        p = pos[i]
        return {"t0": p["t"], "lat0": p["lat"], "lon0": p["lon"], "dist_m": 0.0, "speeds": [], "stops": [], "gaps": [],
                "unknown_s": 0.0, "partial": False, "n_pts": 1, "sh": p["sh"], "last": i,
                "segments": [{"kind": "rec", "coords": [(p["lon"], p["lat"])], "ts": [p["t"]], "acc": [p["acc"]], "cnt": []}]}   # [roads] ts, acc, cnt

    def add_speeds(trip, i):
        """What item i vouches for: the top since the last item (vm), the instant speed, else the hop's own."""
        a, got = pos[i], False
        for v in (a["vm"], a["speed"]):
            if v is not None:
                got = True
                if v <= MAX_SPEED_MS:
                    trip["speeds"].append(v)
        nxt = pos[i + 1] if i + 1 < n else None
        if not got and nxt is not None and 0 < nxt["t"] - a["t"] <= HOP_MAX_MS and link(a, nxt) == "cont":
            v = metres(a["lat"], a["lon"], nxt["lat"], nxt["lon"]) / ((nxt["t"] - a["t"]) / 1000.0)
            if v <= MAX_SPEED_MS:
                trip["speeds"].append(v)

    def close_trip(why, end_i, end_t, open_=False):
        nonlocal cur, pend
        trip, cur, pend = cur, None, None
        e = pos[end_i]
        top = max(trip["speeds"], default=None)
        dur_s = round(max(0, end_t - trip["t0"]) / 1000.0)
        trip.update(t1=end_t, lat1=e["lat"], lon1=e["lon"], why=why, open=open_, dur_s=dur_s,
                    top_kmh=round(top * 3.6, 1) if top is not None else None,
                    dist_m=round(trip["dist_m"], 1), dist_km=round(trip["dist_m"] / 1000.0, 3),
                    stop_s=round(sum(s["dur_s"] for s in trip["stops"])), unknown_s=round(trip["unknown_s"]))
        trip["avg_kmh"] = round(trip["dist_m"] / dur_s * 3.6, 1) if dur_s >= 10 and not trip["partial"] else None
        for key in ("speeds", "last"):
            trip.pop(key, None)
        if trip["dist_m"] < MIN_TRIP_M and not trip["partial"] and not open_:
            dropped.append((trip["t0"], end_t))
            return False
        trips.append(trip)
        return True

    def open_stop(i, t0, t1=None):
        nonlocal stop
        stop = {"t0": t0, "t1": t0 if t1 is None else max(t0, t1), "lat": pos[i]["lat"], "lon": pos[i]["lon"]}

    def end_stop(t1):
        nonlocal stop
        if stop is not None:
            stop["t1"] = max(stop["t1"], t1)
            stop["dur_s"] = round((stop["t1"] - stop["t0"]) / 1000.0)
            stops.append(stop)
            stop = None

    for i, p in enumerate(pos):
        lk = link(pos[i - 1], p) if i else "start"
        if lk not in ("start", "cont"):
            prev = pos[i - 1]
            heard = _last_heard(prev["t"], p["t"], alive)
            if lk in ("gap", "long"):
                gaps_out.append({"t0": heard, "t1": p["t"], "why": "silent"})
            if cur is not None and lk == "gap":
                gap_s = (p["t"] - prev["t"]) / 1000.0
                cur["partial"] = True
                cur["unknown_s"] += gap_s
                cur["gaps"].append({"t0": prev["t"], "t1": p["t"], "dur_s": round(gap_s)})
                cur["segments"] += [{"kind": "gap", "coords": [(prev["lon"], prev["lat"]), (p["lon"], p["lat"])]},
                                    {"kind": "rec", "coords": [(p["lon"], p["lat"])], "ts": [p["t"]], "acc": [p["acc"]], "cnt": []}]   # [roads]
                cur["n_pts"] += 1
                cur["last"] = i
                add_speeds(cur, i)
            elif cur is not None:
                end_i, end_t = (pend["i"], pend["t0"]) if pend else (cur["last"], pos[cur["last"]]["t"])
                had_stop = pend is not None or lk == "park"
                close_trip(WHY_END[lk], end_i, end_t)
                if had_stop:
                    open_stop(end_i, end_t, heard)
            if stop is not None:
                if lk == "park":
                    stop["t1"] = max(stop["t1"], heard)
                else:
                    brk = max([x for x in breaks if prev["t"] < x <= p["t"]], default=0)
                    end_stop(max(heard, brk))
        moving = mv[i]
        if cur is None:
            if moving:
                end_stop(p["t"])
                cur = new_trip(i)
                add_speeds(cur, i)
            elif stop is None:
                open_stop(i, p["t"])        # the first thing known of this vehicle, or what follows an unknown stretch
            else:
                stop["t1"] = max(stop["t1"], p["t"])
            continue
        if lk == "cont":
            a = pos[i - 1]
            cur["n_pts"] += 1
            cur["last"] = i
            cur["segments"][-1]["coords"].append((p["lon"], p["lat"]))
            counted = 0                     # [roads] whether this hop is in dist_m, so a road length covers the same hops
            if mv[i - 1]:
                d = metres(a["lat"], a["lon"], p["lat"], p["lon"])
                if d / max(1.0, (p["t"] - a["t"]) / 1000.0) <= MAX_SPEED_MS:
                    cur["dist_m"] += d
                    counted = 1
            rec = cur["segments"][-1]       # [roads]
            rec["ts"].append(p["t"])        # [roads]
            rec["acc"].append(p["acc"])     # [roads]
            rec["cnt"].append(counted)      # [roads]
            add_speeds(cur, i)
        if moving:
            if pend is not None:
                dur = p["t"] - pend["t0"]
                if dur >= SHORT_STOP_MS:
                    cur["stops"].append({"t0": pend["t0"], "t1": p["t"], "dur_s": round(dur / 1000.0),
                                         "lat": pos[pend["i"]]["lat"], "lon": pos[pend["i"]]["lon"]})
                pend = None
        else:
            if pend is None:
                pend = {"i": i, "t0": p["t"]}
            if p["st"] == "p" or p["t"] - pend["t0"] >= PARK_RUN_MS:
                end_i, end_t = pend["i"], pend["t0"]
                close_trip("park", end_i, end_t)
                open_stop(end_i, end_t, p["t"])
    # the data ends
    if cur is not None:
        if pend is not None:
            end_i, end_t, last_t = pend["i"], pend["t0"], pos[cur["last"]]["t"]
            close_trip("data", end_i, end_t)
            open_stop(end_i, end_t, last_t)
        else:
            close_trip("data", cur["last"], pos[cur["last"]]["t"], open_=True)
    if stop is not None:
        end_stop(_last_heard(stop["t1"], 4.2e12, alive))

    merged = []                     # a stop split by a trip that was only noise is one stop
    for s in stops:
        if merged and any(abs(merged[-1]["t1"] - d0) <= 1000 and abs(s["t0"] - d1) <= 1000 for d0, d1 in dropped):
            merged[-1]["t1"] = s["t1"]
            merged[-1]["dur_s"] = round((s["t1"] - merged[-1]["t0"]) / 1000.0)
        else:
            merged.append(s)
    stops = merged
    gaps_out += [{"t0": m["t0"], "t1": m["t1"], "why": m["why"]} for m in markers]
    gaps_out = _merge_gaps(gaps_out)
    for g in gaps_out:
        g["in_trip"] = any(t["t0"] < g["t1"] and t["t1"] > g["t0"] for t in trips)
    if day is not None:
        lo, hi = day_bounds(day, tz)
        trips = [t for t in trips if lo <= t["t0"] < hi]
        stops = [s for s in stops if lo <= s["t0"] < hi]
        gaps_out = [g for g in gaps_out if lo <= g["t0"] < hi]
    return {"trips": trips, "stops": stops, "gaps": gaps_out, "totals": totals(trips, stops, gaps_out)}


def totals(trips, stops, gaps):
    top = [t["top_kmh"] for t in trips if t["top_kmh"] is not None]
    return {"trips": len(trips), "dist_m": round(sum(t["dist_m"] for t in trips), 1),
            "dist_km": round(sum(t["dist_m"] for t in trips) / 1000.0, 2),
            "drive_s": sum(t["dur_s"] for t in trips), "top_kmh": max(top) if top else None,
            "stops": len(stops) + sum(len(t["stops"]) for t in trips),
            "stop_s": sum(s["dur_s"] for s in stops) + sum(t["stop_s"] for t in trips),
            "gaps": len(gaps), "gap_s": sum(g["dur_s"] for g in gaps),
            "partial": any(t["partial"] for t in trips) or bool(gaps)}


def day_bounds(day, tz=None):
    """(start, end) in ms of a calendar day "YYYY-MM-DD" on the clock of tz (default: this computer's)."""
    d = dt.date.fromisoformat(day)
    tz = tz or dt.datetime.now().astimezone().tzinfo
    lo = dt.datetime(d.year, d.month, d.day, tzinfo=tz)
    hi = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tzinfo=tz)
    return int(lo.timestamp() * 1000), int(hi.timestamp() * 1000)


def local_day(t_ms, tz=None):
    tz = tz or dt.datetime.now().astimezone().tzinfo
    return dt.datetime.fromtimestamp(t_ms / 1000, tz).strftime("%Y-%m-%d")


def utc_days_around(day, tz=None):
    """The stored (UTC) day folders that can hold a local day, with the one before and after (a trip over midnight)."""
    lo, hi = day_bounds(day, tz)
    d = dt.datetime.fromtimestamp(lo / 1000, dt.timezone.utc).date() - dt.timedelta(days=1)
    last = dt.datetime.fromtimestamp(hi / 1000, dt.timezone.utc).date() + dt.timedelta(days=1)
    out = []
    while d <= last:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def utc_days_between(t0_ms, t1_ms):
    """The stored (UTC) day folders from the day of t0_ms to the day of t1_ms."""
    d = dt.datetime.fromtimestamp(t0_ms / 1000, dt.timezone.utc).date()
    last = dt.datetime.fromtimestamp(t1_ms / 1000, dt.timezone.utc).date()
    out = []
    while d <= last and len(out) < 40:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def for_device(store, dev, day, tz=None):
    """build_day() for one device of a TrackStore on a local day (reads the stored days around it)."""
    recs = []
    for d in utc_days_around(day, tz):
        recs.extend(store.read(dev, d))
    return build_day(recs, day, tz)
