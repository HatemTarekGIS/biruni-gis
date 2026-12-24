"""Read a phone's raw GNSS log: the text format of Google's GnssLogger (``Raw,`` and ``Fix,`` lines).

Only the format is followed, none of GnssLogger's code. The column order is taken from the log's own ``# Raw,...``
header line when it has one (the 2016 logs have 29 columns, current ones 37), else the current order below.
Biruni's own recorder (Phase B) wraps the same text in a "BGN1" blob: magic, a 4-byte header length, a JSON header,
then the gzip-compressed log; ``# Biruni {json}`` lines carry extra facts (device, session) and are kept in ``meta``.

The result is plain numpy columns, one row per ``Raw,`` line; integers that do not fit a float exactly
(TimeNanos, FullBiasNanos are ~1e18) are kept as int64.
"""
import gzip
import json
import math
import struct
import zlib
from decimal import Decimal

import numpy as np

RAW_COLUMNS = (
    "utcTimeMillis,TimeNanos,LeapSecond,TimeUncertaintyNanos,FullBiasNanos,BiasNanos,BiasUncertaintyNanos,"
    "DriftNanosPerSecond,DriftUncertaintyNanosPerSecond,HardwareClockDiscontinuityCount,Svid,TimeOffsetNanos,State,"
    "ReceivedSvTimeNanos,ReceivedSvTimeUncertaintyNanos,Cn0DbHz,PseudorangeRateMetersPerSecond,"
    "PseudorangeRateUncertaintyMetersPerSecond,AccumulatedDeltaRangeState,AccumulatedDeltaRangeMeters,"
    "AccumulatedDeltaRangeUncertaintyMeters,CarrierFrequencyHz,CarrierCycles,CarrierPhase,CarrierPhaseUncertainty,"
    "MultipathIndicator,SnrInDb,ConstellationType,AgcDb,BasebandCn0DbHz,FullInterSignalBiasNanos,"
    "FullInterSignalBiasUncertaintyNanos,SatelliteInterSignalBiasNanos,SatelliteInterSignalBiasUncertaintyNanos,"
    "CodeType,ChipsetElapsedRealtimeNanos").split(",")

FIX_COLUMNS = ("Provider,LatitudeDegrees,LongitudeDegrees,AltitudeMeters,SpeedMetersPerSecond,AccuracyMeters,"
               "BearingDegrees,UnixTimeMillis,SpeedAccuracyMetersPerSecond,BearingAccuracyDegrees,"
               "elapsedRealtimeNanos,VerticalAccuracyMeters").split(",")
FIX_COLUMNS_OLD = "Provider,Latitude,Longitude,Altitude,Speed,Accuracy,(UTC)TimeInMs".split(",")

INT_MISSING = np.iinfo(np.int64).min          # "the field was empty" for the integer columns
_INT_COLS = ("TimeNanos", "FullBiasNanos", "HardwareClockDiscontinuityCount", "Svid", "State",
             "ReceivedSvTimeNanos", "AccumulatedDeltaRangeState", "ConstellationType", "LeapSecond")
_STR_COLS = ("CodeType",)
_NEEDED = ("TimeNanos", "FullBiasNanos", "Svid", "State", "ReceivedSvTimeNanos", "ConstellationType")

# Android GnssStatus constellation numbers -> RINEX system letter
CONS_LETTER = {1: "G", 2: "S", 3: "R", 4: "J", 5: "C", 6: "E", 7: "I"}


class RawLogError(Exception):
    pass


def _to_int(s):
    s = s.strip()
    if not s:
        return INT_MISSING
    try:
        return int(s)
    except ValueError:
        try:
            return int(Decimal(s))
        except Exception:  # noqa: BLE001
            return INT_MISSING


def _to_float(s):
    s = s.strip()
    if not s:
        return math.nan
    try:
        return float(s)
    except ValueError:
        return math.nan


class RawLog:
    """cols[name] is a numpy array (int64 / float64 / object for CodeType), one entry per Raw line."""

    def __init__(self):
        self.cols = {}
        self.n = 0
        self.fixes = []           # dicts: prov, lat, lon, alt, acc, vacc, t_ms
        self.meta = {}
        self.header_cols = None   # the column names the log declared (None = default order assumed)
        self.skipped = 0          # Raw lines too broken to use

    def __len__(self):
        return self.n

    def has(self, name):
        return name in self.cols

    def get(self, name, default=None):
        return self.cols.get(name, default)

    # ---- the phone's own position, for the header of the RINEX file and the agreement gate ---------------------------
    def phone_position(self, providers=("gps", "fused", "network"), max_acc=None):
        """Median of the logged fixes of the first provider that has any -> dict(lat, lon, alt, acc, n, provider) or None.
        ``alt`` is what Android reports (ellipsoidal height in GnssLogger's Fix lines)."""
        for prov in providers:
            fx = [f for f in self.fixes if f["prov"].lower() == prov and not (max_acc and f["acc"] and f["acc"] > max_acc)]
            if fx:
                lat = float(np.median([f["lat"] for f in fx]))
                lon = float(np.median([f["lon"] for f in fx]))
                alts = [f["alt"] for f in fx if not math.isnan(f["alt"])]
                accs = [f["acc"] for f in fx if not math.isnan(f["acc"])]
                return {"lat": lat, "lon": lon, "alt": float(np.median(alts)) if alts else 0.0,
                        "acc": float(np.median(accs)) if accs else math.nan, "n": len(fx), "provider": prov}
        return None

    def duration_s(self):
        t = self.cols.get("TimeNanos")
        if t is None or not len(t):
            return 0.0
        return float(int(t.max()) - int(t.min())) * 1e-9


def _split_header(line, prefix):
    parts = [p.strip() for p in line[1:].strip().split(",")]
    if parts and parts[0] == prefix:
        return parts[1:]
    return None


def parse_text(text):
    """Parse GnssLogger text (a str) into a RawLog."""
    log = RawLog()
    raw_names = list(RAW_COLUMNS)
    fix_names = None
    rows = []
    for line in text.splitlines():
        if not line:
            continue
        c = line[0]
        if c == "#":
            h = line.lstrip("#").strip()
            if h.startswith("Raw,"):
                names = [p.strip() for p in h.split(",")][1:]
                if "TimeNanos" in names:
                    raw_names = names
                    log.header_cols = names
            elif h.startswith("Fix,"):
                fix_names = [p.strip() for p in h.split(",")][1:]
            elif h.startswith("Biruni "):
                try:
                    obj = json.loads(h[len("Biruni "):])
                    if isinstance(obj, dict):
                        log.meta.update(obj)
                except ValueError:
                    pass
            continue
        if c == "R" and line.startswith("Raw,"):
            rows.append(line[4:].rstrip("\r\n").split(","))
        elif c == "F" and line.startswith("Fix,"):
            f = _parse_fix(line[4:].rstrip("\r\n").split(","), fix_names)
            if f:
                log.fixes.append(f)
    _fill_columns(log, rows, raw_names)
    return log


def _parse_fix(parts, names):
    if names is None:
        names = FIX_COLUMNS_OLD if len(parts) <= 8 else FIX_COLUMNS
    d = dict(zip(names, parts))

    def g(*keys):
        for k in keys:
            if k in d:
                return _to_float(d[k])
        return math.nan

    lat, lon = g("LatitudeDegrees", "Latitude"), g("LongitudeDegrees", "Longitude")
    if math.isnan(lat) or math.isnan(lon):
        return None
    return {"prov": d.get("Provider", "").strip(), "lat": lat, "lon": lon, "alt": g("AltitudeMeters", "Altitude"),
            "acc": g("AccuracyMeters", "Accuracy"), "vacc": g("VerticalAccuracyMeters"),
            "t_ms": g("UnixTimeMillis", "(UTC)TimeInMs")}


def _fill_columns(log, rows, names):
    n = len(rows)
    idx = {nm: i for i, nm in enumerate(names)}
    missing = [k for k in _NEEDED if k not in idx]
    if n and missing:
        raise RawLogError("the log has no column " + ", ".join(missing))
    keep = []
    need = max([idx[k] for k in _NEEDED if k in idx] or [0])
    for r in rows:
        # a row cut short (a log that stops mid-line) cannot be trusted
        if len(r) <= need:
            log.skipped += 1
            continue
        keep.append(r)
    n = len(keep)
    log.n = n
    for nm, i in idx.items():
        if nm in _STR_COLS:
            log.cols[nm] = np.array([(r[i].strip() if i < len(r) else "") for r in keep], dtype=object)
        elif nm in _INT_COLS:
            log.cols[nm] = np.array([(_to_int(r[i]) if i < len(r) else INT_MISSING) for r in keep], dtype=np.int64)
        else:
            log.cols[nm] = np.array([(_to_float(r[i]) if i < len(r) else math.nan) for r in keep], dtype=np.float64)


# ---- containers -------------------------------------------------------------------------------------------------------
def read_bgn1(data):
    """A BGN1 blob -> (header dict, log text). Layout: b"BGN1" + u32 header length (big endian; little endian is
    accepted when that is the only reading that fits) + JSON header + gzip of the GnssLogger text."""
    if data[:4] != b"BGN1" or len(data) < 9:
        raise RawLogError("not a BGN1 blob")
    n_be = struct.unpack(">I", data[4:8])[0]
    n_le = struct.unpack("<I", data[4:8])[0]
    n = n_be if 8 + n_be <= len(data) else n_le
    if 8 + n > len(data):
        raise RawLogError("BGN1 header is longer than the blob")
    try:
        hdr = json.loads(data[8:8 + n].decode("utf-8"))
    except ValueError as e:
        raise RawLogError("BGN1 header is not JSON") from e
    body = data[8 + n:]
    try:
        text = gzip.decompress(body).decode("utf-8", "replace")
    except (OSError, EOFError, zlib.error) as e:
        raise RawLogError("BGN1 body is not gzip") from e
    return hdr, text


def parse_bytes(data):
    """Bytes of a BGN1 blob, a gzip file or plain GnssLogger text -> RawLog."""
    if data[:4] == b"BGN1":
        hdr, text = read_bgn1(data)
        log = parse_text(text)
        for k, v in (hdr or {}).items():
            log.meta.setdefault(k, v)
        return log
    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError, zlib.error) as e:
            raise RawLogError("the log file is damaged or cut off: copy it from the phone again") from e
    return parse_text(data.decode("utf-8", "replace"))


def parse_file(path):
    with open(path, "rb") as f:
        return parse_bytes(f.read())


def parse_files(paths):
    """Several parts of one recording (e.g. the _pNN.bgl.gz parts of a session), in the order given, as one log."""
    logs = [parse_file(p) for p in paths]
    if len(logs) == 1:
        return logs[0]
    out = RawLog()
    for lg in logs:
        out.fixes.extend(lg.fixes)
        out.meta.update(lg.meta)
        out.skipped += lg.skipped
    names = set().union(*[set(lg.cols) for lg in logs])
    for nm in names:
        parts = []
        for lg in logs:
            if nm in lg.cols:
                parts.append(lg.cols[nm])
            else:
                fill = (INT_MISSING if nm in _INT_COLS else ("" if nm in _STR_COLS else math.nan))
                dtype = np.int64 if nm in _INT_COLS else (object if nm in _STR_COLS else np.float64)
                parts.append(np.full(lg.n, fill, dtype=dtype))
        out.cols[nm] = np.concatenate(parts)
    out.n = sum(lg.n for lg in logs)
    return out
