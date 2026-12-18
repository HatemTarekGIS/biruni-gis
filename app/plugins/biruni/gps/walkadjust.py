"""The walk traverse, office side: a run of step segments adjusted onto all its fixes at once.

A run is a chain of consecutive segments of one shift recorded in one heading reference (see chain_runs). Its fixes are
anchors, a fix at a step index (a node) of the run. The adjustment is a Kalman filter with Rauch-Tung-Striebel smoothing
over the state [px, py, b, s]: the position, the heading offset of the phone and the step scale, with the path of
heading bytes as the process model. Nothing is rejected: a fix far from the prediction gets its variance raised (a Huber
type weight), and a run whose fixes are all farther from the prediction than their declared accuracy allows is flagged as
understated and its radius is widened.

Needs numpy (office only). The phone has no smoother: its live estimate is the window fit in walkfit.py.

Conventions are those of walkfit.py: x east, y north, headings counter-clockwise from east, metres. The smoother works
relative to the run's first anchor, so a large map coordinate and a local one give the same result.
"""
import math

import numpy as np

try:
    from . import walkfit as wf
except ImportError:                      # loaded by file path (the scripts and the tests): the sibling file
    import importlib.util as _u
    import os as _o
    _spec = _u.spec_from_file_location("walkfit", _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "walkfit.py"))
    wf = _u.module_from_spec(_spec)
    _spec.loader.exec_module(wf)

LAG = 6
GATE_CHI2 = wf.P["GATE_CHI2"]
K_MAX, K_FREEZE_ANCHOR, K_UNDER = 6.0, 12, 2.0           # innovation factor: clamp, last anchor that feeds it, flag above
Q_STEP, Q_SCALE = 0.05, 0.0005
K_WINDOW = None            # None: the innovation factor is frozen after K_FREEZE_ANCHOR; a number: a sliding window of that many anchors
Q_BIAS_DEG = 0.30          # heading-offset process noise, degrees per step (a random walk); chosen by the sweep in the evaluator's drift preset.
                           # The reference RTS vectors were computed with 0.02 and are tested with q_bias_deg=0.02 passed explicitly
P0_POS, P0_BIAS_RAD, P0_SCALE = 100.0, math.radians(10.0), 0.15
INIT_ANCHORS = 6                                          # anchors that give the starting offset and scale
RUN_ID_MOD = 65536


# ---- the filter
def _step_matrices(x, th, length):
    """The state after one step and the Jacobian of that step."""
    h = th + x[2]
    c, s = math.cos(h), math.sin(h)
    sl = x[3] * length
    nx = np.array([x[0] + sl * c, x[1] + sl * s, x[2], x[3]])
    f = np.eye(4)
    f[0, 2], f[0, 3], f[1, 2], f[1, 3] = -sl * s, length * c, sl * c, length * s
    return nx, f


def _q_matrix(length, q_bias_rad):
    return np.diag([(Q_STEP * length) ** 2, (Q_STEP * length) ** 2, q_bias_rad ** 2, Q_SCALE ** 2])


def _update(x, p, q_xy, sigma2, gate):
    """Measurement update with a position fix. Returns the new state, covariance and the squared normalised innovation
    d2 (before any re-weighting). With gate, a variance raised by d2 / GATE_CHI2 when d2 is above GATE_CHI2; never skipped."""
    y = np.array([q_xy[0] - x[0], q_xy[1] - x[1]])
    r = sigma2
    s_mat = p[:2, :2] + r * np.eye(2)
    d2 = float(y @ np.linalg.solve(s_mat, y))
    if gate and d2 > GATE_CHI2:
        r = sigma2 * d2 / GATE_CHI2
        s_mat = p[:2, :2] + r * np.eye(2)
    k_gain = np.linalg.solve(s_mat, p[:2, :]).T         # P H^T S^-1, P symmetric
    nx = x + k_gain @ y
    ikh = np.eye(4)
    ikh[:, :2] -= k_gain
    np_ = ikh @ p @ ikh.T + r * (k_gain @ k_gain.T)
    return nx, (np_ + np_.T) / 2.0, d2


def _forward(th, lens, anch, x0, p0, mult, gate, keep, qb, stop_anchor=None):
    """One forward pass over the nodes. anch: [(node, x, y, sigma)] sorted by node; mult: factor on every variance.
    Returns (d2 per anchor, per node filtered states, per node covariances, predicted states, predicted covariances,
    Jacobians) when keep, else only d2 (stopping after anchor index stop_anchor)."""
    n_steps = len(th)
    x, p = x0.copy(), p0.copy()
    d2s, xf, pf, xp, pp, ff = [], [], [], [None], [None], []
    ai = 0
    for node in range(n_steps + 1):
        while ai < len(anch) and anch[ai][0] == node:
            _, ax, ay, sg = anch[ai]
            x, p, d2 = _update(x, p, (ax, ay), sg * sg * (mult[ai] if isinstance(mult, list) else mult), gate)
            d2s.append(d2)
            ai += 1
            if not keep and stop_anchor is not None and ai > stop_anchor:
                return d2s
        if keep:
            xf.append(x.copy())
            pf.append(p.copy())
        if node < n_steps:
            nx, f = _step_matrices(x, th[node], lens[node])
            p = f @ p @ f.T + _q_matrix(lens[node], qb)
            x = nx
            if keep:
                xp.append(x.copy())
                pp.append(p.copy())
                ff.append(f)
    if not keep:
        return d2s
    return d2s, xf, pf, xp, pp, ff


def _ell_from_cov(cxx, cxy, cyy):
    """(major, minor, bearing) of the 95% ellipse of a 2x2 covariance; bearing clockwise from north in [0, 180)."""
    half = (cxx - cyy) / 2.0
    rad = math.sqrt(half * half + cxy * cxy)
    hi, lo = (cxx + cyy) / 2.0 + rad, (cxx + cyy) / 2.0 - rad
    bearing = 0.0
    if rad > 1e-12:
        bearing = (90.0 - math.degrees(0.5 * math.atan2(2.0 * cxy, cxx - cyy))) % 180.0
    return (math.sqrt(max(0.0, wf.P["CHI2_95"] * hi)), math.sqrt(max(0.0, wf.P["CHI2_95"] * lo)), bearing)


def ellipse_contains(el, ex, ey):
    """Whether the offset (ex east, ey north) from the centre of an ellipse el = (major, minor, bearing) is inside it; the
    bearing is the major axis clockwise from north, as in smooth_run's "ell"."""
    if not isinstance(el, (list, tuple)) or len(el) != 3 or not wf.finite(*el, ex, ey) or el[0] <= 0.0:
        return False
    b = math.radians(el[2])
    along = ex * math.sin(b) + ey * math.cos(b)
    across = ex * math.cos(b) - ey * math.sin(b)
    if el[1] <= 0.0:
        return abs(across) < 1e-9 and abs(along) <= el[0]
    return (along / el[0]) ** 2 + (across / el[1]) ** 2 <= 1.0


def _clean_anchors(anchors, n_steps):
    """Anchors with a finite position, an integer node inside the run and a positive finite sigma, in node order (the order
    the caller gave inside one node is kept). The sigma is used as given: run_inputs applies wf.anchor_sigma."""
    out = []
    for a in anchors or []:
        try:
            node, x, y, sg = a[0], float(a[1]), float(a[2]), a[3]
        except (TypeError, ValueError, IndexError):
            continue
        if isinstance(node, bool) or not isinstance(node, int) or node < 0 or node > n_steps or not wf.finite(x, y, sg) or sg <= 0.0:
            continue
        out.append((node, x, y, float(sg)))
    out.sort(key=lambda a: a[0])
    return out


def smooth_run(headings, anchors, step=None, lengths=None, lag=LAG, init="fit", gate=True, adapt=True, origin=None, q_bias_deg=None, k_window=None, stretch_lost=None, _stale_pass=False):
    """Adjust a run onto its anchors.

    headings: radians, one per step. anchors: [(node, x, y, sigma)], node the step index (0 .. len(headings)), x and y
    in metres in any plane, sigma the one-axis standard deviation in metres, used as given (run_inputs applies
    wf.anchor_sigma to the declared accuracy). step / lengths: the step length
    (default STEP_DEF_M) or one length per step. init: "fit" starts the heading offset and scale from the similarity fit
    of the first anchors (needed in production: the game rotation vector has an arbitrary azimuth); None starts at offset 0
    and scale 1. gate: raise the variance of a fix far from the prediction. adapt: the innovation factor (see below).
    origin: (lat, lon) of the plane, kept in the result for stretch_points and node_estimate. q_bias_deg: the heading-offset
    process noise in degrees per step (None: Q_BIAS_DEG). k_window: None uses K_WINDOW, which is None (the factor is frozen after
    anchor 12, as described below); a number makes the factor follow the last k_window anchors (experimental). stretch_lost: lost steps per stretch (between
    consecutive anchors), for the warning bound; default none.

    Returns None when there is no usable anchor, else a dict with, per node 0 .. n: "x", "y" (input plane), "ell"
    ((major, minor, bearing) raw 95% ellipse), "r95" (its major semi-axis, raw: the caller inflates it through
    wf.inflation), "b", "s" (the state); and "d2" (per anchor), "k" (innovation factor, 1 to 6), "understated" (at least
    4 anchors and k above 2), "n_anchor", "final_upto" (the node up to which the output cannot change when more anchors
    arrive: the end of the last block that has `lag` stretches of look-ahead, -1 when none), "origin", and the per-stretch
    guard (see _guard): "fallback" and "warned" (one flag per stretch between consecutive anchors), "fb" ({stretch: two-fix
    points in the input plane}) and "fb_node" ({node: point} for every node of a fallback stretch). "stale_open" is True when the first fix of the run was not
    believable (see the end of this function) and the run was smoothed again with it nearly ignored.

    Fixed lag: stretches are grouped in blocks of `lag`; block q is smoothed by a backward pass that starts at the
    filtered state of anchor min(m - 1, lag * (q + 2)), so a run of up to 2 * lag stretches equals the fixed-interval
    smoother. After the last anchor the forward prediction is the output. The innovation factor k is the mean squared
    normalised innovation of anchors 1 .. min(m - 1, 12) of a first pass (gate off) divided by 2; when understated,
    every variance is multiplied by k in the real pass. k does not change after anchor 12."""
    qb = math.radians(Q_BIAS_DEG if q_bias_deg is None else float(q_bias_deg))
    th = [float(h) for h in headings]
    n_steps = len(th)
    if lengths is None:
        lens = [float(wf.P["STEP_DEF_M"] if step is None else step)] * n_steps
    else:
        lens = [float(v) for v in lengths]
        if len(lens) != n_steps:
            return None
    anch = _clean_anchors(anchors, n_steps)
    if not anch or not all(wf.finite(v) for v in th) or not all(wf.finite(v) for v in lens):
        return None
    lag = max(1, int(lag))
    m = len(anch)
    ox, oy = anch[0][1], anch[0][2]
    rel = [(nd, x - ox, y - oy, sg) for nd, x, y, sg in anch]

    # nominal path with these lengths, for the start values
    path = [0j]
    for t_, l_ in zip(th, lens):
        path.append(path[-1] + l_ * complex(math.cos(t_), math.sin(t_)))
    b0, s0 = 0.0, 1.0
    if init == "fit":
        use = rel[:INIT_ANCHORS]
        fit = wf.similarity_fit([path[a[0]] for a in use], [complex(a[1], a[2]) for a in use], [a[3] for a in use])
        if fit is not None:
            mean_len = sum(lens) / n_steps if n_steps else wf.P["STEP_DEF_M"]
            b0 = math.atan2(fit["z"].imag, fit["z"].real)
            s0 = min(wf.P["STEP_MAX_M"] / mean_len, max(wf.P["STEP_MIN_M"] / mean_len, abs(fit["z"])))
    first = path[rel[0][0]] * s0 * complex(math.cos(b0), math.sin(b0))
    x0 = np.array([-first.real, -first.imag, b0, s0])
    p0 = np.diag([P0_POS ** 2, P0_POS ** 2, P0_BIAS_RAD ** 2, P0_SCALE ** 2])

    k_fac, under, mult = 1.0, False, 1.0
    kwin = K_WINDOW if k_window is None else k_window
    if adapt and m >= 2 and not kwin:
        d2a = _forward(th, lens, rel, x0, p0, 1.0, False, False, qb, stop_anchor=min(m - 1, K_FREEZE_ANCHOR))
        used = d2a[2 if _stale_pass else 1:min(m - 1, K_FREEZE_ANCHOR) + 1]      # a stale first fix says nothing of the accuracy
        if used:
            k_fac = min(K_MAX, max(1.0, (sum(used) / len(used)) / 2.0))
        under = m >= 4 and k_fac > K_UNDER
        mult = k_fac if under else 1.0
    elif adapt and m >= 2:
        # experimental: the factor of anchor i is from the last kwin anchors up to i, so it can follow a drift that grows
        d2a = _forward(th, lens, rel, x0, p0, 1.0, False, False, qb)
        ks = [1.0] + [min(K_MAX, max(1.0, (sum(d2a[max(1, i - kwin + 1):i + 1]) / len(d2a[max(1, i - kwin + 1):i + 1])) / 2.0)) for i in range(1, m)]
        k_fac = ks[-1]
        under = m >= 4 and k_fac > K_UNDER
        mult = [kk if (m >= 4 and kk > K_UNDER) else 1.0 for kk in ks]
    d2s, xf, pf, xp, pp, ff = _forward(th, lens, rel, x0, p0, mult, gate, True, qb)

    # block-aligned fixed-lag smoothing
    nodes_a = [a[0] for a in rel]
    xs, ps = [None] * (n_steps + 1), [None] * (n_steps + 1)
    last_node = nodes_a[-1]
    for n in range(last_node + 1, n_steps + 1):         # the open tail: the forward prediction
        xs[n], ps[n] = xf[n], pf[n]
    n_blocks = max(1, -(-(m - 1) // lag))
    final_upto = -1
    for q in range(n_blocks):
        end_a = min(m - 1, lag * (q + 1))
        start_a = min(m - 1, lag * (q + 2))
        lo = 0 if q == 0 else nodes_a[lag * q] + 1
        hi, top = nodes_a[end_a], nodes_a[start_a]
        cx, cp = xf[top], pf[top]
        if top <= hi:
            xs[top], ps[top] = cx, cp
        for k in range(top - 1, lo - 1, -1):
            gain = pf[k] @ ff[k].T @ np.linalg.inv(pp[k + 1])
            cx = xf[k] + gain @ (cx - xp[k + 1])
            cp = pf[k] + gain @ (cp - pp[k + 1]) @ gain.T
            if k <= hi:
                xs[k], ps[k] = cx, (cp + cp.T) / 2.0
        if lag * (q + 2) <= m - 1:
            final_upto = hi
    ell = []
    for n in range(n_steps + 1):
        pc = ps[n]
        ell.append(_ell_from_cov(float(pc[0, 0]), float(pc[0, 1]), float(pc[1, 1])))
    px = [float(v[0]) + ox for v in xs]
    py = [float(v[1]) + oy for v in xs]
    fallback, warned, fb, fb_node = _guard(th, anch, d2s, px, py, stretch_lost)
    if not _stale_pass and m >= 3 and warned[0] and not warned[1]:
        # The first fix of the run is not believable (it is farther from the second than the steps allow, and the second and
        # third agree with the steps): a stale fix, as when a walk resumes after a ride on the last fix before it. The run is
        # smoothed again with that fix nearly ignored, so the first stretch hangs on the second fix by its steps.
        again = [(a[0], a[1], a[2], wf.P["SIGMA_MAX_M"] if i == 0 else a[3]) for i, a in enumerate(anch)]
        res2 = smooth_run(th, again, step=step, lengths=lens, lag=lag, init=init, gate=gate, adapt=adapt, origin=origin,
                          q_bias_deg=q_bias_deg, k_window=k_window, stretch_lost=stretch_lost, _stale_pass=True)
        if res2 is not None:
            res2["stale_open"] = True
            return res2
    for j, pts in fb.items():
        for node, pt in zip(range(anch[j][0], anch[j + 1][0] + 1), pts):
            fb_node[node] = pt
    return {"x": px, "y": py, "ell": ell, "r95": [e[0] for e in ell],
            "b": [float(v[2]) for v in xs], "s": [float(v[3]) for v in xs], "d2": d2s, "k": k_fac, "understated": under,
            "n_anchor": m, "final_upto": final_upto, "origin": origin, "fallback": fallback, "warned": warned, "fb": fb, "fb_node": fb_node,
            "stale_open": False}


def _guard(th, anch, d2s, px, py, stretch_lost):
    """The per-stretch guard. For each stretch between consecutive anchors j and j + 1:
    warned: the closing fix is farther away than the counted steps explain (wf.bound_exceeded, with the anchors' sigmas as
    the accuracies); the smoother's result stays, the fix is already down-weighted.
    fallback: the plain two-fix fit of the stretch (wf.fit_local, both ends pinned to their fixes) replaces the smoothed
    path when the closing fix is physically possible for the steps (not warned) and yet the smoother disagrees with it
    (innovation d2 above GATE_CHI2), when the smoothed stretch is not finite, or when its length is more than 3 times or
    less than a third of steps * STEP_DEF_M. Returns (fallback flags, warned flags, {j: points of the fallback stretch},
    {node: point} of every node of a fallback stretch)."""
    fallback, warned, fb = [], [], {}
    for j in range(len(anch) - 1):
        n0, n1 = anch[j][0], anch[j + 1][0]
        n = n1 - n0
        chord = complex(anch[j + 1][1] - anch[j][1], anch[j + 1][2] - anch[j][2])
        lost = stretch_lost[j] if stretch_lost is not None and j < len(stretch_lost) and wf.finite(stretch_lost[j]) else 0
        warn = wf.bound_exceeded(abs(chord), n, lost, anch[j][3], anch[j + 1][3])
        pts = list(zip(px[n0:n1 + 1], py[n0:n1 + 1]))
        bad = len(pts) != n + 1 or not all(wf.finite(a, b) for a, b in pts)
        off = False
        if not bad and n > 0:
            length = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(n))
            ref = n * wf.P["STEP_DEF_M"]
            off = length > 3.0 * ref or length < ref / 3.0
        fall = bad or off or (not warn and d2s[j + 1] > GATE_CHI2)
        warned.append(bool(warn))
        fallback.append(bool(fall))
        if fall:
            out = wf.fit_local(th[n0:n1], chord)
            ox_, oy_ = anch[j][1], anch[j][2]
            fb[j] = [(ox_ + v.real, oy_ + v.imag) for v in out["pts"]]
    return fallback, warned, fb, {}


# ---- runs of segments
def _cell(lat, lon):
    """A fix as a key: its two coordinates to 6 decimals (0.1 m), the same key as shift_tracks._cell."""
    return (round(lat * 1e6), round(lon * 1e6))


def _seg(item):
    """The segment dict of an item that is a joined segment or a wrapper {"seg": segment, ...}."""
    if isinstance(item, dict) and isinstance(item.get("seg"), dict):
        return item["seg"]
    return item if isinstance(item, dict) else None


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _continues(s1, s2):
    """Segment s2 continues s1: s1 has a closing fix and no reason to stop, s2 is the next segment number (mod 65536)
    and opens on the fix that closed s1. Exact for old and new phones: the phone opens the next segment at the same
    moment, and the heading reference changes only on a carry change or a pause, both of which close with a reason."""
    if not isinstance(s1.get("b"), (list, tuple)) or s1.get("why") or not wf.valid_fix(s1["b"]):
        return False
    if not _is_int(s1.get("i")) or not _is_int(s2.get("i")) or s2["i"] != (s1["i"] + 1) % RUN_ID_MOD:
        return False
    a = s2.get("a")
    return wf.valid_fix(a) and _cell(a[0], a[1]) == _cell(s1["b"][0], s1["b"][1])


def chain_runs(segs):
    """Group the segments of one shift into runs: [[item, ...], ...] in time order. Items are joined segments (the
    output of wf.join_chunks) or wrappers {"seg": segment}; a segment without a usable opening fix is left out. Only the
    structure is checked here (run_inputs decodes the steps). A run ends at a segment with a reason ("why"), without a
    closing fix, or followed by one that does not open on its closing fix with the next number."""
    items = []
    for it in segs or []:
        s = _seg(it)
        if s is not None and wf.valid_fix(s.get("a")):
            items.append(it)
    items.sort(key=lambda it: (_seg(it).get("t") if wf.finite(_seg(it).get("t")) else 0, _seg(it).get("i") if _is_int(_seg(it).get("i")) else 0))
    runs = []
    for it in items:
        if runs and _continues(_seg(runs[-1][-1]), _seg(it)):
            runs[-1].append(it)
        else:
            runs.append([it])
    return runs


def run_inputs(run_segs):
    """(origin, headings, anchors, seg_nodes) of a run, ready for smooth_run, or None when a segment's steps cannot be
    decoded. origin = (lat, lon) of the opening fix; headings in radians; anchors [(node, x, y, sigma)] with the opening fix
    at node 0 and each closing fix at the end node of its segment (the next segment's opening fix is the same fix);
    seg_nodes [(first node, last node)] per segment."""
    segs = [_seg(it) for it in run_segs]
    if not segs or any(s is None for s in segs):
        return None
    a0 = segs[0].get("a")
    if not wf.valid_fix(a0):
        return None
    lat0, lon0 = a0[0], a0[1]
    heads, anchors, seg_nodes = [], [], []

    def fix(f, node):
        x, y = wf.to_plane(lat0, lon0, f[0], f[1])
        anchors.append((node, x, y, wf.anchor_sigma(f[2] if len(f) > 2 else None)))

    fix(a0, 0)
    for s in segs:
        chk = wf.check_segment(s)
        if chk is None:
            return None
        n0 = len(heads)
        heads += chk[0]
        seg_nodes.append((n0, len(heads)))
        if s.get("b") is not None:
            fix(s["b"], len(heads))
    return (lat0, lon0), heads, anchors, seg_nodes


def _latlon(result, n):
    org = result.get("origin")
    if org is None:
        return None
    return wf.from_plane(org[0], org[1], result["x"][n], result["y"][n])


def stretch_points(result, seg_nodes, j):
    """[(lat, lon), ...] of the adjusted nodes of segment j (its first to its last node), or [] when there is no origin
    in the result or j is out of range."""
    if not isinstance(result, dict) or result.get("origin") is None or not _is_int(j) or not 0 <= j < len(seg_nodes):
        return []
    n0, n1 = seg_nodes[j]
    fbk = result.get("fb") or {}
    if j in fbk and len(fbk[j]) == n1 - n0 + 1:                 # a fallback stretch: the two-fix path, ends on its fixes
        org = result["origin"]
        return [wf.from_plane(org[0], org[1], x, y) for x, y in fbk[j]]
    return [_latlon(result, n) for n in range(n0, n1 + 1)]


def node_estimate(result, node):
    """The adjusted position of a node: {"lat", "lon", "ell", "r", "infl", "rp", "ellp", "method"}; method is "rts", or "2" on a
    fallback stretch (the two-fix position, no ellipse, radius or factor). ell and r are the raw 95%
    ellipse and its major semi-axis; infl is wf.inflation for the run's anchors (None below 3); rp and ellp are the
    printed radius (0.1 m) and ellipse, None when infl is None. None when the node is outside the run or there is no
    origin."""
    if not isinstance(result, dict) or not _is_int(node) or not 0 <= node < len(result["x"]):
        return None
    ll = _latlon(result, node)
    if ll is None:
        return None
    fbn = (result.get("fb_node") or {}).get(node)
    if fbn is not None:                                      # on a fallback stretch: the two-fix position, no radius
        la, lo = wf.from_plane(result["origin"][0], result["origin"][1], fbn[0], fbn[1])
        return {"lat": la, "lon": lo, "ell": None, "r": None, "infl": None, "rp": None, "ellp": None, "method": "2"}
    ell = result["ell"][node]
    infl = wf.inflation(result["n_anchor"], result["understated"])
    out = {"lat": ll[0], "lon": ll[1], "ell": list(ell), "r": ell[0], "infl": infl, "rp": None, "ellp": None, "method": "rts"}
    if infl is not None:
        out["rp"] = wf.rnd(ell[0] * infl * 10.0) / 10.0
        out["ellp"] = [ell[0] * infl, ell[1] * infl, ell[2]]
    return out
