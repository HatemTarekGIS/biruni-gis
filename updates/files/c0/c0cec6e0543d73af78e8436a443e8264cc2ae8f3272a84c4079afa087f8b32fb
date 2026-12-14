"""rnx2rtkp option sets for phone data: phone_code, phone_ppp_static, phone_ppk_static.

Each preset is the complete list of keys RTKLIB-EX 2.5.1 reads from a ``-k`` configuration file (taken from the
release's own sample .conf files), so the result never depends on what the program's defaults happen to be. Values the
phone case changes are set in the preset; the rest keep the release's sample values. Every number here is a default:
"uncalibrated" until it has been measured on real phones (PLAN_gnss.md section 6).

Frequencies: a phone logs L1/E1/B1 and L5/E5a/B2a, so ``l1+l2+l5`` is used where RTKLIB should see the second
frequency (RTKLIB calls the third slot L5; with no L2 observations nothing is lost).
"""
from collections import OrderedDict

NAVSYS = {"G": 1, "S": 2, "R": 4, "E": 8, "J": 16, "C": 32, "I": 64}
FREQUENCY = {1: "l1", 2: "l1+l2", 3: "l1+l2+l5", 4: "l1+l2+l5+l6"}

# One table of the numbers the presets choose (shown to the user as "uncalibrated").
CONSTANTS = {
    "snr_mask_dbhz": 24.0,        # phone C/N0 below this is not used (phone_code, rover side of phone_ppk_static)
    "snr_mask_ppp_dbhz": 20.0,
    "elevation_mask_deg": 15.0,
    "ppp_elevation_mask_deg": 15.0,
    "phone_code_noise_m": 0.01,   # stats-errphase; with the 300:1 code/phase ratio that is a 3 m zenith code sigma
    "ppk_innovation_m": 1.0,      # pos2-rejionno
    "ppk_doppler_slip_hz": 5.0,   # pos2-dopthres
}

BASE = OrderedDict([
    ("pos1-posmode", "single"),
    ("pos1-frequency", "l1"),
    ("pos1-soltype", "forward"),
    ("pos1-elmask", "15"),
    ("pos1-snrmask_r", "off"),
    ("pos1-snrmask_b", "off"),
    ("pos1-snrmask_L1", ",".join(["0"] * 9)),
    ("pos1-snrmask_L2", ",".join(["0"] * 9)),
    ("pos1-snrmask_L5", ",".join(["0"] * 9)),
    ("pos1-dynamics", "off"),
    ("pos1-tidecorr", "off"),
    ("pos1-ionoopt", "brdc"),
    ("pos1-tropopt", "saas"),
    ("pos1-sateph", "brdc"),
    ("pos1-posopt1", "off"),
    ("pos1-posopt2", "off"),
    ("pos1-posopt3", "off"),
    ("pos1-posopt4", "off"),
    ("pos1-posopt5", "off"),
    ("pos1-posopt6", "off"),
    ("pos1-exclsats", ""),
    ("pos1-navsys", "61"),
    ("pos2-armode", "off"),
    ("pos2-gloarmode", "off"),
    ("pos2-bdsarmode", "off"),
    ("pos2-arfilter", "on"),
    ("pos2-arthres", "3"),
    ("pos2-arthresmin", "3"),
    ("pos2-arthresmax", "3"),
    ("pos2-arthres1", "0.1"),
    ("pos2-arthres2", "0"),
    ("pos2-arthres3", "1e-09"),
    ("pos2-arthres4", "1e-05"),
    ("pos2-varholdamb", "0.1"),
    ("pos2-gainholdamb", "0.01"),
    ("pos2-arlockcnt", "5"),
    ("pos2-minfixsats", "4"),
    ("pos2-minholdsats", "5"),
    ("pos2-mindropsats", "10"),
    ("pos2-arelmask", "25"),
    ("pos2-arminfix", "20"),
    ("pos2-armaxiter", "1"),
    ("pos2-elmaskhold", "15"),
    ("pos2-aroutcnt", "20"),
    ("pos2-maxage", "30"),
    ("pos2-syncsol", "off"),
    ("pos2-slipthres", "0.05"),
    ("pos2-dopthres", "0"),
    ("pos2-rejionno", "30"),
    ("pos2-rejcode", "30"),
    ("pos2-niter", "1"),
    ("pos2-baselen", "0"),
    ("pos2-basesig", "0"),
    ("out-solformat", "llh"),
    ("out-outhead", "on"),
    ("out-outopt", "on"),
    ("out-outvel", "off"),
    ("out-timesys", "gpst"),
    ("out-timeform", "hms"),
    ("out-timendec", "3"),
    ("out-degform", "deg"),
    ("out-fieldsep", ""),
    ("out-outsingle", "off"),
    ("out-maxsolstd", "0"),
    ("out-height", "ellipsoidal"),
    ("out-geoid", "internal"),
    ("out-solstatic", "all"),
    ("out-nmeaintv1", "0"),
    ("out-nmeaintv2", "0"),
    ("out-outstat", "off"),
    ("stats-eratio1", "300"),
    ("stats-eratio2", "300"),
    ("stats-eratio5", "300"),
    ("stats-errphase", "0.01"),
    ("stats-errphaseel", "0.01"),
    ("stats-errphasebl", "0"),
    ("stats-errdoppler", "1"),
    ("stats-snrmax", "52"),
    ("stats-errsnr", "0"),
    ("stats-errrcv", "0"),
    ("stats-stdbias", "30"),
    ("stats-stdiono", "0.03"),
    ("stats-stdtrop", "0.3"),
    ("stats-prnaccelh", "3"),
    ("stats-prnaccelv", "1"),
    ("stats-prnbias", "0.0001"),
    ("stats-prniono", "0.001"),
    ("stats-prntrop", "0.0001"),
    ("stats-prnpos", "0"),
    ("stats-clkstab", "5e-12"),
    ("ant1-postype", "llh"),
    ("ant1-pos1", "90"),
    ("ant1-pos2", "0"),
    ("ant1-pos3", "-6335367.6285"),
    ("ant1-anttype", ""),
    ("ant1-antdele", "0"),
    ("ant1-antdeln", "0"),
    ("ant1-antdelu", "0"),
    ("ant2-postype", "rinexhead"),
    ("ant2-pos1", "0"),
    ("ant2-pos2", "0"),
    ("ant2-pos3", "0"),
    ("ant2-anttype", ""),
    ("ant2-antdele", "0"),
    ("ant2-antdeln", "0"),
    ("ant2-antdelu", "0"),
    ("ant2-maxaveep", "1"),
    ("ant2-initrst", "on"),
    ("misc-timeinterp", "off"),
    ("misc-sbasatsel", "0"),
    ("misc-rnxopt1", ""),
    ("misc-rnxopt2", ""),
    ("misc-pppopt", ""),
    ("file-satantfile", ""),
    ("file-rcvantfile", ""),
    ("file-staposfile", ""),
    ("file-geoidfile", ""),
    ("file-ionofile", ""),
    ("file-dcbfile", ""),
    ("file-eopfile", ""),
    ("file-blqfile", ""),
    ("file-tempdir", ""),
    ("file-geexefile", ""),
    ("file-solstatfile", ""),
    ("file-tracefile", ""),
])


def navsys(letters):
    """'GREC' -> the number pos1-navsys wants (1 GPS + 2 SBAS + 4 GLO + 8 GAL + 16 QZS + 32 BDS + 64 NavIC)."""
    return sum(NAVSYS[c] for c in set(letters.upper()) if c in NAVSYS)


def _mask(v):
    return ",".join(["%g" % v] * 9)


def _phone_code():
    c = CONSTANTS
    return {
        "pos1-posmode": "single", "pos1-frequency": "l1", "pos1-soltype": "forward",
        "pos1-elmask": "%g" % c["elevation_mask_deg"],
        "pos1-snrmask_r": "on", "pos1-snrmask_L1": _mask(c["snr_mask_dbhz"]), "pos1-snrmask_L2": _mask(c["snr_mask_dbhz"]),
        "pos1-snrmask_L5": _mask(c["snr_mask_dbhz"]),
        "pos1-ionoopt": "brdc", "pos1-tropopt": "saas", "pos1-sateph": "brdc",
        "stats-errphase": "%g" % c["phone_code_noise_m"], "stats-errphaseel": "%g" % c["phone_code_noise_m"],
    }


def _phone_ppp_static():
    c = CONSTANTS
    return {
        "pos1-posmode": "ppp-static", "pos1-frequency": "l1+l2+l5", "pos1-soltype": "forward",
        "pos1-elmask": "%g" % c["ppp_elevation_mask_deg"],
        "pos1-snrmask_r": "on", "pos1-snrmask_L1": _mask(c["snr_mask_ppp_dbhz"]), "pos1-snrmask_L2": _mask(c["snr_mask_ppp_dbhz"]),
        "pos1-snrmask_L5": _mask(c["snr_mask_ppp_dbhz"]),
        "pos1-dynamics": "off", "pos1-tidecorr": "on", "pos1-ionoopt": "dual-freq", "pos1-tropopt": "est-ztd",
        "pos1-sateph": "precise",
        "pos1-posopt3": "on",      # phase wind-up
        "pos1-posopt4": "on",      # exclude satellites in eclipse
        "pos2-armode": "off", "pos2-gloarmode": "off", "pos2-bdsarmode": "off",
        "pos2-rejionno": "30", "pos2-rejcode": "30",
        "stats-errphase": "%g" % c["phone_code_noise_m"], "stats-errphaseel": "%g" % c["phone_code_noise_m"],
        "misc-timeinterp": "off",
    }


def _phone_ppk_static():
    c = CONSTANTS
    return {
        "pos1-posmode": "static", "pos1-frequency": "l1+l2+l5",
        "pos1-soltype": "combined-nophasereset",       # GSDC: combined filter, the phase biases are not reset
        "pos1-elmask": "%g" % c["elevation_mask_deg"],
        "pos1-snrmask_r": "on", "pos1-snrmask_b": "off", "pos1-snrmask_L1": _mask(c["snr_mask_dbhz"]),
        "pos1-snrmask_L2": _mask(c["snr_mask_dbhz"]), "pos1-snrmask_L5": _mask(c["snr_mask_dbhz"]),
        "pos1-dynamics": "off", "pos1-ionoopt": "brdc", "pos1-tropopt": "saas", "pos1-sateph": "brdc",
        "pos2-armode": "off",                          # Float: ambiguity resolution stays off unless a person turns it on
        "pos2-gloarmode": "off", "pos2-bdsarmode": "off",
        "pos2-rejionno": "%g" % c["ppk_innovation_m"],
        "pos2-dopthres": "%g" % c["ppk_doppler_slip_hz"],
        "stats-errphase": "%g" % c["phone_code_noise_m"], "stats-errphaseel": "%g" % c["phone_code_noise_m"],
        "misc-timeinterp": "on",
    }


PRESETS = OrderedDict([
    ("phone_code", ("Code positions of every epoch, averaged robustly (no base, no products)", _phone_code)),
    ("phone_ppp_static", ("Precise point positioning, static, with precise orbits and clocks", _phone_ppp_static)),
    ("phone_ppk_static", ("Static baseline from a base station, float", _phone_ppk_static)),
])


def names():
    return list(PRESETS)


def describe(name):
    return PRESETS[name][0]


def build(name, systems=None, overrides=None, satant=None):
    """The full option set of a preset as an ordered dict of conf keys. ``systems`` ('GREC'...) sets pos1-navsys,
    ``satant`` is a satellite antenna file (.atx) for PPP (switches the satellite antenna model on), ``overrides`` is a
    dict of conf keys that win over everything. An unknown key is an error (it would be silently ignored by RTKLIB)."""
    if name not in PRESETS:
        raise KeyError("unknown preset " + str(name))
    opts = OrderedDict(BASE)
    opts.update(PRESETS[name][1]())
    if systems:
        opts["pos1-navsys"] = str(navsys(systems))
    if satant:
        opts["file-satantfile"] = satant
        opts["pos1-posopt1"] = "on"
    for k, v in (overrides or {}).items():
        if k not in opts:
            raise KeyError("unknown option " + k)
        opts[k] = str(v)
    return opts
