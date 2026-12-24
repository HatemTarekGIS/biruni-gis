"""Total-station and survey field-book parsers (no Qt):

- Leica GSI (GSI-8 and GSI-16)
- Trimble JobXML (.jxl, parsed via safe_files.safe_xml_parse)
- Topcon GTS-7 (.gt7 / .gts / .raw)
- Sokkia SDR33 (.sdr, 16-char SDR33 and 10-char SDR20 fixed-width layouts)
- Plain CSV / TXT with automatic or user-chosen column mapping

Every line or record that cannot be understood is counted and recorded with its
1-based line number and reason so nothing is silently dropped.
"""
import csv
import io
import math
import os
import re
from dataclasses import dataclass, field

from .. import read_values as rv
from .. import safe_files

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_LINES = 500_000
FT_TO_M = 0.3048

FORMATS = [
    ("auto", "Automatic"),
    ("gsi", "Leica GSI (8 / 16)"),
    ("jxl", "Trimble JobXML (.jxl)"),
    ("gts7", "Topcon GTS-7 (.gt7 / .gts)"),
    ("sdr33", "Sokkia SDR33 (.sdr)"),
    ("csv", "Plain CSV / TXT"),
]

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")


@dataclass
class SurveyPoint:
    point_id: str
    easting: float
    northing: float
    elevation: float = None
    code: str = ""
    description: str = ""
    line_no: int = 0
    source_type: str = "coordinate"  # coordinate, station, sideshot, wgs84


class _Why(str):
    """A reason with its numbers kept apart, so the window can translate the sentence and put them back."""

    def __new__(cls, text, **args):
        said = super().__new__(cls, text.format(**args))
        said.text, said.args = text, args
        return said


@dataclass
class SkippedLine:
    line_no: int
    raw: str
    reason: str


@dataclass
class ParseResult:
    format_name: str
    points: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    total_lines: int = 0
    warnings: list = field(default_factory=list)
    is_geographic: bool = False
    crs_hint: str = ""

    @property
    def skipped_count(self):
        return len(self.skipped)


def _norm_num(s):
    return (s or "").strip().translate(_AR_DIGITS)


def _try_float(s):
    t = _norm_num(s)
    if not t:
        return None
    try:
        v = float(t)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _split_code_desc(text):
    """Split a combined code/description string into (code, description)."""
    s = (text or "").strip()
    if not s:
        return "", ""
    for sep in ("|", ";", "/"):
        if sep in s:
            a, b = s.split(sep, 1)
            return a.strip(), b.strip()
    parts = s.split(None, 1)
    return (parts[0], parts[1].strip()) if len(parts) == 2 else (parts[0], "")


def _read_text(path):
    size = os.path.getsize(path)
    if size > MAX_FILE_BYTES:
        raise safe_files.UnsafeFile(f"file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
    with open(path, "rb") as fh:
        raw = fh.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise safe_files.UnsafeFile(f"file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
    for enc in ("utf-8-sig", "utf-8", "cp1256", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ---- format detection --------------------------------------------------------------------

_GSI_WORD_RE = re.compile(r"^\*?(\d{2})([^\s+-]{4})([+-])([^\s]+)$")
_GTS7_TAGS = {"NEZ", "XYZ", "PT", "OC", "STN", "BK", "BS", "SS", "FS", "TR", "NOTE", "JOB", "DATE", "UNIT", "IH",
              "HR", "PC"}
_SDR_PREFIX_RE = re.compile(r"^(00|01|02|03|06|07|08|09|10|13)[A-Z0-9]{2}")
# to recognise a file: the derivation code after the record type starts with a letter (00NM, 08KI, 09F1) and no
# separator follows. A list numbered 1001, 1002… is not an SDR file.
_SDR_DETECT_RE = re.compile(r"^(00|01|02|03|06|07|08|09|10|13)[A-Z][A-Z0-9](?![,;\t])")


def detect_format(text, filename=""):
    """Guess the field-book format from file extension and content: gsi, jxl, gts7, sdr33, csv."""
    ext = os.path.splitext(filename or "")[1].lower()
    head = (text or "").lstrip()
    if ext == ".jxl" or (head.startswith("<") and ("JOBFile" in head[:400] or "FieldBook" in head[:800])):
        return "jxl"
    if ext == ".gsi":
        return "gsi"
    if ext == ".sdr":
        return "sdr33"
    if ext in (".gt7", ".gts"):
        return "gts7"

    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()][:30]
    if not lines:
        return "csv"
    if ext != ".csv" or lines[0].startswith("00NM"):
        if sum(1 for ln in lines[:15] if _SDR_DETECT_RE.match(ln)) >= max(1, min(3, len(lines))):
            return "sdr33"
    gsi_hits = 0
    for ln in lines[:15]:
        toks = ln.lstrip("*").split()
        if toks and all(_GSI_WORD_RE.match(t) for t in toks[:3]):
            gsi_hits += 1
    if gsi_hits >= max(1, min(2, len(lines))):
        return "gsi"
    gts_hits = 0
    for ln in lines[:15]:
        first = ln.split(",", 1)[0].strip().upper()
        if first in _GTS7_TAGS:
            gts_hits += 1
    if gts_hits >= max(1, min(2, len(lines))):
        return "gts7"
    return "csv"


# ---- 1. Leica GSI (GSI-8 and GSI-16) -----------------------------------------------------

_GSI_UNIT_SCALE = {
    "0": 1e-3,            # mm
    "1": 1e-3 * FT_TO_M,  # 1/1000 ft
    "6": 1e-4,            # 1/10 mm
    "7": 1e-4 * FT_TO_M,  # 1/10000 ft
    "8": 1e-5,            # 1/100 mm
    ".": 1e-3,
}


def _gsi_text(data):
    """Strip leading numeric padding zeros from a GSI text/ID field while keeping real zeros."""
    s = data.strip()
    stripped = s.lstrip("0")
    return stripped if stripped else ("0" if s else "")


def _gsi_coord(info, sign, data):
    """Convert a GSI coordinate word to metres using the unit digit (info[3])."""
    scale = _GSI_UNIT_SCALE.get(info[3] if len(info) >= 4 else "0", 1e-3)
    try:
        val = int(data)
    except ValueError:
        return None
    if sign == "-":
        val = -val
    return val * scale


def parse_gsi(text):
    """Parse Leica GSI-8 (8-char data) and GSI-16 (*-prefixed 16-char data) survey files."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise safe_files.UnsafeFile(f"file exceeds {MAX_LINES} lines")
    points = []
    skipped = []
    pending_code = ""
    pending_desc = ""
    is_gsi16 = False

    for line_no, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s:
            continue
        line16 = s.startswith("*")
        if line16:
            is_gsi16 = True
            s = s[1:].strip()
        tokens = s.split()
        if not tokens:
            continue
        words = {}
        bad_token = False
        for tok in tokens:
            m = _GSI_WORD_RE.match(tok)
            if not m:
                bad_token = True
                break
            wi, info, sign, data = m.groups()
            if len(data) not in (8, 16):
                bad_token = True
                break
            if len(data) == 16:
                is_gsi16 = True
            words[wi] = (info, sign, data)
        if bad_token or not words:
            skipped.append(SkippedLine(line_no, raw, "not valid Leica GSI words"))
            continue

        # Code block (WI 41 + optional 42..49 attributes)
        if "41" in words and not ({"81", "82", "84", "85"} & words.keys()):
            pending_code = _gsi_text(words["41"][2])
            attrs = [_gsi_text(words[str(k)][2]) for k in range(42, 50) if str(k) in words]
            pending_desc = " ".join(a for a in attrs if a)
            continue

        pt_id = _gsi_text(words["11"][2]) if "11" in words else str(len(points) + 1)
        code = _gsi_text(words["71"][2]) if "71" in words else pending_code
        remarks = [_gsi_text(words[str(k)][2]) for k in range(72, 80) if str(k) in words]
        desc = " ".join(r for r in remarks if r) or (pending_desc if "71" not in words else "")

        # Target coordinates (81=E, 82=N, 83=Z) or Station coordinates (84=E0, 85=N0, 86=Z0)
        if "81" in words and "82" in words:
            e = _gsi_coord(*words["81"])
            n = _gsi_coord(*words["82"])
            z = _gsi_coord(*words["83"]) if "83" in words else None
            if e is None or n is None:
                skipped.append(SkippedLine(line_no, raw, "invalid coordinate value in GSI word"))
                continue
            points.append(SurveyPoint(pt_id, e, n, z, code, desc, line_no, "coordinate"))
            pending_code = pending_desc = ""
        elif "84" in words and "85" in words:
            e = _gsi_coord(*words["84"])
            n = _gsi_coord(*words["85"])
            z = _gsi_coord(*words["86"]) if "86" in words else None
            if e is None or n is None:
                skipped.append(SkippedLine(line_no, raw, "invalid station coordinate in GSI word"))
                continue
            points.append(SurveyPoint(pt_id, e, n, z, code or "STN", desc, line_no, "station"))
            pending_code = pending_desc = ""
        else:
            reason = ("polar observation without coordinates"
                      if ({"21", "22", "31", "32"} & words.keys())
                      else "no coordinate words (81/82 or 84/85)")
            skipped.append(SkippedLine(line_no, raw, reason))

    fmt_label = "Leica GSI-16" if is_gsi16 else "Leica GSI-8"
    return ParseResult(fmt_label, points, skipped, len(lines))


# ---- 2. Trimble JobXML (.jxl) ------------------------------------------------------------

def _local_tag(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _child_text(elem, *names):
    want = set(names)
    for child in elem:
        if _local_tag(child.tag) in want and child.text is not None:
            t = child.text.strip()
            if t:
                return t
    return ""


def _child_elem(elem, *names):
    want = set(names)
    for child in elem:
        if _local_tag(child.tag) in want:
            return child
    return None


def _jxl_point_from_elem(elem, idx):
    """Extract a SurveyPoint from a JobXML <Point> or <PointRecord> element, or return (None, reason)."""
    if _child_text(elem, "Deleted").lower() == "true":
        return None, "deleted"
    name = _child_text(elem, "Name") or str(idx)
    code = _child_text(elem, "Code")
    descs = [_child_text(elem, tag) for tag in ("Description1", "Description2", "Notes", "Note")]
    desc = " | ".join(d for d in descs if d)

    grid = _child_elem(elem, "Grid", "ComputedGrid")
    if grid is not None:
        north = _try_float(_child_text(grid, "North"))
        east = _try_float(_child_text(grid, "East"))
        elev = _try_float(_child_text(grid, "Elevation"))
        if north is not None and east is not None:
            return SurveyPoint(name, east, north, elev, code, desc, idx, "coordinate"), None
        return None, _Why("Point '{name}' has incomplete <Grid> coordinates", name=name)

    wgs = _child_elem(elem, "WGS84")
    if wgs is not None:
        lat = _try_float(_child_text(wgs, "Latitude"))
        lon = _try_float(_child_text(wgs, "Longitude"))
        h = _try_float(_child_text(wgs, "Height"))
        if lat is not None and lon is not None:
            return SurveyPoint(name, lon, lat, h, code, desc, idx, "wgs84"), None
        return None, _Why("Point '{name}' has incomplete <WGS84> coordinates", name=name)

    return None, _Why("Point '{name}' has no <Grid> or <WGS84> coordinates", name=name)


def parse_jxl(data, is_path=False):
    """Parse Trimble JobXML (.jxl) using safe_files (blocks XXE/DOCTYPE)."""
    root = safe_files.safe_xml_parse(data) if is_path else safe_files.safe_xml_bytes(data)
    if _local_tag(root.tag) != "JOBFile":
        raise ValueError("Not a Trimble JobXML file (expected <JOBFile> root)")

    crs_parts = []
    cs = _child_elem(root, "Environment")
    if cs is not None:
        csys = _child_elem(cs, "CoordinateSystem")
        if csys is not None:
            for tag in ("SystemName", "ZoneName", "DatumName"):
                val = _child_text(csys, tag)
                if val:
                    crs_parts.append(val)

    points_by_name = {}
    order = []
    skipped = []
    record_idx = 0

    # Prefer <Reductions>/<Point> (adjusted/reduced coordinates)
    reductions = _child_elem(root, "Reductions")
    if reductions is not None:
        for child in reductions:
            if _local_tag(child.tag) != "Point":
                continue
            record_idx += 1
            pt, err = _jxl_point_from_elem(child, record_idx)
            if pt is not None:
                if pt.point_id not in points_by_name:
                    order.append(pt.point_id)
                points_by_name[pt.point_id] = pt
            elif err != "deleted":
                skipped.append(SkippedLine(record_idx, f"<Point>{_child_text(child, 'Name')}</Point>", err))

    # Also inspect <FieldBook>/<PointRecord> for any points not in <Reductions> or extra descriptions
    fieldbook = _child_elem(root, "FieldBook")
    if fieldbook is not None:
        for child in fieldbook:
            if _local_tag(child.tag) != "PointRecord":
                continue
            record_idx += 1
            pt, err = _jxl_point_from_elem(child, record_idx)
            if pt is not None:
                if pt.point_id in points_by_name:
                    existing = points_by_name[pt.point_id]
                    if not existing.code and pt.code:
                        existing.code = pt.code
                    if not existing.description and pt.description:
                        existing.description = pt.description
                else:
                    order.append(pt.point_id)
                    points_by_name[pt.point_id] = pt
            elif err != "deleted":
                name = _child_text(child, "Name")
                if name not in points_by_name:
                    skipped.append(SkippedLine(record_idx, f"<PointRecord>{name}</PointRecord>", err))

    points = [points_by_name[k] for k in order]
    is_geo = bool(points) and all(p.source_type == "wgs84" for p in points)
    return ParseResult("Trimble JobXML", points, skipped, record_idx,
                       is_geographic=is_geo, crs_hint=" / ".join(crs_parts))


# ---- 3. Topcon GTS-7 ---------------------------------------------------------------------

def ddd_mmss_to_deg(text):
    """Convert Topcon DDD.MMSS angle notation (e.g. '90.3015' = 90°30'15\") to decimal degrees."""
    s = _norm_num(text)
    if not s:
        return None
    neg = s.startswith("-")
    if s[0] in "+-":
        s = s[1:]
    if "." in s:
        d_str, frac = s.split(".", 1)
    else:
        d_str, frac = s, ""
    try:
        deg = int(d_str) if d_str else 0
    except ValueError:
        return None
    frac_padded = (frac + "0000")
    try:
        mins = int(frac_padded[:2])
        secs_whole = int(frac_padded[2:4])
        secs_frac = float("0." + frac_padded[4:]) if len(frac_padded) > 4 else 0.0
    except ValueError:
        return None
    if mins >= 60 or secs_whole >= 60:
        return None
    val = deg + mins / 60.0 + (secs_whole + secs_frac) / 3600.0
    return -val if neg else val


def parse_gts7(text):
    """Parse Topcon GTS-7 raw/coordinate files (NEZ, XYZ, OC, BK, BS, SS, FS, NOTE, etc.)."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise safe_files.UnsafeFile(f"file exceeds {MAX_LINES} lines")
    points = []
    by_id = {}
    skipped = []
    scale = 1.0          # 1.0 = metres, FT_TO_M if UNIT,FT
    station = None       # (E0, N0, Z0, ih)
    bs_az_deg = None
    bs_hz_deg = 0.0
    cur_ih = 0.0
    cur_hr = 0.0
    cur_code = ""

    def add_point(pt):
        points.append(pt)
        by_id[pt.point_id] = pt

    for line_no, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith(";"):
            continue
        parts = [p.strip() for p in s.split(",")]
        tag = parts[0].upper()

        if tag in ("NOTE", "JOB", "DATE"):
            continue
        if tag == "UNIT":
            if len(parts) >= 2 and parts[1].upper().startswith("F"):
                scale = FT_TO_M
            else:
                scale = 1.0
            continue
        if tag == "IH":
            v = _try_float(parts[1]) if len(parts) >= 2 else None
            if v is None:
                skipped.append(SkippedLine(line_no, raw, "invalid instrument height (IH)"))
            else:
                cur_ih = v * scale
                if station is not None:
                    station = (station[0], station[1], station[2], cur_ih)
            continue
        if tag == "HR":
            v = _try_float(parts[1]) if len(parts) >= 2 else None
            if v is None:
                skipped.append(SkippedLine(line_no, raw, "invalid rod height (HR)"))
            else:
                cur_hr = v * scale
            continue
        if tag == "PC":
            cur_code = parts[1] if len(parts) >= 2 else ""
            continue

        if tag in ("NEZ", "PT", "XYZ"):
            if len(parts) < 4:
                skipped.append(SkippedLine(line_no, raw, _Why("{tag} record needs point ID, N, E", tag=tag)))
                continue
            pt_id = parts[1]
            c1 = _try_float(parts[2])
            c2 = _try_float(parts[3])
            z = _try_float(parts[4]) if len(parts) >= 5 and parts[4] != "" else None
            if not pt_id or c1 is None or c2 is None:
                skipped.append(SkippedLine(line_no, raw, _Why("invalid coordinates in {tag} record", tag=tag)))
                continue
            e, n = (c1 * scale, c2 * scale) if tag == "XYZ" else (c2 * scale, c1 * scale)
            if z is None and len(parts) >= 5 and parts[4] != "":
                skipped.append(SkippedLine(line_no, raw, "elevation was not read (point kept without a height)"))
            z = z * scale if z is not None else None
            code = parts[5] if len(parts) >= 6 else cur_code
            desc = parts[6] if len(parts) >= 7 else ""
            if not desc and code:
                code, desc = _split_code_desc(code)
            add_point(SurveyPoint(pt_id, e, n, z, code, desc, line_no, "coordinate"))
            continue

        if tag in ("OC", "STN"):
            # a new set-up: nothing of the last station (its position or its orientation) carries over
            station, bs_az_deg, bs_hz_deg = None, None, 0.0
            # OC,pt,N,E,Z[,ih[,code]]  or  STN,pt,ih[,desc] (referencing previously seen point)
            if len(parts) >= 4 and _try_float(parts[2]) is not None and _try_float(parts[3]) is not None:
                pt_id = parts[1]
                n = _try_float(parts[2]) * scale
                e = _try_float(parts[3]) * scale
                z = _try_float(parts[4]) if len(parts) >= 5 else None
                if z is None and len(parts) >= 5 and parts[4] != "":
                    skipped.append(SkippedLine(line_no, raw, "station elevation was not read (station kept)"))
                z = None if z is None else z * scale
                if len(parts) >= 6 and _try_float(parts[5]) is not None:
                    cur_ih = _try_float(parts[5]) * scale
                code = parts[6] if len(parts) >= 7 else "STN"
                station = (e, n, z, cur_ih)
                add_point(SurveyPoint(pt_id, e, n, z, code, "", line_no, "station"))
            elif len(parts) >= 2 and parts[1] in by_id:
                ref = by_id[parts[1]]
                if len(parts) >= 3 and _try_float(parts[2]) is not None:
                    cur_ih = _try_float(parts[2]) * scale
                station = (ref.easting, ref.northing, ref.elevation, cur_ih)
            else:
                skipped.append(SkippedLine(line_no, raw, _Why("incomplete station record ({tag})", tag=tag)))
            continue

        if tag == "BK":
            # BK,bs_pt,bs_azimuth(DDD.MMSS),bs_circle(DDD.MMSS)
            az = ddd_mmss_to_deg(parts[2]) if len(parts) >= 3 else None
            hz = ddd_mmss_to_deg(parts[3]) if len(parts) >= 4 and parts[3] != "" else 0.0
            if az is None and len(parts) >= 2 and parts[1] in by_id and station is not None:
                bp = by_id[parts[1]]
                az = math.degrees(math.atan2(bp.easting - station[0], bp.northing - station[1])) % 360.0
            if az is None or hz is None:
                skipped.append(SkippedLine(line_no, raw, "invalid backsight orientation (BK)"))
                continue
            bs_az_deg, bs_hz_deg = az, hz
            continue

        if tag == "BS":
            # BS,bs_pt[,hr,hz,va,sd]
            bs_id = parts[1] if len(parts) >= 2 else ""
            hz = ddd_mmss_to_deg(parts[3]) if len(parts) >= 4 and parts[3] != "" else 0.0
            if station is not None and bs_id in by_id and hz is not None:
                bp = by_id[bs_id]
                bs_az_deg = math.degrees(math.atan2(bp.easting - station[0], bp.northing - station[1])) % 360.0
                bs_hz_deg = hz
            else:
                skipped.append(SkippedLine(line_no, raw, "backsight point or occupied station not defined"))
            continue

        if tag in ("SS", "FS", "TR"):
            # SS,pt,hr,hz(DDD.MMSS),va(DDD.MMSS),sd[,code[,desc]]
            if len(parts) < 6:
                skipped.append(SkippedLine(line_no, raw, _Why("{tag} polar shot needs pt, hr, hz, va, sd", tag=tag)))
                continue
            if station is None or bs_az_deg is None:
                why = _Why("{tag} polar shot before station/backsight setup", tag=tag)
                skipped.append(SkippedLine(line_no, raw, why))
                continue
            pt_id = parts[1]
            hr = _try_float(parts[2])
            hz = ddd_mmss_to_deg(parts[3])
            va = ddd_mmss_to_deg(parts[4])
            sd = _try_float(parts[5])
            if not pt_id or hz is None or va is None or sd is None:
                skipped.append(SkippedLine(line_no, raw, _Why("invalid observation values in {tag} record", tag=tag)))
                continue
            hr_m = (hr * scale) if hr is not None else cur_hr
            sd_m = sd * scale
            az_rad = math.radians(bs_az_deg + (hz - bs_hz_deg))
            va_rad = math.radians(va)
            hd = sd_m * math.sin(va_rad)
            e = station[0] + hd * math.sin(az_rad)
            n = station[1] + hd * math.cos(az_rad)
            z = None if station[2] is None else station[2] + sd_m * math.cos(va_rad) + station[3] - hr_m
            code = parts[6] if len(parts) >= 7 else cur_code
            desc = parts[7] if len(parts) >= 8 else ""
            if not desc and code:
                code, desc = _split_code_desc(code)
            add_point(SurveyPoint(pt_id, e, n, z, code, desc, line_no, "sideshot"))
            continue

        skipped.append(SkippedLine(line_no, raw, _Why("unrecognised Topcon GTS-7 record '{tag}'", tag=tag)))

    return ParseResult("Topcon GTS-7", points, skipped, len(lines))


# ---- 4. Sokkia SDR33 (.sdr) --------------------------------------------------------------

def _sdr_fields(line):
    """Extract (pt_id, north, east, elev, code_raw) from an SDR 08/02 record.
    Tries standard 16-char SDR33 columns first, then 10-char SDR20 columns."""
    # Standard SDR33: 4 (code) + 16 (ID) + 16 (N) + 16 (E) + 16 (Z) + 16 (Code)
    if len(line) >= 52:
        pid = line[4:20].strip()
        n = _try_float(line[20:36])
        e = _try_float(line[36:52])
        z_str = line[52:68].strip() if len(line) > 52 else ""
        z = _try_float(z_str) if z_str else None
        if pid and n is not None and e is not None and (not z_str or z is not None):
            code_raw = line[68:].strip() if len(line) > 68 else ""
            return pid, n, e, z, code_raw
    # Older SDR20: 4 (code) + 4 (ID) + 10 (N) + 10 (E) + 10 (Z) + 16 (Code)
    if len(line) >= 28:
        pid = line[4:8].strip()
        n = _try_float(line[8:18])
        e = _try_float(line[18:28])
        z_str = line[28:38].strip() if len(line) > 28 else ""
        z = _try_float(z_str) if z_str else None
        if pid and n is not None and e is not None and (not z_str or z is not None):
            code_raw = line[38:].strip() if len(line) > 38 else ""
            return pid, n, e, z, code_raw
    return None


def parse_sdr33(text):
    """Parse Sokkia SDR33 / SDR20 fixed-width survey field-book files."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise safe_files.UnsafeFile(f"file exceeds {MAX_LINES} lines")
    points = []
    skipped = []
    station = None      # (E0, N0, Z0, hi)
    bs_az_deg = None
    bs_hz_deg = 0.0
    cur_hr = 0.0
    scale = 1.0         # to metres, from the header's distance unit
    to_deg = 1.0        # to degrees, from the header's angle unit
    warnings = []

    def metres(v):
        return None if v is None else v * scale

    for line_no, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        if len(raw) < 4 or not _SDR_PREFIX_RE.match(raw):
            skipped.append(SkippedLine(line_no, raw, "not a valid Sokkia SDR33 record"))
            continue
        rec = raw[:2]
        if rec == "00":
            # 00NM + version + date + unit digits: angle (1 degrees, 2 gons), distance (1 metres, 2 feet) …
            m = re.search(r"\s([1-4])([12])\d{2,5}\s*$", raw)
            if m:
                scale = FT_TO_M if m.group(2) == "2" else 1.0
                to_deg = 0.9 if m.group(1) == "2" else 1.0
                if scale != 1.0:
                    warnings.append("The file is in feet: the coordinates were converted to metres.")
                if m.group(1) in "34":
                    to_deg = None
                    warnings.append("The file's angles are neither degrees nor gons: its measured shots were skipped.")
            continue
        if rec in ("01", "06", "10"):
            continue
        if rec == "03":
            v = _try_float(raw[4:20]) or _try_float(raw[4:14])
            if v is not None:
                cur_hr = v * scale
            continue
        if rec == "13":
            note = raw[4:].strip()
            if note and points and not points[-1].description:
                points[-1].description = note
            continue
        if rec == "02":
            # Station record: 02TP + ID(16) + N(16) + E(16) + Z(16) + HI(16) + Desc(16)
            station, bs_az_deg, bs_hz_deg = None, None, 0.0      # a new set-up needs its own backsight
            parsed = _sdr_fields(raw)
            if parsed is None:
                skipped.append(SkippedLine(line_no, raw, "malformed SDR33 station (02) record"))
                continue
            pid, n, e, z, tail = parsed
            n, e, z = n * scale, e * scale, metres(z)
            hi = _try_float(raw[68:84]) if len(raw) >= 84 else 0.0
            hi = hi * scale if hi is not None else 0.0
            code_raw = raw[84:].strip() if len(raw) > 84 else ("" if hi else tail)
            code, desc = _split_code_desc(code_raw)
            station = (e, n, z, hi)
            points.append(SurveyPoint(pid, e, n, z, code or "STN", desc, line_no, "station"))
            continue
        if rec == "07":
            # Backsight bearing: 07TP + StnID(16) + BSID(16) + Azimuth(16) + Circle(16)
            az = _try_float(raw[36:52]) if len(raw) >= 52 else None
            hz = _try_float(raw[52:68]) if len(raw) >= 68 else 0.0
            if az is None:
                skipped.append(SkippedLine(line_no, raw, "malformed SDR33 backsight (07) record"))
                continue
            if to_deg is not None:
                bs_az_deg, bs_hz_deg = az * to_deg, (hz or 0.0) * to_deg
            continue
        if rec == "08":
            parsed = _sdr_fields(raw)
            if parsed is None:
                skipped.append(SkippedLine(line_no, raw, "malformed SDR33 coordinate (08) record"))
                continue
            pid, n, e, z, code_raw = parsed
            n, e, z = n * scale, e * scale, metres(z)
            code, desc = _split_code_desc(code_raw)
            points.append(SurveyPoint(pid, e, n, z, code, desc, line_no, "coordinate"))
            continue
        if rec == "09":
            # Observation: 09F1 + Stn(16) + Pt(16) + SD(16) + VA(16) + HA(16) + Code(16)
            if station is None or bs_az_deg is None or len(raw) < 84:
                skipped.append(SkippedLine(line_no, raw, "SDR33 observation (09) missing station/backsight or fields"))
                continue
            pid = raw[20:36].strip()
            sd = _try_float(raw[36:52])
            va = _try_float(raw[52:68])
            ha = _try_float(raw[68:84])
            if not pid or sd is None or va is None or ha is None:
                skipped.append(SkippedLine(line_no, raw, "invalid numbers in SDR33 observation (09) record"))
                continue
            code, desc = _split_code_desc(raw[84:].strip() if len(raw) > 84 else "")
            sd, va, ha = sd * scale, va * to_deg, ha * to_deg
            az_rad = math.radians(bs_az_deg + (ha - bs_hz_deg))
            va_rad = math.radians(va)
            hd = sd * math.sin(va_rad)
            e = station[0] + hd * math.sin(az_rad)
            n = station[1] + hd * math.cos(az_rad)
            z = None if station[2] is None else station[2] + sd * math.cos(va_rad) + station[3] - cur_hr
            points.append(SurveyPoint(pid, e, n, z, code, desc, line_no, "sideshot"))
            continue
        skipped.append(SkippedLine(line_no, raw, _Why("unrecognised SDR33 record type '{rec}'", rec=rec)))

    return ParseResult("Sokkia SDR33", points, skipped, len(lines), warnings=warnings)


# ---- 5. Plain CSV / TXT with column picker -----------------------------------------------

_COL_SYNONYMS = {
    "point_id": {"pt", "point", "point_id", "pointid", "id", "p", "no", "num", "number", "name", "stn",
                 "النقطة", "رقم", "رقم النقطة", "الاسم"},
    "easting": {"e", "east", "easting", "x", "lon", "lng", "long", "longitude",
                "شرق", "شرقيات", "الشرقيات", "س", "خط الطول"},
    "northing": {"n", "north", "northing", "y", "lat", "latitude",
                 "شمال", "شماليات", "الشماليات", "ص", "دائرة العرض"},
    "elevation": {"z", "elev", "elevation", "h", "height", "rl", "alt", "altitude",
                  "منسوب", "المنسوب", "ارتفاع", "الارتفاع", "ع"},
    "code": {"code", "fcode", "feature", "feature_code", "cd", "c", "layer",
             "كود", "الكود", "الرمز", "رمز"},
    "description": {"desc", "description", "remark", "remarks", "note", "notes", "comment", "d",
                    "وصف", "الوصف", "ملاحظات", "ملاحظة"},
}


def detect_delimiter(text):
    """Detect the column delimiter (',', ';', '\\t', or ' ' for whitespace) of a text survey file."""
    sample = [ln for ln in text.splitlines() if ln.strip()][:20]
    if not sample:
        return ","
    scores = {}
    for delim in (",", ";", "\t"):
        counts = [ln.count(delim) for ln in sample]
        if max(counts) > 0:
            consistent = sum(1 for c in counts if c == counts[0] and c > 0)
            scores[delim] = (consistent, min(counts), max(counts))
    if scores:
        best = max(scores, key=lambda d: scores[d])
        if scores[best][2] >= 2:
            return best
    return " "


def _split_csv_lines(text, delimiter):
    """Yield (1-based line_no, [cells]) for non-empty lines."""
    if delimiter == " ":
        for i, raw in enumerate(text.splitlines(), 1):
            if raw.strip():
                yield i, raw, raw.strip().split()
    else:
        for i, raw in enumerate(text.splitlines(), 1):
            if not raw.strip():
                continue
            row = next(csv.reader(io.StringIO(raw, newline=""), delimiter=delimiter), [])
            yield i, raw, [c.strip() for c in row]


def _starts_with_coordinates(rows):
    """True when the first three columns read as easting, northing, height: there is no point number."""
    seen = 0
    for r in rows[:30]:
        if len(r) < 3:
            continue
        a, b, c = (_try_float(v) for v in r[:3])
        if a is None or b is None or abs(a) < 1000 or abs(b) < 1000:
            return False
        if r[2] != "" and (c is None or abs(c) > 9000 or abs(c) >= abs(b) / 10):
            return False
        seen += 1
    return seen > 0


def _northing_first(rows, i, j):
    """Column i holds seven-figure northings and column j six-figure eastings (UTM written N before E)."""
    pairs = [(_try_float(r[i]), _try_float(r[j])) for r in rows[:30] if len(r) > max(i, j)]
    return bool(pairs) and all(a is not None and b is not None and 1_000_000 <= a <= 10_000_000
                               and 100_000 <= b < 1_000_000 for a, b in pairs)


def _guessed(mapping, sample_rows, warnings):
    """Say which columns were taken by their position, putting N before E right when the values show it."""
    e, n = mapping["easting"], mapping["northing"]
    swapped = _northing_first(sample_rows, e, n)
    if swapped:
        mapping["easting"], mapping["northing"] = n, e
    if mapping["point_id"] is None:
        warnings.append(
            "No column names were recognised: the columns were read as northing, easting, elevation. Check them."
            if swapped else
            "No column names were recognised: the columns were read as easting, northing, elevation. Check them.")
    else:
        warnings.append(
            "No column names were recognised: the columns were read as point number, northing, easting. Check them."
            if swapped else
            "No column names were recognised: the columns were read as point number, easting, northing. Check them.")


def guess_csv_columns(headers, sample_rows, has_header, warnings=None):
    """Auto-guess column indices for point_id, easting, northing, elevation, code, description. What had to be
    guessed from positions is added to `warnings`."""
    warnings = [] if warnings is None else warnings
    mapping = {"point_id": None, "easting": None, "northing": None, "elevation": None, "code": None, "description": None}
    if has_header:
        for idx, name in enumerate(headers):
            key = re.sub(r"[\s\-]+", "_", name.strip().lower())
            for role, syns in _COL_SYNONYMS.items():
                if mapping[role] is None and (key in syns or name.strip().lower() in syns):
                    mapping[role] = idx
                    break
    if has_header:                       # longer names: "الإحداثي الشرقي", "Point Easting"
        for idx, name in enumerate(headers):
            axis, strong = rv.axis_of(name)
            role = {"x": "easting", "lon": "easting", "y": "northing", "lat": "northing"}.get(axis)
            if role and strong and mapping[role] is None and idx not in mapping.values():
                mapping[role] = idx
    if mapping["easting"] is not None and mapping["northing"] is not None:
        return mapping

    # Fallback by position (P, E, N, Z, Code, Desc) or numeric columns
    ncols = len(headers)
    if ncols >= 3 and mapping["easting"] is None and mapping["northing"] is None \
            and _starts_with_coordinates(sample_rows):
        mapping.update({"point_id": None, "easting": 0, "northing": 1, "elevation": 2})
        for idx, role in ((3, "code"), (4, "description")):
            if idx < ncols and mapping[role] is None:
                mapping[role] = idx
        _guessed(mapping, sample_rows, warnings)
        return mapping
    if ncols >= 3:
        if ncols >= 5:
            mapping["point_id"] = mapping["point_id"] if mapping["point_id"] is not None else 0
            mapping["easting"] = mapping["easting"] if mapping["easting"] is not None else 1
            mapping["northing"] = mapping["northing"] if mapping["northing"] is not None else 2
            mapping["elevation"] = mapping["elevation"] if mapping["elevation"] is not None else 3
            mapping["code"] = mapping["code"] if mapping["code"] is not None else 4
            if ncols >= 6 and mapping["description"] is None:
                mapping["description"] = 5
        elif ncols == 4:
            mapping["point_id"] = mapping["point_id"] if mapping["point_id"] is not None else 0
            mapping["easting"] = mapping["easting"] if mapping["easting"] is not None else 1
            mapping["northing"] = mapping["northing"] if mapping["northing"] is not None else 2
            # 4th col: elevation if numeric, else code
            col3_num = sum(1 for r in sample_rows[:10] if len(r) > 3 and _try_float(r[3]) is not None)
            if col3_num >= max(1, len(sample_rows[:10]) // 2):
                mapping["elevation"] = 3
            else:
                mapping["code"] = 3
        elif ncols == 3:
            mapping["point_id"] = 0
            mapping["easting"] = 1
            mapping["northing"] = 2
        _guessed(mapping, sample_rows, warnings)
    return mapping


def inspect_csv(text, delimiter=None, has_header=None, max_rows=30):
    """Inspect a CSV/TXT survey file for the column picker dialog."""
    delim = delimiter if delimiter else detect_delimiter(text)
    rows_iter = list(_split_csv_lines(text, delim))
    if not rows_iter:
        return {"delimiter": delim, "has_header": False, "headers": [], "rows": [], "mapping": {}, "warnings": []}
    first_cells = rows_iter[0][2]
    warnings = []
    if has_header and not rv.looks_like_header(first_cells):
        has_header = False
        warnings.append("The first row holds numbers, so it was read as a point, not as column names.")
    elif has_header is None and not rv.looks_like_header(first_cells):
        has_header = False                  # "1,500000,2500000,10,C": the C is a code, not a column name
    elif has_header is None:
        # Row 0 is a header if none of its middle cells parse as floats or it matches known header names
        low = [c.strip().lower() for c in first_cells]
        all_syns = set().union(*_COL_SYNONYMS.values())
        if any(c in all_syns for c in low):
            has_header = True
        else:
            nums = sum(1 for c in first_cells if _try_float(c) is not None)
            has_header = (nums == 0 and len(rows_iter) > 1)
    if has_header:
        headers = [c or f"Col {i + 1}" for i, c in enumerate(first_cells)]
        data_rows = [r[2] for r in rows_iter[1:max_rows + 1]]
    else:
        max_c = max(len(r[2]) for r in rows_iter[:max_rows])
        headers = [f"Col {i + 1}" for i in range(max_c)]
        data_rows = [r[2] for r in rows_iter[:max_rows]]
    mapping = guess_csv_columns(headers, data_rows, has_header, warnings)
    return {"delimiter": delim, "has_header": has_header, "headers": headers, "rows": data_rows, "mapping": mapping,
            "warnings": warnings}


def _resolve_col(spec, headers):
    """Turn a column name, 1-based string index, or 0-based int into a 0-based index (or None)."""
    if spec is None or spec == "":
        return None
    if isinstance(spec, int):
        return spec if spec >= 0 else None
    s = str(spec).strip()
    if not s:
        return None
    low = s.lower()
    for i, h in enumerate(headers):
        if h.strip().lower() == low:
            return i
    if s.isdigit():
        idx = int(s) - 1   # 1-based when typed as a string in Processing
        return idx if idx >= 0 else None
    return None


def parse_csv(text, delimiter=None, has_header=None, columns=None):
    """Parse a plain CSV/TXT survey file with explicit or auto-detected column mapping."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise safe_files.UnsafeFile(f"file exceeds {MAX_LINES} lines")
    info = inspect_csv(text, delimiter=delimiter, has_header=has_header)
    delim = info["delimiter"]
    hdr_flag = info["has_header"]
    headers = info["headers"]
    mapping = dict(info["mapping"])
    if columns:
        for role, val in columns.items():
            if role in mapping and val is not None and val != "":
                mapping[role] = _resolve_col(val, headers)

    e_col = mapping.get("easting")
    n_col = mapping.get("northing")
    if e_col is None or n_col is None:
        return ParseResult("CSV / TXT", [], [SkippedLine(1, "", "easting and northing columns could not be identified")],
                           len(lines))

    id_col = mapping.get("point_id")
    z_col = mapping.get("elevation")
    c_col = mapping.get("code")
    d_col = mapping.get("description")

    points = []
    skipped = []
    first_data = True
    for line_no, raw, cells in _split_csv_lines(text, delim):
        if first_data and hdr_flag:
            first_data = False
            continue
        first_data = False
        need = max(e_col, n_col)
        if len(cells) <= need:
            why = _Why("too few columns ({n}, need at least {need})", n=len(cells), need=need + 1)
            skipped.append(SkippedLine(line_no, raw, why))
            continue
        e = _try_float(cells[e_col])
        n = _try_float(cells[n_col])
        if e is None or n is None:
            skipped.append(SkippedLine(line_no, raw, "easting or northing is not a valid number"))
            continue
        z = None
        if z_col is not None and z_col < len(cells) and cells[z_col] != "":
            z = _try_float(cells[z_col])
            if z is None:
                skipped.append(SkippedLine(line_no, raw, "elevation is not a valid number"))
                continue
        pt_id = cells[id_col].strip() if (id_col is not None and id_col < len(cells) and cells[id_col].strip()) \
            else str(len(points) + 1)
        code = cells[c_col].strip() if (c_col is not None and c_col < len(cells)) else ""
        desc = cells[d_col].strip() if (d_col is not None and d_col < len(cells)) else ""
        if not desc and code and d_col is None:
            code, desc = _split_code_desc(code)
        points.append(SurveyPoint(pt_id, e, n, z, code, desc, line_no, "coordinate"))

    # a guess the caller replaced with its own columns is no longer a guess
    kept = all(mapping.get(r) == info["mapping"].get(r) for r in ("easting", "northing"))
    return ParseResult("CSV / TXT", points, skipped, len(lines),
                       warnings=[w for w in info["warnings"] if kept or not w.startswith("No column names")])


def not_degrees(points):
    """True when a point cannot be a longitude and latitude: the figures are metres or feet."""
    return any(abs(p.easting) > 180 or abs(p.northing) > 90 for p in points)


# ---- unified entry point -----------------------------------------------------------------

def parse_text(text, fmt="auto", filename="", csv_options=None):
    """Parse survey field-book text in the specified or auto-detected format."""
    chosen = detect_format(text, filename=filename) if (not fmt or fmt == "auto") else fmt.lower()
    if chosen == "gsi":
        return parse_gsi(text)
    if chosen == "jxl":
        return parse_jxl(text, is_path=False)
    if chosen == "gts7":
        return parse_gts7(text)
    if chosen == "sdr33":
        return parse_sdr33(text)
    opts = csv_options or {}
    return parse_csv(text, delimiter=opts.get("delimiter"), has_header=opts.get("has_header"),
                     columns=opts.get("columns"))


def parse_file(path, fmt="auto", csv_options=None):
    """Read and parse a survey field-book file safely (size/line/XML limits enforced)."""
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(path)
    ext = os.path.splitext(path)[1].lower()
    if fmt == "jxl" or (fmt in ("", "auto") and ext == ".jxl"):
        return parse_jxl(path, is_path=True)
    text = _read_text(path)
    chosen = detect_format(text, filename=path) if (not fmt or fmt == "auto") else fmt.lower()
    if chosen == "jxl":
        return parse_jxl(path, is_path=True)
    return parse_text(text, fmt=chosen, filename=path, csv_options=csv_options)
