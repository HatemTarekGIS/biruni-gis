# FROZEN COPY of app/plugins/biruni/gps/walkfit.py as it was before the walk-fit rebuild (learner, radius, learned fit).
# It exists only so scripts/walk_eval.py can score the trial recording against the old behaviour. Do not edit it and
# do not import it from the application.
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

Honesty: nothing in this file states how accurate the result is. The radius is a rule with starting constants that
scripts/walk_eval.py is meant to set from a real recorded walk; until then the app says "not calibrated".
"""
import math

TAU = 2.0 * math.pi
M_DEG = 111320.0

P = {
    "STEP_MIN_M": 0.30, "STEP_MAX_M": 1.20, "STEP_DEF_M": 0.70,
    "FIT_MIN_STEPS": 8, "CLOSE_RATIO": 0.25, "LEARN_ALPHA": 0.1, "LEARN_ALPHA_ANG": 0.5, "LEARN_MIN_SEGS": 5,
    "SEG_MAX_STEPS": 600, "CHUNKS_MAX": 64,
    "R_OPEN": 0.35, "R_CLOSED": 0.10,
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
    """The learned z of an item, [metres, degrees], as a complex number; None when it is not usable."""
    if not isinstance(z, (list, tuple)) or len(z) != 2 or not finite(*z):
        return None
    if not P["STEP_MIN_M"] <= z[0] <= P["STEP_MAX_M"]:
        return None
    r = math.radians(z[1])
    return complex(z[0] * math.cos(r), z[0] * math.sin(r))


def z_to_wire(length, ang):
    """[metres to 3 decimals, degrees in [0, 360) to 1 decimal] from a length and an angle in radians."""
    deg = rnd(math.degrees(ang % TAU) * 10.0) / 10.0
    if deg >= 360.0:
        deg -= 360.0
    return [rnd(length * 1000.0) / 1000.0, deg]


def fit_local(headings, b=None, learned=None):
    """The core, in the local plane. headings: radians, one per step. b: the closing fix as a complex number (metres
    from the opening fix) or None. learned: the learned z as a complex number or None.

    Returns {"f", "pts", "z", "state", "chord"}; pts are n + 1 complex points in metres from the opening fix (empty when
    there is nothing honest to draw), z is the complex number that was used or None.
      f = 1  fitted: the rotation and scale that put the path end on b;
      f = 2  learned z, with the misclosure spread linearly along the path when b is known (Bowditch);
      f = 0  unfitted: the straight line to b (nothing invented), or no points at all when b is not known.
    A closed segment is degenerate (not fitted) when it has fewer than FIT_MIN_STEPS steps, when chord / path is below
    CLOSE_RATIO, or when |z| is outside STEP_MIN_M..STEP_MAX_M.
    """
    n = len(headings)
    p = unit_path(headings)
    chord = abs(p[n])
    if b is None:
        if learned is None or n == 0:
            return {"f": 0, "pts": [], "z": None, "state": "none", "chord": chord}
        return {"f": 2, "pts": [learned * v for v in p], "z": learned, "state": "open", "chord": chord}
    if n >= P["FIT_MIN_STEPS"] and chord > 0.0 and chord / n >= P["CLOSE_RATIO"]:
        z = b / p[n]
        if P["STEP_MIN_M"] <= abs(z) <= P["STEP_MAX_M"]:
            return {"f": 1, "pts": [z * v for v in p], "z": z, "state": "closed", "chord": chord}
    if learned is not None and n > 0:
        q = [learned * v for v in p]
        miss = b - q[n]
        return {"f": 2, "pts": [q[i] + miss * (i / n) for i in range(n + 1)], "z": learned, "state": "closed", "chord": chord}
    if n == 0:
        return {"f": 0, "pts": [0j], "z": None, "state": "unfitted", "chord": chord}
    return {"f": 0, "pts": [b * (i / n) for i in range(n + 1)], "z": None, "state": "unfitted", "chord": chord}


def check_segment(seg, n_max=None):
    """(headings in radians, step bytes) of a segment dict, or None when it is not usable. A segment is
    {"a": [lat, lon, acc], "b": [lat, lon, acc] or None, "n", "h", "s", "z": [m, deg] or None, "t", "d"}."""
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
    {"f", "pts": [[lat, lon], ...], "z": [metres, degrees] or None, "state": "open" | "closed" | "unfitted" | "none",
    "n"}. A "z" in the segment is the learned z that was in force when it was recorded."""
    chk = check_segment(seg)
    if chk is None:
        return None
    heads, _ = chk
    a = seg["a"]
    b = None
    if seg.get("b") is not None:
        bx, by = to_plane(a[0], a[1], seg["b"][0], seg["b"][1])
        b = complex(bx, by)
    out = fit_local(heads, b, z_from_wire(seg.get("z")))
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


# ---- the learner
class Learner:
    """Learns |z| (the step length) as a running average over fitted segments, and carries arg z (the heading offset)
    from one segment to the next while the sensor reference persists. A carry change or a sensor restart calls
    reset_angle(): the angle is unknown again, the length is kept."""

    def __init__(self):
        self.length, self.ang, self.segs = None, None, 0

    @property
    def learned(self):
        return self.segs >= P["LEARN_MIN_SEGS"] and self.length is not None

    def update(self, z):
        """z: complex from a fitted segment (f = 1)."""
        length, ang = abs(z), math.atan2(z.imag, z.real)
        if self.length is None:
            self.length = length
        else:
            self.length += P["LEARN_ALPHA"] * (length - self.length)
        if self.ang is None:
            self.ang = ang
        else:
            d = (ang - self.ang + math.pi) % TAU - math.pi
            self.ang = (self.ang + P["LEARN_ALPHA_ANG"] * d) % TAU
        self.segs += 1

    def reset_angle(self):
        self.ang = None

    def z(self):
        """The learned z as a complex number, or None unless it is learned and its angle is known."""
        if not self.learned or self.ang is None:
            return None
        return complex(self.length * math.cos(self.ang), self.length * math.sin(self.ang))

    def wire(self):
        """The z of an item: [metres, degrees], or None."""
        return None if self.z() is None else z_to_wire(self.length, self.ang)


# ---- how far to trust a point
def radius(steps_since_fix, steps_to_next_fix, learned, acc_m=0.0):
    """The honest radius in metres of a point that many steps after the last fix, or None when the constants are not
    calibrated (learned is False) or an input is not usable.

    open (steps_to_next_fix is None):  sqrt(acc^2 + (R_OPEN * steps_since_fix)^2)
    closed:  sqrt(acc^2 + (R_CLOSED * min(steps_since_fix, steps_to_next_fix))^2)
    R_OPEN and R_CLOSED are metres per step, starting values to be reset by scripts/walk_eval.py."""
    if not learned or not finite(steps_since_fix, acc_m) or steps_since_fix < 0 or acc_m < 0:
        return None
    if steps_to_next_fix is None:
        k, n = P["R_OPEN"], steps_since_fix
    else:
        if not finite(steps_to_next_fix) or steps_to_next_fix < 0:
            return None
        k, n = P["R_CLOSED"], min(steps_since_fix, steps_to_next_fix)
    return math.hypot(acc_m, k * n)


def point_from_fit(seg, fit, n):
    """The point after n steps of a fitted segment: {"lat", "lon", "r", "state", "since", "to", "n"} or None. The
    radius is None unless the segment carries a learned z (the phone sends z only when it is calibrated)."""
    if fit is None or not fit["pts"] or isinstance(n, bool) or not finite(n):
        return None
    total = fit["n"]
    k = max(0, min(total, int(n)))
    lat, lon = fit["pts"][k]
    closed = fit["state"] in ("closed", "unfitted")
    since = k
    to = total - k if closed else None
    acc = seg["a"][2] if len(seg["a"]) > 2 else 0.0
    r = radius(since, to, seg.get("z") is not None, acc)
    return {"lat": lat, "lon": lon, "r": r, "state": fit["state"], "since": since, "to": to, "n": k}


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
