"""The places a vehicle visited in a day, from its track records. Pure Python, no Qt.

visits(records, inside) walks the cleaned positions (trips.clean) and joins the ones that follow each other inside the
same place into one visit. `inside(lon, lat)` answers the place's name, or "" outside every place: the places module
(or any test stub) is plugged in from outside, nothing here knows how a place is made.

A visit is a stretch of consecutive positions that are all in one place. Two such positions are one visit when the hop
between them is short (trips.HOP_MAX_MS) or the quiet between them is a parked stretch that beats cover (the same rule
as the trips); otherwise it is two visits, because nothing says the vehicle stayed. It counts when it lasts at least
MIN_DWELL_S or the phone itself said stopped or parked inside, so a drive through a place is not a visit. A visit ends
at its last position inside, or at the last beat of a parked chain when the vehicle was parked there.
"""
from . import trips as T
from .alerts import plain

MIN_DWELL_S = 60
MAX_VISITS = 500                # per vehicle and day: a damaged file cannot make an endless list


def _name(inside, lon, lat):
    try:
        name = inside(lon, lat)
    except Exception:  # noqa: BLE001 - a broken place lookup must not break a report
        return ""
    return plain(name, 60) if isinstance(name, str) else ""


def visits(records, inside, day=None, tz=None, min_dwell_s=MIN_DWELL_S):
    """The visits in these records, oldest first: [{"place", "t0", "t1", "dur_s", "lat", "lon", "open"}] where lat/lon is
    the first position inside and `open` says the data ends while the vehicle is still there. day ("YYYY-MM-DD" on the
    clock of tz): only the visits that START in that local day."""
    pos, alive, _gaps, _evs = T.clean(records)
    out = []
    cur = None                          # {"place", "first", "last", "stopped"} while inside a place

    def close(next_t, open_=False):
        nonlocal cur
        c, cur = cur, None
        last = c["last"]
        t1 = last["t"]
        if last["st"] == "p":
            t1 = max(t1, T._last_heard(last["t"], next_t, alive))
        t0 = c["first"]["t"]
        dur = round((t1 - t0) / 1000.0)
        if dur >= min_dwell_s or c["stopped"]:
            out.append({"place": c["place"], "t0": t0, "t1": t1, "dur_s": dur, "lat": c["first"]["lat"],
                        "lon": c["first"]["lon"], "open": open_})

    for p in pos:
        place = _name(inside, p["lon"], p["lat"])
        if cur is not None:
            joined = place == cur["place"] and (p["t"] - cur["last"]["t"] <= T.HOP_MAX_MS or T._covered(cur["last"], p, alive))
            if joined:
                cur["last"] = p
                cur["stopped"] = cur["stopped"] or p["st"] in ("s", "p")
                continue
            close(p["t"])
        if place:
            cur = {"place": place, "first": p, "last": p, "stopped": p["st"] in ("s", "p")}
        if len(out) >= MAX_VISITS:
            cur = None
            break
    if cur is not None:
        close(4.2e12, open_=True)
    if day is not None:
        lo, hi = T.day_bounds(day, tz)
        out = [v for v in out if lo <= v["t0"] < hi]
    return out[:MAX_VISITS]


def day_visits(store, devs, day, inside, tz=None):
    """{dev: visits} for these vehicles on a local day, read from a TrackStore; vehicles without a visit are left out."""
    res = {}
    days = T.utc_days_around(day, tz)
    for dev in devs:
        recs = []
        for d in days:
            recs.extend(store.read(dev, d))
        v = visits(recs, inside, day, tz)
        if v:
            res[dev] = v
    return res
