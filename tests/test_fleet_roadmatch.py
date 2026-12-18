r"""Package R, the map matcher (fleet/roadgraph.py and fleet/roadmatch.py), pure Python on synthetic grids of streets:
a known staircase and L-shaped drive with noise, an off-road stretch, one-way streets, a bridge without a junction, chains
of two points, the detour and speed checks, a time limit, hostile numbers, and how long a graph and a trip take.

All the road data here is made by tests/roads_synth.py. No network is used.

Run:  engine\bin\python-qgis.bat tests\test_fleet_roadmatch.py
"""
import json
import math
import os
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(1, os.path.join(ROOT, "app", "python"))
sys.path.insert(2, os.path.dirname(os.path.abspath(__file__)))

import roads_synth as S  # noqa: E402

import biruni  # noqa: E402
from biruni.fleet import roadgraph as RG  # noqa: E402
from biruni.fleet import roadmatch as RM  # noqa: E402
from biruni.fleet import trips as T  # noqa: E402

FAILS = []
T0 = 1_800_000_000_000


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def trip_of(grid, pts_m, every_s=6, acc=6.0, st="m"):
    recs = S.records(grid, pts_m, every_s=every_s, acc=acc)
    for r in recs:
        r["st"] = st
    day = T.build_day(recs)
    assert day["trips"], "the synthetic drive makes a trip"
    return day["trips"][0]


def dist_to_polyline(grid, pt_lonlat, verts_m):
    """Metres from a (lon, lat) to a polyline given in (east, north) metres."""
    x = (pt_lonlat[0] - grid.lon0) * grid.kx
    y = (pt_lonlat[1] - grid.lat0) * S.KY
    best = 1e18
    for (x0, y0), (x1, y1) in zip(verts_m, verts_m[1:]):
        dx, dy = x1 - x0, y1 - y0
        ll = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / ll)) if ll else 0.0
        best = min(best, math.hypot(x - (x0 + t * dx), y - (y0 + t * dy)))
    return best


def road_coords(match):
    return [c for q in match["parts"] if q["k"] == "r" for c in q["c"]]


print("biruni from", biruni.__file__, flush=True)
check(os.path.abspath(biruni.__file__).startswith(os.path.abspath(os.path.join(ROOT, "app", "plugins"))),
      "the plugin under test is this checkout's")

# ---- the data: parsing
g = S.Grid(20, 100.0)
ways = g.ways()
check(len(ways) == 42 and all(len(w) == 6 and w[4] == "B" for w in ways), "a grid of 21 + 21 streets is read; two ways both ways")
check(RG.oneway_code({"oneway": "yes"}) == "F" and RG.oneway_code({"oneway": "-1"}) == "T" and RG.oneway_code({"oneway": "no"}) == "B"
      and RG.oneway_code({"junction": "roundabout"}) == "F" and RG.oneway_code({"junction": "roundabout", "oneway": "no"}) == "B"
      and RG.oneway_code({}, "motorway") == "F" and RG.oneway_code({"oneway": "no"}, "motorway") == "B" and RG.oneway_code({}, "residential") == "B",
      "oneway tags: yes, -1, no, roundabouts and motorways")
graph = g.graph()
check(graph.n_edges == 42 * 20 and graph.n_nodes == 21 * 21, f"every crossing is a junction: {graph.n_edges} edges, {graph.n_nodes} nodes")

# ---- a staircase: east 100, north 100, ... one point just after each corner, 8 m of noise
stairs = [(0.0, 0.0)]
for k in range(10):
    stairs += [(stairs[-1][0] + 100.0, stairs[-1][1]), (stairs[-1][0] + 100.0, stairs[-1][1] + 100.0)]
truth_len = 100.0 * (len(stairs) - 1)
import random  # noqa: E402

_rnd = random.Random(3)
pts = []
for k, (x, y) in enumerate(stairs[:-1]):
    nx, ny = stairs[k + 1]
    ux, uy = (nx - x) / 100.0, (ny - y) / 100.0
    pts.append((x + 20.0 * ux + _rnd.gauss(0, 8.0), y + 20.0 * uy + _rnd.gauss(0, 8.0)))
trip = trip_of(g, pts)
match = RM.match_trip(graph, trip)
sm = match["summary"]
check(sm["grade"] == "road" and sm["share"] >= 0.99, f"the staircase is drawn on the roads: {sm}")
check(abs(sm["road_m"] - truth_len) <= 0.05 * truth_len + 40, f"road length {sm['road_m']} m is near the true {truth_len:.0f} m (within the first and last 20 m)")
check(sm["straight_m"] < 0.85 * sm["road_m"], f"the straight length {sm['straight_m']} m is clearly lower than the road one")
check(abs(sm["straight_m"] - trip["dist_m"]) < 1.0, "the straight length is the trip's own distance")
rc = road_coords(match)
worst = max(dist_to_polyline(g, c, stairs) for c in rc)
check(worst < 3.0, f"every vertex of the drawn line is on the true route (worst {worst:.2f} m)")
corners = [stairs[i] for i in range(1, len(stairs) - 1)]
miss = max(min(math.hypot((c[0] - g.lon0) * g.kx - cx, (c[1] - g.lat0) * S.KY - cy) for c in rc) for cx, cy in corners)
check(miss < 3.0, f"the line goes through every corner of the route (worst {miss:.2f} m)")

# ---- an L-shaped drive with a point every 60 m
ell = S.walk([(0, 0), (1000, 0), (1000, 1000)], 60.0, 8.0, 2)
trip = trip_of(g, ell)
m2 = RM.match_trip(graph, trip)
check(m2["summary"]["grade"] == "road" and abs(m2["summary"]["road_m"] - 2000.0) <= 0.02 * 2000.0 + 20,
      f"L-shaped drive: road length {m2['summary']['road_m']} m, true 2000 m (2 %)")

# ---- an off-road stretch: 5 points 250 m from any street, then back on the street
a = S.walk([(0, 0), (600, 0)], 60.0, 5.0, 4)
off = [(640.0 + 60 * i, -250.0) for i in range(5)]
b = S.walk([(1000, 0), (1600, 0)], 60.0, 5.0, 5)
trip = trip_of(g, a + off + b)
m3 = RM.match_trip(graph, trip)
kinds = [q["k"] for q in m3["parts"]]
check(kinds == ["r", "s", "r"], f"parts: roads, straight, roads ({kinds})")
on_road = sum(h[0] for h in m3["hops"] if h[2] is not None)
expect = on_road / sum(h[0] for h in m3["hops"])
check(abs(m3["summary"]["share"] - round(expect, 3)) < 0.002 and 0.5 < m3["summary"]["share"] < 0.7,
      f"the share of the trip on roads is {m3['summary']['share']}, as counted by hand ({expect:.3f})")
s_part = m3["parts"][1]
check(len(s_part["c"]) >= 7 and s_part["ix"] == [len(a) - 1, len(a) + len(off)], f"the straight part runs between the two matched pieces ({s_part['ix']}, {len(a)} + {len(off)})")
check(m3["summary"]["grade"] in ("road", "partly") and m3["summary"]["road_m"] > m3["summary"]["straight_m"] * 0.97,
      "the road length stays comparable to the straight one over the same hops")

# ---- one-way streets
g1 = S.Grid(10, 100.0)
for tag, label in (("yes", "northbound"), (None, "two-way")):
    gg = g1.graph(oneway={("v", 2): "yes"} if tag else None)
    a_ = RG.Cand(gg.near(*g1.lonlat(200, 150), 30, 1)[0].edge, 0, 0, 0, 0)
    ca = gg.near(*g1.lonlat(200, 150), 30, 1)[0]
    cb = gg.near(*g1.lonlat(200, 50), 30, 1)[0]
    tree = gg.routes(ca, 2000, 4000)
    ln, line = gg.path(ca, cb, tree)
    if tag:
        check(ln is not None and 480 <= ln <= 520, f"{label}: from y=150 down to y=50 the way goes round the block ({ln} m)")
        check(max(abs(c[0] - g1.lon0) * g1.kx for c in line) > 90 and any(abs((c[1] - g1.lat0) * S.KY - 200) < 1 for c in line),
              "the round-the-block line really leaves the one-way street")
    else:
        check(ln is not None and 99 <= ln <= 101, f"{label}: straight through, {ln} m")
# a trip that drives south on a northbound street: the wrong-way hops are not drawn through it
southbound = [(200.0 + (i % 2) * 2, 500.0 - 60.0 * i) for i in range(9)]
gt = g1.graph(oneway={("v", 2): "yes"})
trip = trip_of(g1, southbound)
mw = RM.match_trip(gt, trip)
mf = RM.match_trip(g1.graph(), trip)
check(mf["summary"]["grade"] == "road" and mw["summary"]["share"] < 0.5 and mw["summary"]["grade"] == "none",
      f"against a one-way tag the trip stays straight (share {mw['summary']['share']}); without the tag it is on the road ({mf['summary']['share']})")

# ---- a bridge: two ways that cross without a shared node
els = [g1.way(1, [(5, j) for j in range(11)], {"highway": "primary"}), g1.way(2, [(i, 5) for i in range(11)], {"highway": "primary"})]
els[1]["nodes"] = [9000 + i for i in range(11)]            # nothing in common with the first way, not even the crossing
doc = {"elements": els}
bg = RG.build(RG.parse_overpass(json.dumps(doc).encode(), g1.box()))
pa, pb = bg.near(*g1.lonlat(300, 500), 20, 1)[0], bg.near(*g1.lonlat(500, 300), 20, 1)[0]
tr_ = bg.routes(pa, 3000, 4000)
check(bg.cost(pa, pb, tr_)[0] is None, "a bridge shares no node, so no route turns from one way to the other")
els[1]["nodes"][5] = els[0]["nodes"][5]
bg2 = RG.build(RG.parse_overpass(json.dumps({"elements": els}).encode(), g1.box()))
pa, pb = bg2.near(*g1.lonlat(300, 500), 20, 1)[0], bg2.near(*g1.lonlat(500, 300), 20, 1)[0]
ln, _ = bg2.cost(pa, pb, bg2.routes(pa, 3000, 4000))
check(ln is not None and 390 <= ln <= 410, f"with a shared node the same two places are 400 m apart ({ln})")

# ---- a chain of two points is not trusted, three are
two = trip_of(g, [(10.0, 3.0), (70.0, 4.0)])
m_two = RM.match_trip(graph, two)
check(m_two["summary"]["share"] == 0 and all(q["k"] == "s" for q in m_two["parts"]), "a chain of 2 matched points stays a straight line")
three = trip_of(g, [(10.0, 3.0), (70.0, 4.0), (130.0, 3.0)])
m_three = RM.match_trip(graph, three)
check(m_three["summary"]["share"] > 0.95 and any(q["k"] == "r" for q in m_three["parts"]), "a chain of 3 is drawn on the road")

# ---- check 3 (detour) and check 4 (speed) each reject a planted case
stair_trip = trip_of(g, pts)
check(RM.match_trip(graph, stair_trip)["summary"]["grade"] == "road", "the staircase passes with the default detour factor")
ladder = S.Grid(20, 100.0)
lg = ladder.graph(skip={("v", j) for j in range(2, 21) if j != 3})        # two streets side by side, joined only at x = 100 and x = 300
hop_pts = [(120.0, 2.0), (160.0, 3.0), (200.0, 2.0), (200.0, 98.0), (240.0, 99.0), (280.0, 98.0)]
ladder_trip = trip_of(ladder, hop_pts, every_s=20)
m_det = RM.match_trip(lg, ladder_trip)
print("   detour planted:", m_det["summary"], [q["k"] for q in m_det["parts"]], flush=True)
check([q["k"] for q in m_det["parts"]] == ["r", "s", "r"] and 0.3 < m_det["summary"]["share"] < 0.9,
      "a hop of 96 m whose road is 300 m long is left straight, the two pieces around it are drawn (check 3)")
m_det2 = RM.match_trip(lg, ladder_trip, params={"detour": 5.0})
check([q["k"] for q in m_det2["parts"]] == ["r"] and m_det2["summary"]["road_m"] > m_det["summary"]["road_m"] + 150,
      "with the detour check loosened the same hop is drawn on the road (so it was check 3 that stopped it)")
m_det3 = RM.match_trip(lg, ladder_trip, params={"detour": 5.0, "max_speed": 10.0})
check(not any(q["k"] == "r" and len(q["ix"]) == 6 for q in m_det3["parts"]), "and a lower top speed (check 4) stops it again")
fast = trip_of(g, S.walk([(0, 0), (1000, 0), (1000, 1000)], 60.0, 5.0, 6), every_s=1)     # 60 m every second: 60 m/s
mfast = RM.match_trip(graph, fast)
check(fast["dist_m"] > 1000 and mfast["summary"]["grade"] == "none", f"60 m/s between two fixes is not drawn on a road (check 4): {mfast['summary']}")
slow_ok = RM.match_trip(graph, trip_of(g, S.walk([(0, 0), (1000, 0), (1000, 1000)], 60.0, 5.0, 6), every_s=5))
check(slow_ok["summary"]["grade"] == "road", "the same drive at 12 m/s is drawn on the road")

# ---- a gap is never matched across; the segments are matched one by one
gap_recs = S.records(g, S.walk([(0, 0), (600, 0)], 60.0, 5.0, 7)) + S.records(g, S.walk([(800, 0), (1400, 0)], 60.0, 5.0, 8), t0=T0 + 10 * 60_000 + 11 * 6000)
for r in gap_recs:
    r["st"] = "m"
dg = T.build_day(sorted(gap_recs, key=lambda r: r["t"]))
tg = dg["trips"][0]
check(any(s["kind"] == "gap" for s in tg["segments"]), "the drive has a gap in it")
mg = RM.match_trip(graph, tg)
check({q["seg"] for q in mg["parts"]} <= {i for i, s in enumerate(tg["segments"]) if s["kind"] == "rec"}, "no part belongs to a gap segment")
check(tg["dist_m"] > 0 and abs(mg["summary"]["straight_m"] - tg["dist_m"]) < 1.0, "both lengths cover the counted hops only (the gap is in neither)")

# ---- the cache key, and what a replay gets from the match
k1 = RM.trip_key(stair_trip)
check(k1 == RM.trip_key(stair_trip) and k1 != RM.trip_key(trip_of(g, pts[:-1])) and len(k1) == 24, "a trip key is stable and changes with the points")
check(RM.trip_key(stair_trip, {"sigma_min": 9.0}) != k1, "a changed tuning is a different key")
ms_ = RM.match_trip(graph, stair_trip)
rp = RM.RoadPaths(stair_trip, ms_)
seg0 = stair_trip["segments"][0]
mid = (seg0["ts"][3] + seg0["ts"][4]) // 2
got = rp.at(mid)
check(got is not None and dist_to_polyline(g, (got[1], got[0]), stairs) < 3.0, "a moment between two fixes is on the road")
check(rp.at(seg0["ts"][0] - 100000) is None and rp.at(seg0["ts"][-1] + 100000) is None, "a moment outside the trip has no place")
prev_t = None
dd = []
for t in range(seg0["ts"][0], seg0["ts"][-1], 1000):
    q = rp.at(t)
    if q is not None and prev_t is not None:
        dd.append(math.hypot((q[1] - prev_t[1]) * g.kx, (q[0] - prev_t[0]) * S.KY))
    prev_t = q
check(dd and max(dd) < 60.0, f"the replayed place moves smoothly along the road (largest step {max(dd):.1f} m per second)")
ps = RM.PathSet([(stair_trip, ms_)])
check(len(ps) == 1 and ps.at(mid) is not None and ps.at(0) is None, "a set of paths answers for the moments of its trips")

# ---- the deadline, and sizes
big = S.Grid(40, 100.0)
t_b = time.perf_counter()
bgraph = big.graph()
build_s = time.perf_counter() - t_b
snake = []
for r in range(1, 12, 2):
    row = [(0.0, 100.0 * r), (3900.0, 100.0 * r)]
    snake += S.walk(row if (r // 2) % 2 == 0 else row[::-1], 52.0, 6.0, 10 + r)
snake = snake[:300]
trip300 = trip_of(big, snake, every_s=6)
t_m = time.perf_counter()
m300 = RM.match_trip(bgraph, trip300)
t300 = time.perf_counter() - t_m
check(len(trip300["segments"][0]["coords"]) >= 280 and t300 < 5.0, f"a 300-point trip on a 40 x 40 grid takes {t300:.2f} s (limit 5 s)")
check(m300["summary"]["grade"] in ("road", "partly") and not m300["aborted"], f"... and is drawn on the roads: {m300['summary']}")
print(f"MEASURED small grid (40x40 blocks, {bgraph.n_edges} edges) build {build_s:.2f} s; 300-point trip {t300:.2f} s", flush=True)
t_m = time.perf_counter()
m_cut = RM.match_trip(bgraph, trip300, deadline_s=0.0)
check(m_cut["aborted"] and m_cut["summary"]["grade"] == "none" and m_cut["parts"] and all(q["k"] == "s" for q in m_cut["parts"])
      and abs(m_cut["summary"]["straight_m"] - trip300["dist_m"]) < 1.0, "a deadline that has passed leaves the trip straight and says so")
cancelled = RM.match_trip(bgraph, trip300, cancel=lambda: True)
check(cancelled["aborted"] and cancelled["summary"]["grade"] == "none", "a cancelled match is straight")

# ---- a city-sized graph: tens of thousands of ways
n_city = 130
cg = S.Grid(n_city, 70.0)
elements = []
wid = 1
for i in range(n_city + 1):                    # every side of every block is a way of its own
    for j in range(n_city):
        elements.append(cg.way(wid, [(i, j), (i, j + 1)], {"highway": "residential"}))
        wid += 1
for j in range(n_city + 1):
    for i in range(n_city):
        elements.append(cg.way(wid, [(i, j), (i + 1, j)], {"highway": "residential" if (i + j) % 7 else "tertiary", "oneway": "no"}))
        wid += 1
body = json.dumps({"elements": elements}).encode()
t_b = time.perf_counter()
cw = RG.parse_overpass(body, cg.box())
parse_s = time.perf_counter() - t_b
t_b = time.perf_counter()
cgraph = RG.build(cw)
cbuild_s = time.perf_counter() - t_b
check(len(cw) == 2 * n_city * (n_city + 1) and cgraph.n_edges == len(cw), f"a city: {len(cw)} ways, {cgraph.n_edges} edges")
print(f"MEASURED city graph ({len(cw)} ways, {len(cw) * 2} vertices): parse {parse_s:.2f} s, build {cbuild_s:.2f} s", flush=True)
check(parse_s + cbuild_s < 8.0, f"parse and build of {len(cw)} ways take {parse_s + cbuild_s:.1f} s (limit 8 s here; the plan's estimate is 3 s)")
rnd_pts = S.walk([(0, 0), (5950, 0), (5950, 3500), (700, 3500)], 55.0, 6.0, 33)      # along the streets: multiples of 70 m
city_trip = trip_of(cg, rnd_pts, every_s=6)
t_m = time.perf_counter()
mc = RM.match_trip(cgraph, city_trip)
tc = time.perf_counter() - t_m
print(f"MEASURED city trip of {len(city_trip['segments'][0]['coords'])} points: {tc:.2f} s; {mc['summary']}", flush=True)
check(tc < 10.0 and mc["summary"]["grade"] == "road" and not mc["aborted"] and abs(mc["summary"]["road_m"] - 14800.0) < 0.04 * 14800.0 + 60, f"a city trip of {len(city_trip['segments'][0]['coords'])} points in {tc:.1f} s is on the roads")
day_pts = []
for lap in range(6):
    y = 490 + 280 * lap
    day_pts += S.walk([(0, 0), (4970, 0), (4970, y), (0, y), (0, 0)], 55.0, 6.0, 40 + lap)
t_m = time.perf_counter()
day_trip = trip_of(cg, day_pts[:1500], every_s=6)
mday = RM.match_trip(cgraph, day_trip)
tday = time.perf_counter() - t_m
print(f"MEASURED a day-sized trip of {len(day_trip['segments'][0]['coords'])} points: {tday:.2f} s; {mday['summary']} aborted={mday['aborted']}", flush=True)
check(tday < 25.0 and not mday["aborted"], f"1,500 points in {tday:.1f} s (the plan's budget for a vehicle-day is 20 s)")
t_m = time.perf_counter()
m_cut2 = RM.match_trip(cgraph, day_trip, deadline_s=0.02)
el = time.perf_counter() - t_m
check(m_cut2["aborted"] and el < 1.0 and abs(m_cut2["summary"]["straight_m"] - day_trip["dist_m"]) < 1.0,
      f"a deadline of 20 ms stops a day-sized trip at once ({el:.2f} s) and both lengths still cover the same hops")

# ---- the worst case for speed: streets only 30 m apart, so every point has six candidates
dense = S.Grid(110, 30.0)
t_b = time.perf_counter()
dgraph = dense.graph()
dbuild = time.perf_counter() - t_b
dpts = []
for r in range(0, 20):
    row = [(0.0, 30.0 * (2 + 4 * r)), (3240.0, 30.0 * (2 + 4 * r))]
    dpts += S.walk(row if r % 2 == 0 else row[::-1], 40.0, 8.0, 70 + r)
dpts = dpts[:1500]
dtrip = trip_of(dense, dpts, every_s=6, acc=10.0)
t_m = time.perf_counter()
mdense = RM.match_trip(dgraph, dtrip)
tdense = time.perf_counter() - t_m
print(f"MEASURED dense grid (30 m blocks, {dgraph.n_edges} edges): build {dbuild:.2f} s; {len(dtrip['segments'][0]['coords'])} points {tdense:.2f} s; {mdense['summary']}", flush=True)
check(tdense < 20.0 and not mdense["aborted"], f"1,500 points among streets 30 m apart take {tdense:.1f} s, inside the 20 s limit")

# ---- sparse fixes (one every 40 s, 600 m apart) on a dense street net: the searches are long
sp = []
for r in range(0, 10):
    row = [(0.0, 30.0 * (2 + 8 * r)), (3240.0, 30.0 * (2 + 8 * r))]
    sp += S.walk(row if r % 2 == 0 else row[::-1], 600.0, 8.0, 90 + r)
sparse_trip = trip_of(dense, sp, every_s=40, acc=10.0)
t_m = time.perf_counter()
msp = RM.match_trip(dgraph, sparse_trip)
tsp = time.perf_counter() - t_m
print(f"MEASURED sparse fixes on the dense net: {len(sparse_trip['segments'][0]['coords'])} points {tsp:.2f} s; {msp['summary']} aborted={msp['aborted']}", flush=True)
check(tsp < 20.0, f"{len(sparse_trip['segments'][0]['coords'])} fixes 600 m apart on a dense net take {tsp:.1f} s")

# ---- hostile input never raises
hostile = [
    [], [None], [(1, 2)], [(float("nan"), 30.0, 1, 5.0)] * 5, [(31.0, float("inf"), 1, 5.0)] * 4, [(1e9, 1e9, 1, 1)] * 4,
    [(31.0, 30.0, None, None)] * 6, [(31.0 + i * 1e-4, 30.0, 1000 * i, "x") for i in range(5)],
    [(31.0 + i * 1e-4, 30.0, 5000 - 1000 * i, -5.0) for i in range(5)], [("a", "b", "c", "d")] * 3,
    [(31.0 + 1e-4 * i, 30.0, 10 ** 15, 1e300) for i in range(4)], [(31.0, 30.0, 0, 0)] * 50,
]
ok = True
for h in hostile:
    try:
        r = RM.match_points(graph, h)
        assert isinstance(r["parts"], list)
    except Exception as e:  # noqa: BLE001
        ok = False
        print("   raised on", str(h)[:60], type(e).__name__, e, flush=True)
check(ok, "match_points takes NaN, None, huge and empty numbers without raising")
ok = True
for t in (None, {}, {"segments": None}, {"segments": [None, 5, {"kind": "rec"}, {"kind": "rec", "coords": [(1, 2)]}]},
          {"segments": [{"kind": "rec", "coords": [(float("nan"), 1), (2, 3), (4, 5)], "ts": ["x"], "acc": [None], "cnt": [None]}]}):
    try:
        if t is None:
            continue
        r = RM.match_trip(graph, t)
        RM.summary(t, r)
        RM.trip_key(t)
        RM.RoadPaths(t, r).at(5)
        RM.PathSet([(t, r)]).at(5)
    except Exception as e:  # noqa: BLE001
        ok = False
        print("   raised on", str(t)[:60], type(e).__name__, e, flush=True)
check(ok, "match_trip, summary, trip_key and the paths take damaged trips without raising")
ok = True
for q in (float("nan"), None, 1e308, -1e308):
    try:
        graph.near(q, 30.0, 50.0, 6)
        graph.near(31.0, q, 50.0, 6)
    except Exception as e:  # noqa: BLE001
        ok = False
        print("   near raised", q, e, flush=True)
check(ok and graph.near(31.0, 30.0, 1e9, 6) == [], "looking up a huge radius or a NaN gives nothing and does not raise")
check(RG.build([]).near(31.0, 30.0, 50.0) == [], "an empty graph has no candidates")
em = RM.match_points(RG.build([]), [(31.0 + i * 1e-3, 30.0, i * 1000, 5.0) for i in range(5)])
check(em["parts"] and all(q["k"] == "s" for q in em["parts"]), "an empty graph leaves the drive straight")
bad_docs = [b"", b"<html>busy</html>", b"[]", b'{"elements": 5}', b'{"elements": [{"type": "way", "id": "x", "tags": {}}]}',
            json.dumps({"elements": [{"type": "way", "id": 1, "tags": {"highway": "residential"}, "nodes": [1, 2], "geometry": [{"lat": 30.0, "lon": float("nan")}, {"lat": 30.0, "lon": 31.0}]}]}).encode(),
            json.dumps({"elements": [{"type": "way", "id": 1, "tags": {"highway": "residential"}, "nodes": [1, 2], "geometry": [{"lat": 30.0, "lon": 31.0}]}]}).encode(),
            json.dumps({"elements": [{"type": "way", "id": 1, "tags": {"highway": "residential"}, "nodes": [1, 2], "geometry": [{"lat": 80.0, "lon": 10.0}, {"lat": 80.0, "lon": 10.1}]}]}).encode(),
            json.dumps({"remark": "runtime error: Query timed out in \"query\" at line 3 after 61 seconds.", "elements": []}).encode(),
            b"{" * 100000]
check(RG.parse_overpass(b'{"elements": [1, 2, null, "x", {"type": "node"}]}', g.box()) == [], "junk elements are skipped")
raised = []
for d in bad_docs:
    try:
        RG.parse_overpass(d, g.box())
        raised.append(False)
    except RG.RoadDataError:
        raised.append(True)
    except Exception as e:  # noqa: BLE001
        raised.append(None)
        print("   wrong exception", type(e).__name__, e, flush=True)
check(all(r is True for r in raised), f"damaged Overpass answers give RoadDataError and nothing else ({raised})")
try:
    RG.parse_overpass(json.dumps({"remark": "runtime error: Query timed out", "elements": []}).encode(), g.box())
except RG.RoadDataError as e:
    check(e.kind == "timeout", "a timeout remark inside a 200 answer is a timeout, not data")
big_way = {"type": "way", "id": 7, "tags": {"highway": "residential"}, "nodes": list(range(2001)),
           "geometry": [{"lat": 30.0 + i * 1e-6, "lon": 31.0} for i in range(2001)]}
try:
    RG.parse_overpass(json.dumps({"elements": [big_way]}).encode(), g.box())
    check(False, "a way of 2001 vertices is refused")
except RG.RoadDataError:
    check(True, "a way of 2001 vertices is refused")
long_way = {"type": "way", "id": 8, "tags": {"highway": "primary"}, "nodes": [1, 2, 3, 4, 5],
            "geometry": [{"lat": 30.0, "lon": 28.0}, {"lat": 30.0, "lon": 30.5}, {"lat": 30.0, "lon": 31.001}, {"lat": 30.0, "lon": 31.004}, {"lat": 30.0, "lon": 36.0}]}
cut = RG.parse_overpass(json.dumps({"elements": [long_way]}).encode(), g.box())
check(len(cut) == 1 and len(cut[0][1]) == 4 and cut[0][3][0] == 30.0, "a way that runs far out of the box is cut one vertex after the box")
mix = RG.parse_overpass(json.dumps({"elements": [dict(long_way, id=9, tags={"highway": "footway"}), dict(long_way, id=10, tags={"highway": "primary", "access": "no"}),
                                                  dict(long_way, id=11, tags={"highway": "primary", "motor_vehicle": "no"}), long_way,
                                                  {"type": "node", "id": 3}]}).encode(), g.box())
check(len(mix) == 1, "footways, ways closed to cars and nodes are left out")

print("\n%d failed" % len(FAILS) if FAILS else "\nALL PASS", flush=True)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
