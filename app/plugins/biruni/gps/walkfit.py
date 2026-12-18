"""The walk traverse: a step path between two sparse GPS fixes, fitted onto them by one rotation and one scale.

Pure Python (standard library only, no Qt, no numpy). The Android app carries the same rules in Kotlin; the shared
vectors in tests/vectors/walkfit.json keep the two alike, so a change here needs new vectors and a new app.

What is recorded between two fixes is only the heading of each step (one byte, 1/256 of a turn) and the time since the
previous step (one byte, 20 ms units). The path of unit steps is p_i = sum of (cos h_k, sin h_k). With the fix A at the
start and the fix B at the end, one complex number z = (B - A) / (p_end - p_0) turns that path into metres on the ground:
|z| is the step length and arg z is the heading offset of the phone. The adjusted point is A + z * (p_i - p_0). A
constant step-length error and a constant heading offset are removed by this fit; drift inside the segment is not.

Conventions (the Kotlin copy must keep them):
- Local plane around A: x east, y north, in metres, equirectangular like trackpolicy.dist_m (k = cos(lat of A)).
- Angles are counter-clockwise seen from above (the mathematical sense), z is an ordinary complex number x + iy.
- Heading byte b means b * 360 / 256 degrees. Rounding is "floor(x + 0.5)" everywhere (not banker's rounding).
- A quaternion is (x, y, z, w), the order of Android's rotation-vector sensor.

Besides the two-fix fit above, the live estimate on the phone is a weighted similarity (Helmert) fit of the last few
anchors of a run (a fix at a step index), with one Huber re-weighting pass, and its 95% ellipse is read from the fit
covariance plus the path noise since the nearest anchor. Nothing is learned from earlier stretches: every window is fitted
on its own. The saved track is smoothed on the office side (gps/walkadjust.py); this file is its standard-library twin.

Honesty: the radius printed with an estimate is the major semi-axis of the 95% ellipse times an inflation that depends on
the number of anchors (few anchors give an unsure variance); with two anchors there is no radius at all, only a position.
"""
import math

TAU = 2.0 * math.pi
M_DEG = 111320.0

P = {
    "STEP_MIN_M": 0.30, "STEP_MAX_M": 1.20, "STEP_DEF_M": 0.70,
    "FIT_MIN_STEPS": 8, "CLOSE_RATIO": 0.25,
    "SEG_MAX_STEPS": 600, "CHUNKS_MAX": 64,
    # the window fit and its ellipse
    "WIN_MAX": 6, "WIN_CAL": 4, "GATE_CHI2": 13.816, "CHI2_95": 5.991,
    "INFL_3": 1.60, "INFL_4": 1.5225, "INFL_5": 1.3103, "INFL_6": 1.30, "INFL_UNDER": 1.61,
    "PATH_SIGMA_STEP": 0.05, "PATH_SIGMA_HEAD_DEG": 2.0,
    "TURN_LINE_DEG": 10, "TURN_BLOCK": 6, "SIGMA_MIN_M": 1.0, "SIGMA_MAX_M": 100.0,
    # the bound that only raises a warning (a fix farther from the last one than the counted steps explain)
    "JUMP_K": 2, "JUMP_SLACK_M": 10,
}

_ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_INDEX = {c: i for i, c in enumerate(_ALPHA)}


def rnd(x):
    """Round half up. Python's round() is banker's rounding; Kotlin's Math.round is half up."""
    return int(math.floor(x + 0.5))


def finite(*vals):
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (math.inf, -math.inf):
            return False
    return True


# ---- codec: base64url without padding, strict
def b64u_encode(data):
    out = []
    for i in range(0, len(data), 3):
        part = bytes(data[i:i + 3])
        n = int.from_bytes(part + b"\0" * (3 - len(part)), "big")
        text = _ALPHA[(n >> 18) & 63] + _ALPHA[(n >> 12) & 63] + _ALPHA[(n >> 6) & 63] + _ALPHA[n & 63]
        out.append(text[:len(part) + 1])
    return "".join(out)


def b64u_decode(text, max_len=70000):
    """The bytes, or None when the text is not canonical unpadded base64url (a bad character, padding, a length
    that cannot be, leftover bits that are not zero, or longer than max_len characters)."""
    if not isinstance(text, str) or len(text) > max_len or len(text) % 4 == 1:
        return None
    vals = []
    for c in text:
        v = _INDEX.get(c)
        if v is None:
            return None
        vals.append(v)
    out = bytearray()
    for i in range(0, len(vals), 4):
        grp = vals[i:i + 4]
        n = 0
        for v in grp:
            n = (n << 6) | v
        n <<= 6 * (4 - len(grp))
        out += n.to_bytes(3, "big")[:len(grp) - 1]
    data = bytes(out)
    return data if b64u_encode(data) == text else None


def heading_to_byte(rad):
    """Heading in radians (any turn count) -> 0..255, or None when it is not a finite number."""
    if not finite(rad):
        return None
    return rnd((rad % TAU) / TAU * 256.0) % 256


def byte_to_heading(b):
    return (b % 256) * TAU / 256.0


def dt_to_byte(ms):
    """Time since the previous step -> 20 ms units, 255 = saturated (5100 ms or more). None when not finite."""
    if not finite(ms):
        return None
    return max(0, min(255, rnd(ms / 20.0)))


def byte_to_dt(b):
    return (b % 256) * 20


def encode_steps(h_bytes, s_bytes):
    """(h, s) strings for chunks of 1..SEG_MAX_STEPS steps; None when the lists differ in length, are empty or too long."""
    n = len(h_bytes)
    if n < 1 or n > P["SEG_MAX_STEPS"] or len(s_bytes) != n:
        return None
    if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 or v > 255 for v in list(h_bytes) + list(s_bytes)):
        return None
    return b64u_encode(bytes(h_bytes)), b64u_encode(bytes(s_bytes))


def decode_steps(h, s, n, n_max=None):
    """(h_bytes, s_bytes) as lists of ints, or None: n outside 1..n_max (default SEG_MAX_STEPS), a bad character, or
    a decoded length that is not exactly n."""
    n_max = P["SEG_MAX_STEPS"] if n_max is None else n_max
    if isinstance(n, bool) or not isinstance(n, int) or n < 1 or n > n_max:
        return None
    hb, sb = b64u_decode(h, 2 * n_max), b64u_decode(s, 2 * n_max)
    if hb is None or sb is None or len(hb) != n or len(sb) != n:
        return None
    return list(hb), list(sb)


# ---- heading from the game rotation vector
def yaw_from_quat(q, q0):
    """Heading change since the reference, in radians in [0, 2*pi), counter-clockwise seen from above; None when the
    input is not two usable quaternions.

    q and q0 are (x, y, z, w) of the game rotation vector, which rotates device vectors into the world frame (z up).
    The result is the twist about gravity (the world z axis) of d = q * q0^-1: the rotation of the phone since the
    reference, expressed in the world frame, split into a turn about the vertical and the remaining tilt (swing). It is
    NOT the angle of a device axis, so it has no singularity when the phone stands upright in a pocket: a phone whose
    reference is q0 = a quarter turn about x and which then turns with the body by an angle a about the vertical gives
    exactly a. Leg swing and tilt change only the swing part.
    """
    try:
        a = [float(v) for v in q]
        b = [float(v) for v in q0]
    except (TypeError, ValueError):
        return None
    if len(a) != 4 or len(b) != 4 or not finite(*a, *b):
        return None
    na, nb = math.sqrt(sum(v * v for v in a)), math.sqrt(sum(v * v for v in b))
    if na < 1e-9 or nb < 1e-9:
        return None
    ax, ay, az, aw = (v / na for v in a)
    bx, by, bz, bw = (v / nb for v in b)
    bx, by, bz = -bx, -by, -bz                     # the conjugate of q0 is its inverse
    dz = aw * bz + ax * by - ay * bx + az * bw
    dw = aw * bw - ax * bx - ay * by - az * bz
    if abs(dz) < 1e-12 and abs(dw) < 1e-12:
        return None                                # a half turn of pure swing: the vertical twist is undefined
    return (2.0 * math.atan2(dz, dw)) % TAU


# ---- local metric plane around a fix
def _k(lat0):
    return max(1e-6, abs(math.cos(math.radians(lat0))))


def to_plane(lat0, lon0, lat, lon):
    """(x east, y north) in metres of (lat, lon) around (lat0, lon0)."""
    return (lon - lon0) * M_DEG * _k(lat0), (lat - lat0) * M_DEG


def from_plane(lat0, lon0, x, y):
    return lat0 + y / M_DEG, lon0 + x / (M_DEG * _k(lat0))


def dist_m(lat0, lon0, lat1, lon1):
    x, y = to_plane(lat0, lon0, lat1, lon1)
    return math.hypot(x, y)


def valid_fix(f):
    """[lat, lon, acc] with sane numbers."""
    if not isinstance(f, (list, tuple)) or len(f) < 2 or len(f) > 3 or not finite(*f):
        return False
    return -90.0 <= f[0] <= 90.0 and -180.0 <= f[1] <= 180.0 and (len(f) < 3 or 0.0 <= f[2] <= 100000.0)


# ---- the fit
def unit_path(headings):
    """p_0 .. p_n as complex numbers: the cumulative sum of the unit steps (cos h, sin h)."""
    p = [0j]
    for h in headings:
        p.append(p[-1] + complex(math.cos(h), math.sin(h)))
    return p


def z_from_wire(z):
    """The z of an item from an older phone, [metres, degrees], as a complex number; None when it is not usable. The
    office only validates it (a phone sends none any more, and nothing is fitted from it)."""
    if not isinstance(z, (list, tuple)) or len(z) != 2 or not finite(*z):
        return None
    if not P["STEP_MIN_M"] <= z[0] <= P["STEP_MAX_M"]:
        return None
    r = math.radians(z[1])
    return complex(z[0] * math.cos(r), z[0] * math.sin(r))


def fit_local(headings, b=None):
    """The core, in the local plane. headings: radians, one per step. b: the closing fix as a complex number (metres
    from the opening fix) or None.

    Returns {"f", "pts", "z", "state", "chord"}; pts are n + 1 complex points in metres from the opening fix (empty when
    there is nothing honest to draw), z is the complex number that was used or None.
      f = 1  fitted: the rotation and scale that put the path end on b;
      f = 0  unfitted: the straight line to b (nothing invented), or no points at all when b is not known.
    A closed segment is degenerate (not fitted) when it has fewer than FIT_MIN_STEPS steps, when chord / path is below
    CLOSE_RATIO, or when |z| is outside STEP_MIN_M..STEP_MAX_M.
    """
    n = len(headings)
    p = unit_path(headings)
    chord = abs(p[n])
    if b is None:
        return {"f": 0, "pts": [], "z": None, "state": "none", "chord": chord}
    if n >= P["FIT_MIN_STEPS"] and chord > 0.0 and chord / n >= P["CLOSE_RATIO"]:
        z = b / p[n]
        if P["STEP_MIN_M"] <= abs(z) <= P["STEP_MAX_M"]:
            return {"f": 1, "pts": [z * v for v in p], "z": z, "state": "closed", "chord": chord}
    if n == 0:
        return {"f": 0, "pts": [0j], "z": None, "state": "unfitted", "chord": chord}
    return {"f": 0, "pts": [b * (i / n) for i in range(n + 1)], "z": None, "state": "unfitted", "chord": chord}


def check_segment(seg, n_max=None):
    """(headings in radians, step bytes) of a segment dict, or None when it is not usable. A segment is
    {"a": [lat, lon, acc], "b": [lat, lon, acc] or None, "n", "h", "s", "t", "d"}; a "z" from an older phone is ignored."""
    if not isinstance(seg, dict) or not valid_fix(seg.get("a")):
        return None
    if seg.get("b") is not None and not valid_fix(seg["b"]):
        return None
    dec = decode_steps(seg.get("h"), seg.get("s"), seg.get("n"), n_max if n_max else P["SEG_MAX_STEPS"] * P["CHUNKS_MAX"])
    if dec is None:
        return None
    return [byte_to_heading(v) for v in dec[0]], dec


def fit_segment(seg):
    """fit_local on a segment dict, in latitude and longitude. None when the segment is not valid. The result has
    {"f", "pts": [[lat, lon], ...], "z": [metres, degrees] or None, "state": "closed" | "unfitted" | "none", "n"}.
    This is the two-fix fit of one segment; runs of segments are adjusted by gps/walkadjust.py."""
    chk = check_segment(seg)
    if chk is None:
        return None
    heads, _ = chk
    a = seg["a"]
    b = None
    if seg.get("b") is not None:
        bx, by = to_plane(a[0], a[1], seg["b"][0], seg["b"][1])
        b = complex(bx, by)
    out = fit_local(heads, b)
    pts = [list(from_plane(a[0], a[1], v.real, v.imag)) for v in out["pts"]]
    z = None if out["z"] is None else [abs(out["z"]), math.degrees(math.atan2(out["z"].imag, out["z"].real)) % 360.0]
    return {"f": out["f"], "pts": pts, "z": z, "state": out["state"], "n": len(heads), "chord": out["chord"]}


# ---- chunks of one segment, joined
def join_chunks(chunks, partial=False):
    """One segment from its chunks (a list of items {"c", "e", "i", "n", "h", "s", "a", "b", "z", "f", "lost", "why",
    "t", "d"}), or None when they are not in order: chunk numbers must run 0, 1, 2, ... of one segment i, "a" only in
    chunk 0, "b" and e = 1 only in the last. With partial=True the chunks so far are joined as an open segment (no
    "b", "done": False); without it the last chunk must have e = 1."""
    if not isinstance(chunks, (list, tuple)) or not chunks or len(chunks) > P["CHUNKS_MAX"]:
        return None
    hb, sb, total, dur, lost = [], [], 0, 0, 0
    seg = None
    for idx, c in enumerate(chunks):
        if not isinstance(c, dict) or c.get("c") != idx or isinstance(c.get("c"), bool):
            return None
        last = idx == len(chunks) - 1
        e = c.get("e")
        if e not in (0, 1, True, False) or (bool(e) and not last) or (last and not bool(e) and not partial):
            return None
        if idx > 0 and (c.get("i") != chunks[0].get("i") or c.get("a") is not None):
            return None
        if c.get("b") is not None and not (last and bool(e)):
            return None
        dec = decode_steps(c.get("h"), c.get("s"), c.get("n"))
        if dec is None:
            return None
        hb += dec[0]
        sb += dec[1]
        total += len(dec[0])
        d = c.get("d")
        dur += d if finite(d) else 0
        lost += c.get("lost") if finite(c.get("lost")) else 0
        if idx == 0:
            if not valid_fix(c.get("a")):
                return None
            seg = {"i": c.get("i"), "a": list(c["a"])}
    first, lastc = chunks[0], chunks[-1]
    b = lastc.get("b") if bool(lastc.get("e")) else None
    if b is not None and not valid_fix(b):
        return None
    seg.update({"b": None if b is None else list(b), "n": total, "h": b64u_encode(bytes(hb)), "s": b64u_encode(bytes(sb)),
                "z": lastc.get("z"), "f": lastc.get("f", 0), "lost": lost, "why": lastc.get("why"),
                "t": lastc.get("t"), "d": dur, "done": bool(lastc.get("e"))})
    return seg


def step_times(seg):
    """Absolute time (ms) of each of the n steps: the segment start (t - d) plus the cumulative step intervals. A
    saturated interval (255) counts as 5100 ms, so after a pause the times are late by the unknown rest; every time is
    held to at most t."""
    chk = check_segment(seg)
    if chk is None or not finite(seg.get("t"), seg.get("d")):
        return None
    t0 = seg["t"] - seg["d"]
    out, acc = [], t0
    for v in chk[1][1]:
        acc += byte_to_dt(v)
        out.append(min(acc, seg["t"]))
    return out


# ---- the weighted similarity (Helmert) fit of a run of anchors
# A run is a chain of consecutive segments recorded in one heading reference. An anchor is a fix at a step index (a node)
# of the run: (p, q, sigma) with p the nominal-path point, q the fix in the local plane (complex metres) and sigma its
# one-axis standard deviation. The fit is complex least squares, q = z * p + t, so no matrix library is needed.
def nominal_path(headings, step=None):
    """p_0 .. p_n: the cumulative sum of steps of length `step` (default STEP_DEF_M) in the given headings (radians)."""
    step = P["STEP_DEF_M"] if step is None else step
    p = [0j]
    for h in headings:
        p.append(p[-1] + step * complex(math.cos(h), math.sin(h)))
    return p


def anchor_sigma(acc):
    """The one-axis sigma of an anchor from the fix's declared accuracy: held to SIGMA_MIN_M..SIGMA_MAX_M, and the
    maximum when it is not a finite number."""
    if not finite(acc):
        return P["SIGMA_MAX_M"]
    return min(P["SIGMA_MAX_M"], max(P["SIGMA_MIN_M"], float(acc)))


def similarity_fit(p, q, sigma, w=None):
    """Weighted similarity fit of q on p (lists of complex numbers, one sigma per point). w: weights, default 1 / sigma^2.

    Returns {"z", "t", "n", "dof", "s0", "W", "S", "pbar", "w"} or None (fewer than 2 points, unequal lists, a weight that
    is not positive and finite, or all the p equal). z is the scale and rotation, t the translation, dof = 2n - 4, s0 the
    unit-weight standard deviation (None when dof <= 0), W the sum of weights, S the weighted spread of p about its mean."""
    n = len(p)
    if n < 2 or len(q) != n or len(sigma) != n or (w is not None and len(w) != n):
        return None
    ww = [1.0 / (s * s) for s in sigma] if w is None else [float(v) for v in w]
    if any(not (v > 0.0) or v == math.inf for v in ww):
        return None
    big_w = sum(ww)
    pbar = sum(wi * pi for wi, pi in zip(ww, p)) / big_w
    qbar = sum(wi * qi for wi, qi in zip(ww, q)) / big_w
    s_sp = sum(wi * abs(pi - pbar) ** 2 for wi, pi in zip(ww, p))
    if not s_sp > 1e-12:
        return None
    z = sum(wi * (pi - pbar).conjugate() * (qi - qbar) for wi, pi, qi in zip(ww, p, q)) / s_sp
    t = qbar - z * pbar
    dof = 2 * n - 4
    s0 = None
    if dof > 0:
        s0 = math.sqrt(max(0.0, sum(wi * abs(qi - z * pi - t) ** 2 for wi, pi, qi in zip(ww, p, q)) / dof))
    return {"z": z, "t": t, "n": n, "dof": dof, "s0": s0, "W": big_w, "S": s_sp, "pbar": pbar, "w": ww}


def path_cov(headings, i0, i1, step=None):
    """(cxx, cxy, cyy): the covariance of the nominal-path displacement between nodes i0 and i1 (either order, the steps
    between them), a sum over the steps of R(theta) diag(s^2, (L * rad(2 deg))^2) R(theta)^T with s = PATH_SIGMA_STEP
    metres along the step and L the step length across it (a heading error of PATH_SIGMA_HEAD_DEG per step)."""
    step = P["STEP_DEF_M"] if step is None else step
    lo, hi = max(0, min(i0, i1)), min(len(headings), max(i0, i1))
    va = P["PATH_SIGMA_STEP"] ** 2
    vc = (step * math.radians(P["PATH_SIGMA_HEAD_DEG"])) ** 2
    cxx = cxy = cyy = 0.0
    for k in range(lo, hi):
        c, s = math.cos(headings[k]), math.sin(headings[k])
        cxx += va * c * c + vc * s * s
        cyy += va * s * s + vc * c * c
        cxy += (va - vc) * s * c
    return cxx, cxy, cyy


def ellipse95(fit, p, pc):
    """(major, minor, bearing): the 95% error ellipse of the node whose nominal-path point is p (complex), from the fit
    covariance var_fit(p) I + |z|^2 R(arg z) C R(arg z)^T, C = pc = (cxx, cxy, cyy) the path covariance since the nearest
    anchor. Semi-axes are sqrt(CHI2_95 * eigenvalue) in metres; bearing is the major axis clockwise from north in
    [0, 180), 0 when the ellipse is a circle. None when the fit has no s0 (two anchors) or pc is not usable."""
    if fit is None or fit.get("s0") is None or not isinstance(pc, (list, tuple)) or len(pc) != 3 or not finite(*pc, p.real, p.imag):
        return None
    z = fit["z"]
    mz = abs(z)
    if mz <= 0.0:
        return None
    c, s = z.real / mz, z.imag / mz
    cxx, cxy, cyy = pc
    rxx = c * c * cxx - 2 * c * s * cxy + s * s * cyy
    rxy = c * s * (cxx - cyy) + (c * c - s * s) * cxy
    ryy = s * s * cxx + 2 * c * s * cxy + c * c * cyy
    var_fit = fit["s0"] ** 2 * (1.0 / fit["W"] + abs(p - fit["pbar"]) ** 2 / fit["S"])
    a, b, d = var_fit + mz * mz * rxx, mz * mz * rxy, var_fit + mz * mz * ryy
    half = (a - d) / 2.0
    rad = math.sqrt(half * half + b * b)
    lam_hi, lam_lo = (a + d) / 2.0 + rad, (a + d) / 2.0 - rad
    major = math.sqrt(max(0.0, P["CHI2_95"] * lam_hi))
    minor = math.sqrt(max(0.0, P["CHI2_95"] * lam_lo))
    bearing = 0.0
    if rad > 1e-12:
        phi = 0.5 * math.atan2(2.0 * b, a - d)          # the major axis, counter-clockwise from east
        bearing = (90.0 - math.degrees(phi)) % 180.0
    return major, minor, bearing


def window_fit(anchors):
    """The fit of the last WIN_MAX anchors of a run: anchors is a list of (p, q, sigma, node) in run order, node the step
    index of the anchor in the run. None unless there are at least 2 anchors, at least FIT_MIN_STEPS steps across the
    window, a spread of p, and a step length |z| * STEP_DEF_M inside STEP_MIN_M..STEP_MAX_M. With 4 or more anchors one
    Huber pass follows: a point whose squared normalised residual d2 is above GATE_CHI2 gets its weight cut by
    GATE_CHI2 / d2, and the fit is made once more. Nothing is rejected."""
    win = list(anchors)[-P["WIN_MAX"]:]
    if len(win) < 2 or win[-1][3] - win[0][3] < P["FIT_MIN_STEPS"]:
        return None
    p = [a[0] for a in win]
    q = [a[1] for a in win]
    sg = [a[2] for a in win]
    fit = similarity_fit(p, q, sg)
    if fit is None:
        return None
    if len(win) >= 4:
        w, cut = [], False
        for i, wi in enumerate(fit["w"]):
            d2 = abs(q[i] - fit["z"] * p[i] - fit["t"]) ** 2 / (sg[i] * sg[i])
            if d2 > P["GATE_CHI2"]:
                wi, cut = wi * P["GATE_CHI2"] / d2, True
            w.append(wi)
        if cut:
            again = similarity_fit(p, q, sg, w)
            if again is not None:
                fit = again
    if not P["STEP_MIN_M"] <= abs(fit["z"]) * P["STEP_DEF_M"] <= P["STEP_MAX_M"]:
        return None
    return fit


def inflation(n_anchors, understated=False):
    """The factor on the printed radius: INFL_3 with 3 anchors, INFL_4, INFL_5, and INFL_6 with 6 or more (the variance
    is estimated with 2n - 4 degrees of freedom, so few anchors need a wider multiplier); None below 3 anchors. When
    the declared accuracies were found understated, at least INFL_UNDER."""
    if isinstance(n_anchors, bool) or not finite(n_anchors) or n_anchors < 3:
        return None
    n = int(n_anchors)
    f = {3: P["INFL_3"], 4: P["INFL_4"], 5: P["INFL_5"]}.get(n, P["INFL_6"])
    return max(f, P["INFL_UNDER"]) if understated else f


def live_estimate(fit, k, p_now, pc_since, last=None):
    """The position of the walker now, {"x", "y", "r", "el", "k"} in the plane of the anchors, or None.

    fit: window_fit's result (or None), k: the number of anchors behind the estimate, p_now: the nominal-path point now
    (complex), pc_since: path_cov since the last anchor, last: the last anchor's position as a complex number.
      k = 0                      nothing;
      k = 1, or no valid fit     the last anchor, no radius (k reported as 1);
      k = 2                      the fitted position, no radius and no ellipse;
      k >= 3                     the fitted position, its 95% ellipse times inflation(k); r is the major semi-axis in
                                 metres to 0.1 m, el = [major, minor, bearing]."""
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        return None
    if k == 1 or fit is None:
        if last is None:
            return None
        return {"x": last.real, "y": last.imag, "r": None, "el": None, "k": 1}
    pos = fit["z"] * p_now + fit["t"]
    if k == 2:
        return {"x": pos.real, "y": pos.imag, "r": None, "el": None, "k": 2}
    ell = ellipse95(fit, p_now, pc_since)
    if ell is None:
        return {"x": pos.real, "y": pos.imag, "r": None, "el": None, "k": k}
    f = inflation(k)
    major, minor = ell[0] * f, ell[1] * f
    return {"x": pos.real, "y": pos.imag, "r": rnd(major * 10.0) / 10.0, "el": [major, minor, ell[2]], "k": k}


def turning_deg(headings):
    """How much a stretch turns, in degrees: the circular mean heading of each consecutive full block of TURN_BLOCK
    steps, unwrapped along the stretch, and the largest minus the smallest of those means. 0 with fewer than 2 blocks."""
    nb = P["TURN_BLOCK"]
    means = []
    for i in range(0, len(headings) - nb + 1, nb):
        blk = headings[i:i + nb]
        means.append(math.atan2(sum(math.sin(h) for h in blk), sum(math.cos(h) for h in blk)))
    if len(means) < 2:
        return 0.0
    un = [means[0]]
    for m in means[1:]:
        un.append(un[-1] + (m - un[-1] + math.pi) % TAU - math.pi)
    return math.degrees(max(un) - min(un))


def bound_exceeded(dist_m, steps, lost, acc_a, acc_b):
    """True when a fix is farther from the previous one than the counted steps explain:
    dist > JUMP_K * (steps + lost) * STEP_MAX_M + JUMP_SLACK_M + acc_a + acc_b. A warning only; nothing is rejected."""
    if not finite(dist_m, steps, lost, acc_a, acc_b):
        return False
    return dist_m > P["JUMP_K"] * (steps + lost) * P["STEP_MAX_M"] + P["JUMP_SLACK_M"] + acc_a + acc_b


def point_from_fit(seg, fit, n):
    """The point after n steps of a fitted segment: {"lat", "lon", "r", "state", "since", "to", "n"} or None. There is
    no radius here ("r" is None): the two-fix fit has no covariance; radii come from gps/walkadjust.py."""
    if fit is None or not fit["pts"] or isinstance(n, bool) or not finite(n):
        return None
    total = fit["n"]
    k = max(0, min(total, int(n)))
    lat, lon = fit["pts"][k]
    closed = fit["state"] in ("closed", "unfitted")
    since = k
    to = total - k if closed else None
    return {"lat": lat, "lon": lon, "r": None, "state": fit["state"], "since": since, "to": to, "n": k}


def point_at(seg, n):
    """Where the segment says the walker was after n steps (see point_from_fit); None when there is nothing to say."""
    return point_from_fit(seg, fit_segment(seg), n)


def point_at_time(seg, t_ms):
    """The same, for a moment: the number of steps taken by then (from the step intervals) picks the point."""
    times = step_times(seg)
    if times is None or not finite(t_ms):
        return None
    k = 0
    for v in times:
        if v <= t_ms:
            k += 1
        else:
            break
    return point_at(seg, k)
