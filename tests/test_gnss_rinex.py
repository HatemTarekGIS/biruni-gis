r"""gnsspp: GnssLogger raw lines -> RINEX 3.04, against a simulated phone (tests\gnss_synth.py).

The simulator knows where the receiver is and where every satellite is (Keplerian GPS / Galileo / BeiDou MEO, an
integrated GLONASS state vector) and writes the Raw lines the phone would write. The converter must give back the
simulated pseudoranges, Doppler and carrier phase: through a GPS week rollover, through the GLONASS day rollover,
with BeiDou's 14 s offset, with a Galileo satellite whose transmit time is known only modulo 100 ms, with the phone's
slip flags ignored or kept, and with the BGN1 container and a gzip file.

Run:  engine\bin\python-qgis.bat tests\test_gnss_rinex.py
"""
import gzip
import json
import math
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, HERE)

from backup_helpers import Checker  # noqa: E402  (only the Checker class is used)

from biruni.gnsspp import gtime, rawlog, rinex  # noqa: E402
import gnss_synth as gs  # noqa: E402

check = Checker()
work = tempfile.mkdtemp(prefix="biruni_gnss_rinex_")
C = gs.C


def compare(sim, rnx, label, pr_tol=0.3, expect_sys="GREC", check_phase=True):
    """Every simulated measurement must be in the RINEX file with the right values."""
    types = rnx["types"]
    check(set(types) == set(expect_sys), f"{label}: systems in the header are {''.join(sorted(types))}")
    check(len(rnx["epochs"]) == sim.n, f"{label}: {len(rnx['epochs'])} epochs of {sim.n}")
    worst_pr = worst_d = worst_l = worst_t = 0.0
    n_pr = n_missing = 0
    for k, (week, tow, sats) in enumerate(rnx["epochs"]):
        info = sim.epoch_info[k]
        worst_t = max(worst_t, abs((week - info["week"]) * gs.WEEK + tow - info["tag_tow"]))
        for eph in sim.sats:
            bands = [0, 1] if sim.dual else [0]
            for b in bands:
                tr = sim.truth[(k, eph.sid, b)]
                row = sats.get(eph.sid)
                band_digit = None
                if row is None:
                    n_missing += 1
                    continue
                lam = C / tr["freq"]
                names = {t[0] + t[1]: t for t in types[eph.sid[0]]}
                # which band digit is this: the one whose frequency is nearest
                want = rinex.band_of(eph.sid[0], tr["freq"])
                if want is None:
                    continue
                band_digit = want[0]
                tp, tl, td = names.get("C" + band_digit), names.get("L" + band_digit), names.get("D" + band_digit)
                if tp not in row:
                    n_missing += 1
                    continue
                n_pr += 1
                worst_pr = max(worst_pr, abs(row[tp][0] - tr["pr"]))
                if td in row:
                    worst_d = max(worst_d, abs(row[td][0] + tr["prr"] / lam))
                if check_phase and tl in row:
                    worst_l = max(worst_l, abs(row[tl][0] * lam - tr["adr"]))
    check(n_missing == 0, f"{label}: no simulated measurement is missing ({n_pr} pseudoranges compared, {n_missing} missing)")
    check(worst_pr <= pr_tol, f"{label}: pseudoranges within {pr_tol} m of the simulation (worst {worst_pr:.3f} m)")
    check(worst_d <= 0.01, f"{label}: Doppler within 0.01 Hz (worst {worst_d:.4f})")
    if check_phase:
        check(worst_l <= 0.002, f"{label}: carrier phase equals ADR / wavelength (worst {worst_l * 1000:.2f} mm)")
    check(worst_t <= 2e-7, f"{label}: epoch times are the receiver's GPS times (worst {worst_t * 1e9:.0f} ns)")
    return worst_pr


def run(sim, label, path=None, opts=None, **kw):
    log = rawlog.parse_text(sim.raw_text())
    out = path or os.path.join(work, label.replace(" ", "_") + ".obs")
    sess = rinex.convert(log, out, opts=opts, **kw)
    return log, sess, rinex.read_obs(out), out


# ---- 1. a normal epoch run: four systems, two frequencies, one Galileo satellite known only modulo 100 ms -----------------
sim = gs.Sim(start=(2448, 302400.0), n=40, systems="GREC", dual=True, e1c_ambiguous=())
e_sats = [s.num for s in sim.sats if s.sys == "E"]
check(sum(1 for s in sim.sats if s.sys == "G") >= 5 and len(e_sats) >= 3 and any(s.sys == "C" for s in sim.sats)
      and any(s.sys == "R" for s in sim.sats), f"the simulator sees {len(sim.sats)} satellites of all four systems")
sim = gs.Sim(start=(2448, 302400.0), n=40, systems="GREC", dual=True, e1c_ambiguous=(e_sats[0],))
log, sess, rnx, path = run(sim, "midweek")
check(len(log) == len(sim.lines) - 1, f"the parser reads every Raw line ({len(log)})")
check(log.has("FullBiasNanos") and int(log.cols["FullBiasNanos"][0]) < -1_000_000_000_000_000_000,
      "FullBiasNanos (~-1.4e18) keeps all its digits as int64")
compare(sim, rnx, "mid-week")
check(any("C5Q" in t or "C5P" in t or "C5" in "".join(t) for t in rnx["types"].values()), "the second frequency (L5/E5a/B2a) is written")
check("G" in rnx["types"] and rnx["types"]["G"][:4] == ["C1C", "L1C", "D1C", "S1C"], f"observation types GPS: {rnx['types'].get('G')}")
check(rnx["types"].get("C", [""])[0] == "C2I", f"BeiDou B1I is C2I ({rnx['types'].get('C')})")
check(set(rnx["glo"]) == {s.num for s in sim.sats if s.sys == "R"}, "GLONASS slot / frequency numbers are in the header")
check(all(rnx["glo"][s.num] == s.fcn for s in sim.sats if s.sys == "R"), "...with the right channel numbers")
# the Galileo satellite with only 100 ms ambiguity was resolved against the others
amb_sid = "E%02d" % e_sats[0]
amb_pr = [e[2][amb_sid]["C1C"][0] - sim.truth[(k, amb_sid, 0)]["pr"] for k, e in enumerate(rnx["epochs"]) if amb_sid in e[2] and "C1C" in e[2][amb_sid]]
check(len(amb_pr) == sim.n and max(abs(v) for v in amb_pr) < 0.3, f"a Galileo E1 time known only modulo 100 ms is resolved ({len(amb_pr)} epochs)")
check(sess.stats["kept"] > 0 and sess.stats["ambiguous_no_reference"] == 0, f"stats: {dict(sess.stats)}")

# ---- 2. through a GPS week rollover ------------------------------------------------------------------------------------------
sim2 = gs.Sim(start=(2448, gs.WEEK - 12.0), n=30, systems="GREC", dual=False)
log2, sess2, rnx2, _ = run(sim2, "week_rollover")
compare(sim2, rnx2, "week rollover")
weeks = [e[0] for e in rnx2["epochs"]]
check(weeks[0] == 2448 and weeks[-1] == 2449 and weeks.count(2449) == 18, f"the epochs cross from week 2448 to 2449 ({weeks.count(2448)} + {weeks.count(2449)})")
d0 = rnx2["epochs"][0]
d1 = rnx2["epochs"][-1]
check(abs((d1[0] * gs.WEEK + d1[1]) - (d0[0] * gs.WEEK + d0[1]) - 29.0) < 1e-6, "the time between first and last epoch is 29 s across the rollover")

# ---- 3. through the GLONASS day rollover (UTC+3h midnight = 21:00:18 GPST) ---------------------------------------------------
day_tow = 4 * 86400 + 75618.0
sim3 = gs.Sim(start=(2448, day_tow - 15.0), n=30, systems="GREC", dual=False)
log3, sess3, rnx3, _ = run(sim3, "glonass_day_rollover")
compare(sim3, rnx3, "GLONASS day rollover")
tods = {sim3.truth[(k, s.sid, 0)]["sv_ns"] for k in range(sim3.n) for s in sim3.sats if s.sys == "R"}
check(min(tods) < 1_000_000_000_000 and max(tods) > 86_300_000_000_000, "the simulated GLONASS time of day really wraps at midnight")

# ---- 4. the leap second: from the log, else from the table; a wrong one cannot pass as a measurement ------------------------
def with_leap(text, value):
    out = []
    for ln in text.splitlines():
        if ln.startswith("Raw,"):
            parts = ln.split(",")
            parts[3] = value          # LeapSecond column
            ln = ",".join(parts)
        out.append(ln)
    return "\n".join(out) + "\n"


sb = rinex.build(rawlog.parse_text(with_leap(sim3.raw_text(), "")))      # empty: the table says 18 s for 2026
glo_ok = [sid for e in sb.epochs[:1] for sid in e.sats if sid[0] == "R"]
check(len(glo_ok) == len([s for s in sim3.sats if s.sys == "R"]), f"no LeapSecond in the log: the table's 18 s is used, GLONASS ranges are right ({len(glo_ok)} sats)")
sb = rinex.build(rawlog.parse_text(with_leap(sim3.raw_text(), "17")))
check(not [sid for e in sb.epochs for sid in e.sats if sid[0] == "R"] and sb.stats["range_implausible"] > 0,
      "a LeapSecond of 17 in the log moves GLONASS ranges by ~300 000 km: they are refused, not written")

# ---- 5. phone flags: ignore_slip_flags ----------------------------------------------------------------------------------------
sim5 = gs.Sim(start=(2448, 302400.0), n=12, systems="G", dual=False)
txt = sim5.raw_text().splitlines()
hdr = txt[0][len("# Raw,"):].split(",")
i_state = hdr.index("AccumulatedDeltaRangeState")
mod = []
changed = {}
for ln in txt:
    if ln.startswith("Raw,"):
        parts = ln.split(",")
        tn = int(parts[1 + hdr.index("TimeNanos")])
        svid = parts[1 + hdr.index("Svid")]
        k = round((tn - sim5.hw0) / 1e9)
        if svid == str(sim5.sats[0].num) and k == 5:
            parts[1 + i_state] = "5"          # VALID + CYCLE_SLIP
            changed["slip"] = (k, svid)
        if svid == str(sim5.sats[1].num) and k == 6:
            parts[1 + i_state] = "0"          # not valid: no phase
            changed["invalid"] = (k, svid)
        ln = ",".join(parts)
    mod.append(ln)
lg5 = rawlog.parse_text("\n".join(mod) + "\n")
for strict in (False, True):
    o = rinex.Options(ignore_slip_flags=not strict)
    p5 = os.path.join(work, "flags_%s.obs" % strict)
    rinex.convert(lg5, p5, opts=o)
    r5 = rinex.read_obs(p5)
    sat_slip = "G%02d" % sim5.sats[0].num
    sat_bad = "G%02d" % sim5.sats[1].num
    lli = r5["epochs"][5][2][sat_slip]["L1C"][1]
    check(lli == (1 if strict else 0), f"ignore_slip_flags={not strict}: a phone cycle-slip bit gives LLI {lli}")
    check("L1C" not in r5["epochs"][6][2][sat_bad], f"ignore_slip_flags={not strict}: phase with ADR state not VALID is not written")
    check("L1C" in r5["epochs"][4][2][sat_slip], f"ignore_slip_flags={not strict}: neighbouring epochs keep their phase")
# a hardware clock discontinuity always flags a slip
mod2 = []
for ln in txt:
    if ln.startswith("Raw,"):
        parts = ln.split(",")
        tn = int(parts[1 + hdr.index("TimeNanos")])
        k = round((tn - sim5.hw0) / 1e9)
        if k >= 8:
            parts[1 + hdr.index("HardwareClockDiscontinuityCount")] = "1"
        ln = ",".join(parts)
    mod2.append(ln)
p6 = os.path.join(work, "disc.obs")
rinex.convert(rawlog.parse_text("\n".join(mod2) + "\n"), p6)
r6 = rinex.read_obs(p6)
check(r6["epochs"][8][2]["G%02d" % sim5.sats[0].num]["L1C"][1] == 1 and r6["epochs"][9][2]["G%02d" % sim5.sats[0].num]["L1C"][1] == 0,
      "a hardware clock discontinuity flags a loss of lock on that epoch only, even with the phone's flags ignored")

# ---- 6. dropping the unusable -----------------------------------------------------------------------------------------------
sim7 = gs.Sim(start=(2448, 302400.0), n=6, systems="G", dual=False)
t7 = sim7.raw_text().splitlines()
hdr7 = t7[0][len("# Raw,"):].split(",")
mod3 = []
for ln in t7:
    if ln.startswith("Raw,"):
        parts = ln.split(",")
        if parts[1 + hdr7.index("Svid")] == str(sim7.sats[0].num):
            parts[1 + hdr7.index("State")] = "1"          # code lock only: no time of week
        elif parts[1 + hdr7.index("Svid")] == str(sim7.sats[1].num):
            parts[1 + hdr7.index("ReceivedSvTimeUncertaintyNanos")] = "900"
        ln = ",".join(parts)
    mod3.append(ln)
s7 = rinex.build(rawlog.parse_text("\n".join(mod3) + "\n"))
ids = s7.sat_ids()
check("G%02d" % sim7.sats[0].num not in ids, "a satellite with code lock but no time of week is dropped")
check("G%02d" % sim7.sats[1].num not in ids, "a satellite with a 900 ns transmit-time uncertainty is dropped")
check(s7.stats["state_unusable"] == 6 and s7.stats["tx_uncertain"] == 6, f"...and counted: {dict(s7.stats)}")

# ---- 7. alignment to whole seconds (for a PPK base) ---------------------------------------------------------------------------
sim8 = gs.Sim(start=(2448, 302400.37), n=10, systems="GE", dual=False, clock_bias_s=0.0, clock_drift=0.0)   # epochs at x.37 s
lg8 = rawlog.parse_text(sim8.raw_text())
s8 = rinex.build(lg8, rinex.Options(align_s=1.0))
check(len(s8.epochs) == 10 and all(abs(e.tow - round(e.tow)) < 1e-9 for e in s8.epochs), "align_s=1 puts every epoch on a whole second")
raw8 = rinex.build(lg8)
e_al, e_raw = s8.epochs[2], raw8.epochs[2]
sid = sorted(e_raw.sats)[0]
ob_a, ob_r = e_al.sats[sid][next(iter(e_al.sats[sid]))], e_raw.sats[sid][next(iter(e_raw.sats[sid]))]
dt_shift = e_raw.tow - e_al.tow           # 0.37 s later than the grid second
check(abs(dt_shift - 0.37) < 1e-6 and abs((ob_r["C"] - ob_a["C"]) - ob_r["rate"] * dt_shift) < 1e-6 and abs(ob_r["rate"] * dt_shift) > 50,
      f"...and the pseudorange is moved with its rate ({ob_r['C'] - ob_a['C']:.2f} m for {dt_shift:.2f} s)")
d8 = rinex.build(lg8, rinex.Options(decimate_s=5.0))
check(len(d8.epochs) == 2, f"decimate_s=5 keeps one epoch in five seconds ({len(d8.epochs)})")

# ---- 8. containers ------------------------------------------------------------------------------------------------------------
txt9 = sim5.raw_text()
hdr_json = json.dumps({"v": 1, "sid": "abc", "dev": {"maker": "Acme", "model": "Phone 1"}}).encode()
blob = b"BGN1" + struct.pack(">I", len(hdr_json)) + hdr_json + gzip.compress(("# Biruni " + json.dumps({"note": "x"}) + "\n" + txt9).encode())
lg9 = rawlog.parse_bytes(blob)
check(len(lg9) == len(sim5.lines) - 1 and lg9.meta.get("sid") == "abc" and lg9.meta.get("note") == "x" and len(lg9.fixes) == 1,
      "a BGN1 blob: header, '# Biruni' line, raw lines and fix are all read")
le = b"BGN1" + struct.pack("<I", len(hdr_json)) + hdr_json + gzip.compress(txt9.encode())
check(len(rawlog.parse_bytes(le)) == len(lg9), "...the little-endian length is accepted too")
gz = os.path.join(work, "log.txt.gz")
with open(gz, "wb") as f:
    f.write(gzip.compress(txt9.encode()))
check(len(rawlog.parse_file(gz)) == len(lg9), "a gzip file is read")
try:
    rawlog.read_bgn1(b"BGN1\x00\x00\xff\xffxx")
    check(False, "a BGN1 blob with a header longer than itself is refused")
except rawlog.RawLogError:
    check(True, "a BGN1 blob with a header longer than itself is refused")
fx = lg9.phone_position()
check(fx and abs(fx["lat"] - (sim5.rx_llh[0] + 3e-5)) < 1e-9 and fx["provider"] == "gps", "the phone's own fix is found (header of the RINEX file, agreement gate)")
# the old 2016 column set (29 columns, no frequency, no ADR) still parses by its own header
old_hdr = "# Raw,ElapsedRealtimeMillis,TimeNanos,LeapSecond,TimeUncertaintyNanos,FullBiasNanos,BiasNanos,BiasUncertaintyNanos,DriftNanosPerSecond,DriftUncertaintyNanosPerSecond,HardwareClockDiscontinuityCount, Svid,TimeOffsetNanos,State,ReceivedSvTimeNanos,ReceivedSvTimeUncertaintyNanos,Cn0DbHz,PseudorangeRateMetersPerSecond,PseudorangeRateUncertaintyMetersPerSecond,AccumulatedDeltaRangeState,AccumulatedDeltaRangeMeters,AccumulatedDeltaRangeUncertaintyMeters,CarrierFrequencyHz,CarrierCycles,CarrierPhase,CarrierPhaseUncertainty,MultipathIndicator,SnrInDb,ConstellationType"
old_row = "Raw,72065126,72076939000000,,,-1151285108458178048,0.0,26.5,-0.63,5.86,188,6,0.0,15,422785326362991,13,31.6,-384.09,0.034,0,0.0,0.0,,,,,0,,1"
lo = rawlog.parse_text(old_hdr + "\n" + old_row + "\n")
check(len(lo) == 1 and int(lo.cols["Svid"][0]) == 6 and int(lo.cols["FullBiasNanos"][0]) == -1151285108458178048
      and int(lo.cols["ConstellationType"][0]) == 1, "a 2016 log (29 columns, header with spaces) is read by its own header")
so = rinex.build(lo)
check(so.epochs and "G06" in so.epochs[0].sats and 20e6 < so.epochs[0].sats["G06"]["1"]["C"] < 27e6,
      f"...and a GPS-only phone without a carrier frequency still gives an L1 range ({so.epochs[0].sats['G06']['1']['C'] / 1e3:.0f} km)")

# ---- 9. the file is what RTKLIB expects ---------------------------------------------------------------------------------------
with open(path, "r", encoding="ascii") as f:
    head = [ln for ln in f.read().split("END OF HEADER")[0].splitlines() if ln.strip()]  # the cut leaves 60 blanks before the END label
check(head[0].startswith("     3.04           OBSERVATION DATA    M") and head[0][60:] == "RINEX VERSION / TYPE", "RINEX header line 1 is exact")
check(all(60 < len(ln) <= 80 and ln[60:].strip() for ln in head), "every header line has its label from column 61 and is at most 80 columns")
check(any(ln[60:].strip() == "TIME OF FIRST OBS" and ln[48:51] == "GPS" for ln in head), "time system GPS in TIME OF FIRST OBS")

import shutil  # noqa: E402

shutil.rmtree(work, ignore_errors=True)
check.done()
