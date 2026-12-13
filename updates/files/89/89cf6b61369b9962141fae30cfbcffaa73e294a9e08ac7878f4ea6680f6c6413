"""Shift tracks on the office computer: every position, gap and shift event of a day, per phone, kept as it came,
and turned into segments to draw (recorded = solid, gap = dashed). No QGIS here, so it is easy to test.

Files: <photo folder>/tracks/<YYYY-MM-DD>/<device>.jsonl (UTC day of the item's time), one JSON object per line:
  {"k": "p", "t", "lat", "lon", "acc", "sh", "src", "seq"}   a position of a shift
  {"k": "g", "t", "dur", "why", "sh", "src"}                    a gap the phone reported (t = end of the gap)
  {"k": "e", "t", "ev", "why", "sh", "src"}                     a shift started, ended, paused or resumed

The phone's word is what is stored: a gap marker can only add a dashed part, it never removes anything.
"""
import datetime as dt
import json
import math
import os
import re
import threading
import time

DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_MARKERS_PER_DAY = 500           # gaps + events per device per day: a phone cannot flood the drawing
MAX_LINE = 600                      # bytes per stored line
ANCHOR_MAX_AGE_S = 30               # a photo's own fix must be this fresh to stand inside a gap
ANCHOR_MAX_ACC = 50.0               # and this accurate (metres)


KEEP_DAYS_DEFAULT = 30


def keep_days(folder):
    """How many days of shift tracks this folder keeps (the office's setting; 30 when never set)."""
    try:
        with open(os.path.join(folder, "tracks", "keep.json"), encoding="utf-8") as f:
            n = json.load(f).get("days")
        return int(n) if isinstance(n, int) and 1 <= n <= 3650 else KEEP_DAYS_DEFAULT
    except (OSError, ValueError, AttributeError):
        return KEEP_DAYS_DEFAULT


def set_keep_days(folder, days):
    days = max(1, min(3650, int(days)))
    os.makedirs(os.path.join(folder, "tracks"), exist_ok=True)
    with open(os.path.join(folder, "tracks", "keep.json"), "w", encoding="utf-8") as f:
        json.dump({"days": days}, f)
    return days


def _day(t_ms):
    return dt.datetime.fromtimestamp(t_ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


class TrackStore:
    """Append-only per device and day; thread-safe (positions arrive on server threads)."""

    def __init__(self, folder):
        self.folder = folder
        self.root = os.path.join(folder, "tracks")
        self._lock = threading.Lock()
        self._markers = {}   # (dev, day) -> count

    def _path(self, dev, day):
        return os.path.join(self.root, day, dev + ".jsonl")

    def _append(self, dev, t_ms, rec, marker=False):
        if not DEV_RE.match(str(dev or "")) or not isinstance(t_ms, (int, float)) or not t_ms > 0:
            return False
        day = _day(t_ms)
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        if len(line.encode("utf-8")) > MAX_LINE:
            return False
        with self._lock:
            if marker:
                key = (dev, day)
                if key not in self._markers:
                    self._markers[key] = sum(1 for r in self.read(dev, day) if r.get("k") in ("g", "e"))
                if self._markers[key] >= MAX_MARKERS_PER_DAY:
                    return False
                self._markers[key] += 1
            p = self._path(dev, day)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "ab") as f:
                if f.tell() > 0:    # a line torn by a power cut must not swallow this one
                    with open(p, "rb") as r:
                        r.seek(-1, os.SEEK_END)
                        if r.read(1) != b"\n":
                            f.write(b"\n")
                f.write((line + "\n").encode("utf-8"))
        return True

    def add_pos(self, pos):
        """A position that belongs to a shift (pos["sh"] set); others are not kept here."""
        sh = pos.get("sh")
        if not sh or pos.get("lat") is None or pos.get("lon") is None:
            return False
        t = pos.get("t") or time.time() * 1000
        rec = {"k": "p", "t": int(t), "lat": round(float(pos["lat"]), 7), "lon": round(float(pos["lon"]), 7),
               "acc": pos.get("acc"), "sh": sh, "src": pos.get("src") or ""}
        if isinstance(pos.get("seq"), int):
            rec["seq"] = pos["seq"]
        return self._append(pos.get("id"), t, rec)

    def add_gap(self, g):
        rec = {"k": "g", "t": int(g["t"]), "dur": int(g["dur"]), "why": g["why"], "sh": g["sh"], "src": g.get("src") or ""}
        return self._append(g.get("id"), g["t"], rec, marker=True)

    def add_event(self, e):
        rec = {"k": "e", "t": int(e["t"]), "ev": e["ev"], "why": e["why"], "sh": e["sh"], "src": e.get("src") or ""}
        return self._append(e.get("id"), e["t"], rec, marker=True)

    def read(self, dev, day):
        """Every stored record of one device and day; a torn last line is skipped."""
        if not DEV_RE.match(str(dev or "")) or not DAY_RE.match(str(day or "")):
            return []
        out = []
        try:
            with open(self._path(dev, day), encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("k") in ("p", "g", "e"):
                        out.append(r)
        except OSError:
            return []
        return out

    def devices(self, day):
        try:
            return sorted(n[:-6] for n in os.listdir(os.path.join(self.root, day))
                          if n.endswith(".jsonl") and DEV_RE.match(n[:-6]))
        except OSError:
            return []

    def days(self):
        try:
            return sorted(n for n in os.listdir(self.root) if DAY_RE.match(n))
        except OSError:
            return []

    def purge(self, keep_days, now=None):
        """Delete day folders older than keep_days; returns how many were removed."""
        if not keep_days or keep_days <= 0:
            return 0
        now = now or time.time()
        cut = dt.datetime.fromtimestamp(now, dt.timezone.utc).date() - dt.timedelta(days=int(keep_days))
        n = 0
        for day in self.days():
            try:
                d = dt.date.fromisoformat(day)
            except ValueError:
                continue
            if d < cut:
                folder = os.path.join(self.root, day)
                for name in os.listdir(folder):
                    try:
                        os.remove(os.path.join(folder, name))
                    except OSError:
                        pass
                try:
                    os.rmdir(folder)
                    n += 1
                except OSError:
                    pass
        return n


def _metres(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[1], a[0], b[1], b[0]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(h)))


def silence_limit(pts, floor_ms=120_000):
    """How long a phone may be quiet before it counts as a gap: 3 x the median hop of its shift, at least 2 min."""
    hops = sorted(b["t"] - a["t"] for a, b in zip(pts, pts[1:]) if a.get("sh") == b.get("sh") and b["t"] > a["t"])
    if not hops:
        return floor_ms
    return max(floor_ms, 3 * hops[(len(hops) - 1) // 2])   # the lower median: one long silence does not hide itself


def build_segments(records, anchors=(), max_silence_ms=None):
    """Turn one device's day into segments to draw.

    records: from TrackStore.read (any order). anchors: [{"t": ms, "lat", "lon", "acc", "fix_age"}] (photos of the
    same device). A hop between two consecutive positions of one shift is a gap when a gap marker overlaps it or
    the phone was silent longer than max_silence_ms; otherwise it extends the recorded line. A gap's line goes from
    the point before it, through the fresh, accurate photo anchors inside it in time order, to the point after it.
    Nothing is drawn across a pause or an end and the next start or resume, nor between two shifts.
    max_silence_ms defaults to silence_limit(): 2 minutes, or three usual hops when the office asked for a position
    every few minutes (otherwise a 5-minute track would be all gaps).

    Returns [{"kind": "rec"|"gap", "sh", "t0", "t1", "coords": [(lon, lat), ...], "why", "anchors", "n_pts", "src"}].
    """
    pts, gaps, evs = [], [], []
    seen = set()
    for r in records or ():
        k = r.get("k")
        if k == "p":
            key = (r.get("sh"), r.get("t"), r.get("lat"), r.get("lon"))
            if key in seen:
                continue
            seen.add(key)
            pts.append(r)
        elif k == "g":
            gaps.append(r)
        elif k == "e":
            evs.append(r)
    pts.sort(key=lambda r: r["t"])
    if max_silence_ms is None:
        max_silence_ms = silence_limit(pts)
    breaks = sorted(e["t"] for e in evs if e.get("ev") in ("pause", "end"))
    good_anchors = sorted(
        (a for a in anchors or () if a.get("t") and a.get("lat") is not None and a.get("lon") is not None
         and (a.get("fix_age") is None or a["fix_age"] <= ANCHOR_MAX_AGE_S)
         and (a.get("acc") is None or a["acc"] <= ANCHOR_MAX_ACC)),
        key=lambda a: a["t"])

    def gap_why(t0, t1):
        for g in gaps:
            g1, g0 = g["t"], g["t"] - g["dur"]
            if g0 < t1 and g1 > t0:     # the marker's interval overlaps the hop
                return g.get("why") or "silent"
        return None

    def broken(t0, t1):
        return any(t0 < b <= t1 for b in breaks)

    out = []
    cur = None
    for a, b in zip(pts, pts[1:]):
        if a.get("sh") != b.get("sh") or broken(a["t"], b["t"]):
            if cur:
                out.append(cur)
            cur = None
            continue
        why = gap_why(a["t"], b["t"])
        if why is None and b["t"] - a["t"] > max_silence_ms:
            why = "silent"
        pa, pb = (a["lon"], a["lat"]), (b["lon"], b["lat"])
        if why is None:
            if cur is None:
                cur = {"kind": "rec", "sh": a.get("sh"), "t0": a["t"], "t1": b["t"], "coords": [pa, pb], "why": "",
                       "anchors": 0, "n_pts": 2, "src": a.get("src") or ""}
            else:
                cur["coords"].append(pb)
                cur["t1"] = b["t"]
                cur["n_pts"] += 1
            continue
        if cur:
            out.append(cur)
            cur = None
        inside = [(x["lon"], x["lat"]) for x in good_anchors if a["t"] < x["t"] < b["t"]]
        out.append({"kind": "gap", "sh": a.get("sh"), "t0": a["t"], "t1": b["t"], "coords": [pa] + inside + [pb],
                    "why": why, "anchors": len(inside), "n_pts": 2, "src": a.get("src") or ""})
    if cur:
        out.append(cur)
    for s in out:
        s["len_m"] = round(sum(_metres(p, q) for p, q in zip(s["coords"], s["coords"][1:])), 1)
    return out
