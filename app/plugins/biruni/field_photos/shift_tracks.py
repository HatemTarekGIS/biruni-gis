"""Shift tracks on the office computer: every position, gap and shift event of a day, per phone, kept as it came,
and turned into segments to draw (recorded = solid, gap = dashed). No QGIS here, so it is easy to test.

Files: <photo folder>/tracks/<YYYY-MM-DD>/<device>.jsonl (UTC day of the item's time), one JSON object per line:
  {"k": "p", "t", "lat", "lon", "acc", "sh", "src", "seq"}   a position of a shift
  {"k": "g", "t", "dur", "why", "sh", "src"}                    a gap the phone reported (t = end of the gap)
  {"k": "e", "t", "ev", "why", "sh", "src"}                     a shift started, ended, paused or resumed
  {"k": "b", "t", "st": "p", "bat", "chg", "sh", "src"}         a parked beat of a vehicle (no coordinates)
  {"k": "w", "t", "d", "i", "c", "e", "n", "h", "s", "a"?, "b"?, "z"?, "f"?, "lost"?, "why"?, "sh", "src"}
                                                                 one chunk of a walk segment: the steps between two fixes
  {"k": "s", "t", "sc", "bat", "chg", "sh", "src"}              a standing beat of a walker (steps counted, battery)
A vehicle's position may also carry "st" (m|s|p), "pe" (bound, m), "vm" (top speed since the last item, m/s) and
"gt" (GNSS time, ms). Older files without them, and without beats, read exactly as before.

Walk shifts (gps/walkfit.py): the chunks "w" of one segment (shift, i) are joined and fitted onto their two fixes;
build_segments then draws that stretch from the adjusted steps as kind "walk" (closed) or "walk_open" (no closing fix
yet). A shift without "w" and "s" records gives exactly the segments it gave before the walk traverse.

An identical (device, t, kind) is stored once. The phone's word is what is stored: a gap marker can only add a dashed
part, it never removes anything. A parked stretch covered by beats is not a gap (build_segments).
"""
import datetime as dt
import json
import math
import os
import re
import shutil
import threading
import time

from ..gps import walkfit as wf

DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_MARKERS_PER_DAY = 500           # gaps + events per device per day: a phone cannot flood the drawing
MAX_BEATS_PER_DAY = 400             # parked beats per device per day
MAX_LINE = 600                      # bytes per stored line
MAX_WALK_LINE = 2400                # a walk chunk of 600 steps (two 800-character strings) fits with room to spare
MAX_WALKS_PER_DAY = 3000            # walk chunks per device per day
MAX_STILLS_PER_DAY = 400            # standing beats per device per day
BEAT_COVER_MS = 35 * 60_000         # a parked stretch is covered while no beat is missing for longer than this
PARK_MAX_M = 300.0                  # ... and the two positions around it are no further apart than this
MAX_CACHED = 256                    # (device, day) states kept in memory
ANCHOR_MAX_AGE_S = 30               # a photo's own fix must be this fresh to stand inside a gap
ANCHOR_MAX_ACC = 50.0               # and this accurate (metres)
OPEN_JOIN_M = 25.0                  # a walk segment with no closing fix joins the next fix when that fix is this near its last point,
OPEN_JOIN_FRAC = 0.25               # ... plus this share of the path it walked (a ride in between is a measured line, not steps)
POOR_FIX_ACC = 50.0                 # a position worse than this (metres) is kept but never joined into the line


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


def _extras(rec, item):
    """The item's sequence number and the clock correction the office added to its time (ck, ms; only when not zero)."""
    if type(item.get("seq")) is int:
        rec["seq"] = item["seq"]
    ck = item.get("ck")
    if type(ck) is int and ck != 0 and abs(ck) <= 30 * 86_400_000:
        rec["ck"] = ck


class TrackStore:
    """Append-only per device and day; thread-safe (positions arrive on server threads)."""

    def __init__(self, folder):
        self.folder = folder
        self.root = os.path.join(folder, "tracks")
        self._lock = threading.Lock()
        self._state = {}   # (dev, day) -> {"keys": {(kind, t, extra)}, "markers": n, "beats": n}, read once from the file

    def _path(self, dev, day):
        return os.path.join(self.root, day, dev + ".jsonl")

    @staticmethod
    def _ident(r):
        """What makes a record 'the same' for the store: its kind and time (a gap or event also its own detail, so
        two different events in one millisecond are both kept)."""
        k = r.get("k")
        if k == "w":      # a chunk is the same chunk whatever time a clock correction gave it
            return (k, None, (r.get("sh"), r.get("i"), r.get("c")))
        return (k, r.get("t"), r.get("dur") if k == "g" else r.get("ev") if k == "e" else None)

    @staticmethod
    def _seq_ident(r):
        """The same item delivered again with another time (a clock correction that changed): (shift, seq) plus what the
        item is, so two phones or epochs that happen to reuse a number do not swallow each other. None without a seq."""
        sh, seq = r.get("sh"), r.get("seq")
        if not sh or type(seq) is not int:
            return None
        if r.get("k") == "w":
            return (sh, seq, "w", r.get("i"), r.get("c"), None, None)
        return (sh, seq, r.get("k"), r.get("lat"), r.get("lon"), r.get("dur"), r.get("ev"))

    def _day_state(self, dev, day):
        key = (dev, day)
        st = self._state.get(key)
        if st is None:
            recs = self.read(dev, day)
            st = {"keys": {self._ident(r) for r in recs},
                  "seqkeys": {k for k in (self._seq_ident(r) for r in recs) if k is not None},
                  "markers": sum(1 for r in recs if r.get("k") in ("g", "e")),
                  "beats": sum(1 for r in recs if r.get("k") == "b"),
                  "walks": sum(1 for r in recs if r.get("k") == "w"),
                  "stills": sum(1 for r in recs if r.get("k") == "s")}
            if len(self._state) >= MAX_CACHED:
                self._state.pop(next(iter(self._state)))
            self._state[key] = st
        return st

    def _append(self, dev, t_ms, rec, marker=False, max_line=MAX_LINE):
        if not DEV_RE.match(str(dev or "")) or not isinstance(t_ms, (int, float)) or not t_ms > 0:
            return False
        day = _day(t_ms)
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        if len(line.encode("utf-8")) > max_line:
            return False
        with self._lock:
            st = self._day_state(dev, day)
            ident = self._ident(rec)
            if ident in st["keys"]:
                return False      # already stored (a resent item, or the same item by another route)
            sid = self._seq_ident(rec)
            if sid is not None and sid in st["seqkeys"]:
                return False      # the same item again, only its time differs
            beat = rec.get("k") == "b"
            if marker and st["markers"] >= MAX_MARKERS_PER_DAY:
                return False
            if beat and st["beats"] >= MAX_BEATS_PER_DAY:
                return False
            walk, still = rec.get("k") == "w", rec.get("k") == "s"
            if walk and st["walks"] >= MAX_WALKS_PER_DAY:
                return False
            if still and st["stills"] >= MAX_STILLS_PER_DAY:
                return False
            p = self._path(dev, day)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "ab") as f:
                if f.tell() > 0:    # a line torn by a power cut must not swallow this one
                    with open(p, "rb") as r:
                        r.seek(-1, os.SEEK_END)
                        if r.read(1) != b"\n":
                            f.write(b"\n")
                f.write((line + "\n").encode("utf-8"))
            st["keys"].add(ident)       # counted only once the line is on disk
            if sid is not None:
                st["seqkeys"].add(sid)
            st["markers"] += 1 if marker else 0
            st["beats"] += 1 if beat else 0
            st["walks"] += 1 if walk else 0
            st["stills"] += 1 if still else 0
        return True

    def add_pos(self, pos):
        """A position that belongs to a shift (pos["sh"] set); others are not kept here."""
        sh = pos.get("sh")
        if not sh or pos.get("lat") is None or pos.get("lon") is None:
            return False
        t = pos.get("t") or time.time() * 1000
        rec = {"k": "p", "t": int(t), "lat": round(float(pos["lat"]), 7), "lon": round(float(pos["lon"]), 7),
               "acc": pos.get("acc"), "sh": sh, "src": pos.get("src") or ""}
        _extras(rec, pos)
        if pos.get("st") in ("m", "s", "p"):
            rec["st"] = pos["st"]
        for key in ("pe", "vm", "gt"):
            v = pos.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                rec[key] = int(v) if key == "gt" else round(float(v), 2)
        return self._append(pos.get("id"), t, rec)

    def add_beat(self, b):
        """A parked beat (g=3), at most MAX_BEATS_PER_DAY per device and day."""
        rec = {"k": "b", "t": int(b["t"]), "st": "p", "bat": round(float(b.get("bat") or 0), 3), "chg": b.get("chg") is True,
               "sh": b["sh"], "src": b.get("src") or ""}
        _extras(rec, b)
        return self._append(b.get("id"), b["t"], rec)

    def add_walk(self, w):
        """One chunk of a walk segment (cleaned by server.clean_walk), at most MAX_WALKS_PER_DAY a device and day."""
        rec = {"k": "w", "t": int(w["t"]), "d": int(w["d"]), "i": int(w["i"]), "c": int(w["c"]), "e": int(w["e"]),
               "n": int(w["n"]), "h": w["h"], "s": w["s"]}
        for key in ("a", "b", "z", "f", "lost", "why"):
            if w.get(key) is not None:
                rec[key] = w[key]
        rec.update(sh=w["sh"], src=w.get("src") or "")
        _extras(rec, w)
        return self._append(w.get("id"), w["t"], rec, max_line=MAX_WALK_LINE)

    def add_still(self, b):
        """A standing beat of a walker (g=5), at most MAX_STILLS_PER_DAY a device and day."""
        rec = {"k": "s", "t": int(b["t"]), "sc": int(b["sc"]), "bat": round(float(b.get("bat") or 0), 3),
               "chg": b.get("chg") is True, "sh": b["sh"], "src": b.get("src") or ""}
        _extras(rec, b)
        return self._append(b.get("id"), b["t"], rec)

    def add_gap(self, g):
        rec = {"k": "g", "t": int(g["t"]), "dur": int(g["dur"]), "why": g["why"], "sh": g["sh"], "src": g.get("src") or ""}
        _extras(rec, g)
        return self._append(g.get("id"), g["t"], rec, marker=True)

    def add_event(self, e):
        rec = {"k": "e", "t": int(e["t"]), "ev": e["ev"], "why": e["why"], "sh": e["sh"], "src": e.get("src") or ""}
        _extras(rec, e)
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
                    if isinstance(r, dict) and r.get("k") in ("p", "g", "e", "b", "w", "s"):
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
                shutil.rmtree(os.path.join(self.folder, "fleet", "roadmatch", day), ignore_errors=True)    # [roads] the matched lines of that day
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
                with self._lock:
                    for key in [k for k in self._state if k[1] == day]:
                        del self._state[key]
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


def _poor(r):
    """A fix too inaccurate to draw as part of the line (indoors, under cover): its accuracy is known and worse than POOR_FIX_ACC."""
    acc = r.get("acc")
    return isinstance(acc, (int, float)) and not isinstance(acc, bool) and acc > POOR_FIX_ACC


def _cell(lat, lon):
    """A fix as a key: its two coordinates to 6 decimals (0.1 m), so the same fix written twice is the same key."""
    return (round(lat * 1e6), round(lon * 1e6))


def _walk_fits(walks):
    """The walk segments of one shift, joined from their chunks and fitted: [{"seg", "fit", "a", "b", "closed", "t0",
    "t1", "used"}]. A segment whose chunks are not in order from chunk 0 is joined as far as they go; one that cannot
    be joined or fitted is left out (the fixes around it still draw their plain hop)."""
    by_seg = {}
    for r in walks:
        by_seg.setdefault(r.get("i"), {}).setdefault(r.get("c"), r)
    out = []
    for i, chunks in by_seg.items():
        run = []
        while len(run) in chunks and len(run) < wf.P["CHUNKS_MAX"]:
            c = chunks[len(run)]
            run.append(c)
            if c.get("e"):
                break
        if not run:
            continue
        seg = wf.join_chunks(run, partial=not run[-1].get("e"))
        fit = wf.fit_segment(seg) if seg is not None else None
        if fit is None:
            continue
        a, b = seg["a"], seg.get("b")
        out.append({"seg": seg, "fit": fit, "i": i, "a": _cell(a[0], a[1]), "b": None if b is None else _cell(b[0], b[1]),
                    "closed": b is not None, "t1": seg["t"], "t0": seg["t"] - seg["d"], "used": False})
    out.sort(key=lambda f: (f["t1"], f["i"] if isinstance(f["i"], int) else 0))
    return out


def _joins(f, b):
    """The next fix is near enough to where the steps of an open segment ended to be the place the walker stood still."""
    pts = f["fit"]["pts"]
    path = sum(_metres((p[1], p[0]), (q[1], q[0])) for p, q in zip(pts, pts[1:]))
    return _metres((pts[-1][1], pts[-1][0]), (b["lon"], b["lat"])) <= OPEN_JOIN_M + OPEN_JOIN_FRAC * path


def _walk_part(sh, src, f, extra=None, t0=None, t1=None):
    """A drawn part from a fitted walk segment: the adjusted steps between its two fixes (kind "walk"), or from the
    last fix with no closing one yet (kind "walk_open"). `extra` (lon, lat) is appended: the fix that closed it."""
    fit = f["fit"]
    coords = [(p[1], p[0]) for p in fit["pts"]]
    if extra is not None:
        coords.append(extra)
    return {"kind": "walk" if f["closed"] or extra is not None else "walk_open", "sh": sh,
            "t0": f["t0"] if t0 is None else t0, "t1": f["t1"] if t1 is None else t1, "coords": coords, "why": "",
            "anchors": 0, "n_pts": len(coords), "src": src,
            "est": {"f": fit["f"], "n": fit["n"], "state": fit["state"]}}


def _shift_segments(pts, gaps, evs, beats, good_anchors, max_silence_ms, walks=(), stills=()):
    """The segments of ONE shift (see build_segments)."""
    pts.sort(key=lambda r: r["t"])
    beats = sorted(list(beats) + list(stills), key=lambda r: r["t"])    # a standing beat covers a quiet stretch like a parked one
    fits = [f for f in _walk_fits(walks) if f["fit"]["f"] in (1, 2) and f["fit"]["pts"]] if walks else []
    starts = {}
    for f in fits:
        starts.setdefault(f["a"], []).append(f)
    if max_silence_ms is None:
        max_silence_ms = silence_limit(pts)      # the cadence of every fix, poor ones included
    pts = [r for r in pts if not _poor(r)]       # a poor fix is not joined into the line: it goes from good fix to good fix
    breaks = sorted(e["t"] for e in evs if e.get("ev") in ("pause", "end"))

    def gap_why(t0, t1):
        for g in gaps:
            g1, g0 = g["t"], g["t"] - g["dur"]
            if g0 < t1 and g1 > t0:     # the marker's interval overlaps the hop
                return g.get("why") or "silent"
        return None

    def broken(t0, t1):
        return any(t0 < b <= t1 for b in breaks)

    def parked(a, b):
        """The long quiet between two positions was a parked stretch: beats of this shift cover it (none missing for
        longer than BEAT_COVER_MS) and the vehicle stayed put (a tow or ferry is a gap, never a solid line)."""
        inside = [x["t"] for x in beats if a["t"] < x["t"] < b["t"]]
        if not inside and a.get("st") != "p":
            return False                # a short stop has no beat yet, but the phone said it was parking
        marks = [a["t"]] + inside + [b["t"]]
        if any(q - p > BEAT_COVER_MS for p, q in zip(marks, marks[1:])):
            return False
        return _metres((a["lon"], a["lat"]), (b["lon"], b["lat"])) <= PARK_MAX_M

    out = []
    cur = None
    for a, b in zip(pts, pts[1:]):
        if broken(a["t"], b["t"]):
            if cur:
                out.append(cur)
            cur = None
            continue
        wf_hop = None
        if fits:
            ka, kb = _cell(a["lat"], a["lon"]), _cell(b["lat"], b["lon"])
            wf_hop = next((f for f in starts.get(ka, ()) if not f["used"] and f["closed"] and f["b"] == kb), None)
            if wf_hop is None:
                wf_hop = next((f for f in starts.get(ka, ()) if not f["used"] and not f["closed"]
                               and f["t1"] <= b["t"] + 1000 and _joins(f, b)), None)
        if wf_hop is not None:
            # the steps fill this hop: drawn from the adjusted steps, never as a measured line or a gap
            if cur:
                out.append(cur)
                cur = None
            wf_hop["used"] = True
            out.append(_walk_part(a.get("sh"), a.get("src") or "", wf_hop, None if wf_hop["closed"] else (b["lon"], b["lat"]),
                                  t0=a["t"], t1=b["t"]))
            continue
        why = gap_why(a["t"], b["t"])
        if why is None and b["t"] - a["t"] > max_silence_ms and not parked(a, b):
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
    for f in fits:
        if not f["used"]:       # steps whose fixes are not both here: still drawn, from their own two ends
            out.append(_walk_part(walks[0].get("sh"), walks[0].get("src") or "", f))
    return out


def build_segments(records, anchors=(), max_silence_ms=None):
    """Turn one device's day into segments to draw.

    records: from TrackStore.read (any order). anchors: [{"t": ms, "lat", "lon", "acc", "fix_age"}] (photos of the
    same device). A hop between two consecutive positions of one shift is a gap when a gap marker overlaps it or
    the phone was silent longer than max_silence_ms; otherwise it extends the recorded line. A gap's line goes from
    the point before it, through the fresh, accurate photo anchors inside it in time order, to the point after it.
    Nothing is drawn across a pause or an end and the next start or resume, nor between two shifts: each shift is
    handled alone (its own points, gap markers, events and beats), so one shift's stamps never cut another's line.
    A position whose accuracy is worse than POOR_FIX_ACC is not part of the line (the layer draws lines only, so it is
    simply left out): the line runs from the last good fix to the next good one, dashed only when that hop passes the
    gap rule.
    max_silence_ms defaults to silence_limit(): 2 minutes, or three usual hops when the office asked for a position
    every few minutes (otherwise a 5-minute track would be all gaps).

    Walk shifts: chunks of kind "w" (one segment = the steps between two fixes) are joined and fitted (gps/walkfit.py);
    a hop between two fixes that a fitted segment covers is returned as kind "walk" (the adjusted step path from fix to
    fix, "est": {"f", "n", "state"}) in place of the measured line or a gap; a segment with no closing fix yet comes back
    as "walk_open". An unfitted segment is left out here: its hop is the plain straight part it always was. Standing
    beats ("s") cover a quiet stretch like parked beats. Records without "w" and "s" give exactly today's result.

    Returns [{"kind": "rec"|"gap"|"walk"|"walk_open", "sh", "t0", "t1", "coords": [(lon, lat), ...], "why", "anchors", "n_pts", "src"}].
    """
    groups = {}      # one shift at a time: its events, gaps and beats never cut or shape another shift's line
    seen = set()
    for r in records or ():
        k = r.get("k")
        if k not in ("p", "g", "e", "b", "w", "s"):
            continue
        g = groups.setdefault(r.get("sh") or "", {"pts": [], "gaps": [], "evs": [], "beats": [], "walks": [], "stills": []})
        if k == "p":
            key = (r.get("sh"), r.get("t"), r.get("lat"), r.get("lon"))
            if key in seen:
                continue
            seen.add(key)
            g["pts"].append(r)
        elif k == "g":
            g["gaps"].append(r)
        elif k == "e":
            g["evs"].append(r)
        elif k == "w":
            g["walks"].append(r)
        elif k == "s":
            if isinstance(r.get("t"), (int, float)):
                g["stills"].append(r)
        elif isinstance(r.get("t"), (int, float)):
            g["beats"].append(r)
    good_anchors = sorted(
        (a for a in anchors or () if a.get("t") and a.get("lat") is not None and a.get("lon") is not None
         and (a.get("fix_age") is None or a["fix_age"] <= ANCHOR_MAX_AGE_S)
         and (a.get("acc") is None or a["acc"] <= ANCHOR_MAX_ACC)),
        key=lambda a: a["t"])
    out = []
    for g in groups.values():
        out.extend(_shift_segments(g["pts"], g["gaps"], g["evs"], g["beats"], good_anchors, max_silence_ms,
                                   g["walks"], g["stills"]))
    out.sort(key=lambda s: (s["t0"], s["t1"]))
    for s in out:
        s["len_m"] = round(sum(_metres(p, q) for p, q in zip(s["coords"], s["coords"][1:])), 1)
    return out


def _taken_ms(rec):
    try:
        return dt.datetime.fromisoformat(str(rec.get("taken"))).timestamp() * 1000
    except (TypeError, ValueError):
        return None


def _segment_chunks(tracks, dev, sh, i, t_ms):
    """The stored chunks of segment i of one shift of one device: from the days around the photo (a shift can cross
    midnight), each chunk number once."""
    out = []
    for off in (-86_400_000, 0, 86_400_000):
        for r in tracks.read(dev, _day(t_ms + off)):
            if r.get("k") == "w" and r.get("sh") == sh and r.get("i") == i:
                out.append(r)
    return out


def reconcile_photos(tracks, store, device_id=None, sh=None, ids=None):
    """Move the photos that a phone placed by steps (records with `ws`, pos_src "steps") to where the closed segment
    says they were: the point after ws["n"] steps of the fitted segment (gps/walkfit.point_from_fit). It runs when the
    segment's closing chunk arrives and again when a photo arrives after it (either order gives the same result), and
    never moves a photo without `ws`. A segment still open leaves the phone's own estimate and its state "open"; a
    closed segment that could not be fitted is marked "unfitted"; a closed, fitted one is "closed" with the radius the
    segment's learned step length gives (None when it is not calibrated).

    tracks: TrackStore. store: PhotoStore (records, lock, adjust_pos). device_id, sh, ids narrow the photos looked at.
    Returns the changed records."""
    with store.lock:
        cand = [r for r in store.records.values()
                if isinstance(r.get("ws"), dict) and r.get("pos_src") == "steps" and r.get("est_state") != "closed"
                and r.get("ws", {}).get("i") is not None
                and (device_id is None or r.get("device_id") == device_id)
                and (sh is None or r["ws"].get("sh") == sh)
                and (ids is None or r.get("id") in ids)]
    changed = []
    groups = {}
    for r in cand:
        groups.setdefault((r.get("device_id"), r["ws"]["sh"], r["ws"]["i"]), []).append(r)
    for (dev, shift, i), recs in groups.items():
        if not DEV_RE.match(str(dev or "")):
            continue
        t_ms = _taken_ms(recs[0])
        if t_ms is None:
            continue
        fits = _walk_fits(_segment_chunks(tracks, dev, shift, i, t_ms))
        f = next((x for x in fits if x["i"] == i and x["closed"]), None)
        if f is None:
            continue
        for r in recs:
            if f["fit"]["state"] == "unfitted":
                pt = None
                state = "unfitted"
            else:
                pt = wf.point_from_fit(f["seg"], f["fit"], r["ws"].get("n", 0))
                state = "closed"
            if pt is None and state != "unfitted":
                continue
            lat, lon = (r["lat"], r["lon"]) if pt is None else (pt["lat"], pt["lon"])
            est_r = r.get("est_r") if pt is None else pt["r"]
            if store.adjust_pos(r["id"], lat, lon, est_r, state):
                changed.append(r)
    return changed
