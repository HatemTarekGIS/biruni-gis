r"""Package R, the road data (fleet/roadfetch.py, fleet/roadcache.py): the rectangle that is asked for, what is sent (four numbers,
no track point), one request for an area and none for the same area again, only the missing cells of a neighbour, the area caps
and the main-roads tier, the failures (busy, timeout, HTML, too big, outside the box), the gate's spacing and back-off, the
User-Agent, https and the Overpass host only, nothing written to disk, and the cache of the matched line.

The network is never used: a guard makes any real request fail loudly.

Run:  engine\bin\python-qgis.bat tests\test_fleet_roadfetch.py
"""
import builtins
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.parse

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

import roads_synth as S  # noqa: E402

import qgis.core  # noqa: E402

from biruni.fleet import roadcache as RC  # noqa: E402
from biruni.fleet import roadfetch as RF  # noqa: E402
from biruni.fleet import roadgraph as RG  # noqa: E402
from biruni.fleet import roadmatch as RM  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402

FAILS = []
REAL_REQUESTS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


# ---- the guard: any real request fails loudly
def _guard(*a, **k):
    REAL_REQUESTS.append(a)
    raise AssertionError("a REAL network request was attempted in a test")


RF.TRANSPORT = _guard
for _name in ("post", "get", "head", "put"):
    try:
        setattr(qgis.core.QgsBlockingNetworkRequest, _name, _guard)
    except (TypeError, AttributeError):
        pass

work = tempfile.mkdtemp(prefix="biruni_roadfetch_")
try:
    g = S.Grid(20, 100.0)
    LON0, LAT0 = g.lon0, g.lat0

    # ---- the rectangle
    box = RF.request_box((LAT0 + 0.002, LON0 + 0.003, LAT0 + 0.016, LON0 + 0.019))
    k = 50.0
    check(all(abs(v * k - round(v * k)) < 1e-6 for v in box), f"the rectangle lies on the 0.02 degree grid {box}")
    s0, w0, n0, e0 = LAT0 + 0.002, LON0 + 0.003, LAT0 + 0.016, LON0 + 0.019
    check(box[0] < s0 - 0.0099 and box[1] < w0 - 0.0099 and box[2] > n0 + 0.0099 and box[3] > e0 + 0.0099, "it is at least 0.01 degree larger on every side")
    check(box[0] >= s0 - 0.0301 and box[1] >= w0 - 0.0301 and box[2] <= n0 + 0.0301 and box[3] <= e0 + 0.0301, "and at most 0.03 degree larger")
    gap_km = [(s0 - box[0]) * 110.57, (w0 - box[1]) * 111.32 * math.cos(math.radians(LAT0)), (box[2] - n0) * 110.57, (box[3] - e0) * 111.32 * math.cos(math.radians(LAT0))]
    check(all(1.0 <= v <= 3.4 for v in gap_km), f"every edge is 1.1 to 3.3 km from the nearest measured point ({[round(v, 2) for v in gap_km]})")
    check(RF.request_box(box) is not None and RF.request_box((1, 2)) is None and RF.request_box(None) is None
          and RF.request_box((float("nan"), 0, 1, 1)) is None and RF.request_box((50, 10, 40, 11)) is None and RF.request_box((0, 0, 99, 1)) is None,
          "a damaged box gives None")
    check(RF.request_box((-0.001, -0.001, 0.001, 0.001)) == (-0.02, -0.02, 0.02, 0.02), "a box over the equator and the meridian is rounded outwards")

    # ---- what is sent
    srv = S.FakeServer(g)
    track = [(LAT0 + 0.00537, LON0 + 0.0041), (LAT0 + 0.01103, LON0 + 0.0152)]      # the points of a trip
    tbox = RF.request_box((min(p[0] for p in track), min(p[1] for p in track), max(p[0] for p in track), max(p[1] for p in track)))
    store = RF.RoadStore()
    gate = RF.Gate(sleep=lambda s: None, gap_s=0.0)
    n = store.ensure(tbox, srv, gate=gate)
    call = srv.calls[0]
    nums = re.findall(r"-?\d+\.\d+", call["text"])
    check(n == 1 and len(srv.calls) == 1, "one request for a new area")
    check(call["url"] == "https://overpass-api.de/api/interpreter" and call["body"].startswith(b"data="),
          "a POST of data=... to the Overpass interpreter")
    check(len(nums) == 4 and all(abs(float(v) * 50 - round(float(v) * 50)) < 1e-6 for v in nums), f"the request holds four numbers, all on the 0.02 grid ({nums})")
    blob = call["body"].decode() + call["text"]
    leak = [str(round(x, 3)) for p in track for x in p]
    check(not any(t in blob for t in leak) and "0.00537" not in blob and "0.0041" not in blob, "no track coordinate is in the request")
    check("out body geom qt" in call["text"] and "[out:json]" in call["text"] and "residential" in call["text"] and "motorway" in call["text"],
          "the query asks for the geometry of all drivable classes")
    check("footway" not in call["text"] and "path" not in call["text"].replace("^(", ""), "and not for footways or paths")

    # ---- the same area again: nothing is asked
    n = store.ensure(tbox, srv, gate=gate)
    n2 = store.ensure(RF.request_box((LAT0 + 0.006, LON0 + 0.005, LAT0 + 0.010, LON0 + 0.012)), srv, gate=gate)
    check(n == 0 and n2 == 0 and len(srv.calls) == 1, "a second trip in the same area makes zero requests")
    gr = store.graph(tbox)
    check(gr.n_edges > 100 and store.graph(tbox) is gr, f"the graph of the store has {gr.n_edges} edges and is kept while the store is unchanged")

    # ---- a neighbour: only what is missing
    nb = RF.request_box((LAT0 + 0.010, LON0 + 0.030, LAT0 + 0.014, LON0 + 0.050))
    miss = store.missing(nb)
    n = store.ensure(nb, srv, gate=gate)
    check(n == 1 and len(srv.calls) == 2 and all(abs(a - b) < 1e-6 for a, b in zip(srv.calls[1]["box"], miss)), f"a neighbouring trip asks only for its missing cells {miss}")
    check(miss[3] - miss[1] < nb[3] - nb[1] + 1e-9 or miss == nb, "the second request is smaller than a whole new rectangle when part of it is held")
    cells_old = set(RF.cells_of(tbox))
    check(not set(RF.cells_of(miss)) & cells_old, "and none of the cells already held")

    # ---- the area caps and the main-roads tier
    big_box = RF.request_box((LAT0, LON0, LAT0 + 0.3, LON0 + 0.3))               # about 33 x 29 km: main roads only
    check(RF.area_km2(big_box) > 400 and RF.tier_for(big_box) == "main", f"{RF.area_km2(big_box):.0f} km2 is the main-roads tier")
    srv2 = S.FakeServer(g)
    st2 = RF.RoadStore()
    st2.ensure(big_box, srv2, gate=RF.Gate(sleep=lambda s: None, gap_s=0.0))
    q = srv2.calls[0]["text"]
    check("primary" in q and "tertiary_link" in q and "residential" not in q and "service" not in q and "track" not in q, "the main tier asks for motorway to tertiary and their links only")
    check(st2.tier_of(big_box) == "main" and st2.missing(big_box) is None, "the store knows the area holds main roads only")
    small_inside = RF.request_box((LAT0 + 0.01, LON0 + 0.01, LAT0 + 0.02, LON0 + 0.02))
    check(RF.tier_for(small_inside) == "all" and st2.missing(small_inside) is not None, "a small trip in that area still needs the minor roads")
    huge = RF.request_box((LAT0, LON0, LAT0 + 1.2, LON0 + 1.2))
    check(RF.tier_for(huge) is None, "above 10,000 km2 there is no tier")
    try:
        RF.fetch(huge, srv2, gate=RF.Gate(sleep=lambda s: None, gap_s=0.0))
        check(False, "a too large area raises")
    except RF.FetchError as e:
        check(e.kind == "area", "a too large area is refused as 'area' without any request")
    try:
        st2.ensure(huge, srv2)
        check(False, "ensure on a huge area raises")
    except RF.FetchError as e:
        check(e.kind == "area" and len(srv2.calls) == 1, "the store refuses it too")
    old = RF.AREA_MAIN_KM2
    RF.AREA_MAIN_KM2 = 0
    try:
        RF.fetch(big_box, srv2, gate=RF.Gate(sleep=lambda s: None, gap_s=0.0))
        check(False, "strict mode refuses a large area")
    except RF.FetchError as e:
        check(e.kind == "area", "with the main tier switched off (AREA_MAIN_KM2 = 0) a large area stays straight")
    finally:
        RF.AREA_MAIN_KM2 = old

    # ---- failures
    def fetch_with(transport, gate=None, b=tbox):
        try:
            RF.fetch(b, transport, gate=gate or RF.Gate(sleep=lambda s: None, gap_s=0.0))
            return None
        except RF.FetchError as e:
            return e.kind

    bad = S.FakeServer(g)
    bad.status, bad.raw = 429, b"too many requests"
    check(fetch_with(bad) == "busy", "HTTP 429 is busy")
    bad.status = 504
    check(fetch_with(bad) == "busy", "HTTP 504 is busy")
    bad.status = 502
    check(fetch_with(bad) == "busy", "HTTP 502 is busy")
    bad.status = 500
    check(fetch_with(bad) == "bad", "HTTP 500 is bad")
    bad.status, bad.raw = 200, b"<html><body>Overpass is busy</body></html>"
    check(fetch_with(bad) == "bad", "HTML instead of JSON is bad")
    bad.raw = json.dumps({"remark": "runtime error: Query timed out in \"query\" at line 1 after 61 seconds.", "elements": []}).encode()
    check(fetch_with(bad) == "timeout", "a timeout remark in a 200 answer is a timeout")
    bad.raw = b"x" * (RF.MAX_BYTES + 1)
    check(fetch_with(bad) == "too_big", "an oversize body is too big")
    many = {"elements": [{"type": "way", "id": i, "tags": {"highway": "residential"}, "nodes": [i * 2, i * 2 + 1],
                          "geometry": [{"lat": tbox[0] + 0.01, "lon": tbox[1] + 0.01}, {"lat": tbox[0] + 0.0101, "lon": tbox[1] + 0.0101}]} for i in range(70_000)]}
    bad.raw = json.dumps(many).encode()
    check(fetch_with(bad) == "too_big", "70,000 ways are too big")
    outside = {"elements": [{"type": "way", "id": 1, "tags": {"highway": "residential"}, "nodes": [1, 2],
                             "geometry": [{"lat": tbox[2] + 1.0, "lon": tbox[3] + 1.0}, {"lat": tbox[2] + 1.001, "lon": tbox[3] + 1.0}]}]}
    bad.raw = json.dumps(outside).encode()
    check(fetch_with(bad) == "bad", "ways far outside the rectangle are bad")
    bad.raw = None
    bad.error = RF.FetchError("timeout")
    check(fetch_with(bad) == "timeout", "a transport timeout is a timeout")
    bad.error = RF.FetchError("offline")
    check(fetch_with(bad) == "offline", "no connection is offline")
    bad.error = None
    check(fetch_with(S.FakeServer(g)) is None, "and a good answer is none of these")

    # ---- the gate
    clock = [1000.0]
    slept = []

    def fake_sleep(s):
        slept.append(s)
        clock[0] += s

    gt = RF.Gate(clock=lambda: clock[0], sleep=fake_sleep)
    srv3 = S.FakeServer(g)
    RF.fetch(tbox, srv3, gate=gt)
    check(not slept and gt.count == 1, "the first request goes at once")
    clock[0] += 3.0
    RF.fetch(tbox, srv3, gate=gt)
    check(abs(sum(slept) - 7.0) < 0.01 and gt.count == 2, f"the second waits until 10 s after the first ({sum(slept):.2f} s of waiting)")
    clock[0] += 60.0
    n0 = len(slept)
    RF.fetch(tbox, srv3, gate=gt)
    check(len(slept) == n0, "after a long quiet there is no wait")
    srv3.status, srv3.raw = 429, b""
    clock[0] += 20.0
    check(fetch_with(srv3, gt) == "busy" and len(srv3.calls) == 4, "a 429 reaches the transport once")
    calls = len(srv3.calls)
    clock[0] += 120.0
    check(fetch_with(srv3, gt) == "busy" and len(srv3.calls) == calls, "for the next 5 minutes nothing is sent at all")
    check(gt.blocked_for() > 100, f"the back-off has {gt.blocked_for():.0f} s left")
    clock[0] += 200.0
    srv3.status, srv3.raw = 200, None
    check(fetch_with(srv3, gt) is None and len(srv3.calls) == calls + 1, "after 5 minutes requests go again")
    gc = RF.Gate(clock=lambda: clock[0], sleep=fake_sleep, gap_s=0.0)
    ok = 0
    for _ in range(RF.SESSION_CAP):
        if fetch_with(srv3, gc) is None:
            ok += 1
    check(ok == RF.SESSION_CAP and fetch_with(srv3, gc) == "busy", f"at most {RF.SESSION_CAP} requests in a session, then busy")
    flag = {"c": False}
    gcan = RF.Gate(clock=lambda: clock[0], sleep=lambda s: flag.__setitem__("c", True))
    RF.fetch(tbox, srv3, gate=gcan)
    try:
        class Fb:
            def isCanceled(self):  # noqa: N802
                return flag["c"]

        RF.fetch(tbox, srv3, feedback=Fb(), gate=gcan)
        check(False, "a cancelled wait raises")
    except RF.FetchError as e:
        check(e.kind == "cancel", "cancelling while waiting for the gate stops the request")

    # ---- the real transport, with a fake QgsBlockingNetworkRequest: headers, cache, https and host only
    seen = {}

    class FakeReply:
        def __init__(self, status, data):
            self._s, self._d = status, data

        def attribute(self, _a):
            return self._s

        def content(self):
            return self._d

    class _Sig:
        def __init__(self):
            self.cb = None

        def connect(self, f):
            self.cb = f

    class FakeBlocking:
        ErrorCode = qgis.core.QgsBlockingNetworkRequest.ErrorCode
        mode = "ok"

        def __init__(self):
            self.downloadProgress = _Sig()
            self.aborted = False
            seen["inst"] = self

        def post(self, req, data, force=False, feedback=None):
            seen.update(req=req, data=bytes(data), force=force)
            self._r = FakeReply(0, b"")
            if FakeBlocking.mode == "big":
                self.downloadProgress.cb(RF.MAX_BYTES + 5, -1)
                return self.ErrorCode.NetworkError
            if FakeBlocking.mode == "timeout":
                return self.ErrorCode.TimeoutError
            if FakeBlocking.mode == "429":
                self._r = FakeReply(429, b"slow down")
                return self.ErrorCode.ServerExceptionError
            if FakeBlocking.mode == "down":
                return self.ErrorCode.NetworkError
            self._r = FakeReply(200, b'{"elements": []}')
            return self.ErrorCode.NoError

        def reply(self):
            return self._r

        def abort(self):
            self.aborted = True

        def errorMessage(self):  # noqa: N802
            return "no route to host"

    real = qgis.core.QgsBlockingNetworkRequest
    qgis.core.QgsBlockingNetworkRequest = FakeBlocking
    try:
        from qgis.PyQt.QtNetwork import QNetworkRequest as QNR

        status, data = RF.qgis_transport(RF.URL, b"data=x")
        rq = seen["req"]
        check(status == 200 and data == b'{"elements": []}', "the real transport returns the status and the bytes")
        check(seen["force"] is True and rq.attribute(QNR.Attribute.CacheLoadControlAttribute) == QNR.CacheLoadControl.AlwaysNetwork
              and rq.attribute(QNR.Attribute.CacheSaveControlAttribute) is False, "the request asks the network every time and forbids saving the reply in the cache")
        ua = bytes(rq.rawHeader(b"User-Agent")).decode()
        check(re.match(r"^BiruniGIS/[\d.]+ \(\+desktop GIS\)$", ua) is not None, f"the User-Agent is generic ({ua})")
        check(not any(w in ua.lower() for w in ("hatem", "tarek", "@", "windows", "c:\\")), "and holds no personal detail")
        check(rq.url().toString() == RF.URL and rq.transferTimeout() == RF.TIMEOUT_S * 1000, "https URL and a transfer timeout of 75 s")
        for u in ("http://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass-api.de.evil.example/x",
                  "https://user@evil.example/", "https://evil.example/@overpass-api.de", "ftp://overpass-api.de/", "file:///C:/x"):
            try:
                RF.qgis_transport(u, b"x")
                check(False, f"{u} is refused")
            except RF.FetchError as e:
                check(e.kind == "bad", f"{u} is refused")
        FakeBlocking.mode = "429"
        check(RF.qgis_transport(RF.URL, b"x")[0] == 429, "a server answer with an HTTP status is passed on")
        FakeBlocking.mode = "timeout"
        try:
            RF.qgis_transport(RF.URL, b"x")
        except RF.FetchError as e:
            check(e.kind == "timeout", "a timeout is a timeout")
        FakeBlocking.mode = "down"
        try:
            RF.qgis_transport(RF.URL, b"x")
        except RF.FetchError as e:
            check(e.kind == "offline", "no connection is offline")
        FakeBlocking.mode = "big"
        try:
            RF.qgis_transport(RF.URL, b"x")
        except RF.FetchError as e:
            check(e.kind == "too_big" and seen["inst"].aborted, "an answer past the limit is aborted while it comes")
    finally:
        qgis.core.QgsBlockingNetworkRequest = real
    check(not REAL_REQUESTS, "no real network request was made by this test so far")

    # ---- nothing of the road data is written to disk
    writes = []
    orig_open, orig_replace, orig_makedirs, orig_mkdir = builtins.open, os.replace, os.makedirs, os.mkdir

    def spy_open(f, mode="r", *a, **kw):
        if isinstance(mode, str) and any(c in mode for c in "wax+"):
            writes.append(("open", str(f)))
        return orig_open(f, mode, *a, **kw)

    def spy_replace(a, b):
        writes.append(("replace", str(b)))
        return orig_replace(a, b)

    def spy_mkdirs(p, *a, **kw):
        writes.append(("makedirs", str(p)))
        return orig_makedirs(p, *a, **kw)

    builtins.open, os.replace, os.makedirs = spy_open, spy_replace, spy_mkdirs
    try:
        ss = S.FakeServer(g)
        st = RF.RoadStore()
        st.ensure(tbox, ss, gate=RF.Gate(sleep=lambda s: None, gap_s=0.0))
        gg = st.graph(tbox)
        recs = S.records(g, S.walk([(100, 0), (1000, 0), (1000, 800)], 60.0, 6.0, 5))
        trip = T.build_day(recs)["trips"][0]
        mm = RM.match_trip(gg, trip)
        st.clear()
    finally:
        builtins.open, os.replace, os.makedirs = orig_open, orig_replace, orig_makedirs
    check(mm["summary"]["grade"] == "road" and not writes, f"fetching, building the graph, matching and clearing wrote nothing to disk ({writes})")
    check(len(st) == 0 and st.missing(tbox) is not None, "clear() empties the store")
    srcs = ""
    for name in ("roadfetch.py", "roadgraph.py", "roadmatch.py"):
        with open(os.path.join(ROOT, "app", "plugins", "biruni", "fleet", name), encoding="utf-8") as fh:
            srcs += fh.read()
    check(not re.search(r"\bopen\(|\.write\(|tempfile|os\.makedirs|shutil|NamedTemporary|mkstemp", srcs), "the three modules that touch road data have no file code in them")
    small = RF.RoadStore(max_ways=35)
    ws = RG.parse_overpass(g.body(), g.box())
    b1, b2 = (29.98, 30.98, 30.02, 31.02), (30.02, 30.98, 30.06, 31.02)
    small.add(b1, ws[:30], "all")
    check(len(small) == 30 and small.missing(b1) is None, "a rectangle just added is held")
    small.add(b2, ws[30:], "all")
    check(len(small) == 12 and small.missing(b1) is not None and small.missing(b2) is None, "past the cap of ways the oldest rectangle goes first")

    # ---- the cache of the matched line
    folder = os.path.join(work, "photos")
    os.makedirs(folder)
    before = set()
    for r_, d_, f_ in os.walk(folder):
        before.add(r_)
    key = RM.trip_key(trip)
    day = RC.utc_day(trip["t0"])
    dev = "dev-aaaa-0001"
    entry = {"t0": trip["t0"], "tier": "all", "summary": mm["summary"], "parts": mm["parts"]}
    check(RC.put(folder, dev, day, key, entry) is True, "a matched line is kept")
    p = os.path.join(folder, "fleet", "roadmatch", day, dev + ".json")
    check(os.path.isfile(p), f"in fleet/roadmatch/<UTC day>/<device>.json")
    with open(p, encoding="utf-8") as fh:
        doc = json.load(fh)
    check(doc["v"] == 1 and doc["attribution"] == "© OpenStreetMap contributors" and key in doc["trips"], "the file carries the attribution")
    got = RC.get(folder, dev, day, key)
    check(got is not None and got["summary"] == mm["summary"] and len(got["parts"]) == len(mm["parts"]), "and it is read back")
    check(RC.get(folder, dev, day, "0" * 24) is None and RC.get(folder, "../x", day, key) is None and RC.get(folder, dev, "2026-1-1", key) is None
          and RC.get("", dev, day, key) is None and RC.get(folder, None, day, key) is None, "an unknown key, a bad device, a bad day and no folder give None")
    check(RC.put(folder, "../../evil", day, key, entry) is False and RC.put(folder, dev, day, "../k", entry) is False, "a device or key that is not plain is not written")
    leftovers = [f for r_, d_, fs in os.walk(os.path.join(folder, "fleet", "roadmatch")) for f in fs if f != dev + ".json"]
    check(not leftovers, "no temporary file stays behind")
    outside = [r_ for r_, d_, fs in os.walk(folder) if not os.path.relpath(r_, folder).replace("\\", "/").startswith("fleet")]
    check(outside == [folder], "nothing is written outside fleet/roadmatch")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("{ not json")
    check(RC.get(folder, dev, day, key) is None, "a damaged file is as if there were none")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"v": 1, "trips": {key: {"summary": {"straight_m": "x"}, "parts": 5}, "zz": 1}}))
    check(RC.get(folder, dev, day, key) is None, "a damaged entry is dropped")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"v": 1, "trips": {key: {"summary": mm["summary"], "tier": "all", "parts": [{"k": "r", "seg": 0, "ix": [0, 1, 2], "c": [[31.0, 30.0], [float("nan"), 30.0]], "cut": [0, 1, 1]}]}}}))
    check(RC.get(folder, dev, day, key) is None, "a NaN vertex or a cut list that does not fit is dropped")
    os.remove(p)
    with open(p, "wb") as fh:
        fh.write(b" " * (RC.MAX_FILE_BYTES + 10))
    check(RC.get(folder, dev, day, key) is None, "a file above 2 MB is not read")
    os.remove(p)
    for i in range(80):                                    # 64 trips a file
        e = dict(entry, t0=1_000 + i)
        RC.put(folder, dev, day, f"{i:024x}", e)
    es = RC.entries_of_day(folder, dev, day)
    check(len(es) == 64 and f"{79:024x}" in es and f"{0:024x}" not in es, f"at most 64 trips a file, the oldest go first ({len(es)})")
    long_line = [(31.0 + i * 0.00002, 30.0 + 0.000001 * (i % 3)) for i in range(30_000)]          # 30,000 vertices, a vertex per 2 m
    big_entry = {"t0": 10_000_000, "tier": "all", "summary": mm["summary"],
                 "parts": [{"k": "r", "seg": 0, "ix": [0, 1], "c": long_line[:2000] * 1, "cut": [0, 1999]}]}
    big_entry["parts"][0]["c"] = long_line[:2000]
    many_parts = dict(big_entry, parts=[dict(big_entry["parts"][0], seg=i, c=long_line[i * 1500:(i + 1) * 1500], cut=[0, 1499]) for i in range(20)])
    ok = RC.put(folder, dev, day, "a" * 24, many_parts)
    got = RC.get(folder, dev, day, "a" * 24)
    nv = sum(len(q["c"]) for q in got["parts"]) if got else 0
    check(ok and got is not None and nv <= RC.MAX_VERTICES, f"30,000 vertices are simplified to {nv} (limit {RC.MAX_VERTICES})")
    check(all(q["cut"][0] == 0 and q["cut"][-1] == len(q["c"]) - 1 for q in got["parts"]), "and the vertices the points sit on are kept")

    # ---- retention
    folder2 = os.path.join(work, "photos2")
    r_ = RC.root(folder2)
    for d_ in ("2026-01-01", "2026-06-01", "2026-12-17", "2026-12-18"):
        os.makedirs(os.path.join(r_, d_), exist_ok=True)
        with open(os.path.join(r_, d_, dev + ".json"), "w", encoding="utf-8") as fh:
            fh.write("x" * 1000)
    now = time.mktime((2026, 12, 18, 12, 0, 0, 0, 0, 0))
    n = RC.purge(folder2, 30, now=now)
    days = sorted(os.listdir(r_))
    check(days == ["2026-12-17", "2026-12-18"] and n == 2, f"the purge honours keep_days: days left {days}")
    n = RC.purge(folder2, 30, max_total=1500, now=now)
    days = sorted(os.listdir(r_))
    check(n == 1 and days == ["2026-12-18"], f"and the total size cap removes the oldest days first ({days})")
    check(RC.purge("", 30) == 0 and RC.purge(os.path.join(work, "none"), 30) == 0, "a missing folder is nothing to purge")
    check(not REAL_REQUESTS, "no real network request was made by this test")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("\n%d failed" % len(FAILS) if FAILS else "\nALL PASS", flush=True)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
