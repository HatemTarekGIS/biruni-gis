r"""A small GNSS simulator for the gnsspp tests (not a test itself): a receiver at a known position, satellites on
Keplerian orbits (GPS, Galileo, BeiDou MEO) or integrated state vectors (GLONASS), the broadcast navigation file that
describes them (RINEX 3.04), and the GnssLogger ``Raw,`` lines a phone would write for them.

The truth is computed with the same published formulas RTKLIB uses (ICD broadcast orbit, GLONASS ICD RK4 with J2),
the Earth-rotation (Sagnac) term included, so a position computed from the synthetic data should come back to the
simulated one within the noise that was put in. No ionosphere or troposphere is simulated.
"""
import math
import random

import numpy as np

C = 299792458.0
WEEK = 604800

# RTKLIB's constants (rtklib.h)
MU = {"G": 3.9860050e14, "E": 3.986004418e14, "C": 3.986004418e14, "J": 3.9860050e14}
OMGE = {"G": 7.2921151467e-5, "E": 7.2921151467e-5, "C": 7.292115e-5, "J": 7.2921151467e-5}
MU_GLO, OMGE_GLO, J2_GLO, RE_GLO = 3.9860044e14, 7.292115e-5, 1.0826257e-3, 6378136.0
OMGE_RTK = 7.2921151467e-5          # the Sagnac term of geodist() always uses this one
BDT_MINUS_GPST = -14.0

# name: (a, inclination deg, planes, per plane)
CONSTELLATIONS = {
    "G": (26559800.0, 55.0, 6, 4),
    "E": (29600318.0, 56.0, 3, 8),
    "C": (27906100.0, 55.0, 3, 8),
    "R": (25508000.0, 64.8, 3, 8),
}
FREQ = {"G": (1575.42e6, 1176.45e6), "E": (1575.42e6, 1176.45e6), "C": (1561.098e6, 1176.45e6), "R": (1602.0e6, 1246.0e6)}


def llh_ecef(lat, lon, h):
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    la, lo = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
    return np.array([(n + h) * math.cos(la) * math.cos(lo), (n + h) * math.cos(la) * math.sin(lo),
                     (n * (1 - e2) + h) * math.sin(la)])


def ecef_llh(p):
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    x, y, z = p
    lon = math.atan2(y, x)
    r = math.hypot(x, y)
    lat = math.atan2(z, r * (1 - e2))
    h = 0.0
    for _ in range(8):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        h = r / math.cos(lat) - n
        lat = math.atan2(z, r * (1 - e2 * n / (n + h)))
    return math.degrees(lat), math.degrees(lon), h


def elevation(rx, sat):
    lat, lon, _ = ecef_llh(rx)
    la, lo = math.radians(lat), math.radians(lon)
    up = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
    d = sat - rx
    return math.degrees(math.asin(float(np.dot(d, up) / np.linalg.norm(d))))


def saastamoinen(lat_deg, h, el_deg, humi=0.7):
    """RTKLIB's tropmodel(): the slant delay in metres (the model the presets switch on with pos1-tropopt=saas)."""
    el = math.radians(el_deg)
    if h < -100.0 or h > 1e4 or el <= 0.0:
        return 0.0
    hgt = max(h, 0.0)
    pres = 1013.25 * (1.0 - 2.2557e-5 * hgt) ** 5.2568
    temp = 15.0 - 6.5e-3 * hgt + 273.16
    e = 6.108 * humi * math.exp((17.15 * temp - 4684.0) / (temp - 38.45))
    z = math.pi / 2.0 - el
    trph = 0.0022768 * pres / (1.0 - 0.00266 * math.cos(2.0 * math.radians(lat_deg)) - 0.00028 * hgt / 1e3) / math.cos(z)
    trpw = 0.002277 * (1255.0 / temp + 0.05) * e / math.cos(z)
    return trph + trpw


def wrap(t, period=WEEK):
    return (t + period / 2.0) % period - period / 2.0


class Kepler:
    """One broadcast ephemeris and the way RTKLIB turns it into a position (eph2pos)."""

    def __init__(self, sys, num, toe_week, toe, a, e, i0, omg0, omega, m0, omgd=-8.0e-9, af0=0.0, af1=0.0):
        self.sys, self.num = sys, num
        self.week, self.toe = toe_week, toe
        self.a, self.e, self.i0, self.omg0, self.omega, self.m0, self.omgd = a, e, i0, omg0, omega, m0, omgd
        self.af0, self.af1 = af0, af1
        self.deln = self.idot = 0.0
        self.cuc = self.cus = self.crc = self.crs = self.cic = self.cis = 0.0

    @property
    def sid(self):
        return "%s%02d" % (self.sys, self.num)

    def pos_clock(self, t_sys_tow, t_week=None):
        """ECEF position (m) and satellite clock offset (s) at a time of week in the satellite system's time scale."""
        sysk = self.sys
        mu, omge = MU[sysk], OMGE[sysk]
        tk = wrap(t_sys_tow - self.toe)
        m = self.m0 + (math.sqrt(mu / self.a ** 3) + self.deln) * tk
        ek = 0.0
        ee = m
        for _ in range(30):
            ek = ee
            ee -= (ee - self.e * math.sin(ee) - m) / (1.0 - self.e * math.cos(ee))
            if abs(ee - ek) < 1e-13:
                break
        sin_e, cos_e = math.sin(ee), math.cos(ee)
        u = math.atan2(math.sqrt(1 - self.e ** 2) * sin_e, cos_e - self.e) + self.omega
        r = self.a * (1 - self.e * cos_e)
        i = self.i0 + self.idot * tk
        s2, c2 = math.sin(2 * u), math.cos(2 * u)
        u += self.cus * s2 + self.cuc * c2
        r += self.crs * s2 + self.crc * c2
        i += self.cis * s2 + self.cic * c2
        x, y = r * math.cos(u), r * math.sin(u)
        cosi = math.cos(i)
        o = self.omg0 + (self.omgd - omge) * tk - omge * self.toe
        so, co = math.sin(o), math.cos(o)
        rs = np.array([x * co - y * cosi * so, x * so + y * cosi * co, y * math.sin(i)])
        dts = self.af0 + self.af1 * tk - 2.0 * math.sqrt(mu * self.a) * self.e * sin_e / C ** 2
        return rs, dts


class Glonass:
    """A GLONASS broadcast state vector (PZ-90, ECEF) integrated the way RTKLIB's geph2pos does it."""

    def __init__(self, num, toe_week, toe, pos, vel, taun_file, gamn, fcn):
        self.sys, self.num, self.week, self.toe = "R", num, toe_week, toe
        self.pos, self.vel, self.d0, self.d1, self.fcn = np.array(pos), np.array(vel), taun_file, gamn, fcn

    @property
    def sid(self):
        return "R%02d" % self.num

    @staticmethod
    def _deq(x):
        r2 = float(np.dot(x[:3], x[:3]))
        r3 = r2 * math.sqrt(r2)
        omg2 = OMGE_GLO ** 2
        a = 1.5 * J2_GLO * MU_GLO * RE_GLO ** 2 / r2 / r3
        b = 5.0 * x[2] * x[2] / r2
        c = -MU_GLO / r3 - a * (1.0 - b)
        return np.array([x[3], x[4], x[5], (c + omg2) * x[0] + 2.0 * OMGE_GLO * x[4],
                         (c + omg2) * x[1] - 2.0 * OMGE_GLO * x[3], (c - 2.0 * a) * x[2]])

    def pos_clock(self, t_gpst_tow, t_week=None):
        t = wrap(t_gpst_tow - self.toe)
        dts = self.d0 + self.d1 * t
        x = np.concatenate([self.pos, self.vel])
        step = -60.0 if t < 0 else 60.0
        while abs(t) > 1e-9:
            if abs(t) < 60.0:
                step = t
            k1 = self._deq(x)
            k2 = self._deq(x + k1 * step / 2)
            k3 = self._deq(x + k2 * step / 2)
            k4 = self._deq(x + k3 * step)
            x = x + (k1 + 2 * k2 + 2 * k3 + k4) * step / 6.0
            t -= step
        return x[:3], dts


def make_constellation(sysk, toe_week, toe, rx, rng, min_el=8.0, first_prn=1, fcn_base=0):
    """Satellites of one system that are above ``min_el`` degrees at the receiver at time ``toe``."""
    a, inc, planes, per = CONSTELLATIONS[sysk]
    sats = []
    prn = first_prn
    for p in range(planes):
        raan = math.radians(p * 360.0 / planes + rng.uniform(-8, 8))
        for s in range(per):
            m0 = math.radians(s * 360.0 / per + p * 360.0 / (planes * per) * 3 + rng.uniform(-5, 5))
            if sysk == "R":
                u = m0
                r = a
                vc = math.sqrt(MU_GLO / r)
                i = math.radians(inc)
                pos = np.array([r * (math.cos(raan) * math.cos(u) - math.sin(raan) * math.cos(i) * math.sin(u)),
                                r * (math.sin(raan) * math.cos(u) + math.cos(raan) * math.cos(i) * math.sin(u)),
                                r * math.sin(i) * math.sin(u)])
                vin = np.array([vc * (-math.cos(raan) * math.sin(u) - math.sin(raan) * math.cos(i) * math.cos(u)),
                                vc * (-math.sin(raan) * math.sin(u) + math.cos(raan) * math.cos(i) * math.cos(u)),
                                vc * math.sin(i) * math.cos(u)])
                vel = np.array([vin[0] + OMGE_GLO * pos[1], vin[1] - OMGE_GLO * pos[0], vin[2]])
                eph = Glonass(prn, toe_week, toe + 18.0, pos, vel, rng.uniform(-8e-5, 8e-5), rng.uniform(-2e-12, 2e-12),
                              ((prn + fcn_base) % 14) - 7)
            else:
                toe_sys = toe + (BDT_MINUS_GPST if sysk == "C" else 0.0)      # BeiDou broadcasts in its own time
                eph = Kepler(sysk, prn, toe_week, toe_sys, a, 0.004 + 0.004 * rng.random(), math.radians(inc + rng.uniform(-0.4, 0.4)),
                             raan + OMGE[sysk] * toe_sys, math.radians(rng.uniform(0, 360)), m0,
                             af0=rng.uniform(-2e-4, 2e-4), af1=rng.uniform(-2e-12, 2e-12))
            pos_t, _ = eph.pos_clock(toe_sys if sysk != "R" else toe + 18.0)
            if elevation(rx, pos_t) >= min_el:
                sats.append(eph)
            prn += 1
    return sats


# ---- RINEX 3.04 navigation file ---------------------------------------------------------------------------------------
def _d(v):
    return ("%19.12E" % v).replace("E", "D")


def _cal(week, tow):
    import datetime as dt
    d = dt.datetime(1980, 1, 6) + dt.timedelta(days=week * 7, seconds=int(round(tow)))
    return d


def nav_text(sats):
    out = ["     3.04           N: GNSS NAV DATA    M: MIXED            RINEX VERSION / TYPE\n",
           "gnss_synth          test                20261214 000000 UTC PGM / RUN BY / DATE\n",
           "%60s%s\n" % ("", "END OF HEADER")]
    for s in sats:
        if isinstance(s, Glonass):
            d = _cal(s.week, s.toe - 18.0)
            tod = d.hour * 3600 + d.minute * 60 + d.second
            out.append("%s %04d %02d %02d %02d %02d %02d%s%s%s\n" % (s.sid, d.year, d.month, d.day, d.hour, d.minute, d.second,
                                                                    _d(s.d0), _d(s.d1), _d(float(tod))))
            out.append("    %s%s%s%s\n" % (_d(s.pos[0] / 1e3), _d(s.vel[0] / 1e3), _d(0.0), _d(0.0)))
            out.append("    %s%s%s%s\n" % (_d(s.pos[1] / 1e3), _d(s.vel[1] / 1e3), _d(0.0), _d(float(s.fcn))))
            out.append("    %s%s%s%s\n" % (_d(s.pos[2] / 1e3), _d(s.vel[2] / 1e3), _d(0.0), _d(0.0)))
            continue
        for src in ((517.0, 258.0) if s.sys == "E" else (0.0,)):
            d = _cal(s.week, s.toe)           # BeiDou: toe is already in BDT, and so is its calendar epoch
            out.append("%s %04d %02d %02d %02d %02d %02d%s%s%s\n" % (s.sid, d.year, d.month, d.day, d.hour, d.minute, d.second,
                                                                    _d(s.af0), _d(s.af1), _d(0.0)))
            row = lambda *v: "    " + "".join(_d(x) for x in v) + "\n"
            out.append(row(1.0, s.crs, s.deln, s.m0))
            out.append(row(s.cuc, s.e, s.cus, math.sqrt(s.a)))
            out.append(row(s.toe, s.cic, s.omg0, s.cis))
            out.append(row(s.i0, s.crc, s.omega, s.omgd))
            if s.sys == "E":
                out.append(row(s.idot, src, float(s.week), 0.0))
                out.append(row(3.12, 0.0, 0.0, 0.0))
            elif s.sys == "C":
                out.append(row(s.idot, 0.0, float(s.week - 1356), 0.0))
                out.append(row(2.0, 0.0, 0.0, 0.0))
            else:
                out.append(row(s.idot, 1.0, float(s.week), 0.0))
                out.append(row(2.0, 0.0, 0.0, 1.0))
            out.append(row(s.toe, 4.0, 0.0, 0.0))
    return "".join(out)


# ---- the measurements ---------------------------------------------------------------------------------------------------
RAW_HEADER = ("# Raw,utcTimeMillis,TimeNanos,LeapSecond,TimeUncertaintyNanos,FullBiasNanos,BiasNanos,BiasUncertaintyNanos,"
              "DriftNanosPerSecond,DriftUncertaintyNanosPerSecond,HardwareClockDiscontinuityCount,Svid,TimeOffsetNanos,State,"
              "ReceivedSvTimeNanos,ReceivedSvTimeUncertaintyNanos,Cn0DbHz,PseudorangeRateMetersPerSecond,"
              "PseudorangeRateUncertaintyMetersPerSecond,AccumulatedDeltaRangeState,AccumulatedDeltaRangeMeters,"
              "AccumulatedDeltaRangeUncertaintyMeters,CarrierFrequencyHz,CarrierCycles,CarrierPhase,CarrierPhaseUncertainty,"
              "MultipathIndicator,SnrInDb,ConstellationType,AgcDb,BasebandCn0DbHz,FullInterSignalBiasNanos,"
              "FullInterSignalBiasUncertaintyNanos,SatelliteInterSignalBiasNanos,SatelliteInterSignalBiasUncertaintyNanos,"
              "CodeType,ChipsetElapsedRealtimeNanos")
CONS_TYPE = {"G": 1, "R": 3, "J": 4, "C": 5, "E": 6, "I": 7}
STATE_ABS = {"G": 1 | 2 | 4 | 8, "E": 1 | 8 | 1024, "C": 1 | 2 | 4 | 8, "R": 1 | 2 | 64 | 128}
STATE_E1_AMBIG = 1 | 1024 | 2048


class Sim:
    """rx_llh: truth; start=(week, tow) GPST of the first epoch; n epochs at 1/rate s."""

    def __init__(self, rx_llh=(24.7136, 46.6753, 600.0), start=(2448, 302400.0), n=60, rate=1.0, systems="GREC",
                 dual=False, noise_m=0.0, clock_bias_s=3.2e-6, clock_drift=2e-9, seed=7, hw0=7_000_000_000_000,
                 e1c_ambiguous=(), adr=True, drop_first_epochs=0, sat_clock_scale=1.0, troposphere=False):
        self.rx_llh = rx_llh
        self.rx = llh_ecef(*rx_llh)
        self.start, self.n, self.rate = start, n, rate
        self.systems, self.dual, self.noise = systems, dual, noise_m
        self.clock_bias, self.clock_drift, self.hw0 = clock_bias_s, clock_drift, hw0
        self.e1c_ambiguous = set(e1c_ambiguous)
        self.adr = adr
        self.troposphere = troposphere
        self.rng = random.Random(seed)
        self.nprng = np.random.default_rng(seed)
        mid = start[1] + n / rate / 2.0
        toe = round(mid / 900.0) * 900.0          # ephemerides valid around the middle of the session
        self.toe = toe
        self.sats = []
        for k, sk in enumerate(systems):
            self.sats += make_constellation(sk, start[0], toe, self.rx, self.rng, first_prn=1 + (10 if sk == "C" else 0))
        for eph in self.sats:
            if isinstance(eph, Glonass):
                eph.d0 *= sat_clock_scale
                eph.d1 *= sat_clock_scale
            else:
                eph.af0 *= sat_clock_scale
                eph.af1 *= sat_clock_scale
        self.truth = {}          # (k, sid, band) -> dict
        self.epoch_info = []
        self._adr0 = {}
        self.lines = self._make()

    def _range(self, eph, t_rx_true_tow):
        """Geometric range (with Sagnac), the transmit time in the satellite's system time scale, satellite clock."""
        tau = 0.075
        for _ in range(6):
            t_tx = t_rx_true_tow - tau
            t_eval = t_tx + (BDT_MINUS_GPST if eph.sys == "C" else 0.0)
            rs, dts = eph.pos_clock(t_eval)
            rng_ = float(np.linalg.norm(rs - self.rx)) + OMGE_RTK * (rs[0] * self.rx[1] - rs[1] * self.rx[0]) / C
            tau = rng_ / C
        return rng_, t_tx, dts, rs

    def _make(self):
        lines = [RAW_HEADER]
        week0, tow0 = self.start
        for k in range(self.n):
            t_tow = tow0 + k / self.rate
            week = week0
            if t_tow >= WEEK:
                t_tow -= WEEK
                week += 1
            dt_r = self.clock_bias + self.clock_drift * k / self.rate
            # the receiver's own GPS time = truth + its clock error; Android keeps it as TimeNanos - (FullBias + Bias)
            dt_ns = dt_r * 1e9
            dt_whole = int(math.floor(dt_ns))
            whole = week * WEEK * 10 ** 9 + int(round(t_tow * 1e9)) + dt_whole        # exact: ~1.4e18 does not fit a float
            time_nanos = self.hw0 + int(round(k * 1e9 / self.rate))
            full_bias = time_nanos - whole
            bias_ns = -(dt_ns - dt_whole)
            self.epoch_info.append({"k": k, "week": week, "tow": t_tow, "dt_r": dt_r, "tag_tow": t_tow + dt_r})
            leap = 18
            for eph in self.sats:
                rng_, t_tx, dts, rs = self._range(eph, t_tow)
                trop = saastamoinen(self.rx_llh[0], self.rx_llh[2], elevation(self.rx, rs)) if self.troposphere else 0.0
                # satellite time of transmission = true transmit time + satellite clock offset (and minus the extra
                # delay of the troposphere: the signal arrives later, so it looks as if it left earlier), in its own scale
                t_tx = t_tx - trop / C
                if eph.sys == "R":
                    # GLONASS time of day: GPST tow -> UTC -> +3 h, modulo a day
                    tx_val = (t_tx + dts - leap + 10800.0) % 86400.0
                elif eph.sys == "C":
                    tx_val = (t_tx + dts + BDT_MINUS_GPST) % WEEK
                else:
                    tx_val = (t_tx + dts) % WEEK
                # range rate by central difference (the measurement of a moving receiver would add the clock drift)
                r1 = self._range(eph, t_tow + 0.5)[0]
                r0 = self._range(eph, t_tow - 0.5)[0]
                prr = r1 - r0                      # one second apart
                pr_true = rng_ + C * dt_r - C * dts + trop
                bands = [0, 1] if self.dual else [0]
                for b in bands:
                    f = FREQ[eph.sys][b]
                    if eph.sys == "R":
                        f = f + eph.fcn * (562.5e3 if b == 0 else 437.5e3)
                    noise = float(self.nprng.normal(0, self.noise)) if self.noise else 0.0
                    sv_ns = int(round(tx_val * 1e9))
                    state = STATE_ABS[eph.sys]
                    if eph.sys == "E" and eph.num in self.e1c_ambiguous and b == 0:
                        sv_ns = sv_ns % 100_000_000
                        state = STATE_E1_AMBIG
                    key = (k, eph.sid, b)
                    adr_m = pr_true - self._adr0.setdefault((eph.sid, b), pr_true)
                    self.truth[key] = {"pr": pr_true + noise, "range": rng_, "dts": dts, "t_tx": t_tx, "prr": prr, "adr": adr_m,
                                       "freq": f, "sv_ns": sv_ns}
                    cn0 = 38.0 + 6.0 * math.sin(k / 40.0 + eph.num) - (3.0 if b else 0.0)
                    svid = eph.num
                    adr_state = 1 if self.adr else 0
                    fields = {
                        "utcTimeMillis": "1767225600000", "TimeNanos": str(time_nanos), "LeapSecond": str(leap),
                        "TimeUncertaintyNanos": "", "FullBiasNanos": str(full_bias), "BiasNanos": repr(bias_ns),
                        "BiasUncertaintyNanos": "2.5", "DriftNanosPerSecond": "0.0", "DriftUncertaintyNanosPerSecond": "1.0",
                        "HardwareClockDiscontinuityCount": "0", "Svid": str(svid), "TimeOffsetNanos": "0.0",
                        "State": str(state), "ReceivedSvTimeNanos": str(self._tx_with_noise(sv_ns, noise)),
                        "ReceivedSvTimeUncertaintyNanos": "20", "Cn0DbHz": "%.1f" % cn0,
                        "PseudorangeRateMetersPerSecond": "%.4f" % prr, "PseudorangeRateUncertaintyMetersPerSecond": "0.05",
                        "AccumulatedDeltaRangeState": str(adr_state), "AccumulatedDeltaRangeMeters": "%.4f" % adr_m,
                        "AccumulatedDeltaRangeUncertaintyMeters": "0.01", "CarrierFrequencyHz": "%.1f" % f,
                        "ConstellationType": str(CONS_TYPE[eph.sys]), "CodeType": "C" if b == 0 else "Q",
                    }
                    lines.append("Raw," + ",".join(fields.get(nm, "") for nm in RAW_HEADER[len("# Raw,"):].split(",")))
        return lines

    def _tx_with_noise(self, sv_ns, noise_m):
        # the pseudorange noise is put into the satellite transmit time (a range error is a time error)
        return sv_ns - int(round(noise_m / C * 1e9)) if noise_m else sv_ns

    def raw_text(self, with_fix=True):
        lines = list(self.lines)
        if with_fix:
            lat, lon, h = self.rx_llh
            lines.append("Fix,gps,%.7f,%.7f,%.2f,0.0,5.0,0.0,1767225600000,0.1,1.0,100,8.0" % (lat + 3e-5, lon - 2e-5, h + 4.0))
        return "\n".join(lines) + "\n"

    def nav_text(self):
        return nav_text(self.sats)

    def expected_pr(self, k, sid, band=0):
        return self.truth[(k, sid, band)]["pr"]


def week_tow_gps_ns(week, tow):
    return (week * WEEK) * 1_000_000_000 + int(round(tow * 1e9))
