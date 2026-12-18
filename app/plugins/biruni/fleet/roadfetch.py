"""Road data for the map matcher from the OpenStreetMap Overpass API, into memory only.

What is sent: one POST with the four edges of a rectangle (enlarged and rounded to a 0.02 degree grid), never a track point.
What comes back is read into the memory of a RoadStore and thrown away when the Vehicles panel closes: nothing of it is written
to a file, and the request is made so that the QGIS network cache does not keep it either (the request asks for the network
every time, forbids saving the reply, and a POST is not cached by Qt anyway).

Overpass etiquette is part of the feature: one request at a time, at least GAP_S seconds between two requests, a back-off of
BACKOFF_S after "busy", at most SESSION_CAP requests in a run of the program, no retry, no mirror, a plain User-Agent.

The transport is replaceable (module variable TRANSPORT, or an argument), so tests never touch the network.
"""
import collections
import math
import threading
import time
import urllib.parse

from ..version import VERSION
from . import roadgraph as RG

URL = "https://overpass-api.de/api/interpreter"
HOST = "overpass-api.de"
USER_AGENT = f"BiruniGIS/{VERSION} (+desktop GIS)"
GRID_DEG = 0.02
PAD_DEG = 0.01
AREA_ALL_KM2 = 400.0            # up to this area every drivable class is asked for
AREA_MAIN_KM2 = 10000.0         # up to this area only motorway to tertiary (and their links); above it the area is refused
MAX_BYTES = 40 * 1024 * 1024
TIMEOUT_S = 75
GAP_S = 10.0
BACKOFF_S = 300.0
SESSION_CAP = 40
STORE_MAX_WAYS = 400_000

KINDS = ("busy", "timeout", "offline", "too_big", "bad", "area", "cancel")


class FetchError(Exception):
    """kind: busy (429, 502, 503, 504, or the gate says wait), timeout, offline, too_big, bad, area, cancel."""

    def __init__(self, kind, text=""):
        super().__init__(text or kind)
        self.kind = kind


# ---- the rectangle
def request_box(bbox):
    """(south, west, north, east) of what is measured -> the rectangle to ask for: 0.01 degree more on every side, then
    rounded outwards to the 0.02 degree grid. None for a damaged box."""
    try:
        s, w, n, e = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (s, w, n, e)) or not (-85 <= s <= n <= 85 and -180 <= w <= e <= 180):
        return None
    k = 1.0 / GRID_DEG
    s_i, w_i = math.floor(round((s - PAD_DEG) * k, 6)), math.floor(round((w - PAD_DEG) * k, 6))
    n_i, e_i = math.ceil(round((n + PAD_DEG) * k, 6)), math.ceil(round((e + PAD_DEG) * k, 6))
    return s_i / k, w_i / k, n_i / k, e_i / k


def box_of_points(points):
    """(south, west, north, east) of [(lon, lat)], or None."""
    lons, lats = [], []
    for p in points:
        try:
            lo, la = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(lo) and math.isfinite(la):
            lons.append(lo)
            lats.append(la)
    return (min(lats), min(lons), max(lats), max(lons)) if lats else None


def area_km2(box):
    s, w, n, e = box
    return abs((n - s) * 110.574 * (e - w) * 111.32 * math.cos(math.radians((s + n) / 2)))


def tier_for(box):
    """"all", "main" or None (too large)."""
    a = area_km2(box)
    if a <= AREA_ALL_KM2:
        return "all"
    if a <= AREA_MAIN_KM2:
        return "main"
    return None


def cells_of(box):
    """The 0.02 degree cells (row, column) a grid-aligned rectangle covers."""
    k = 1.0 / GRID_DEG
    s, w, n, e = box
    return [(i, j) for i in range(round(s * k), round(n * k)) for j in range(round(w * k), round(e * k))]


def query(box, tier):
    classes = RG.MAIN if tier == "main" else RG.ALLOW
    s, w, n, e = box
    cls = "|".join(sorted(classes))
    return f'[out:json][timeout:60];way["highway"~"^({cls})$"]({s:.2f},{w:.2f},{n:.2f},{e:.2f});out body geom qt;'


# ---- the transport
def qgis_transport(url, body, timeout_s=TIMEOUT_S, max_bytes=MAX_BYTES, feedback=None):
    """POST `body` to `url` and return (HTTP status, bytes). https and the Overpass host only. The network cache is not used
    and nothing is retried. Raises FetchError (timeout, offline, too_big, cancel)."""
    from qgis.core import QgsBlockingNetworkRequest
    from qgis.PyQt.QtCore import QUrl
    from qgis.PyQt.QtNetwork import QNetworkRequest

    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname != HOST or u.username or u.password:
        raise FetchError("bad", "only https://" + HOST + " is allowed")
    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", USER_AGENT.encode())
    req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/x-www-form-urlencoded")
    req.setTransferTimeout(int(timeout_s * 1000))
    req.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
    req.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
    br = QgsBlockingNetworkRequest()
    state = {"big": False}

    def progress(got, total):
        if got > max_bytes or total > max_bytes:
            state["big"] = True
            br.abort()

    br.downloadProgress.connect(progress)
    err = br.post(req, body if isinstance(body, bytes) else body.encode("utf-8"), True, feedback)
    if feedback is not None and feedback.isCanceled():
        raise FetchError("cancel")
    if state["big"]:
        raise FetchError("too_big", "the answer is larger than the limit")
    reply = br.reply()
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    status = int(status) if status is not None else 0
    NoError = QgsBlockingNetworkRequest.ErrorCode.NoError
    if err == NoError:
        data = bytes(reply.content())
        if len(data) > max_bytes:
            raise FetchError("too_big", "the answer is larger than the limit")
        return status or 200, data
    if err == QgsBlockingNetworkRequest.ErrorCode.TimeoutError:
        raise FetchError("timeout")
    if err == QgsBlockingNetworkRequest.ErrorCode.ServerExceptionError and status:
        return status, bytes(reply.content())[:2000]
    raise FetchError("offline", br.errorMessage())


TRANSPORT = qgis_transport


# ---- the gate: one request at a time, spaced, with a back-off
class Gate:
    def __init__(self, clock=time.monotonic, sleep=time.sleep, gap_s=None, cap=None, backoff_s=None):
        self.clock, self.sleep = clock, sleep
        self.gap_s = GAP_S if gap_s is None else gap_s
        self.cap = SESSION_CAP if cap is None else cap
        self.backoff_s = BACKOFF_S if backoff_s is None else backoff_s
        self._lock = threading.Lock()
        self.count = 0
        self._last = None
        self._until = 0.0

    def blocked_for(self):
        """Seconds until a request is allowed again after a "busy" (0 when none)."""
        return max(0.0, self._until - self.clock())

    def acquire(self, cancel=None):
        """Wait for our turn. FetchError("busy") when the back-off or the cap says no; FetchError("cancel") when cancelled."""
        while not self._lock.acquire(timeout=0.2):
            if cancel is not None and cancel():
                raise FetchError("cancel")
        try:
            if self.count >= self.cap:
                raise FetchError("busy", "the limit of requests for this session is reached")
            if self.blocked_for() > 0:
                raise FetchError("busy", "waiting after a busy answer")
            if self._last is not None:
                while True:
                    wait = self._last + self.gap_s - self.clock()
                    if wait <= 0:
                        break
                    if cancel is not None and cancel():
                        raise FetchError("cancel")
                    self.sleep(min(wait, 0.25))
            self._last = self.clock()
            self.count += 1
        except BaseException:
            self._lock.release()
            raise

    def release(self, busy=False):
        if busy:
            self._until = self.clock() + self.backoff_s
        self._lock.release()


GATE = Gate()


def fetch(box, transport=None, feedback=None, gate=None):
    """The ways inside a grid-aligned rectangle: (ways, tier). One request, no retry. FetchError on any failure."""
    cancel = feedback.isCanceled if feedback is not None else None
    tier = tier_for(box) if box is not None else None
    if tier is None:
        raise FetchError("area", "the area is too large")
    send = transport or TRANSPORT
    body = ("data=" + urllib.parse.quote(query(box, tier), safe="")).encode()
    gate = gate or GATE
    gate.acquire(cancel)
    busy = False
    try:
        try:
            status, data = send(URL, body, timeout_s=TIMEOUT_S, max_bytes=MAX_BYTES, feedback=feedback)
        except FetchError as e:
            busy = e.kind == "busy"
            raise
        if status in (429, 502, 503, 504):
            busy = True
            raise FetchError("busy", f"HTTP {status}")
        if status != 200:
            raise FetchError("bad", f"HTTP {status}")
        if not isinstance(data, (bytes, bytearray)):
            raise FetchError("bad", "no data")
        if len(data) > MAX_BYTES:
            raise FetchError("too_big", "the answer is larger than the limit")
    finally:
        gate.release(busy)
    try:
        ways = RG.parse_overpass(bytes(data), box)
    except RG.RoadDataError as e:
        raise FetchError(e.kind if e.kind in KINDS else "bad", str(e)) from None
    return ways, tier


# ---- the memory
class RoadStore:
    """Ways in memory, with the grid cells they were asked for. Thread-safe. clear() forgets everything."""

    def __init__(self, max_ways=STORE_MAX_WAYS):
        self._lock = threading.RLock()
        self.max_ways = max_ways
        self._ways = {}
        self._bbox = {}
        self._cells = {}                    # (row, col) -> "all" | "main"
        self._boxes = collections.OrderedDict()     # box -> (way ids it brought, tier)
        self._refs = {}
        self._graphs = collections.OrderedDict()
        self.version = 0

    def __len__(self):
        with self._lock:
            return len(self._ways)

    def clear(self):
        with self._lock:
            self._ways.clear()
            self._bbox.clear()
            self._cells.clear()
            self._boxes.clear()
            self._refs.clear()
            self._graphs.clear()
            self.version += 1

    def missing(self, box):
        """The bounding box (grid-aligned) of the cells of `box` this store does not hold at the tier the box needs, or None
        when nothing is missing, or "area" when the box is too large."""
        tier = tier_for(box)
        if tier is None:
            return "area"
        with self._lock:
            miss = [c for c in cells_of(box) if not self._holds(c, tier)]
        if not miss:
            return None
        k = GRID_DEG
        return (min(i for i, _ in miss) * k, min(j for _, j in miss) * k, (max(i for i, _ in miss) + 1) * k, (max(j for _, j in miss) + 1) * k)

    def _holds(self, cell, tier):
        have = self._cells.get(cell)
        return have == "all" or (have == "main" and tier == "main")

    def tier_of(self, box):
        """"all" when every cell of the box was fetched with every class, else "main"."""
        with self._lock:
            return "all" if all(self._cells.get(c) == "all" for c in cells_of(box)) else "main"

    def add(self, box, ways, tier):
        with self._lock:
            ids = []
            for w in ways:
                wid = w[0]
                if wid not in self._ways:
                    self._ways[wid] = w
                    self._bbox[wid] = (min(w[3]), min(w[2]), max(w[3]), max(w[2]))
                self._refs[wid] = self._refs.get(wid, 0) + 1
                ids.append(wid)
            for c in cells_of(box):
                if self._cells.get(c) != "all":
                    self._cells[c] = tier
            old = self._boxes.pop(box, None)
            if old is not None:
                self._unref(old[0])
            self._boxes[box] = (ids, tier)
            while len(self._ways) > self.max_ways and len(self._boxes) > 1:
                b, (old_ids, _t) = self._boxes.popitem(last=False)
                self._unref(old_ids)
                for c in cells_of(b):
                    self._cells.pop(c, None)
            self._graphs.clear()
            self.version += 1

    def _unref(self, ids):
        for wid in ids:
            n = self._refs.get(wid, 0) - 1
            if n <= 0:
                self._refs.pop(wid, None)
                self._ways.pop(wid, None)
                self._bbox.pop(wid, None)
            else:
                self._refs[wid] = n

    def ways_in(self, box):
        s, w, n, e = box
        m = 0.005
        with self._lock:
            return [self._ways[i] for i, (a, b, c, d) in self._bbox.items() if c >= s - m and a <= n + m and d >= w - m and b <= e + m]

    def graph(self, box, cancel=None):
        """The RoadGraph of the store's ways in a rectangle (kept for the next call while the store is unchanged)."""
        with self._lock:
            key = (box, self.version)
            g = self._graphs.get(key)
            if g is not None:
                return g
            ways = self.ways_in(box)
            ver = self.version
        g = RG.build(ways, cancel)
        with self._lock:
            if ver == self.version:
                self._graphs[key] = g
                while len(self._graphs) > 2:
                    self._graphs.popitem(last=False)
        return g

    def ensure(self, box, transport=None, feedback=None, gate=None):
        """Make the store hold `box`: nothing is asked when it already does, otherwise one request for the missing cells.
        Returns the number of requests made (0 or 1). FetchError on failure."""
        miss = self.missing(box)
        if miss == "area":
            raise FetchError("area", "the area is too large")
        if miss is None:
            return 0
        ways, tier = fetch(miss, transport, feedback, gate)
        self.add(miss, ways, tier)
        return 1
