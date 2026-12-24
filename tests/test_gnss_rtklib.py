r"""gnsspp: a simulated phone (tests\gnss_synth.py) through the whole office chain, with the real rnx2rtkp.exe of
RTKLIB-EX 2.5.1: raw lines -> RINEX -> rnx2rtkp -> robust combine -> estimate -> agreement gate.

The simulated receiver sits at a known point; the position that comes out must be that point within the noise that was
put in. Each constellation is also solved alone, which checks GPS, GLONASS, Galileo and BeiDou time handling of the
converter against RTKLIB's own, independent, models. Skips cleanly when rnx2rtkp.exe is not installed.

Run:  engine\bin\python-qgis.bat tests\test_gnss_rtklib.py
"""
import math
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, HERE)

from backup_helpers import Checker  # noqa: E402

import numpy as np  # noqa: E402
from biruni.gnsspp import gtime, presets, rawlog, rinex, rtklib, solve  # noqa: E402
import gnss_synth as gs  # noqa: E402

check = Checker()
work = tempfile.mkdtemp(prefix="biruni_gnss_rtk_")

# ---- the options, no program needed -----------------------------------------------------------------------------------------------
code = presets.build("phone_code")
ppp = presets.build("phone_ppp_static")
ppk = presets.build("phone_ppk_static")
check(code["pos1-posmode"] == "single" and code["pos1-snrmask_L1"] == ",".join(["24"] * 9) and code["pos1-elmask"] == "15"
      and code["pos1-snrmask_r"] == "on", "phone_code: single point, C/N0 mask 24 dB-Hz, elevation 15 degrees")
check(ppp["pos1-posmode"] == "ppp-static" and ppp["pos1-sateph"] == "precise" and ppp["pos1-ionoopt"] == "dual-freq"
      and ppp["pos1-tropopt"] == "est-ztd" and ppp["pos2-armode"] == "off", "phone_ppp_static: PPP static, precise orbits, iono-free, no ambiguity fixing")
check(ppk["pos1-posmode"] == "static" and ppk["pos1-soltype"] == "combined-nophasereset" and ppk["pos2-armode"] == "off"
      and ppk["pos2-rejionno"] == "1" and ppk["pos2-dopthres"] == "5", "phone_ppk_static: combined without phase reset, AR off, innovation 1 m, Doppler slip 5 Hz")
check(list(code) == list(ppp) == list(ppk), "all presets write the same complete list of keys")
check(presets.navsys("GREC") == 45 and presets.navsys("GREJC") == 61, "navigation system numbers")
check(presets.build("phone_code", systems="GE")["pos1-navsys"] == "9", "systems override")
try:
    presets.build("phone_code", overrides={"pos1-nonsense": "1"})
    check(False, "an unknown option key is refused")
except KeyError:
    check(True, "an unknown option key is refused")
conf = rtklib.write_conf(os.path.join(work, "a.conf"), code)
txt = open(conf, "rb").read().decode("ascii")
check(txt.count("\r\n") == txt.count("\n") and "pos1-posmode       =single" in txt, "the .conf is ASCII with CRLF line ends")
d = rtklib.ascii_workdir(parent=work)
check(os.path.isdir(d) and d.isascii(), "the RTKLIB work folder has a plain ASCII path")

# ---- the unit parts of solve ----------------------------------------------------------------------------------------------------------
rng = np.random.default_rng(3)
pts = rng.normal(0, 1.0, (200, 3)) * [1, 1, 2]
pts[:20] += [40.0, -30.0, 50.0]             # 10 % outliers, far away
rc = solve.robust_center(pts)
check(abs(rc["center"][0]) < 0.25 and abs(rc["center"][1]) < 0.25 and abs(rc["center"][2]) < 0.5 and rc["n_used"] <= 185,
      f"the robust centre ignores 10% outliers (centre {np.round(rc['center'], 2)}, {rc['n_used']} of 200 used) while the plain mean is off by {np.round(pts.mean(axis=0), 1)}")
est = solve.estimate("code", 600.0, {"acc_med_m": 4.0, "sigma_h": 1.0})
check(abs(est["n_eff"] - 8.0) < 1e-9 and abs(est["r68"] - max(4.0 * 0.6, 1.51)) < 1e-9 and abs(est["r95"] - 2 * est["r68"]) < 1e-9,
      f"honest estimate: n_eff 8, r68 {est['r68']:.2f}, r95 {est['r95']:.2f} (the plan's formula)")
est2 = solve.estimate("code", 30.0, {"acc_med_m": 1.0, "sigma_h": 3.0})
check(abs(est2["r68"] - 3.0 * 1.51) < 1e-9, "the estimate is never below the scatter of the epochs themselves")
g = solve.agreement(24.0, 46.0, 4.0, {"lat": 24.0, "lon": 46.0001, "acc": 5.0})
check(g["ok"] and g["checked"], f"agreement: {g['dist_m']:.1f} m from the phone is accepted")
g = solve.agreement(24.0, 46.0, 4.0, {"lat": 24.0, "lon": 46.005, "acc": 5.0})
check(not g["ok"] and g["reason"] == "Not improved: the result disagrees with the phone's position", f"agreement: {g['dist_m']:.0f} m from the phone is refused")
check(solve.agreement(24.0, 46.0, 4.0, None)["checked"] is False, "agreement without a phone position says it was not checked")
check(solve.choose_path(300, False, "A", True, True)[0] == "code" and solve.choose_path(1500, False, "A", True, True)[0] == "ppp"
      and solve.choose_path(1500, False, "A", False, True)[0] == "code" and solve.choose_path(1500, False, "C", True, True)[0] == "code"
      and solve.choose_path(300, True, "C", False, True)[0] == "ppk" and solve.choose_path(300, True, "C", False, False)[0] == "code",
      "path choice: short = code, 20+ min dual frequency with products = PPP, a base = PPK")

exe = rtklib.locate()
if not exe:
    print("SKIP rnx2rtkp.exe is not installed (engine\\tools\\rtklib): the program-dependent checks are skipped")
    shutil.rmtree(work, ignore_errors=True)
    check.done()

import subprocess  # noqa: E402

rr = subprocess.run([exe, "-?"], capture_output=True, text=True, timeout=30)
out = rr.stdout + rr.stderr
check("usage: rnx2rtkp" in out, f"rnx2rtkp.exe runs and prints its usage ({exe})")


def enu_err(sim, lat, lon, h):
    x, y, z = gtime.llh_to_ecef(lat, lon, h)
    tx, ty, tz = sim.rx
    return gtime.ecef_to_enu(x - tx, y - ty, z - tz, *sim.rx_llh[:2])


def files(name, sim, **kw):
    d = os.path.join(work, name)
    os.makedirs(d, exist_ok=True)
    nav = os.path.join(d, "nav.nav")
    open(nav, "w").write(sim.nav_text())
    return d, nav


# ---- each constellation alone, single point, through the real program ---------------------------------------------------------------------
NOIATM = {"pos1-ionoopt": "off", "pos1-snrmask_r": "on"}          # the simulator has a troposphere (the model RTKLIB uses) but no ionosphere
t0 = time.time()
for sk, name in (("G", "GPS"), ("R", "GLONASS"), ("E", "Galileo"), ("C", "BeiDou")):
    sim = gs.Sim(start=(2448, 302400.0), n=30, systems=sk, troposphere=True, seed=11)
    d, nav = files("alone_" + sk, sim)
    log = rawlog.parse_text(sim.raw_text())
    rv = os.path.join(d, "rover.obs")
    rinex.convert(log, rv)
    pos = os.path.join(d, "o.pos")
    rtklib.run(rv, [nav], pos, presets.build("phone_code", systems=sk, overrides=NOIATM))
    pf = rtklib.parse_pos(pos)
    errs = np.array([enu_err(sim, pf.lat[i], pf.lon[i], pf.h[i]) for i in range(len(pf))])
    h_med = float(np.median(np.hypot(errs[:, 0], errs[:, 1])))
    u_med = float(np.median(np.abs(errs[:, 2])))
    check(len(pf) >= 25 and h_med < 0.6 and u_med < 1.0, f"{name} alone: {len(pf)} solutions, median error {h_med:.2f} m horizontal, {u_med:.2f} m vertical ({len(sim.sats)} satellites)")

# ---- the full code path with noise, through solve.improve ------------------------------------------------------------------------------------
sim = gs.Sim(start=(2448, 302400.0), n=300, systems="GREC", troposphere=True, noise_m=2.0, seed=5)
d, nav = files("code", sim)
log = rawlog.parse_text(sim.raw_text())
steps = []
res = solve.improve(log, workdir=d, manual_nav=nav, use_products=False, preset_overrides=NOIATM, progress=lambda f, t: steps.append(f))
e = enu_err(sim, res["lat"], res["lon"], res["alt"])
eh = math.hypot(e[0], e[1])
check(res["method"] == "code" and res["label"] == "Code" and res["path"] == "code", f"improve (5 min, no base): path {res['path']}, label {res['label']}: {res['path_reason']}")
check(eh < 0.6 and abs(e[2]) < 1.5, f"2 m of simulated code noise over 300 epochs: robust combine {eh:.2f} m horizontal, {e[2]:.2f} m vertical from the truth")
check(res["r68"] >= 0.5 and res["r95"] == res["r68"] * 2 and eh <= res["r95"] and abs(e[2]) <= res["r95"] * 2,
      f"the honest estimate covers the real error: +-{res['r68']:.1f} m (68%) / +-{res['r95']:.1f} m (95%) against {eh:.2f} m")
check(res["agreement"]["checked"] and res["agreement"]["ok"] and res["ok"] and 3 < res["dist_to_phone_m"] < 10,
      f"the phone's own fix is {res['dist_to_phone_m']:.1f} m away: the result is accepted")
check(res["n_used"] > 250 and res["n_epochs"] == 300 and res["uncalibrated"] is True and steps and steps[-1] == 1.0, "bookkeeping: epochs used, 'uncalibrated', progress reached 100%")
check(os.path.isfile(res["files"]["obs"]) and os.path.isfile(res["files"]["pos"]), "the RINEX and the .pos are kept in the work folder")
# a phone fix 600 m away makes the same result a refusal
far = dict(res["phone"])
far["lat"] += 0.0055
res2 = solve.improve(log, workdir=os.path.join(work, "code2"), manual_nav=nav, use_products=False, preset_overrides=NOIATM, phone=far)
check(not res2["ok"] and res2["refused"] == "Not improved: the result disagrees with the phone's position" and res2["dist_to_phone_m"] > 500,
      f"a result {res2['dist_to_phone_m']:.0f} m from the phone's position is refused, not applied")
# the unmodified preset (broadcast ionosphere model, which the simulator does not have) is still in the right place
res3 = solve.improve(log, workdir=os.path.join(work, "code3"), manual_nav=nav, use_products=False)
e3 = enu_err(sim, res3["lat"], res3["lon"], res3["alt"])
check(math.hypot(e3[0], e3[1]) < 6.0 and abs(e3[2]) < 15.0, f"default preset (Klobuchar default model against an iono-free simulation): {math.hypot(e3[0], e3[1]):.1f} m horizontal, {e3[2]:.1f} m vertical")
# no navigation data and no internet: a clear refusal, not a crash
try:
    solve.improve(log, workdir=os.path.join(work, "code4"), offline=True, use_products=False)
    check(False, "offline with an empty cache is a clear error")
except solve.SolveError as ex:
    check(ex.code in ("offline", "no_nav"), f"offline with nothing cached: SolveError '{ex.code}' (choose a file by hand)")
t_code = time.time() - t0

# ---- PPP static: 20 minutes of dual-frequency phone data -----------------------------------------------------------------------------------------
t1 = time.time()
sim = gs.Sim(start=(2448, 302400.0 - 600), n=1200, systems="GREC", dual=True, troposphere=True, noise_m=1.0, seed=7)
d, nav = files("ppp", sim)
log = rawlog.parse_text(sim.raw_text())
resp = solve.improve(log, workdir=d, manual_nav=nav, use_products=False, force_path="ppp",
                     preset_overrides={"pos1-sateph": "brdc", "stats-eratio1": "100", "stats-eratio5": "100"})
ep = enu_err(sim, resp["lat"], resp["lon"], resp["alt"])
check(resp["method"] == "ppp" and resp["label"] == "PPP" and "ppp_on_broadcast_orbits" in resp["warnings"], f"PPP path: label {resp['label']}, warnings {resp['warnings']}")
check(resp["quality"].get(rtklib.Q_PPP, 0) > 0 and math.hypot(ep[0], ep[1]) < 0.8 and abs(ep[2]) < 3.0,
      f"PPP static, 20 min, 1 m simulated code noise (broadcast orbits): {math.hypot(ep[0], ep[1]):.2f} m horizontal, {ep[2]:.2f} m vertical; r68 {resp['r68']:.2f} m")
check(resp["r68"] >= 0.3 and resp["agreement"]["ok"], "the PPP estimate has its floor and the phone agrees (height converges slowest: see the vertical error above)")
t_ppp = time.time() - t1

# ---- PPK static against a base station (a second simulated receiver 300 m away) ------------------------------------------------------------------
t2 = time.time()
start = (2448, 302400.0 - 300)
base_llh = (24.7160, 46.6770, 598.0)
simr = gs.Sim(start=start, n=600, systems="GREC", dual=True, troposphere=True, noise_m=0.5, seed=7)
simb = gs.Sim(rx_llh=base_llh, start=start, n=600, systems="GREC", dual=True, troposphere=True, noise_m=0.5, seed=7,
              clock_bias_s=-1.1e-6, hw0=9_000_000_000_000)
d, nav = files("ppk", simr)
logr, logb = rawlog.parse_text(simr.raw_text()), rawlog.parse_text(simb.raw_text())
resk = solve.improve(logr, workdir=d, manual_nav=nav, use_products=False, base_log=logb, base_llh=base_llh,
                     preset_overrides={"pos1-snrmask_r": "off", "pos1-snrmask_b": "off"})
ek = enu_err(simr, resk["lat"], resk["lon"], resk["alt"])
check(resk["path"] == "ppk" and resk["label"] == "Float" and resk["method"] == "ppk_float" and resk["quality"].get(rtklib.Q_FLOAT, 0) > 0,
      f"PPK path: label {resk['label']} (ambiguity resolution is off in the preset), quality {resk['quality']}")
check(math.hypot(ek[0], ek[1]) < 0.15 and abs(ek[2]) < 0.3, f"PPK float, 10 min, 300 m baseline: {math.hypot(ek[0], ek[1]) * 100:.1f} cm horizontal, {ek[2] * 100:.1f} cm vertical")

# a base phone nobody surveyed: a relative result, never better than the base's own fix (review 12-24, L09 D2)
d2, nav2 = files("ppk_rel", simr)
resr = solve.improve(logr, workdir=d2, manual_nav=nav2, use_products=False, base_log=logb,
                     preset_overrides={"pos1-snrmask_r": "off", "pos1-snrmask_b": "off"})
base_fix = logb.phone_position()
want = max(5.0, base_fix["acc"])
check(resr["relative"] and resr["base_source"] == "phone" and "relative" in resr["label"]
      and "relative_phone_base" in resr["warnings"] and resr["r68"] >= want and resr["r95"] == 2 * resr["r68"]
      and resr["sigma_u"] >= 1.5 * want,
      f"phone base without coordinates: {resr['label']}, ±{resr['r68']:.2f} m (base ±{want:.1f} m)")
check(resk["relative"] is False and resk["base_source"] == "known" and resk["r68"] < 1.0,
      "a surveyed base: not relative")

# the same from a RINEX base file, and one whose header has no position
base_obs = os.path.join(d2, "base_in.obs")
rinex.convert(logb, base_obs)
d3, nav3 = files("ppk_hdr", simr)
resh = solve.improve(logr, workdir=d3, manual_nav=nav3, use_products=False, base_obs=base_obs,
                     preset_overrides={"pos1-snrmask_r": "off", "pos1-snrmask_b": "off"})
check(resh["relative"] and resh["base_source"] == "header" and resh["r68"] >= 5.0
      and "relative_header_base" in resh["warnings"], f"RINEX header base: relative, ±{resh['r68']:.2f} m")
with open(base_obs, encoding="ascii") as fh:
    text = fh.read().splitlines(True)
text = [("%14.4f%14.4f%14.4f%18sAPPROX POSITION XYZ\n" % (0, 0, 0, "")) if "APPROX POSITION XYZ" in ln else ln
        for ln in text]
with open(base_obs, "w", encoding="ascii") as fh:
    fh.writelines(text)
try:
    solve.improve(logr, workdir=d3, manual_nav=nav3, use_products=False, base_obs=base_obs)
    check(False, "a base without any position was solved")
except solve.SolveError as e:
    check(e.code == "base_no_position", f"base without a position: refused ({e.code})")
t_ppk = time.time() - t2

print(f"timing: code {t_code:.0f} s, ppp {t_ppp:.0f} s, ppk {t_ppk:.0f} s")
shutil.rmtree(work, ignore_errors=True)
check.done()
