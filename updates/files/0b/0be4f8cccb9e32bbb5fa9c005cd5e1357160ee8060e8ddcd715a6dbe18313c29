"""From a raw phone log to one honest position: choose the path, run it, combine the epochs, say how good it is.

Paths (PLAN_gnss.md section 4):
    code  every epoch by single-point positioning (broadcast orbits), then a robust static combine; no base, no products.
          Under about 20 minutes this is all there is. Label "Code".
    ppp   20 minutes or more, a phone that tracks carrier phase on two frequencies (class A/B), precise orbits and
          clocks available: PPP-static. Label "PPP".
    ppk   a base station's observations (RINEX or a second phone log): static baseline, float. Label "Float";
          "Fixed" only when ambiguity resolution was switched on by a person (it is off in the preset).

Nothing here claims more than was measured: ``estimate()`` is the plan's honest estimate (it never goes below the
scatter of the epochs themselves), and ``agreement()`` refuses to call a result an improvement when it lands far from
what the phone itself reported. All numbers are defaults in CONSTANTS and "uncalibrated" until field data exists.
"""
import math
import os

import numpy as np

from . import gtime, presets, products, rawlog, rinex, rtklib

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


# ---- the whole run -----------------------------------------------------------------------------------------------------------------------
def _nav_for(first_t, last_t, manual_nav, offline, progress, cancelled, opener=None):
    if manual_nav:
        return [products.use_file(manual_nav).path], "chosen by hand"
    paths, src = [], ""
    for d in products.days_needed(first_t, last_t, margin_s=0):
        try:
            f = products.fetch_brdc(d, offline=offline, opener=opener, progress=progress, cancelled=cancelled)
        except products.Offline as e:
            raise SolveError("offline", "no navigation data and no internet: choose a broadcast navigation file by hand (%s)" % e) from e
        except products.ProductError as e:
            raise SolveError("no_nav", "navigation data for %s could not be fetched: %s" % (d, e)) from e
        paths.append(f.path)
        src = f.source
    return paths, src


def improve(log, workdir=None, base_log=None, base_obs=None, base_llh=None, manual_nav=None, offline=False,
            use_products=True, gnss_class=None, phone=None, force_path=None, rinex_opts=None, preset_overrides=None,
            progress=None, cancelled=None, opener=None, constants=CONSTANTS):
    """Raw log (RawLog) -> result dict. Never changes the log. ``base_log`` (RawLog) or ``base_obs`` (a RINEX file) with
    ``base_llh`` (the base's known position) turn on the PPK path. ``force_path`` ('code'/'ppp'/'ppk') is for tests.
    Raises SolveError with a code the dialog can translate."""
    say = progress or (lambda frac, text: None)
    work = workdir or rtklib.ascii_workdir()
    os.makedirs(work, exist_ok=True)
    phone = phone if phone is not None else log.phone_position()
    warnings = []

    say(0.05, "Converting the phone log")
    want_base = bool(base_log is not None or base_obs)
    o = rinex_opts or rinex.Options()
    if o.approx_llh is None and phone:
        o.approx_llh = (phone["lat"], phone["lon"], phone["alt"])
    if want_base and not o.align_s:
        o.align_s = 1.0
    obs_path = os.path.join(work, "rover.obs")
    sess = rinex.convert(log, obs_path, opts=o)
    if len(sess.epochs) < constants["min_epochs"]:
        raise SolveError("too_short", "only %d usable epochs in the log (%s)" % (len(sess.epochs), dict(sess.stats)))
    first, last = sess.epochs[0], sess.epochs[-1]
    duration = last.gps_s - first.gps_s
    cls = gnss_class or infer_class(sess)
    has_phase = any(ob["L"] is not None for e in sess.epochs[:: max(1, len(sess.epochs) // 50)] for per in e.sats.values() for ob in per.values())

    # navigation data first: without it nothing can be computed
    say(0.15, "Getting the broadcast navigation data")
    nav_paths, nav_src = _nav_for(first.gps_s, last.gps_s, manual_nav, offline, None, cancelled, opener)

    # base station
    base_path = None
    if want_base:
        if base_obs:
            base_path = base_obs
        else:
            bo = rinex.Options(align_s=1.0, approx_llh=base_llh)
            base_path = os.path.join(work, "base.obs")
            bs = rinex.convert(base_log, base_path, opts=bo)
            if len(bs.epochs) < constants["min_epochs"]:
                raise SolveError("base_too_short", "the base log has only %d usable epochs" % len(bs.epochs))
        if not base_llh:
            warnings.append("base_position_from_header")

    # precise products when the long path might be chosen
    precise_files, atx, prod_label = [], None, ""
    products_ok = False
    if use_products and not want_base and duration >= constants["ppp_min_duration_s"] and cls in ("A", "B"):
        say(0.25, "Getting precise orbits and clocks")
        try:
            for d in products.days_needed(first.gps_s, last.gps_s):
                orb, clk, prod_label = products.fetch_precise(d, offline=offline, opener=opener, cancelled=cancelled)
                precise_files += [orb.path, clk.path]
            products_ok = True
            try:
                atx = products.fetch_atx(offline=offline, opener=opener, cancelled=cancelled).path
            except products.ProductError:
                warnings.append("no_antenna_file")
        except products.ProductError as e:
            warnings.append("no_precise_products")
            precise_files = []
            if force_path == "ppp":
                raise SolveError("no_products", str(e)) from e

    path, why = choose_path(duration, want_base, cls, products_ok, has_phase, constants)
    if force_path:
        path, why = force_path, "forced"
    systems = "".join(sorted(sess.obs_types))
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
    say(1.0, "Done")
    return {
        "ok": agr["ok"], "method": method, "label": label, "path": path, "path_reason": why,
        "lat": comb["lat"], "lon": comb["lon"], "alt": comb["alt"], "r68": est["r68"], "r95": est["r95"],
        "n_eff": est["n_eff"], "n_epochs": comb["n"], "n_used": comb["n_used"], "duration_s": duration,
        "sigma_h": comb["sigma_h"], "sigma_u": comb["sigma_u"], "quality": comb["quality"],
        "dist_to_phone_m": agr["dist_m"], "agreement": agr, "refused": None if agr["ok"] else REFUSED,
        "phone": phone, "gnss_class": cls, "systems": systems, "warnings": warnings,
        "nav_source": nav_src, "products": prod_label, "stats": dict(sess.stats), "first_gps_s": first.gps_s,
        "last_gps_s": last.gps_s, "files": {"obs": obs_path, "pos": pos_path, "base": base_path, "nav": nav_paths},
        "uncalibrated": True,
    }


class _Cancel:
    """external_tools.run wants an object with isCanceled(); callers here pass a plain function."""

    def __init__(self, fn):
        self.fn = fn

    def isCanceled(self):  # noqa: N802 (QGIS style, as external_tools expects)
        return bool(self.fn())
