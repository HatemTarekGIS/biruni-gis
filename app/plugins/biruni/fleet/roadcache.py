"""The matched line of a trip, kept next to the vehicle's tracks so it is not computed again. Pure Python, no Qt.

Only OUR derived result is kept: the summary (both lengths, the share, the grade) and the line (parts with their vertices). The
OpenStreetMap data it was derived from is never written anywhere. The file carries the attribution of the data it derives from
and follows the tracks' retention.

Path: <folder>/fleet/roadmatch/<UTC day of the trip's start>/<device>.json
Content: {"v": 1, "attribution": "...", "trips": {trip_key: {"t0", "summary", "parts", "tier"}}}
Read tolerantly (a damaged file is as if there were none), written all or nothing, within the caps below.
"""
import datetime as dt
import json
import math
import os
import re
import shutil
import threading
import time

from ..field_photos.shift_tracks import DAY_RE, DEV_RE

V = 1
ATTRIBUTION = "© OpenStreetMap contributors"
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRIPS = 64
MAX_VERTICES = 20_000
MAX_PARTS = 400
MAX_TOTAL_BYTES = 200 * 1024 * 1024
_LOCK = threading.Lock()         # two jobs may keep a trip of the same file at once
KEY_RE = re.compile(r"^[0-9a-f]{8,64}$")


def utc_day(t_ms):
    return dt.datetime.fromtimestamp(t_ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


def root(folder):
    return os.path.join(folder, "fleet", "roadmatch")


def path_of(folder, dev, day):
    if not (isinstance(folder, str) and folder and DEV_RE.match(str(dev or "")) and DAY_RE.match(str(day or ""))):
        return None
    return os.path.join(root(folder), day, dev + ".json")


# ---- checking what is read
def _num(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi


def _coords(c, cap):
    if not isinstance(c, list) or not 2 <= len(c) <= cap:
        return None
    out = []
    for p in c:
        if not (isinstance(p, (list, tuple)) and len(p) == 2 and _num(p[0], -180, 180) and _num(p[1], -90, 90)):
            return None
        out.append((float(p[0]), float(p[1])))
    return out


def clean_entry(e, cap=MAX_VERTICES):
    """A stored trip entry checked and made plain, or None. cap: the most vertices it may hold."""
    if not isinstance(e, dict):
        return None
    sm, parts = e.get("summary"), e.get("parts")
    if not isinstance(sm, dict) or not isinstance(parts, list) or len(parts) > MAX_PARTS:
        return None
    if not (_num(sm.get("straight_m"), 0, 1e9) and _num(sm.get("road_m"), 0, 1e9) and _num(sm.get("share"), 0, 1)
            and sm.get("grade") in ("road", "partly", "none")):
        return None
    out_parts, verts = [], 0
    for q in parts:
        if not isinstance(q, dict) or q.get("k") not in ("r", "s") or not isinstance(q.get("seg"), int) or isinstance(q.get("seg"), bool):
            return None
        c = _coords(q.get("c"), cap)
        ix = q.get("ix")
        if c is None or not isinstance(ix, list) or not 2 <= len(ix) <= cap or not all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < 10 ** 7 for i in ix):
            return None
        verts += len(c)
        if verts > cap:
            return None
        part = {"k": q["k"], "seg": q["seg"], "ix": ix, "c": c}
        if q["k"] == "r":
            cut = q.get("cut")
            if (not isinstance(cut, list) or len(cut) != len(ix) or not all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(c) for i in cut)
                    or cut != sorted(cut)):
                return None
            part["cut"] = cut
        out_parts.append(part)
    tier = e.get("tier") if e.get("tier") in ("all", "main") else "all"
    t0 = e.get("t0") if _num(e.get("t0"), 0, 4.2e12) else 0
    return {"t0": int(t0), "tier": tier, "summary": {k: sm[k] for k in ("straight_m", "road_m", "share", "grade")}, "parts": out_parts}


def _simplify(parts, tol_m):
    """Drop vertices closer than tol_m to the last kept one (the ends and the vertices the points sit on are always kept)."""
    out = []
    for q in parts:
        c, keep = q["c"], set(q.get("cut") or ()) | {0, len(q["c"]) - 1}
        kept, remap, last = [], {}, None
        for i, pt in enumerate(c):
            if last is not None and i not in keep and _approx_m(last, pt) < tol_m:
                remap[i] = len(kept) - 1
                continue
            kept.append(pt)
            remap[i] = len(kept) - 1
            last = pt
        n = dict(q, c=kept)
        if "cut" in q:
            n["cut"] = [remap[i] for i in q["cut"]]
        out.append(n)
    return out


def _approx_m(a, b):
    dy = (b[1] - a[1]) * 111195.0
    dx = (b[0] - a[0]) * 111195.0 * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(dx, dy)


def _fit(entry):
    """The entry within MAX_VERTICES (simplified by 2, then 5, then 10 m when it is longer), or None."""
    parts = entry["parts"]
    for tol in (0, 2.0, 5.0, 10.0):
        cur = _simplify(parts, tol) if tol else parts
        if sum(len(q["c"]) for q in cur) <= MAX_VERTICES:
            return dict(entry, parts=cur)
    return None


# ---- reading and writing
def _load(p):
    try:
        if os.path.getsize(p) > MAX_FILE_BYTES:
            return {}
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(doc, dict) or doc.get("v") != V or not isinstance(doc.get("trips"), dict):
        return {}
    out = {}
    for k, e in list(doc["trips"].items())[:MAX_TRIPS]:
        ce = clean_entry(e) if isinstance(k, str) and KEY_RE.match(k) else None
        if ce is not None:
            out[k] = ce
    return out


def get(folder, dev, day, key):
    """The stored entry of a trip ({"summary", "parts", "tier", "t0"}), or None."""
    p = path_of(folder, dev, day)
    return _load(p).get(key) if p else None


def put(folder, dev, day, key, entry):
    """Keep an entry. Returns True when it was written. The oldest trips of the file go when it holds more than MAX_TRIPS or
    would pass MAX_FILE_BYTES. OSError is swallowed: a match that cannot be kept is only computed again."""
    p = path_of(folder, dev, day)
    ce = clean_entry(entry, 10 * MAX_VERTICES) if p and isinstance(key, str) and KEY_RE.match(key) else None
    if ce is None:
        return False
    ce = _fit(ce)
    if ce is None:
        return False
    with _LOCK:
        trips = _load(p)
        trips.pop(key, None)
        trips[key] = ce
        while len(trips) > MAX_TRIPS:
            trips.pop(min(trips, key=lambda k: trips[k]["t0"]))
        while True:
            text = json.dumps({"v": V, "attribution": ATTRIBUTION, "trips": trips}, ensure_ascii=False, separators=(",", ":"))
            if len(text.encode("utf-8")) <= MAX_FILE_BYTES or len(trips) <= 1:
                break
            trips.pop(min((k for k in trips if k != key), key=lambda k: trips[k]["t0"]))
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            return False
        tmp = f"{p}.{os.getpid()}.tmp"
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
            return True
        except OSError:
            return False
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass


def entries_of_day(folder, dev, day):
    """Every stored entry of a device and a UTC day: {trip_key: entry}."""
    p = path_of(folder, dev, day)
    return _load(p) if p else {}


def purge(folder, keep_days, max_total=MAX_TOTAL_BYTES, now=None):
    """Remove day folders older than keep_days (the tracks' own retention), then the oldest days while the whole is larger
    than max_total bytes. Returns how many day folders were removed."""
    r = root(folder) if isinstance(folder, str) and folder else None
    if not r or not os.path.isdir(r):
        return 0
    try:
        days = sorted(n for n in os.listdir(r) if DAY_RE.match(n) and os.path.isdir(os.path.join(r, n)))
    except OSError:
        return 0
    removed = 0
    if keep_days and keep_days > 0:
        cut = dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc).date() - dt.timedelta(days=int(keep_days))
        for d in list(days):
            try:
                old = dt.date.fromisoformat(d) < cut
            except ValueError:
                old = False
            if old:
                shutil.rmtree(os.path.join(r, d), ignore_errors=True)
                days.remove(d)
                removed += 1

    def size(d):
        total = 0
        for n in os.listdir(os.path.join(r, d)):
            try:
                total += os.path.getsize(os.path.join(r, d, n))
            except OSError:
                pass
        return total

    try:
        sizes = {d: size(d) for d in days}
    except OSError:
        return removed
    while days and sum(sizes.values()) > max_total:
        d = days.pop(0)
        shutil.rmtree(os.path.join(r, d), ignore_errors=True)
        sizes.pop(d, None)
        removed += 1
    return removed
