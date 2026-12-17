"""Alerts of the vehicle panel: the office's rules per photo folder, and the evaluation of what the phones confirm.

Pure Python, no Qt. Rules (speed limit, long stop, silent phone, allowed area) are saved as <folder>/fleet/rules.json
(atomic write; anything wrong in the file falls back to the default). The area is one polygon layer kept as WKT in
EPSG:4326. Every alert is a line of the append-only <folder>/fleet/alerts-<UTC day>.jsonl, kept as long as the tracks.

Only confirmed items are judged: a position or beat that arrived, never the office's extrapolation. One event gives one
alert (a state per vehicle and rule, with hysteresis), a cool-down per vehicle and kind, at most MAX_PER_DAY a day per
vehicle. A position whose accuracy is worse than MAX_ACC_M is ignored, and the area is left or entered only when the
accuracy cannot explain it. An item older than the newest of its vehicle by LATE_MS is logged with its own time and
never pops up; so are the items replayed after a restart.
"""
import datetime as dt
import json
import math
import os
import re
import threading
import time
import unicodedata

from ..gps import trackpolicy as tp

DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
KINDS = ("speed", "stop", "silent", "area_out", "area_in")
MAX_ACC_M = 50.0
DEFAULT_ACC_M = 20.0            # the margin used for a position that says nothing about its accuracy
LATE_MS = 10 * 60_000
MAX_PER_DAY = 200
COOLDOWN_MS = {"speed": 300_000, "stop": 900_000, "silent": 1_800_000, "area_out": 120_000, "area_in": 120_000}
SPEED_RANGE, STOP_RANGE = (10, 250), (1, 1440)
SPEED_REARM = 0.9               # the speed must fall below this share of the limit before it can alarm again
MAX_SPEED_MS = 70.0
SILENT_POP_MS = 40 * 60_000     # a silence found long after it began is logged, not announced
WKT_MAX = 2_000_000
VERTS_MAX = 100_000
RULES_MAX_BYTES = 4_000_000
LINE_MAX = 1200                 # bytes of a stored line
IDS_KEEP = 60_000               # alert ids remembered per day file
M_DEG = tp.M_DEG

DEFAULT_RULES = {"v": 1, "speed": {"on": False, "kmh": 90}, "stop": {"on": False, "min": 30},
                 "silent": {"on": False}, "area": {"on": False, "name": "", "wkt": ""}}


def _num(v, lo=None, hi=None):
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        return None
    return float(v)


def plain(s, n=40):
    """Text from a phone or a file made safe for a label: no control or direction characters, one line, at most n."""
    if not isinstance(s, str):
        return ""
    s = "".join(c if not unicodedata.category(c).startswith(("C", "Z")) or c == " " else " " for c in s)
    return " ".join(s.split())[:n]


def utc_day(t_ms):
    return dt.datetime.fromtimestamp(t_ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


# ---- the area
def parse_wkt(text):
    """The polygons of a WKT POLYGON or MULTIPOLYGON as [[ring, ring, ...], ...], a ring being [(lon, lat), ...];
    None when it is not one, too big, or has a coordinate outside the world."""
    if not isinstance(text, str) or not text.strip() or len(text) > WKT_MAX:
        return None
    m = re.match(r"\s*(MULTIPOLYGON|POLYGON)\s*(?:Z|M|ZM)?\s*(\(.*\))\s*$", text, re.I | re.S)
    if not m:
        return None
    multi = m.group(1).upper() == "MULTIPOLYGON"
    tokens = re.findall(r"\(|\)|,|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|\S", m.group(2))
    pos, n_verts = 0, 0

    def group(depth):
        nonlocal pos, n_verts
        if pos >= len(tokens) or tokens[pos] != "(" or depth > 4:
            raise ValueError
        pos += 1
        items = []
        while True:
            if pos >= len(tokens):
                raise ValueError
            tok = tokens[pos]
            if tok == "(":
                items.append(group(depth + 1))
            elif tok in (")", ","):
                pos += 1
                if tok == ")":
                    return items
            else:
                nums = []
                while pos < len(tokens) and tokens[pos] not in (",", ")", "("):
                    nums.append(float(tokens[pos]))
                    pos += 1
                if len(nums) < 2:
                    raise ValueError
                n_verts += 1
                if n_verts > VERTS_MAX:
                    raise ValueError
                items.append((nums[0], nums[1]))

    try:
        tree = group(0)
        if pos != len(tokens):
            return None
        polys = tree if multi else [tree]
        out = []
        for poly in polys:
            rings = []
            for ring in poly:
                if not isinstance(ring, list) or len(ring) < 3 or not all(isinstance(v, tuple) for v in ring):
                    return None
                if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in ring):
                    return None
                rings.append(ring)
            if not rings:
                return None
            out.append(rings)
        return out or None
    except (ValueError, IndexError, OverflowError):
        return None


class Area:
    """A parsed allowed area: inside() and the distance to its boundary in metres."""

    def __init__(self, polys):
        self.polys = polys
        self.bbox = [(min(x for r in p[:1] for x, _ in r), min(y for r in p[:1] for _, y in r),
                      max(x for r in p[:1] for x, _ in r), max(y for r in p[:1] for _, y in r)) for p in polys]

    @classmethod
    def from_wkt(cls, wkt):
        polys = parse_wkt(wkt)
        return cls(polys) if polys else None

    def inside(self, lon, lat):
        for poly, (x0, y0, x1, y1) in zip(self.polys, self.bbox):
            if not (x0 <= lon <= x1 and y0 <= lat <= y1):
                continue
            hit = False
            for ring in poly:               # the outer ring and the holes: an odd number of crossings is inside
                j = len(ring) - 1
                for i in range(len(ring)):
                    xi, yi = ring[i]
                    xj, yj = ring[j]
                    if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                        hit = not hit
                    j = i
            if hit:
                return True
        return False

    def edge_m(self, lon, lat):
        """The distance from the point to the nearest edge, in metres (a flat plane around the point)."""
        k = M_DEG * max(1e-6, math.cos(math.radians(lat)))
        best = float("inf")
        for poly in self.polys:
            for ring in poly:
                px, py = (ring[-1][0] - lon) * k, (ring[-1][1] - lat) * M_DEG
                for x, y in ring:
                    qx, qy = (x - lon) * k, (y - lat) * M_DEG
                    dx, dy = qx - px, qy - py
                    L = dx * dx + dy * dy
                    u = 0.0 if L == 0 else max(0.0, min(1.0, -(px * dx + py * dy) / L))
                    d = math.hypot(px + u * dx, py + u * dy)
                    if d < best:
                        best = d
                    px, py = qx, qy
        return best


# ---- rules on disk
def sanitize_rules(d):
    """Rules from any JSON: every field checked, what is wrong replaced by the default."""
    out = json.loads(json.dumps(DEFAULT_RULES))
    if not isinstance(d, dict):
        return out
    for key in ("speed", "stop", "silent", "area"):
        r = d.get(key)
        if isinstance(r, dict) and r.get("on") is True:
            out[key]["on"] = True
    r = d.get("speed")
    v = _num(r.get("kmh"), *SPEED_RANGE) if isinstance(r, dict) else None
    if v is not None:
        out["speed"]["kmh"] = int(round(v))
    r = d.get("stop")
    v = _num(r.get("min"), *STOP_RANGE) if isinstance(r, dict) else None
    if v is not None:
        out["stop"]["min"] = int(round(v))
    r = d.get("area")
    if isinstance(r, dict):
        wkt = r.get("wkt")
        if isinstance(wkt, str) and parse_wkt(wkt):
            out["area"]["wkt"] = wkt
            out["area"]["name"] = plain(r.get("name"), 80)
        else:
            out["area"]["on"] = False
    if not out["area"]["wkt"]:
        out["area"]["on"] = False
    return out


def rules_path(folder):
    return os.path.join(folder, "fleet", "rules.json")


def load_rules(folder):
    try:
        p = rules_path(folder)
        if os.path.getsize(p) > RULES_MAX_BYTES:
            return sanitize_rules(None)
        with open(p, encoding="utf-8") as f:
            return sanitize_rules(json.load(f))
    except (OSError, ValueError, RecursionError):
        return sanitize_rules(None)


def save_rules(folder, rules):
    """Write the rules (checked first) next to the photos, all or nothing. Returns what was written; OSError when the
    folder cannot be written."""
    rules = sanitize_rules(rules)
    p = rules_path(folder)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rules, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return rules


# ---- the log
class AlertLog:
    """Append-only alerts-<day>.jsonl per UTC day; thread-safe; what is read is checked again."""

    def __init__(self, folder):
        self.dir = os.path.join(folder, "fleet")
        self._lock = threading.Lock()
        self._days = {}        # day -> {"ids": set, "count": {dev: n}, "seen": set}

    def _path(self, day):
        return os.path.join(self.dir, f"alerts-{day}.jsonl")

    def _lines(self, day):
        if not DAY_RE.match(day):
            return
        try:
            with open(self._path(day), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if len(line) > LINE_MAX * 2:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict):
                        yield r
        except OSError:
            return

    def _state(self, day):
        st = self._days.get(day)
        if st is None:
            st = {"ids": set(), "count": {}, "seen": set()}
            for r in self._lines(day):
                if r.get("k") == "a" and isinstance(r.get("id"), str) and DEV_RE.match(str(r.get("dev", ""))):
                    if len(st["ids"]) < IDS_KEEP:
                        st["ids"].add(r["id"])
                    st["count"][r["dev"]] = st["count"].get(r["dev"], 0) + 1
                elif r.get("k") == "seen" and isinstance(r.get("id"), str):
                    st["seen"].add(r["id"])
            if len(self._days) > 8:
                self._days.pop(next(iter(self._days)))
            self._days[day] = st
        return st

    def has(self, alert_id, day):
        with self._lock:
            return alert_id in self._state(day)["ids"]

    def count(self, dev, day):
        with self._lock:
            return self._state(day)["count"].get(dev, 0)

    def append(self, alert):
        """Store one alert; False when it is already there or cannot be written."""
        day = utc_day(alert["t"])
        line = json.dumps(dict(alert, k="a"), ensure_ascii=False, separators=(",", ":"))
        if len(line.encode("utf-8")) > LINE_MAX:
            return False
        with self._lock:
            st = self._state(day)
            if alert["id"] in st["ids"]:
                return False
            if not self._write(day, line):
                return False
            st["ids"].add(alert["id"])
            st["count"][alert["dev"]] = st["count"].get(alert["dev"], 0) + 1
        return True

    def _write(self, day, line):
        p = self._path(day)
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(p, "ab") as f:
                if f.tell() > 0:
                    with open(p, "rb") as r:
                        r.seek(-1, os.SEEK_END)
                        if r.read(1) != b"\n":
                            f.write(b"\n")
                f.write((line + "\n").encode("utf-8"))
            return True
        except OSError:
            return False

    def mark_seen(self, alert_id, day):
        if not isinstance(alert_id, str) or len(alert_id) > 120 or not DAY_RE.match(day):
            return False
        with self._lock:
            st = self._state(day)
            if alert_id in st["seen"]:
                return True
            if not self._write(day, json.dumps({"k": "seen", "id": alert_id, "at": int(time.time() * 1000)},
                                               separators=(",", ":"))):
                return False
            st["seen"].add(alert_id)
        return True

    def read(self, days, limit=500):
        """The alerts of these UTC days, newest first, each with "seen"; damaged lines are skipped."""
        out = []
        for day in days:
            with self._lock:
                seen = set(self._state(day)["seen"])
            for r in self._lines(day):
                if r.get("k") != "a":
                    continue
                t, dev, kind = _num(r.get("t"), 1), r.get("dev"), r.get("kind")
                if t is None or not isinstance(dev, str) or not DEV_RE.match(dev) or kind not in KINDS \
                        or not isinstance(r.get("id"), str):
                    continue
                out.append({"id": r["id"], "t": int(t), "dev": dev, "name": plain(r.get("name")), "kind": kind,
                            "val": _num(r.get("val")), "lat": _num(r.get("lat"), -90, 90), "lon": _num(r.get("lon"), -180, 180),
                            "late": r.get("late") is True, "seen": r["id"] in seen, "day": day})
        out.sort(key=lambda a: -a["t"])
        return out[:limit]

    def purge(self, keep_days, now=None):
        """Delete the alert files older than keep_days (the setting that keeps the tracks); returns how many."""
        if not keep_days or keep_days <= 0:
            return 0
        cut = dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc).date() - dt.timedelta(days=int(keep_days))
        n = 0
        try:
            names = os.listdir(self.dir)
        except OSError:
            return 0
        for name in names:
            m = re.match(r"^alerts-(\d{4}-\d{2}-\d{2})\.jsonl$", name)
            if not m:
                continue
            try:
                if dt.date.fromisoformat(m.group(1)) < cut:
                    os.remove(os.path.join(self.dir, name))
                    self._days.pop(m.group(1), None)
                    n += 1
            except (ValueError, OSError):
                pass
        return n


# ---- the evaluation
def _kind(item):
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


class AlertEngine:
    """Feed it the items that arrive (cleaned, as the server gives them, or stored records), and tick() it with the
    vehicles' views for the silent phones. Both return the alerts they made; each has "pop": True when the office
    should be told at once (not late, not replayed)."""

    def __init__(self, log=None, rules=None):
        self.log = log
        self.rules = sanitize_rules(rules)
        self._area = None
        self._area_wkt = ""
        self.st = {}
        self.dropped = 0               # alerts left out by the daily cap
        self.suppressed = 0            # alerts left out by a cool-down

    def set_rules(self, rules):
        self.rules = sanitize_rules(rules)
        if self.rules["area"]["wkt"] != self._area_wkt:
            self._area_wkt = self.rules["area"]["wkt"]
            self._area = Area.from_wkt(self._area_wkt) if self._area_wkt else None
        for s in self.st.values():
            s["area"] = None           # the new area decides again, silently

    def _state(self, dev):
        s = self.st.get(dev)
        if s is None:
            if len(self.st) >= 20000:
                return None
            s = self.st[dev] = {"newest": 0, "over": False, "stop_t0": None, "stop_done": False, "area": None,
                                "silent": False, "last": {}, "name": "", "n": {}}
        return s

    # -- one alert
    def _emit(self, dev, s, kind, t, val, item=None, late=False, replay=False):
        t = int(t)
        last = s["last"].get(kind)
        if last is not None and abs(t - last) < COOLDOWN_MS[kind]:
            self.suppressed += 1
            return None
        day = utc_day(t)
        aid = f"{kind}-{dev}-{t}"
        if self.log is not None and self.log.has(aid, day):
            s["last"][kind] = t
            return None
        if max(s["n"].get(day, 0), self.log.count(dev, day) if self.log is not None else 0) >= MAX_PER_DAY:
            self.dropped += 1
            return None
        s["last"][kind] = t
        s["n"][day] = s["n"].get(day, 0) + 1
        if len(s["n"]) > 4:
            s["n"].pop(next(iter(s["n"])))
        a = {"id": aid, "t": t, "at": int(time.time() * 1000), "dev": dev, "name": s["name"], "kind": kind,
             "val": None if val is None else round(float(val), 1), "late": bool(late)}
        if item is not None:
            lat, lon = _num(item.get("lat"), -90, 90), _num(item.get("lon"), -180, 180)
            if lat is not None and lon is not None:
                a["lat"], a["lon"] = round(lat, 6), round(lon, 6)
        if self.log is not None and not self.log.append(a):
            a["unsaved"] = True
        a["pop"] = not late and not replay
        return a

    # -- items
    def feed(self, item, replay=False):
        if not isinstance(item, dict):
            return []
        dev = item.get("id")
        t = _num(item.get("t"), 1)
        kind = _kind(item)
        if not isinstance(dev, str) or not DEV_RE.match(dev) or t is None or kind is None:
            return []
        s = self._state(dev)
        if s is None:
            return []
        if isinstance(item.get("name"), str) and not s["name"]:
            s["name"] = plain(item["name"])
        late = t < s["newest"] - LATE_MS
        if not late:
            s["newest"] = max(s["newest"], t)
        if kind == "gap":
            return []
        out = []
        if kind == "event":
            if item.get("ev") in ("end", "pause"):
                s["stop_t0"], s["stop_done"] = None, False
            return out
        if not late:
            s["silent"] = False
        if kind == "beat":
            if not late:
                self._stop(dev, s, item, t, "p", out, replay)
            return out
        acc = _num(item.get("acc"), 0)
        if acc is not None and acc > MAX_ACC_M:
            return out
        self._speed(dev, s, item, t, late, replay, out)
        if late:
            return out
        st = item.get("st") if item.get("st") in ("m", "s", "p") else None
        if st is None and _num(item.get("speed"), 0, 200) is not None:
            st = "m" if item["speed"] >= tp.P["GO_MS"] else "s"
        self._stop(dev, s, item, t, st, out, replay)
        self._area_rule(dev, s, item, t, acc, out, replay)
        return out

    def _speed(self, dev, s, item, t, late, replay, out):
        r = self.rules["speed"]
        if not r["on"]:
            return
        vs = [v for v in (_num(item.get("vm"), 0), _num(item.get("speed"), 0)) if v is not None and v <= MAX_SPEED_MS]
        if not vs:
            return
        kmh, limit = max(vs) * 3.6, r["kmh"]
        if kmh > limit:
            if late:
                a = self._emit(dev, s, "speed", t, kmh, item, True, replay)
            elif not s["over"]:
                s["over"] = True
                a = self._emit(dev, s, "speed", t, kmh, item, False, replay)
            else:
                a = None
            if a:
                out.append(a)
        elif kmh <= limit * SPEED_REARM and not late:
            s["over"] = False

    def _stop(self, dev, s, item, t, st, out, replay):
        r = self.rules["stop"]
        if st == "m":
            s["stop_t0"], s["stop_done"] = None, False
            return
        if st not in ("s", "p"):
            return
        if s["stop_t0"] is None:
            s["stop_t0"], s["stop_done"] = t, False
            return
        if r["on"] and not s["stop_done"] and t - s["stop_t0"] >= r["min"] * 60_000:
            s["stop_done"] = True
            a = self._emit(dev, s, "stop", t, (t - s["stop_t0"]) / 60_000.0, item if "lat" in item else None, False, replay)
            if a:
                out.append(a)

    def _area_rule(self, dev, s, item, t, acc, out, replay):
        if not self.rules["area"]["on"] or self._area is None:
            return
        lat, lon = float(item["lat"]), float(item["lon"])
        inside = self._area.inside(lon, lat)
        margin = DEFAULT_ACC_M if acc is None else acc
        cur = s["area"]
        want = "in" if inside else "out"
        if cur == want:
            return
        if self._area.edge_m(lon, lat) <= margin:
            return                      # the accuracy could explain the other side: no change yet
        s["area"] = want
        if cur is None and want == "in":
            return                      # first seen inside: nothing to say
        a = self._emit(dev, s, "area_out" if want == "out" else "area_in", t, None, item, False, replay)
        if a:
            out.append(a)

    def tick(self, views, now_ms):
        """Silent phones. views: FleetTwin.snapshot(now_ms)."""
        if not self.rules["silent"]["on"]:
            return []
        out = []
        for v in views:
            s = self.st.get(v.get("dev"))
            if s is None or s["silent"] or v.get("status") != "silent" or v.get("heard_s") is None:
                if s is not None and v.get("status") != "silent":
                    s["silent"] = False
                continue
            alive = int(now_ms - v["heard_s"] * 1000)
            s["silent"] = True
            a = self._emit(v["dev"], s, "silent", alive, v["heard_s"] / 60.0, None, False, False)
            if a:
                if now_ms - alive > SILENT_POP_MS:
                    a["pop"] = False
                out.append(a)
        return out
