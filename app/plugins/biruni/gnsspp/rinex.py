"""GnssLogger ``Raw,`` lines -> RINEX 3.04 observation file.

Pseudorange follows the method of Google's GNSS measurement documentation (and its sample code), re-derived here:

    tRx = TimeNanos + TimeOffsetNanos - (FullBiasNanos + BiasNanos)           GPS time, ns since 1980-01-06
    pseudorange = (tRx - tTx) * c    tTx = ReceivedSvTimeNanos, in the time scale of the satellite's system:
      GPS, Galileo, QZSS, NavIC   time of week            tRx taken modulo one GPS week
      BeiDou                      time of week in BDT     tRx - 14 s, modulo one week
      GLONASS                     time of day in UTC+3h   tRx - (GPST-UTC) + 3 h, modulo one day

The differences are wrapped to +-half a period, so a week or day rollover between receiver and satellite is harmless.
A satellite whose state only gives the time modulo a period (Galileo E1-C 100 ms) is resolved against the other
satellites of the epoch; those with a shorter ambiguity (1, 4, 20 ms, 2 s) are dropped, they cannot be resolved
without an approximate position. Carrier phase (cycles) is AccumulatedDeltaRangeMeters / wavelength, Doppler is
-PseudorangeRate / wavelength, as RINEX wants (phase grows when the range grows, Doppler is positive on approach).

Policy ``ignore_slip_flags=True`` (default; the finding of the Google Smartphone Decimeter Challenge solutions): the
phone's reset / cycle-slip bits do not become loss-of-lock flags, RTKLIB's own Doppler and geometry tests decide;
phase is still written only while the ADR state says VALID, and a hardware clock discontinuity always flags a slip.
"""
import datetime as _dt
import math
import os
import re
import statistics
from collections import Counter, OrderedDict

import numpy as np

from . import gtime
from .gtime import C_LIGHT, DAY_S, WEEK_S
from .rawlog import CONS_LETTER, INT_MISSING

# ---- constants (defaults, "uncalibrated") ------------------------------------------------------------------------------
STATE_CODE_LOCK = 1
STATE_MSEC_AMBIGUOUS = 16
STATE_TOW_DECODED = 8
STATE_GLO_TOD_DECODED = 128
STATE_GAL_E1BC_CODE_LOCK = 1 << 10
STATE_GAL_E1C_2ND_CODE_LOCK = 1 << 11
STATE_TOW_KNOWN = 1 << 14
STATE_GLO_TOD_KNOWN = 1 << 15

ADR_VALID, ADR_RESET, ADR_SLIP, ADR_HALF_RESOLVED, ADR_HALF_REPORTED = 1, 2, 4, 8, 16

PR_MIN_M, PR_MAX_M = 15.0e6, 45.0e6            # a satellite is 19 000 km (zenith, GPS) to 40 000 km (BeiDou GEO) away
SYSTEM_ORDER = "GREJCI"

# nominal carrier -> (RINEX band digit, default tracking letter); tolerance 1 MHz (GLONASS handled by range)
_BANDS = {
    "G": [(1575.42e6, "1", "C"), (1227.60e6, "2", "L"), (1176.45e6, "5", "Q")],
    "E": [(1575.42e6, "1", "C"), (1176.45e6, "5", "Q"), (1207.14e6, "7", "Q"), (1278.75e6, "6", "C")],
    "C": [(1561.098e6, "2", "I"), (1575.42e6, "1", "P"), (1176.45e6, "5", "P"), (1207.14e6, "7", "I"), (1268.52e6, "6", "I")],
    "J": [(1575.42e6, "1", "C"), (1227.60e6, "2", "L"), (1176.45e6, "5", "Q")],
    "I": [(1176.45e6, "5", "A")],
}
_DEFAULT_FREQ = {"G": 1575.42e6, "E": 1575.42e6, "J": 1575.42e6, "C": 1561.098e6, "I": 1176.45e6}
# tracking letters RINEX 3.04 allows for a band (CodeType from Android is used only when it is one of them)
_ALLOWED = {
    ("G", "1"): "CSLXPWYMN", ("G", "2"): "CDSLXPWYMN", ("G", "5"): "IQX",
    ("R", "1"): "CP", ("R", "2"): "CP",
    ("E", "1"): "ABCXZ", ("E", "5"): "IQX", ("E", "7"): "IQX", ("E", "6"): "ABCXZ",
    ("C", "2"): "IQX", ("C", "1"): "DPXA", ("C", "5"): "DPX", ("C", "7"): "IQXDPZ", ("C", "6"): "IQXADPZ",
    ("J", "1"): "CSLXZ", ("J", "2"): "SLX", ("J", "5"): "IQXDPZ", ("I", "5"): "ABCX",
}
GLO_G1_HZ, GLO_G1_STEP = 1602.0e6, 562.5e3
GLO_G2_HZ, GLO_G2_STEP = 1246.0e6, 437.5e3


class Options:
    """Everything the conversion can be told; all optional."""

    def __init__(self, **kw):
        self.ignore_slip_flags = True      # see the module doc
        self.max_tx_unc_ns = 500.0         # drop a measurement whose ReceivedSvTimeUncertaintyNanos is larger
        self.max_adr_unc_m = 0.5           # drop carrier phase whose ADR uncertainty is larger (0.0 reported counts as fine)
        self.min_cn0 = 0.0                 # dB-Hz
        self.systems = SYSTEM_ORDER
        self.use_phase = True
        self.use_doppler = True
        self.apply_isb = False             # subtract Full+SatelliteInterSignalBias from the pseudorange (off: usually absent)
        self.align_s = 0.0                 # >0: move every epoch to the nearest multiple of this many seconds (PPK with a base)
        self.decimate_s = 0.0              # >0: keep at most one epoch per this many seconds
        self.leap_s = None                 # GPST-UTC override for GLONASS (default: the log's LeapSecond, else the table)
        self.marker = "PHONE"
        self.receiver = ("", "", "")       # number, type, version
        self.antenna = ("", "")
        self.approx_llh = None             # (lat, lon, h) for APPROX POSITION XYZ
        self.observer = ("Biruni GIS", "")
        self.program = "Biruni GIS gnsspp"
        for k, v in kw.items():
            if not hasattr(self, k):
                raise TypeError("unknown option " + k)
            setattr(self, k, v)


class Epoch:
    """One receiver epoch: ``tow`` seconds of week (GPS time) in ``week``; ``sats`` maps 'G05' -> {band: Obs dict}."""
    __slots__ = ("week", "tow", "sats", "disc", "clock_bias_ns")

    def __init__(self, week, tow, disc=False):
        self.week, self.tow, self.disc = week, tow, disc
        self.sats = {}
        self.clock_bias_ns = 0.0

    @property
    def gps_s(self):
        return self.week * WEEK_S + self.tow


class Session:
    def __init__(self):
        self.epochs = []
        self.obs_types = OrderedDict()      # 'G' -> ['C1C','L1C','D1C','S1C', ...]
        self.glo_fcn = {}                   # slot -> frequency channel
        self.stats = Counter()              # why measurements were dropped, how many kept
        self.interval = 0.0
        self.codes = {}                     # (system, band) -> tracking letter

    def first_last(self):
        if not self.epochs:
            return None, None
        return self.epochs[0], self.epochs[-1]

    def sat_ids(self):
        s = set()
        for e in self.epochs:
            s.update(e.sats)
        return sorted(s, key=lambda x: (SYSTEM_ORDER.index(x[0]), x))


# ---- helpers ----------------------------------------------------------------------------------------------------------
def band_of(letter, freq_hz):
    """(band digit, default tracking letter, nominal Hz) for a system letter and carrier frequency, or None."""
    if letter == "R":
        if 1598.0e6 <= freq_hz <= 1610.0e6:
            return "1", "C", freq_hz
        if 1242.0e6 <= freq_hz <= 1256.0e6:
            return "2", "C", freq_hz
        return None
    for nom, band, code in _BANDS.get(letter, ()):
        if abs(freq_hz - nom) <= 1.0e6:
            return band, code, nom
    return None


def sat_number(letter, svid):
    """The RINEX satellite number of an Android Svid, or None."""
    if letter == "G":
        return svid if 1 <= svid <= 40 else None
    if letter == "R":
        return svid if 1 <= svid <= 24 else None
    if letter == "E":
        return svid if 1 <= svid <= 36 else None
    if letter == "C":
        return svid if 1 <= svid <= 63 else None
    if letter == "J":
        if 193 <= svid <= 202:
            return svid - 192
        return None
    if letter == "I":
        return svid if 1 <= svid <= 14 else None
    return None


def sv_time_ambiguity(letter, state):
    """None when the transmit time is unusable, 0.0 when it is absolute (to the week or day), else the ambiguity in s."""
    if not state & (STATE_CODE_LOCK | STATE_GAL_E1BC_CODE_LOCK) or state & STATE_MSEC_AMBIGUOUS:
        return None
    if letter == "R":
        return 0.0 if state & (STATE_GLO_TOD_DECODED | STATE_GLO_TOD_KNOWN) else None
    if state & (STATE_TOW_DECODED | STATE_TOW_KNOWN):
        return 0.0
    if letter == "E" and state & STATE_GAL_E1C_2ND_CODE_LOCK:
        return 0.1
    return None


def _wrap(dt, period):
    return (dt + period / 2.0) % period - period / 2.0


def pseudorange_time(letter, tow_ns_int, frac_ns, tx_ns, leap_s):
    """Seconds between transmit and receive (before multiplying by c), for one measurement, wrapped to +-half a period.
    ``tow_ns_int`` is the receiver's GPS time of week in whole ns, ``frac_ns`` the sub-ns part (TimeOffset - Bias).
    A GPS week is a whole number of days, so the day of GLONASS time follows from the time of week alone."""
    tx_s = tx_ns * 1e-9
    if letter == "R":
        tod_ns = (tow_ns_int - int(round(leap_s * 1e9)) + int(10800e9)) % (DAY_S * 10 ** 9)
        return _wrap(tod_ns * 1e-9 + frac_ns * 1e-9 - tx_s, DAY_S)
    rx_s = tow_ns_int * 1e-9 + frac_ns * 1e-9
    if letter == "C":
        rx_s += gtime.BDT_MINUS_GPST
    return _wrap(rx_s - tx_s, WEEK_S)


def _leap_for(week):
    # GPST-UTC at the middle of that GPS week
    d = gtime.gps_seconds_to_datetime(week * WEEK_S + WEEK_S // 2).date()
    return float(gtime.gps_utc_offset(d))


# ---- conversion -------------------------------------------------------------------------------------------------------
def build(log, opts=None):
    """RawLog -> Session (epochs with RINEX observables). Nothing is written yet."""
    o = opts or Options()
    sess = Session()
    st = sess.stats
    if not len(log):
        return sess
    c = log.cols
    tn, fb = c["TimeNanos"], c["FullBiasNanos"]
    n = len(log)
    bias = c.get("BiasNanos", np.zeros(n))
    toff = c.get("TimeOffsetNanos", np.zeros(n))
    disc_col = c.get("HardwareClockDiscontinuityCount")
    leap_col = c.get("LeapSecond")
    freq_col = c.get("CarrierFrequencyHz", np.full(n, np.nan))
    ctype = c.get("CodeType")
    adr_state = c.get("AccumulatedDeltaRangeState")
    adr = c.get("AccumulatedDeltaRangeMeters")
    adr_unc = c.get("AccumulatedDeltaRangeUncertaintyMeters")
    prr = c.get("PseudorangeRateMetersPerSecond", np.full(n, np.nan))
    cn0 = c.get("Cn0DbHz", np.full(n, np.nan))
    tx_unc = c.get("ReceivedSvTimeUncertaintyNanos")
    isb1 = c.get("FullInterSignalBiasNanos")
    isb2 = c.get("SatelliteInterSignalBiasNanos")
    cons_col, svid_col, state_col, tx_col = c["ConstellationType"], c["Svid"], c["State"], c["ReceivedSvTimeNanos"]

    # rows of one epoch share TimeNanos; keep the file order of the epochs
    order = OrderedDict()
    for i in range(n):
        order.setdefault(int(tn[i]), []).append(i)

    # band -> tracking letter votes per (system, band); filled while building, applied at the end
    letter_votes = {}
    last_disc = None
    glo_fcn = {}
    for tnano, rows in order.items():
        i0 = rows[0]
        if fb[i0] == INT_MISSING or tnano == INT_MISSING:
            st["epoch_no_fullbias"] += 1
            continue
        if disc_col is not None and disc_col[i0] != INT_MISSING:
            disc = last_disc is not None and int(disc_col[i0]) != last_disc
            last_disc = int(disc_col[i0])
        else:
            disc = False
        t_gps_ns = int(tnano) - int(fb[i0])                    # GPS time in whole ns (hardware ns minus full bias)
        b = bias[i0]
        bias_ns = 0.0 if math.isnan(b) else float(b)
        week = t_gps_ns // (WEEK_S * 10 ** 9)
        tow_ns_int = t_gps_ns - week * WEEK_S * 10 ** 9
        leap = o.leap_s
        if leap is None:
            lv = leap_col[i0] if leap_col is not None else INT_MISSING
            leap = float(lv) if lv != INT_MISSING and 0 < lv < 60 else _leap_for(week)

        absolute, ambiguous = [], []
        for i in rows:
            letter = CONS_LETTER.get(int(cons_col[i]))
            if letter is None or letter not in o.systems:
                st["system_skipped"] += 1
                continue
            num = sat_number(letter, int(svid_col[i]))
            if num is None:
                st["bad_svid"] += 1
                continue
            amb = sv_time_ambiguity(letter, int(state_col[i]))
            if amb is None:
                st["state_unusable"] += 1
                continue
            if tx_unc is not None and not math.isnan(tx_unc[i]) and tx_unc[i] > o.max_tx_unc_ns:
                st["tx_uncertain"] += 1
                continue
            cn = float(cn0[i])
            if o.min_cn0 and not (cn >= o.min_cn0):
                st["low_cn0"] += 1
                continue
            f = float(freq_col[i])
            if math.isnan(f) or f <= 0:
                f = _DEFAULT_FREQ.get(letter, 0.0)
                if letter == "R" or not f:
                    st["no_frequency"] += 1
                    continue
            bd = band_of(letter, f)
            if bd is None:
                st["band_unsupported"] += 1
                continue
            band, code, _nom = bd
            fcn = None
            if letter == "R":
                base, step = (GLO_G1_HZ, GLO_G1_STEP) if band == "1" else (GLO_G2_HZ, GLO_G2_STEP)
                k = (f - base) / step
                fcn = int(round(k))
                if abs(k - fcn) > 0.1 or not -7 <= fcn <= 6:
                    st["glo_channel"] += 1
                    continue
            to = toff[i]
            to_ns = 0.0 if math.isnan(to) else float(to)
            frac = to_ns - bias_ns
            dt = pseudorange_time(letter, tow_ns_int, frac, int(tx_col[i]), leap)
            # the receiver's epoch time is TimeNanos - FullBias - Bias; a measurement with its own time offset is
            # moved back to it using the pseudorange rate
            rate = float(prr[i])
            row = {"i": i, "letter": letter, "num": num, "band": band, "code": code, "freq": f, "fcn": fcn,
                   "cn0": cn, "rate": rate, "off_s": to_ns * 1e-9, "dt": dt, "amb": amb}
            (ambiguous if amb else absolute).append(row)

        # resolve the ones that know the time only modulo a period against the absolute ones
        ref = statistics.median([r["dt"] for r in absolute]) if absolute else None
        done = list(absolute)
        for r in ambiguous:
            if ref is None:
                st["ambiguous_no_reference"] += 1
                continue
            m = r["dt"] % r["amb"]
            r["dt"] = m + round((ref - m) / r["amb"]) * r["amb"]
            done.append(r)

        ep = Epoch(int(week), tow_ns_int * 1e-9 - bias_ns * 1e-9, disc)
        ep.clock_bias_ns = bias_ns
        for r in done:
            i, letter = r["i"], r["letter"]
            pr = r["dt"] * C_LIGHT
            if o.apply_isb and isb1 is not None:
                v1 = isb1[i] if not math.isnan(isb1[i]) else 0.0
                v2 = isb2[i] if isb2 is not None and not math.isnan(isb2[i]) else 0.0
                pr -= (v1 + v2) * 1e-9 * C_LIGHT
            if not PR_MIN_M <= pr <= PR_MAX_M:
                st["range_implausible"] += 1
                continue
            rate = r["rate"]
            if r["off_s"] and not math.isnan(rate):
                pr -= rate * r["off_s"]
            lam = C_LIGHT / r["freq"]
            ob = {"C": pr, "S": r["cn0"], "L": None, "D": None, "lli": 0, "freq": r["freq"],
                  "rate": None if math.isnan(rate) else rate}
            if o.use_doppler and not math.isnan(rate):
                ob["D"] = -rate / lam
            if o.use_phase and adr_state is not None and adr is not None:
                a_state = int(adr_state[i]) if adr_state[i] != INT_MISSING else 0
                a = adr[i]
                if a_state & ADR_VALID and not math.isnan(a):
                    ok = True
                    if adr_unc is not None and not math.isnan(adr_unc[i]) and adr_unc[i] > o.max_adr_unc_m:
                        ok = False
                        st["adr_uncertain"] += 1
                    if ok:
                        a_adj = a - (rate * r["off_s"] if (r["off_s"] and not math.isnan(rate)) else 0.0)
                        ob["L"] = a_adj / lam
                        lli = 0
                        if not o.ignore_slip_flags:
                            if a_state & (ADR_RESET | ADR_SLIP):
                                lli |= 1
                            if a_state & ADR_HALF_REPORTED and not a_state & ADR_HALF_RESOLVED:
                                lli |= 2
                        if disc:
                            lli |= 1
                        ob["lli"] = lli
            code = r["code"]
            if ctype is not None:
                ct = str(ctype[i]).strip().upper()
                if len(ct) == 1 and ct in _ALLOWED.get((letter, r["band"]), ""):
                    code = ct
            letter_votes.setdefault((letter, r["band"]), Counter())[code] += 1
            sid = "%s%02d" % (letter, r["num"])
            if letter == "R":
                glo_fcn[r["num"]] = r["fcn"]
            slot = ep.sats.setdefault(sid, {})
            old = slot.get(r["band"])
            if old is None or (ob["S"] or 0) > (old["S"] or 0):
                slot[r["band"]] = ob
            st["kept"] += 1
        if ep.sats:
            sess.epochs.append(ep)

    sess.glo_fcn = glo_fcn
    _align_and_decimate(sess, o)
    # observation types: one tracking letter per (system, band), the most voted
    codes = {k: v.most_common(1)[0][0] for k, v in letter_votes.items()}
    bands_used = {}
    has = {}
    for ep in sess.epochs:
        for sid, per in ep.sats.items():
            for band, ob in per.items():
                bands_used.setdefault(sid[0], set()).add(band)
                for k in "CLDS":
                    if ob[k] is not None:
                        has[(sid[0], band, k)] = True
    for letter in SYSTEM_ORDER:
        if letter not in bands_used:
            continue
        types = []
        for band in sorted(bands_used[letter]):
            cd = codes[(letter, band)]
            for k in "CLDS":
                if has.get((letter, band, k)):
                    types.append(k + band + cd)
        sess.obs_types[letter] = types
    sess.codes = codes
    ts = [e.gps_s for e in sess.epochs]
    if len(ts) > 1:
        d = np.diff(ts)
        sess.interval = float(np.median(d))
    return sess


def _align_and_decimate(sess, o):
    if o.align_s and o.align_s > 0:
        g = o.align_s
        for ep in sess.epochs:
            new = round(ep.tow / g) * g
            dt = ep.tow - new                       # seconds the epoch moves back (positive: earlier)
            if abs(dt) > 1e-9:
                for per in ep.sats.values():
                    for ob in per.values():
                        rate_m = ob["rate"]
                        if rate_m is None:
                            continue
                        ob["C"] -= rate_m * dt
                        if ob["L"] is not None:
                            ob["L"] -= (rate_m / (C_LIGHT / ob["freq"])) * dt
            ep.tow = new
            if ep.tow >= WEEK_S:
                ep.tow -= WEEK_S
                ep.week += 1
        # two epochs may now share a time: keep the first
        seen, keep = set(), []
        for ep in sess.epochs:
            key = (ep.week, round(ep.tow, 6))
            if key in seen:
                sess.stats["epoch_duplicate_after_align"] += 1
                continue
            seen.add(key)
            keep.append(ep)
        sess.epochs = keep
    if o.decimate_s and o.decimate_s > 0:
        keep, last = [], None
        for ep in sess.epochs:
            if last is None or ep.gps_s - last >= o.decimate_s - 0.05:
                keep.append(ep)
                last = ep.gps_s
        sess.epochs = keep


# ---- writer -----------------------------------------------------------------------------------------------------------
def _ascii(s, n):
    s = (s or "").encode("ascii", "replace").decode("ascii")
    return s[:n]


def _hdr(content, label):
    return "%-60s%s\n" % (content, label)


def _epoch_fields(ep):
    total = round(ep.tow, 7)                 # the RINEX time tag has 7 decimals; a fraction that rounds up carries
    whole = int(math.floor(total))
    frac = total - whole
    d = gtime.GPS_EPOCH + _dt.timedelta(days=ep.week * 7, seconds=whole)
    return d.year, d.month, d.day, d.hour, d.minute, d.second + frac


def _fmt_obs(v, lli=0):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return " " * 16
    s = "%14.3f" % v
    if len(s) > 14:
        return " " * 16
    return s + (str(lli) if lli else " ") + " "


def write_obs(sess, path, opts=None, header_extra=None):
    """Write the Session as a RINEX 3.04 observation file. Returns the path."""
    o = opts or Options()
    if not sess.epochs:
        raise ValueError("no usable epochs to write")
    out = []
    out.append("%9.2f%11s%-20s%-20s%s\n" % (3.04, "", "OBSERVATION DATA", "M", "RINEX VERSION / TYPE"))
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d %H%M%S UTC")
    out.append("%-20s%-20s%-20s%s\n" % (_ascii(o.program, 20), _ascii(o.observer[0], 20), now, "PGM / RUN BY / DATE"))
    out.append(_hdr(_ascii(o.marker, 60), "MARKER NAME"))
    out.append(_hdr("NON_GEODETIC", "MARKER TYPE"))
    out.append("%-20s%-40s%s\n" % (_ascii(o.observer[0], 20), _ascii(o.observer[1], 40), "OBSERVER / AGENCY"))
    out.append("%-20s%-20s%-20s%s\n" % (_ascii(o.receiver[0], 20), _ascii(o.receiver[1], 20), _ascii(o.receiver[2], 20),
                                        "REC # / TYPE / VERS"))
    out.append("%-20s%-40s%s\n" % (_ascii(o.antenna[0], 20), _ascii(o.antenna[1], 40), "ANT # / TYPE"))
    if o.approx_llh:
        x, y, z = gtime.llh_to_ecef(*o.approx_llh)
    else:
        x = y = z = 0.0
    out.append("%14.4f%14.4f%14.4f%18s%s\n" % (x, y, z, "", "APPROX POSITION XYZ"))
    out.append("%14.4f%14.4f%14.4f%18s%s\n" % (0.0, 0.0, 0.0, "", "ANTENNA: DELTA H/E/N"))
    for letter, types in sess.obs_types.items():
        chunks = [types[i:i + 13] for i in range(0, len(types), 13)] or [[]]
        for k, ch in enumerate(chunks):
            head = "%-1s  %3d" % (letter, len(types)) if k == 0 else " " * 6
            out.append("%-60s%s\n" % (head + "".join(" %3s" % t for t in ch), "SYS / # / OBS TYPES"))
    out.append(_hdr("DBHZ", "SIGNAL STRENGTH UNIT"))
    if sess.interval:
        out.append("%10.3f%50s%s\n" % (round(sess.interval, 3), "", "INTERVAL"))
    e0 = sess.epochs[0]
    y, mo, d, h, mi, s = _epoch_fields(e0)
    out.append("%6d%6d%6d%6d%6d%13.7f     %3s%9s%s\n" % (y, mo, d, h, mi, s, "GPS", "", "TIME OF FIRST OBS"))
    if sess.glo_fcn:
        slots = sorted(sess.glo_fcn)
        items = ["R%02d %2d " % (sl, sess.glo_fcn[sl]) for sl in slots]
        for k in range(0, len(items), 8):
            head = "%3d " % len(slots) if k == 0 else " " * 4
            out.append("%-60s%s\n" % (head + "".join(items[k:k + 8]), "GLONASS SLOT / FRQ #"))
        out.append("%-60s%s\n" % (" C1C  0.000 C1P  0.000 C2C  0.000 C2P  0.000", "GLONASS COD/PHS/BIS"))
    for line in (header_extra or []):
        out.append(_hdr(_ascii(line, 60), "COMMENT"))
    out.append(_hdr("", "END OF HEADER"))

    for ep in sess.epochs:
        y, mo, d, h, mi, s = _epoch_fields(ep)
        sids = sorted(ep.sats, key=lambda x: (SYSTEM_ORDER.index(x[0]), x))
        out.append("> %4d %02d %02d %02d %02d%11.7f  %1d%3d\n" % (y, mo, d, h, mi, s, 0, len(sids)))
        for sid in sids:
            types = sess.obs_types[sid[0]]
            per = ep.sats[sid]
            cells = []
            for t in types:
                ob = per.get(t[1])
                if ob is None:
                    cells.append(" " * 16)
                    continue
                k = t[0]
                cells.append(_fmt_obs(ob[k], ob["lli"] if k == "L" else 0))
            out.append(sid + "".join(cells).rstrip() + "\n")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("".join(out))
    return path


def convert(log, out_path, opts=None, **kw):
    """RawLog -> RINEX 3.04 OBS file at ``out_path``. Returns the Session (stats, obs types, first/last epoch)."""
    o = opts or Options(**kw)
    if o.approx_llh is None:
        pp = log.phone_position()
        if pp:
            o.approx_llh = (pp["lat"], pp["lon"], pp["alt"])
    meta = log.meta.get("dev") if isinstance(log.meta.get("dev"), dict) else {}
    if meta and not any(o.receiver):
        o.receiver = ("", _ascii(" ".join(filter(None, [meta.get("maker"), meta.get("model")])), 20), "")
    sess = build(log, o)
    write_obs(sess, out_path, o)
    return sess


# ---- reader (tests, and a sanity check of what was written) ------------------------------------------------------------
def read_obs(path):
    """Minimal RINEX 3 OBS reader -> dict(types={sys:[...]}, epochs=[(week, tow, {sat:{type:(value, lli)}})], first=(...), glo=...)."""
    with open(path, "r", encoding="ascii", errors="replace") as f:
        lines = f.read().splitlines()
    types, k = {}, 0
    cur = None
    glo = {}
    while k < len(lines):
        ln = lines[k]
        lab = ln[60:].strip()
        if lab == "SYS / # / OBS TYPES":
            if ln[0] != " ":
                cur = ln[0]
                types[cur] = []
            types[cur] += ln[7:60].split()
        elif lab == "GLONASS SLOT / FRQ #":
            toks = ln[4:60].split()
            for a in range(0, len(toks) - 1, 2):
                glo[int(toks[a][1:])] = int(toks[a + 1])
        elif lab == "END OF HEADER":
            k += 1
            break
        k += 1
    epochs = []
    while k < len(lines):
        ln = lines[k]
        if not ln.startswith(">"):
            k += 1
            continue
        p = ln[1:].split()
        y, mo, d, h, mi = (int(v) for v in p[:5])
        s = float(p[5])
        nsat = int(p[7])
        whole = int(math.floor(s))
        t = _dt.datetime(y, mo, d, h, mi, whole) - gtime.GPS_EPOCH
        gps = t.days * DAY_S + t.seconds + (s - whole)
        week = int(gps // WEEK_S)
        tow = gps - week * WEEK_S
        sats = {}
        for j in range(nsat):
            row = lines[k + 1 + j]
            sid = row[:3]
            vals = {}
            for q, tname in enumerate(types[sid[0]]):
                cell = row[3 + 16 * q:3 + 16 * (q + 1)]
                if cell.strip():
                    v = float(cell[:14])
                    lli = int(cell[14]) if len(cell) > 14 and cell[14].strip() else 0
                    vals[tname] = (v, lli)
            sats[sid] = vals
        epochs.append((week, tow, sats))
        k += 1 + nsat
    return {"types": types, "epochs": epochs, "glo": glo}
