"""From a raw phone log to one honest position: choose the path, run it, combine the epochs, say how good it is.

Paths (PLAN_gnss.md section 4):
    code  every epoch by single-point positioning (broadcast orbits), then a robust static combine; no base, no products.
          Under about 20 minutes this is all there is. Label "Code".
    ppp   20 minutes or more, a phone that tracks carrier phase on two frequencies (class A/B), precise orbits and
          clocks available: PPP-static. Label "PPP".
    ppk   a base station's observations (RINEX or a second phone log): static baseline, float. Label "Float";
          "Fixed" only when ambiguity resolution was switched on by a person (it is off in the preset).

A PPK result is only as good as the base position it starts from. With coordinates typed for the base it is a
position; with none, the base is where its phone (or its RINEX header) says it is, so the result is **relative** to
that point and the base's own uncertainty is added to what is reported.

Nothing here claims more than was measured: ``estimate()`` is the plan's honest estimate (it never goes below the
scatter of the epochs themselves), and ``agreement()`` refuses to call a result an improvement when it lands far from
what the phone itself reported. All numbers are defaults in CONSTANTS and "uncalibrated" until field data exists.
"""
import datetime as _dt
import math
import os
import re
import shutil

import numpy as np

from . import gtime, presets, products, rawlog, rinex, rtklib

MAX_INPUT_BYTES = 256 * 1024 * 1024   # refuse unexpectedly huge files before reading into memory
_RNX3_EPOCH = re.compile(r"^>\s*(\d{4})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d+(?:\.\d+)?)")
_RNX2_EPOCH = re.compile(r"^\s+(\d{2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d+(?:\.\d+)?)\s+[0-6]\s+\d+")

CONSTANTS = {
    "min_epochs": 10,                 # fewer epochs than this: nothing worth averaging
    "ppp_min_duration_s": 20 * 60,    # PPP needs time to converge
    "ppk_min_duration_s": 60,
    "tail_fraction": 0.25,            # PPP/PPK: the last quarter of the epochs is the converged part
    "tail_min_epochs": 10,
    "tukey_c": 4.685,                 # robust mean: Tukey biweight tuning constant (in sigmas)
    "sigma_floor_m": 0.05,
    "n_eff_cap": 8.0,                 # honest estimate (same constants as the phone page's averaging)
    "n_eff_period_s": 60.0,
    "r68_scatter_k": 1.51,            # r68 = 1.51 x the per-axis sigma of a round normal error
    "r95_over_r68": 2.0,
    "floor_r68_m": {"code": 0.0, "ppp": 0.3, "ppk": 0.15},
    "gate_min_m": 10.0,               # a result this close to the phone is never refused
    "gate_k": 3.0,                    # ... else it must be within k x the phone's own accuracy + the result's r95
    "gate_phone_acc_floor_m": 5.0,
    "unknown_base_floor_r68_m": 5.0,  # a base nobody surveyed is never counted as better than this
}

LABELS = {"code": "Code", "ppp": "PPP", "ppk_float": "Float", "ppk_fixed": "Fixed"}
REFUSED = "Not improved: the result disagrees with the phone's position"


class SolveError(Exception):
    """A reason the improvement cannot be made; ``code`` is a short key the dialog can translate."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


# ---- classification and the choice of path ---------------------------------------------------------------------------------------
def infer_class(sess):
    """Phone class from what the log actually delivered: A dual frequency with carrier phase, B dual without usable
    phase, C one frequency, N nothing. (The real classification from the capability report overrides this.)"""
    if not sess.epochs:
        return "N"
    dual = phase2 = 0
    n = 0
    for ep in sess.epochs[:: max(1, len(sess.epochs) // 50)]:
        n += 1
        for per in ep.sats.values():
            if len(per) >= 2:
                dual += 1
                if all(ob["L"] is not None for ob in per.values()):
                    phase2 += 1
    if not dual:
        return "C"
    return "A" if phase2 >= 0.5 * dual else "B"


def choose_path(duration_s, have_base, gnss_class, products_ok, has_phase, constants=CONSTANTS):
    """-> (path, reason) with path in code / ppp / ppk."""
    if have_base:
        if has_phase and duration_s >= constants["ppk_min_duration_s"]:
            return "ppk", "base station given"
        return "code", "base station given, but the phone's carrier phase is missing or the session too short"
    if duration_s >= constants["ppp_min_duration_s"] and gnss_class in ("A", "B") and has_phase and products_ok:
        return "ppp", "long session, dual frequency, precise products available"
    if duration_s < constants["ppp_min_duration_s"]:
        return "code", "session shorter than %d minutes" % (constants["ppp_min_duration_s"] // 60)
    if not products_ok:
        return "code", "precise products not available"
    return "code", "phone class %s cannot use carrier phase" % gnss_class


# ---- robust combine ---------------------------------------------------------------------------------------------------------------
def _mad_sigma(x, floor):
    return max(1.4826 * float(np.median(np.abs(x - np.median(x)))), floor)


def robust_center(enu, c=None, floor=None, iters=50):
    """Tukey-biweight mean of per-epoch offsets (n x 3, metres): horizontal epochs are weighted together (an epoch bad in
    east is bad), height on its own. -> dict(center, sigma (per axis, MAD), n, n_used, weights)."""
    c = c or CONSTANTS["tukey_c"]
    floor = floor or CONSTANTS["sigma_floor_m"]
    a = np.asarray(enu, dtype=float).reshape(-1, 3)
    n = len(a)
    if n == 0:
        raise SolveError("no_epochs", "no solutions to combine")
    mu = np.median(a, axis=0)
    sig = np.array([_mad_sigma(a[:, k], floor) for k in range(3)])
    wh = np.ones(n)
    wu = np.ones(n)
    for _ in range(iters):
        dh = np.hypot((a[:, 0] - mu[0]) / sig[0], (a[:, 1] - mu[1]) / sig[1])
        du = np.abs(a[:, 2] - mu[2]) / sig[2]
        wh = np.where(dh < c, (1 - (dh / c) ** 2) ** 2, 0.0)
        wu = np.where(du < c, (1 - (du / c) ** 2) ** 2, 0.0)
        if wh.sum() <= 0 or wu.sum() <= 0:
            break
        new = np.array([np.average(a[:, 0], weights=wh), np.average(a[:, 1], weights=wh), np.average(a[:, 2], weights=wu)])
        moved = float(np.max(np.abs(new - mu)))
        mu = new
        if moved < 1e-5:
            break
    return {"center": mu, "sigma": sig, "n": n, "n_used": int(np.sum(wh > 0)), "n_used_u": int(np.sum(wu > 0)), "weights_h": wh}


def _enu_about(pf, mask, ref=None):
    """Per-epoch offsets (n x 3) from a reference (median position) and that reference as (lat, lon, h)."""
    lat, lon, h = pf.lat[mask], pf.lon[mask], pf.h[mask]
    if ref is None:
        ref = (float(np.median(lat)), float(np.median(lon)), float(np.median(h)))
    r = gtime.llh_to_ecef(*ref)
    out = np.zeros((len(lat), 3))
    for i in range(len(lat)):
        x, y, z = gtime.llh_to_ecef(lat[i], lon[i], h[i])
        out[i] = gtime.ecef_to_enu(x - r[0], y - r[1], z - r[2], ref[0], ref[1])
    return out, ref


def _enu_to_llh(ref, enu):
    m = gtime.enu_matrix(ref[0], ref[1])
    dx = sum(enu[k] * m[k][0] for k in range(3))
    dy = sum(enu[k] * m[k][1] for k in range(3))
    dz = sum(enu[k] * m[k][2] for k in range(3))
    r = gtime.llh_to_ecef(*ref)
    return gtime.ecef_to_llh(r[0] + dx, r[1] + dy, r[2] + dz)


def combine(pf, method, constants=CONSTANTS):
    """Epoch solutions (PosFile) -> one position. For ``code`` every epoch counts; for ``ppp`` / ``ppk`` the converged
    tail does. -> dict(lat, lon, alt, sigma_h (MAD, m), sigma_u, n, n_used, acc_med_m (the solver's own formal horizontal
    sigma, median), quality (dict Q -> count over the used part))."""
    if len(pf) < 1:
        raise SolveError("no_solutions", "the solver wrote no solutions")
    mask = np.ones(len(pf), dtype=bool)
    if method in ("ppp", "ppk"):
        n_tail = max(constants["tail_min_epochs"], int(len(pf) * constants["tail_fraction"]))
        mask = np.zeros(len(pf), dtype=bool)
        mask[-n_tail:] = True
    sel = pf.select(mask)
    enu, ref = _enu_about(sel, np.ones(len(sel), dtype=bool))
    rc = robust_center(enu, constants["tukey_c"], constants["sigma_floor_m"])
    lat, lon, h = _enu_to_llh(ref, rc["center"])
    sd_h = np.hypot(sel.sdn, sel.sde)
    sd_h = sd_h[np.isfinite(sd_h) & (sd_h > 0)]
    sigma_h = float(math.hypot(rc["sigma"][0], rc["sigma"][1]) / math.sqrt(2.0))      # per-axis sigma of the horizontal scatter
    return {"lat": lat, "lon": lon, "alt": h, "sigma_h": sigma_h, "sigma_u": float(rc["sigma"][2]),
            "n": len(sel), "n_used": rc["n_used"], "acc_med_m": float(np.median(sd_h)) if len(sd_h) else math.nan,
            "quality": sel.quality_counts(), "tail_start_t": float(sel.t[0]), "tail_end_t": float(sel.t[-1])}


# ---- how good is it, honestly --------------------------------------------------------------------------------------------------------
def estimate(path, duration_s, comb, constants=CONSTANTS):
    """The plan's honest estimate: n_eff = min(8, 1 + duration / 60 s); r68 = max(formal * max(0.6, 1/sqrt(n_eff)),
    1.51 * scatter of the epochs), with a floor per method; r95 = 2 * r68. Never less than the scatter itself."""
    n_eff = min(constants["n_eff_cap"], 1.0 + duration_s / constants["n_eff_period_s"])
    formal = comb["acc_med_m"]
    if not math.isfinite(formal):
        formal = 0.0
    r68 = max(formal * max(0.6, 1.0 / math.sqrt(n_eff)), constants["r68_scatter_k"] * comb["sigma_h"],
              constants["floor_r68_m"].get(path, 0.0))
    return {"r68": r68, "r95": r68 * constants["r95_over_r68"], "n_eff": n_eff}


def agreement(lat, lon, r95, phone, constants=CONSTANTS):
    """Is the result plausible next to what the phone itself reported? -> dict(ok, checked, dist_m, allowed_m, reason).
    No phone position means it cannot be checked (checked False, ok True): the caller shows that."""
    if not phone:
        return {"ok": True, "checked": False, "dist_m": None, "allowed_m": None, "reason": "no phone position to compare with"}
    d = gtime.horizontal_distance_m(phone["lat"], phone["lon"], lat, lon)
    acc = phone.get("acc")
    acc = acc if acc and math.isfinite(acc) else constants["gate_phone_acc_floor_m"]
    acc = max(acc, constants["gate_phone_acc_floor_m"])
    allowed = max(constants["gate_min_m"], constants["gate_k"] * acc + r95)
    ok = d <= allowed
    return {"ok": ok, "checked": True, "dist_m": d, "allowed_m": allowed, "reason": "" if ok else REFUSED}


def method_label(path, quality):
    """'Code', 'PPP', 'Float' or 'Fixed' from the path and the solver's quality flags over the used epochs."""
    if path == "code":
        return LABELS["code"], "code"
    if path == "ppp":
        return LABELS["ppp"], "ppp"
    fixed = quality.get(rtklib.Q_FIX, 0)
    total = sum(quality.values()) or 1
    if fixed / total > 0.5:
        return LABELS["ppk_fixed"], "ppk_fixed"
    return LABELS["ppk_float"], "ppk_float"


def is_rinex_obs(path):
    """True when ``path`` starts with a RINEX observation file header."""
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return False
    if head[:4] == b"BGN1" or head[:2] == b"\x1f\x8b":
        return False
    first = head.decode("ascii", "ignore").splitlines()[:5]
    for ln in first:
        if "RINEX VERSION / TYPE" in ln:
            kind = ln[20:40].upper()
            return kind.startswith("O") or "OBSERVATION" in kind
    return False


def _gps_sec(y, mo, d, h, mi, s):
    base = _dt.datetime(y, mo, d, h, mi, int(s))
    return (base - gtime.GPS_EPOCH).total_seconds() + (s - int(s))


def rinex_summary(path):
    """Inspect a RINEX 2/3 observation file -> dict(n_epochs, first_gps_s, last_gps_s, duration_s, systems,
    has_phase, gnss_class, approx_llh)."""
    if not os.path.isfile(path):
        raise SolveError("bad_input", "file not found: " + path)
    if os.path.getsize(path) > MAX_INPUT_BYTES:
        raise SolveError("bad_input", "file is too large to post-process here")
    ver = 3.0
    obs_by_sys = {}
    v2_types = []
    approx_llh = None
    first_s = last_s = None
    n_epochs = 0
    in_header = True
    cur_sys = None
    with open(path, "r", encoding="ascii", errors="replace") as f:
        for line in f:
            if in_header:
                lbl = line[60:80].strip()
                if lbl == "RINEX VERSION / TYPE":
                    try:
                        ver = float(line[:9].strip())
                    except ValueError:
                        ver = 3.0
                    schar = line[40:41].strip().upper()
                    if schar in "GREJCI":
                        obs_by_sys.setdefault(schar, [])
                elif lbl == "APPROX POSITION XYZ":
                    parts = line[:60].split()
                    if len(parts) >= 3:
                        try:
                            x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
                            if math.hypot(x, y) > 1000 or abs(z) > 1000:
                                approx_llh = gtime.ecef_to_llh(x, y, z)
                        except ValueError:
                            pass
                elif lbl == "SYS / # / OBS TYPES":
                    schar = line[0:1].strip().upper()
                    if schar:
                        cur_sys = schar
                    if cur_sys:
                        obs_by_sys.setdefault(cur_sys, []).extend(line[7:60].split())
                elif lbl == "# / TYPES OF OBSERV":
                    v2_types.extend(line[10:60].split())
                elif lbl == "END OF HEADER":
                    in_header = False
                continue
            m = _RNX3_EPOCH.match(line) if ver >= 3.0 else _RNX2_EPOCH.match(line)
            if m:
                y = int(m.group(1))
                if ver < 3.0:
                    y += 1900 if y >= 80 else 2000
                try:
                    t = _gps_sec(y, int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), float(m.group(6)))
                except ValueError:
                    continue
                if first_s is None:
                    first_s = t
                last_s = t
                n_epochs += 1
    if not obs_by_sys and v2_types:
        obs_by_sys["G"] = v2_types
    systems = "".join(s for s in "GREJCI" if s in obs_by_sys) or "GREC"
    all_obs = [o for vals in obs_by_sys.values() for o in vals]
    has_phase = any(o.startswith("L") for o in all_obs)
    bands = {o[1:2] for o in all_obs if len(o) >= 2 and o[0] in ("C", "P", "L")}
    phase_bands = {o[1:2] for o in all_obs if len(o) >= 2 and o[0] == "L"}
    if len(bands) >= 2 and len(phase_bands) >= 2:
        cls = "A"
    elif len(bands) >= 2:
        cls = "B"
    elif bands:
        cls = "C"
    else:
        cls = "N"
    return {"n_epochs": n_epochs, "first_gps_s": first_s or 0.0, "last_gps_s": last_s or 0.0,
            "duration_s": max(0.0, (last_s - first_s) if (first_s is not None and last_s is not None) else 0.0),
            "systems": systems, "has_phase": has_phase, "gnss_class": cls, "approx_llh": approx_llh}


def _stage_ascii(path, work, alias):
    """Copy a file into the ASCII work folder when its own path is non-ASCII (RTKLIB uses ANSI C fopen)."""
    if not path:
        return None
    if str(path).isascii():
        return path
    dst = os.path.join(work, alias)
    shutil.copyfile(path, dst)
    return dst


# ---- the whole run -----------------------------------------------------------------------------------------------------------------------
def _nav_for(first_t, last_t, manual_nav, offline, progress, cancelled, opener=None, work=None):
    if manual_nav:
        p = products.use_file(manual_nav).path
        return [_stage_ascii(p, work, "manual.nav") if work else p], "chosen by hand"
    paths, src = [], ""
    for i, d in enumerate(products.days_needed(first_t, last_t, margin_s=0)):
        try:
            f = products.fetch_brdc(d, offline=offline, opener=opener, progress=progress, cancelled=cancelled)
        except products.Offline as e:
            raise SolveError("offline", "no navigation data and no internet: choose a broadcast navigation file by hand (%s)" % e) from e
        except products.ProductError as e:
            raise SolveError("no_nav", "navigation data for %s could not be fetched: %s" % (d, e)) from e
        paths.append(_stage_ascii(f.path, work, f"brdc_{i}.rnx") if work else f.path)
        src = f.source
    return paths, src


def improve(log=None, workdir=None, base_log=None, base_obs=None, base_llh=None, manual_nav=None, offline=False,
            use_products=True, gnss_class=None, phone=None, force_path=None, rinex_opts=None, preset_overrides=None,
            progress=None, cancelled=None, opener=None, constants=CONSTANTS, rover_obs=None):
    """Raw log (RawLog) or RINEX observation file (``rover_obs``) -> result dict. Never changes the inputs.
    ``base_log`` (RawLog) or ``base_obs`` (a RINEX file) turn on the PPK path; ``base_llh`` is the base's known
    position (lat, lon, ellipsoidal height), without it the result is relative to the base. ``force_path`` ('code'/'ppp'/'ppk') is for tests. Raises SolveError with a code the dialog can translate."""
    say = progress or (lambda frac, text: None)
    work = workdir or rtklib.ascii_workdir()
    os.makedirs(work, exist_ok=True)
    if log is None and not rover_obs:
        raise SolveError("bad_input", "no GNSS log or RINEX file was given")
    if phone is None and log is not None:
        phone = log.phone_position()
    warnings = []
    want_base = bool(base_log is not None or base_obs)
    if base_llh is not None and (len(base_llh) != 3 or any(v is None or not math.isfinite(v) for v in base_llh)):
        raise SolveError("bad_input", "the base needs latitude, longitude and ellipsoidal height")
    if rover_obs and log is None:
        say(0.05, "Reading the RINEX observation file")
        rs = rinex_summary(rover_obs)
        if rs["n_epochs"] < constants["min_epochs"]:
            raise SolveError("too_short", "only %d usable epochs in the RINEX file" % rs["n_epochs"])
        obs_path = _stage_ascii(rover_obs, work, "rover.obs")
        first_s, last_s, duration = rs["first_gps_s"], rs["last_gps_s"], rs["duration_s"]
        cls = gnss_class or rs["gnss_class"]
        has_phase = rs["has_phase"]
        systems = rs["systems"]
        stats = {"rinex_epochs": rs["n_epochs"]}
    else:
        say(0.05, "Converting the phone log")
        o = rinex_opts or rinex.Options()
        if o.approx_llh is None and phone:
            o.approx_llh = (phone["lat"], phone["lon"], phone["alt"])
        if want_base and not o.align_s:
            o.align_s = 1.0
        obs_path = os.path.join(work, "rover.obs")
        sess = rinex.convert(log, obs_path, opts=o)
        if len(sess.epochs) < constants["min_epochs"]:
            raise SolveError("too_short", "only %d usable epochs in the log (%s)" % (len(sess.epochs), dict(sess.stats)))
        first_s, last_s = sess.epochs[0].gps_s, sess.epochs[-1].gps_s
        duration = last_s - first_s
        cls = gnss_class or infer_class(sess)
        has_phase = any(ob["L"] is not None for e in sess.epochs[:: max(1, len(sess.epochs) // 50)]
                        for per in e.sats.values() for ob in per.values())
        systems = "".join(sorted(sess.obs_types))
        stats = dict(sess.stats)

    if cancelled is not None and cancelled():
        raise SolveError("cancelled", "cancelled")

    # navigation data first: without it nothing can be computed
    say(0.15, "Getting the broadcast navigation data")
    nav_paths, nav_src = _nav_for(first_s, last_s, manual_nav, offline, None, cancelled, opener, work=work)

    # base station
    base_path = None
    base_source, base_acc = None, 0.0          # "known" / "phone" / "header", and the r68 of an unsurveyed base (m)
    if want_base:
        if base_obs:
            base_path = _stage_ascii(base_obs, work, "base.obs")
        else:
            bo = rinex.Options(align_s=1.0, approx_llh=base_llh)
            base_path = os.path.join(work, "base.obs")
            bs = rinex.convert(base_log, base_path, opts=bo)
            if len(bs.epochs) < constants["min_epochs"]:
                raise SolveError("base_too_short", "the base log has only %d usable epochs" % len(bs.epochs))
        floor = constants["unknown_base_floor_r68_m"]
        if base_llh:
            base_source = "known"
        elif base_obs:
            if not rinex_summary(base_obs)["approx_llh"]:
                raise SolveError("base_no_position", "the base RINEX header has no position")
            base_source, base_acc = "header", floor
        else:
            fix = base_log.phone_position()
            if not fix:
                raise SolveError("base_no_position", "the base log has no position fix")
            acc = fix.get("acc")
            base_source, base_acc = "phone", max(acc, floor) if acc and math.isfinite(acc) else floor

    if cancelled is not None and cancelled():
        raise SolveError("cancelled", "cancelled")

    # precise products when the long path might be chosen
    precise_files, atx, prod_label = [], None, ""
    products_ok = False
    if use_products and not want_base and duration >= constants["ppp_min_duration_s"] and cls in ("A", "B"):
        say(0.25, "Getting precise orbits and clocks")
        try:
            for i, d in enumerate(products.days_needed(first_s, last_s)):
                orb, clk, prod_label = products.fetch_precise(d, offline=offline, opener=opener, cancelled=cancelled)
                precise_files += [_stage_ascii(orb.path, work, f"orb_{i}.sp3"),
                                  _stage_ascii(clk.path, work, f"clk_{i}.clk")]
            products_ok = True
            try:
                atx_p = products.fetch_atx(offline=offline, opener=opener, cancelled=cancelled).path
                atx = _stage_ascii(atx_p, work, "igs20.atx")
            except products.ProductError:
                warnings.append("no_antenna_file")
        except products.ProductError as e:
            warnings.append("no_precise_products")
            precise_files = []
            if force_path == "ppp":
                raise SolveError("no_products", str(e)) from e

    if cancelled is not None and cancelled():
        raise SolveError("cancelled", "cancelled")

    path, why = choose_path(duration, want_base, cls, products_ok, has_phase, constants)
    if force_path:
        path, why = force_path, "forced"
    preset = {"code": "phone_code", "ppp": "phone_ppp_static", "ppk": "phone_ppk_static"}[path]
    ov = dict(preset_overrides or {})
    if path == "ppk" and base_llh:
        ov.update({"ant2-postype": "llh", "ant2-pos1": "%.9f" % base_llh[0], "ant2-pos2": "%.9f" % base_llh[1],
                   "ant2-pos3": "%.4f" % base_llh[2]})
    opts = presets.build(preset, systems=systems, overrides=ov, satant=atx if path == "ppp" else None)
    if path == "ppp" and not precise_files:
        opts["pos1-sateph"] = "brdc"
        warnings.append("ppp_on_broadcast_orbits")
    say(0.4, "Running RTKLIB (%s)" % preset)
    pos_path = os.path.join(work, "solution.pos")
    res = rtklib.run(obs_path, nav_paths, pos_path, opts, base_obs=base_path if path == "ppk" else None,
                     precise_files=precise_files if path == "ppp" else (), feedback=cancelled and _Cancel(cancelled))
    pf = rtklib.parse_pos(pos_path)
    say(0.85, "Combining the epochs")
    if len(pf) < 1:
        raise SolveError("no_solutions", "RTKLIB produced no solution: " + res.tail())
    comb = combine(pf, path, constants)
    est = estimate(path, duration, comb, constants)
    agr = agreement(comb["lat"], comb["lon"], est["r95"], phone, constants)
    label, method = method_label(path, comb["quality"])
    # the check above compares with the rover's phone; what is reported also carries the base's own error
    r68, sigma_u = est["r68"], comb["sigma_u"]
    relative = path == "ppk" and base_source in ("phone", "header")
    if relative:
        r68 = math.hypot(r68, base_acc)
        sigma_u = math.hypot(sigma_u, 1.5 * base_acc)          # GNSS height is about 1.5 times worse
        label += " (relative)"
        warnings.append("relative_phone_base" if base_source == "phone" else "relative_header_base")
    if want_base and path != "ppk":
        warnings.append("base_not_used")
    say(1.0, "Done")
    return {
        "ok": agr["ok"], "method": method, "label": label, "path": path, "path_reason": why,
        "lat": comb["lat"], "lon": comb["lon"], "alt": comb["alt"], "r68": r68,
        "r95": r68 * constants["r95_over_r68"], "relative": relative, "relative_r68": est["r68"],
        "base_source": base_source if path == "ppk" else None, "base_r68": base_acc if relative else None,
        "n_eff": est["n_eff"], "n_epochs": comb["n"], "n_used": comb["n_used"], "duration_s": duration,
        "sigma_h": comb["sigma_h"], "sigma_u": sigma_u, "quality": comb["quality"],
        "dist_to_phone_m": agr["dist_m"], "agreement": agr, "refused": None if agr["ok"] else REFUSED,
        "phone": phone, "gnss_class": cls, "systems": systems, "warnings": warnings,
        "nav_source": nav_src, "products": prod_label, "stats": stats, "first_gps_s": first_s,
        "last_gps_s": last_s, "files": {"obs": obs_path, "pos": pos_path, "base": base_path, "nav": nav_paths},
        "uncalibrated": True,
    }


class _Cancel:
    """external_tools.run wants an object with isCanceled(); callers here pass a plain function."""

    def __init__(self, fn):
        self.fn = fn

    def isCanceled(self):  # noqa: N802 (QGIS style, as external_tools expects)
        return bool(self.fn())
