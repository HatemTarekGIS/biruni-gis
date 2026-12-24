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

Walk shifts (gps/walkfit.py, gps/walkadjust.py): the chunks "w" of one segment are joined; consecutive segments of one
shift that continue each other form a run, and a run is adjusted onto all its fixes at once (a Kalman filter with
Rauch-Tung-Striebel smoothing). build_segments draws each stretch as kind "walk" (closed) or "walk_open" (no closing fix
yet): a straight line between its two adjusted ends when it turns less than TURN_LINE_DEG, else the smoothed steps,
else (the smoother flagged it, or the compute budget is spent) the plain two-fix fit. A "z" from an older phone is
read and ignored. A shift without "w" and "s" records gives exactly the segments it gave before the walk traverse.

An identical (device, t, kind) is stored once. The phone's word is what is stored: a gap marker can only add a dashed
part, it never removes anything. A parked stretch covered by beats is not a gap (build_segments).
"""
import bisect
import contextlib
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
from collections import OrderedDict

from ..gps import walkadjust as wa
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
SMOOTH_BUDGET_STEPS = 40_000        # steps smoothed in one build_segments (or reconcile_photos) call; the rest is drawn by the
                                    # two-fix fit this time and smoothed on a later call (redraw runs on the GUI thread)
SMOOTH_RUN_MAX = 40_000             # a run longer than this is never smoothed (one hostile day is 3,000 chunks of 600 steps)
RUN_CACHE_RUNS = 512                # smoothed runs kept (their stretches' geometry and radii, not per-step states) ...
RUN_CACHE_VERTS = 200_000           # ... and the vertices of all of them together
RES_CACHE_RUNS = 4                  # whole smoother results kept, so a photo and a redraw of one run smooth it once
BAD_RUNS_MAX = 2048                 # runs the smoother could not adjust, remembered so they are not tried on every redraw
CONNECT_M = 25.0                    # an end of a drawn walk part farther than this from its fix is joined to it by a dashed part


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


def _chunk_sig(r):
    """A short digest of a walk chunk's steps (its heading and time strings)."""
    h = hashlib.blake2b(digest_size=8)
    h.update(str(r.get("h")).encode("utf-8", "replace"))
    h.update(b"|")
    h.update(str(r.get("s")).encode("utf-8", "replace"))
    return h.hexdigest()


class TrackStore:
    """Append-only per device and day; thread-safe (positions arrive on server threads)."""

    def __init__(self, folder):
        self.folder = folder
        self.root = os.path.join(folder, "tracks")
        self._lock = threading.Lock()
        self._files = None  # inside batch(): the files written so far, open
        self._state = {}   # (dev, day) -> {"keys": {(kind, t, extra)}, "markers": n, "beats": n}, read once from the file

    def _path(self, dev, day):
        return os.path.join(self.root, day, dev + ".jsonl")

    def path(self, dev, day):
        """The file that holds this device's records of this day."""
        return self._path(dev, day)

    @staticmethod
    def _ident(r):
        """What makes a record 'the same' for the store: its kind and time (a gap or event also its own detail, so
        two different events in one millisecond are both kept)."""
        k = r.get("k")
        if k == "w":      # a chunk is the same chunk whatever time a clock correction gave it; its steps tell it from the
            # chunk of the same number after a restart of the phone's walk service (segment numbers start at 0 again)
            return (k, None, (r.get("sh"), r.get("i"), r.get("c"), _chunk_sig(r)))
        return (k, r.get("t"), r.get("dur") if k == "g" else r.get("ev") if k == "e" else None)

    @staticmethod
    def _seq_ident(r):
        """The same item delivered again with another time (a clock correction that changed): (shift, seq) plus what the
        item is, so two phones or epochs that happen to reuse a number do not swallow each other. None without a seq."""
        sh, seq = r.get("sh"), r.get("seq")
        if not sh or type(seq) is not int:
            return None
        if r.get("k") == "w":
            return (sh, seq, "w", r.get("i"), r.get("c"), _chunk_sig(r), None)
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
            self._write(p, (line + "\n").encode("utf-8"))
            st["keys"].add(ident)       # counted only once the line is on disk
            if sid is not None:
                st["seqkeys"].add(sid)
            st["markers"] += 1 if marker else 0
            st["beats"] += 1 if beat else 0
            st["walks"] += 1 if walk else 0
            st["stills"] += 1 if still else 0
        return True

    @contextlib.contextmanager
    def batch(self):
        """Many records in one go: each file is opened once (opening one costs far more than writing a line)."""
        with self._lock:
            self._files = {}
        try:
            yield
        finally:
            with self._lock:
                files, self._files = self._files, None
                for f in (files or {}).values():
                    f.close()

    def _write(self, p, data):
        """Whole lines at the end of a file; nothing stays in a buffer, so an OSError is told for the right record."""
        f = self._files.get(p) if self._files is not None else None
        if f is None:
            f = open(p, "a+b", buffering=0)     # noqa: SIM115 - batch() closes it, or the lines below
            if f.seek(0, os.SEEK_END) > 0:      # a line torn by a power cut must not swallow this one
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    data = b"\n" + data
        keep = False
        try:
            if f.write(data) != len(data):
                raise OSError("the line was not written whole")
            keep = self._files is not None and len(self._files) < 200
        finally:
            if keep:
                self._files[p] = f
            else:
                f.close()
                if self._files is not None:
                    self._files.pop(p, None)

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


def _tkey(r):
    t = r.get("t")
    return t if wf.finite(t) else 0


def _walk_segments(walks):
    """The walk segments of one shift, joined from their chunks: [{"seg", "i", "a", "b", "closed", "t0", "t1", "used"}].
    A segment whose chunks are not in order from chunk 0 is joined as far as they go; one that cannot be joined is left
    out (the fixes around it still draw their plain hop). The segment number restarts at 0 when the phone's walk service
    restarts, so several segments of a shift can share a number: each chunk 0 starts one, and a later chunk belongs to
    the latest start before it in time."""
    by_i = {}
    for r in walks:
        if type(r.get("i")) is int and type(r.get("c")) is int:
            by_i.setdefault(r["i"], []).append(r)
    out = []
    for i, rs in by_i.items():
        rs.sort(key=lambda r: (_tkey(r), r["c"], str(r.get("h")), str(r.get("s"))))
        starts = [r for r in rs if r["c"] == 0]
        times = [_tkey(r) for r in starts]
        groups = [{0: s} for s in starts]
        for r in rs:
            if r["c"] != 0:
                j = bisect.bisect_right(times, _tkey(r)) - 1
                if j >= 0:
                    groups[j].setdefault(r["c"], r)
        for chunks in groups:
            run = []
            while len(run) in chunks and len(run) < wf.P["CHUNKS_MAX"]:
                c = chunks[len(run)]
                run.append(c)
                if c.get("e"):
                    break
            seg = wf.join_chunks(run, partial=not run[-1].get("e"))
            if seg is None or not wf.finite(seg.get("t"), seg.get("d")):
                continue
            a, b = seg["a"], seg.get("b")
            out.append({"seg": seg, "i": i, "a": _cell(a[0], a[1]), "b": None if b is None else _cell(b[0], b[1]),
                        "closed": b is not None, "t1": seg["t"], "t0": seg["t"] - seg["d"], "used": False, "fit": None})
    out.sort(key=lambda f: (f["t1"], f["i"]))
    return out


_RUN_CACHE = OrderedDict()      # digest of a run's content -> {"fits": [...], "verts": n}; least recently used first
_RES_CACHE = OrderedDict()      # digest -> (result, seg_nodes, heads) of the last few smoothed runs
_BAD_RUNS = OrderedDict()       # digest -> True: the smoother gave nothing for this run (drawn by the plain fit from then on)
_CACHE_LOCK = threading.Lock()


def _run_digest(sh, run):
    """What a smoothed run depends on, as a key: its shift and every segment's fixes, steps, reason and lost count. Two runs
    with the same digest give the same geometry, so the key needs no device and no clock."""
    h = hashlib.blake2b(digest_size=16)
    h.update(repr(sh).encode("utf-8", "replace"))
    for it in run:
        s = it["seg"]
        h.update(repr((s.get("i"), s.get("a"), s.get("b"), s.get("n"), s.get("h"), s.get("s"), s.get("why"),
                       s.get("lost"))).encode("utf-8", "replace"))
    return h.hexdigest()


def _smoothed(run, digest, budget):
    """(result, seg_nodes, heads) of a run from the smoother, or None when it has fewer than two anchors, cannot be
    decoded, is longer than SMOOTH_RUN_MAX or does not fit what is left of `budget` (a one-item list, steps)."""
    with _CACHE_LOCK:
        hit = _RES_CACHE.get(digest)
        if hit is not None:
            _RES_CACHE.move_to_end(digest)
            return hit
        if digest in _BAD_RUNS:
            return None
    steps = sum(it["seg"].get("n") or 0 for it in run)
    if steps > SMOOTH_RUN_MAX or steps > budget[0]:
        return None
    inp = wa.run_inputs(run)
    if inp is None or len(inp[2]) < 2:
        return None
    origin, heads, anchors, seg_nodes = inp
    lost = [it["seg"].get("lost") or 0 for it in run if it["seg"].get("b") is not None]
    try:
        res = wa.smooth_run(heads, anchors, origin=origin, stretch_lost=lost)
    except Exception:   # noqa: BLE001  numpy on hostile numbers: the run is then drawn by the plain fit, never an error
        res = None
    budget[0] -= steps
    if res is None:
        with _CACHE_LOCK:
            _BAD_RUNS[digest] = True
            while len(_BAD_RUNS) > BAD_RUNS_MAX:
                _BAD_RUNS.popitem(last=False)
        return None
    got = (res, seg_nodes, heads)
    with _CACHE_LOCK:
        _RES_CACHE[digest] = got
        while len(_RES_CACHE) > RES_CACHE_RUNS:
            _RES_CACHE.popitem(last=False)
    return got


def _warned(seg):
    """A closed segment whose closing fix is farther from the opening one than its counted steps explain."""
    a, b = seg.get("a"), seg.get("b")
    if b is None:
        return False
    return wf.bound_exceeded(wf.dist_m(a[0], a[1], b[0], b[1]), seg.get("n") or 0, seg.get("lost") or 0,
                             a[2] if len(a) > 2 else 0.0, b[2] if len(b) > 2 else 0.0)


def _two_fix_fit(it):
    """The plain two-fix fit of a segment as a stretch fit (method "2"), or None when the segment cannot be fitted."""
    seg = it["seg"]
    fit = wf.fit_segment(seg)
    if fit is None:
        return None
    return {"pts": fit["pts"], "f": fit["f"], "n": fit["n"], "state": fit["state"], "m": "2", "r": None, "k": None,
            "warn": _warned(seg)}


def _stretch_mode(res, heads, seg_nodes, j, seg):
    """How stretch j of a smoothed run is drawn: "2" (the smoother flagged it), "l" (a closed stretch that turns less than
    TURN_LINE_DEG, a straight line between its adjusted ends) or "s" (the smoothed steps)."""
    fb = res.get("fallback")
    if isinstance(fb, (list, tuple)) and j < len(fb) and fb[j]:
        return "2"
    n0, n1 = seg_nodes[j]
    if seg.get("b") is not None and wf.turning_deg(heads[n0:n1]) < wf.P["TURN_LINE_DEG"]:
        return "l"
    return "s"


def _stretch_fits(run, res, seg_nodes, heads):
    """One stretch fit per segment of a smoothed run: {"pts": [[lat, lon], ...], "f", "n", "state", "m", "r", "k", "warn"}.
    r is the largest printed radius (m) along the stretch (None below three anchors), k the run's anchors."""
    infl = wf.inflation(res["n_anchor"], res["understated"])
    warned = res.get("warned")
    out = []
    for j, it in enumerate(run):
        seg = it["seg"]
        n0, n1 = seg_nodes[j]
        closed = seg.get("b") is not None
        warn = bool(warned[j]) if isinstance(warned, (list, tuple)) and j < len(warned) else _warned(seg)
        base = {"n": n1 - n0, "k": res["n_anchor"], "warn": warn}
        if n1 - n0 < wf.P["FIT_MIN_STEPS"]:
            out.append(dict(base, pts=[], f=0, state="unfitted", m="2", r=None))     # too few steps to fill a hop
            continue
        m = _stretch_mode(res, heads, seg_nodes, j, seg)
        if m == "2":
            fit = _two_fix_fit(it)
            out.append(dict(base, pts=fit["pts"], f=fit["f"], state=fit["state"], m="2", r=None) if fit else None)
            continue
        pts = wa.stretch_points(res, seg_nodes, j)
        if m == "l" and len(pts) >= 2:
            pts = [pts[0], pts[-1]]
        r = None if infl is None else wf.rnd(max(res["ell"][n][0] for n in range(n0, n1 + 1)) * infl * 10.0) / 10.0
        out.append(dict(base, pts=[list(p) for p in pts], f=1, state="closed" if closed else "open", m=m, r=r))
    return out


def _run_fits(run, sh, budget):
    """The stretch fits of one run, from the cache, the smoother (while the budget lasts) or the plain two-fix fit."""
    digest = _run_digest(sh, run)
    with _CACHE_LOCK:
        hit = _RUN_CACHE.get(digest)
        if hit is not None:
            _RUN_CACHE.move_to_end(digest)
            return hit["fits"]
    got = _smoothed(run, digest, budget)
    if got is None:
        return [_two_fix_fit(it) for it in run]       # cheap; not kept, so a later call can smooth the run
    fits = _stretch_fits(run, *got)
    verts = sum(len(f["pts"]) for f in fits if f)
    with _CACHE_LOCK:
        _RUN_CACHE[digest] = {"fits": fits, "verts": verts}
        total = sum(v["verts"] for v in _RUN_CACHE.values())
        while len(_RUN_CACHE) > 1 and (len(_RUN_CACHE) > RUN_CACHE_RUNS or total > RUN_CACHE_VERTS):
            _, old = _RUN_CACHE.popitem(last=False)
            total -= old["verts"]
    return fits


def _walk_fits(walks, sh="", budget=None):
    """The walk segments of one shift with their fits: the segments of _walk_segments, each with "fit" (a stretch fit, see
    _stretch_fits), runs of consecutive segments adjusted together (gps/walkadjust.py). A segment with no fit is left out.
    budget: steps the smoother may still use in this call (a one-item list), default SMOOTH_BUDGET_STEPS."""
    items = _walk_segments(walks)
    if budget is None:
        budget = [SMOOTH_BUDGET_STEPS]
    for run in wa.chain_runs(items):
        for it, fit in zip(run, _run_fits(run, sh, budget)):
            it["fit"] = fit
    return [it for it in items if it["fit"] is not None]


def _joins(f, b):
    """The next fix is near enough to where the steps of an open segment ended to be the place the walker stood still."""
    pts = f["fit"]["pts"]
    path = sum(_metres((p[1], p[0]), (q[1], q[0])) for p, q in zip(pts, pts[1:]))
    return _metres((pts[-1][1], pts[-1][0]), (b["lon"], b["lat"])) <= OPEN_JOIN_M + OPEN_JOIN_FRAC * path


def _walk_part(sh, src, f, extra=None, t0=None, t1=None):
    """A drawn part from a fitted walk segment: the adjusted steps between its two fixes (kind "walk"), or from the
    last fix with no closing one yet (kind "walk_open"). `extra` (lon, lat) is appended: the fix that closed it. "est"
    says how it was drawn: "m" l (a line between the adjusted ends), s (the smoothed steps) or 2 (the two-fix fit), "r"
    the largest printed radius (m, None below three anchors), "k" the anchors of its run, "warn" a closing fix that the
    counted steps do not explain (then why is "bound")."""
    fit = f["fit"]
    coords = [(p[1], p[0]) for p in fit["pts"]]
    if extra is not None:
        coords.append(extra)
    warn = bool(fit.get("warn"))
    return {"kind": "walk" if f["closed"] or extra is not None else "walk_open", "sh": sh,
            "t0": f["t0"] if t0 is None else t0, "t1": f["t1"] if t1 is None else t1, "coords": coords,
            "why": "bound" if warn else "", "anchors": 0, "n_pts": len(coords), "src": src,
            "est": {"f": fit["f"], "n": fit["n"], "state": fit["state"], "m": fit.get("m"), "r": fit.get("r"),
                    "k": fit.get("k"), "warn": warn}}


def _with_connectors(part, a, b, f, why):
    """The walk part of the hop between the fixes a and b and, for an end of it that lies farther than CONNECT_M from the fix
    of that end, a dashed part (kind "gap") from the fix to it, so the track has no hole. The adjusted steps do not always
    reach a fix they do not believe: a first fix left over from before a ride, a jump, a fix far off with a good declared
    accuracy. The part before the steps takes the time before the segment's steps began and the hop's own gap reason (else
    "bound"); the one after them has no duration and the reason "bound"."""
    pa, pb = (a["lon"], a["lat"]), (b["lon"], b["lat"])
    first, last = part["coords"][0], part["coords"][-1]
    out = []
    if _metres(pa, first) > CONNECT_M:
        t_walk = min(b["t"], max(a["t"], f["t0"]))
        out.append({"kind": "gap", "sh": part["sh"], "t0": a["t"], "t1": t_walk, "coords": [pa, first], "why": why or "bound",
                    "anchors": 0, "n_pts": 2, "src": part["src"]})
        part["t0"] = t_walk
    out.append(part)
    if _metres(last, pb) > CONNECT_M:
        out.append({"kind": "gap", "sh": part["sh"], "t0": b["t"], "t1": b["t"], "coords": [last, pb], "why": "bound",
                    "anchors": 0, "n_pts": 2, "src": part["src"]})
    return out


def _shift_segments(pts, gaps, evs, beats, good_anchors, max_silence_ms, walks=(), stills=(), budget=None):
    """The segments of ONE shift (see build_segments)."""
    pts.sort(key=lambda r: r["t"])
    beats = sorted(list(beats) + list(stills), key=lambda r: r["t"])    # a standing beat covers a quiet stretch like a parked one
    fits = [f for f in _walk_fits(walks, walks[0].get("sh") or "", budget) if f["fit"]["f"] == 1 and f["fit"]["pts"]] if walks else []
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
            part = _walk_part(a.get("sh"), a.get("src") or "", wf_hop, None if wf_hop["closed"] else (b["lon"], b["lat"]),
                              t0=a["t"], t1=b["t"])
            out.extend(_with_connectors(part, a, b, wf_hop, gap_why(a["t"], b["t"])))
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

    Walk shifts: chunks of kind "w" (one segment = the steps between two fixes) are joined, chained into runs and
    adjusted (gps/walkadjust.py, see the top of this file); a hop between two fixes that a fitted segment covers is
    returned as kind "walk" (the adjusted step path from fix to fix, "est": {"f", "n", "state", "m", "r", "k", "warn"})
    in place of the measured line or a gap, with why "bound" when its closing fix is farther than the steps explain (and
    a dashed part joins an end of it to its fix when the adjusted steps stop more than CONNECT_M short of that fix); a
    segment with no closing fix yet comes back as "walk_open" (only inside a run that has two fixes). An unfitted segment
    is left out here: its hop is the plain straight part it always was. At most SMOOTH_BUDGET_STEPS steps are smoothed in
    one call (the rest is drawn by the two-fix fit and smoothed by a later call). Standing beats ("s") cover a quiet
    stretch like parked beats. Records without "w" and "s" give exactly today's result.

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
    budget = [SMOOTH_BUDGET_STEPS]      # one budget for the whole call: a hostile day cannot hold the GUI thread
    for g in groups.values():
        out.extend(_shift_segments(g["pts"], g["gaps"], g["evs"], g["beats"], good_anchors, max_silence_ms,
                                   g["walks"], g["stills"], budget))
    out.sort(key=lambda s: (s["t0"], s["t1"]))
    for s in out:
        s["len_m"] = round(sum(_metres(p, q) for p, q in zip(s["coords"], s["coords"][1:])), 1)
    return out


def _taken_ms(rec):
    try:
        return dt.datetime.fromisoformat(str(rec.get("taken"))).timestamp() * 1000
    except (TypeError, ValueError):
        return None


def _shift_chunks(tracks, dev, sh, times):
    """The stored walk chunks of one shift of one device: from the days around the given times (a shift can cross
    midnight). The whole shift is needed, not one segment: a segment is adjusted together with its run."""
    days = sorted({_day(t + off) for t in times for off in (-86_400_000, 0, 86_400_000)})
    out = []
    for day in days:
        for r in tracks.read(dev, day):
            if r.get("k") == "w" and r.get("sh") == sh:
                out.append(r)
    return out


def _photo_segment(items, i, t_ms):
    """The segment a photo was taken in: among the segments numbered i (the number restarts when the phone's walk service
    restarts) the latest one that began before the photo (the clocks of phone and office may differ by a little)."""
    best = None
    for it in items:
        if it["i"] == i and it["t0"] <= t_ms + 120_000 and (best is None or it["t0"] > best["t0"]):
            best = it
    return best


def _photo_estimate(it, run, got, ended, n):
    """Where a segment of a run says the photo was after n steps: {"lat", "lon", "r", "k", "m", "fin"}, or None when the
    segment has too few steps to place anything. got is the smoother's (result, seg_nodes, heads) of the run or None (the run
    could not be smoothed this time: the plain two-fix fit, final only when the smoother would not have been asked)."""
    seg = it["seg"]
    if seg.get("n", 0) < wf.P["FIT_MIN_STEPS"]:
        return None
    if got is None:
        pt = wf.point_from_fit(seg, wf.fit_segment(seg), n)
        if pt is None:
            return None
        return {"lat": pt["lat"], "lon": pt["lon"], "r": None, "k": 2, "m": "2", "fin": False}
    res, seg_nodes, heads = got
    j = next(x for x, y in enumerate(run) if y is it)
    n0, n1 = seg_nodes[j]
    nn = max(0, min(n1 - n0, int(n)))
    est = wa.node_estimate(res, n0 + nn)
    if est is None:
        return None
    m = _stretch_mode(res, heads, seg_nodes, j, seg)
    lat, lon = est["lat"], est["lon"]
    if m == "l" and n1 > n0:
        e0, e1 = wa.node_estimate(res, n0), wa.node_estimate(res, n1)
        if e0 and e1:
            f = nn / float(n1 - n0)
            lat, lon = e0["lat"] + (e1["lat"] - e0["lat"]) * f, e0["lon"] + (e1["lon"] - e0["lon"]) * f
    fin = ended or n0 + nn <= res.get("final_upto", -1)
    return {"lat": lat, "lon": lon, "r": est["rp"] if m != "2" else None, "k": min(99, res["n_anchor"]), "m": m, "fin": bool(fin)}


def reconcile_photos(tracks, store, device_id=None, sh=None, ids=None):
    """Move the photos that a phone placed by steps (records with `ws`, pos_src "steps") to where the run of segments it
    lies in says they were: the adjusted node after ws["n"] steps of the closed segment (gps/walkadjust.node_estimate; on a
    line stretch the point at that share of the line), with the printed radius of the run's anchors. It runs when the
    segment's closing chunk arrives and again when a photo arrives after it (either order gives the same result), and
    never moves a photo without `ws`. A segment still open leaves the phone's own estimate and its state "open"; a
    closed segment too short to place anything is marked "unfitted"; a closed one is "closed" and the record gets est_m (how
    it was placed: s, l or 2), est_k (the anchors of its run) and est_fin (the position cannot change any more). A "closed"
    photo is looked at again only while it has est_m and not est_fin (more fixes can still arrive); a photo closed before
    est_m existed is never rewritten.

    tracks: TrackStore. store: PhotoStore (records, lock, adjust_pos). device_id, sh, ids narrow the photos looked at.
    Returns the changed records."""
    with store.lock:
        cand = [r for r in store.records.values()
                if isinstance(r.get("ws"), dict) and r.get("pos_src") == "steps"
                and (r.get("est_state") != "closed" or (r.get("est_m") and not r.get("est_fin")))
                and r.get("ws", {}).get("i") is not None
                and (device_id is None or r.get("device_id") == device_id)
                and (sh is None or r["ws"].get("sh") == sh)
                and (ids is None or r.get("id") in ids)]
    changed = []
    groups = {}
    for r in cand:
        groups.setdefault((r.get("device_id"), r["ws"]["sh"]), []).append(r)
    budget = [SMOOTH_BUDGET_STEPS]
    for (dev, shift), recs in groups.items():
        if not DEV_RE.match(str(dev or "")):
            continue
        times = [t for t in (_taken_ms(r) for r in recs) if t is not None]
        if not times:
            continue
        items = _walk_segments(_shift_chunks(tracks, dev, shift, times))
        runs = wa.chain_runs(items)
        where = {id(it): (run, ri) for ri, run in enumerate(runs) for it in run}
        got_by_run = {}
        for r in recs:
            t_ms = _taken_ms(r)
            it = None if t_ms is None else _photo_segment(items, r["ws"]["i"], t_ms)
            if it is None or not it["closed"] or id(it) not in where:
                continue
            run, ri = where[id(it)]
            if ri not in got_by_run:
                got_by_run[ri] = _smoothed(run, _run_digest(shift, run), budget)
            ended = ri < len(runs) - 1 or bool(run[-1]["seg"].get("why"))
            if it["seg"].get("n", 0) < wf.P["FIT_MIN_STEPS"]:
                lat, lon, est_r, state, extra = r["lat"], r["lon"], r.get("est_r"), "unfitted", (None, None, None)
            else:
                est = _photo_estimate(it, run, got_by_run[ri], ended, r["ws"].get("n", 0))
                if est is None:
                    continue
                lat, lon, est_r, state = est["lat"], est["lon"], est["r"], "closed"
                extra = (est["k"], est["m"], est["fin"])
            if store.adjust_pos(r["id"], lat, lon, est_r, state, *extra):
                changed.append(r)
    return changed
