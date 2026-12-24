"""GNSS quality check: which surveyed points meet the accuracy the job needs.

Receivers and field apps export their quality figures under many names
(Emlid "Easting RMS", Trimble "H Prec", QField "horizontal_accuracy", NMEA fix
quality 4/5, Arabic headers…). The columns are found by name, normalised to
metres and fix classes, and every point gets a verdict with the reasons. A
geoid model (raster of N in metres) turns ellipsoidal heights into orthometric
heights H = h - N.
"""
import math
import os
import re

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureSink, QgsField, QgsFields,
                       QgsProcessing, QgsProcessingException, QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterField, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterNumber, QgsProcessingParameterRasterLayer, QgsPointXY,
                       QgsRasterLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .. import proj_grids
from ..arabic_text import light_normalise, normalise
from ..crs import heights
from ..i18n import is_rtl, tr
from .base import BiruniAlgorithm

EGM2008_GRID = "us_nga_egm08_25.tif"
EGM2008_LICENCE = "Public domain (Disclaimed, US National Geospatial-Intelligence Agency, via OSGeo PROJ-data)"
GEOID_MODES = [
    "EGM2008 (PROJ-data, 2.5' global, downloads once)",
    "Custom geoid raster (chosen below)",
    "None (keep ellipsoidal heights)",
    "EGM96 (comes with Biruni, 15' global, about 1 m)",        # added last: saved models keep their meaning
]
GEOID_EGM2008, GEOID_CUSTOM, GEOID_NONE, GEOID_EGM96 = 0, 1, 2, 3

# role -> names (normalised: lower case, no spaces/underscores/dots), checked in order; Arabic too.
# Vertical and per-axis roles come first so the generic "accuracy" cannot take them.
# The photos layer's own columns (field_photos: acc95_m, gnss_sats) are tried first.
ROLE_NAMES = {
    "v_acc": ["vrms", "verticalaccuracy", "vacc", "vaccuracy", "vertacc", "vprec", "verticalprecision",
              "vertprecision", "elevationrms", "heightrms", "sdu", "sigmau", "verticalerror",
              "الدقهالراسيه", "دقهراسيه"],
    "e_acc": ["eastingrms", "erms", "sde", "sigmae", "eastrms", "stdeast"],
    "n_acc": ["northingrms", "nrms", "sdn", "sigman", "northrms", "stdnorth"],
    "h_acc": ["acc95m", "hrms", "horizontalaccuracy", "hacc", "haccuracy", "horizacc", "hprec", "horizontalprecision",
              "horizprecision", "hprecision", "posaccuracy", "accuracy", "horizontalerror", "herror", "sigmah",
              "الدقهالافقيه", "دقهافقيه", "الدقه"],
    "fix": ["solutionstatus", "solution", "fixtype", "fixquality", "fix", "gpsquality", "quality", "rtkstatus",
            "status", "solutiontype", "نوعالحل", "الحل"],
    "pdop": ["pdop", "dop", "gdop"],
    "sats": ["gnsssats", "satellites", "sats", "numsats", "numsat", "satellitesused", "nsat", "svs", "satellitecount",
             "عددالاقمار", "الاقمار"],
    "antenna": ["antennaheight", "antheight", "antenna", "anth", "ارتفاعالهوائي"],
    "height": ["ellipsoidalheight", "ellipsoidheight", "ellheight", "hae", "heightellipsoid", "elevation", "height",
               "altitude", "alt", "z", "الارتفاع", "ارتفاع"],
}
FIX_ORDER = ["unknown", "single", "dgps", "float", "fixed"]
FIX_LEVELS = ["Any fix", "DGPS or better", "RTK float or better", "RTK fixed only"]
FIX_NAMES = {"unknown": "Unknown", "single": "Single (autonomous)", "dgps": "DGPS / SBAS",
             "float": "RTK float", "fixed": "RTK fixed"}
LEVEL_MIN = ["unknown", "dgps", "float", "fixed"]
# the columns this tool writes: a layer that went through it before has them, and they are made again
OWN_FIELDS = ("gnss_ok", "gnss_reasons", "h_acc_m", "v_acc_m", "fix_class", "pdop_value", "satellites_n", "geoid_n",
              "ortho_h")


def key(name):
    return re.sub(r"[\s_\-.()/\[\]]+", "", normalise(name or "").lower())


def detect_fields(names):
    """{role: field name} found among `names` (exact normalised match first, then contains)."""
    keys = {n: key(n) for n in names}
    found, used = {}, set()
    for role, cands in ROLE_NAMES.items():
        hit = None
        for c in cands:
            hit = next((n for n, k in keys.items() if k == c and n not in used), None)
            if hit:
                break
        if hit is None:
            for c in cands:
                if len(c) < 4:
                    continue
                hit = next((n for n, k in keys.items() if c in k and n not in used), None)
                if hit:
                    break
        if hit:
            found[role] = hit
            used.add(hit)
    return found


def fix_class(value):
    """Receiver solution text/number -> one of FIX_ORDER."""
    if value is None:
        return "unknown"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {4: "fixed", 5: "float", 2: "dgps", 9: "dgps", 1: "single", 6: "single"}.get(int(value), "unknown")
    s = normalise(str(value)).lower().strip()
    if s.isdigit():
        return fix_class(int(s))
    if re.search(r"\bfix(ed)?\b|rtk ?fix|ثابت|مثبت", s) and "float" not in s:
        return "fixed"
    if re.search(r"float|عائم|عايم", s):  # normalise() writes ئ as ي
        return "float"
    if re.search(r"dgps|dgnss|sbas|differential|تفاضلي", s):
        return "dgps"
    if re.search(r"single|autonomous|standalone|gps only|3d|مفرد", s):
        return "single"
    return "unknown"


CELL_UNITS = {"mm": 0.001, "cm": 0.01, "m": 1.0, "مم": 0.001, "ملم": 0.001, "سم": 0.01, "م": 1.0, "متر": 1.0,
              "ft": 0.3048, "in": 0.0254}


def to_metres(value, field_name=""):
    """An accuracy cell as metres; centimetre/millimetre columns are recognised by name."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        v = float(value)
        text = ""
    else:
        text = light_normalise(str(value))[0].replace("٫", ".").replace(",", ".").strip()
        v = None
    if v is None:
        try:
            v = float(text)
        except ValueError:
            v = None
    if v is None:
        m = re.search(r"(-?\d+(?:\.\d+)?)\s*([^\d\s()\[\]±,;]*)", text)
        if not m:
            return None
        v = float(m.group(1))
        unit = CELL_UNITS.get(m.group(2).lower().rstrip("."))
        if unit:                        # the cell says its own unit: it counts over the column's name
            return v * unit
    k = key(field_name)
    if k.endswith("mm") or "(mm)" in (field_name or "").lower():
        return v / 1000
    if k.endswith("cm") or "(cm)" in (field_name or "").lower():
        return v / 100
    return v


def looks_like_fix(values, sample=300, share=0.5):
    """True when most of the filled cells of a column read as a receiver solution (fixed, float, DGPS, single or an
    NMEA quality number). A column called "status" or "quality" often holds something else (approved, checked...)."""
    seen = known = 0
    for v in values:
        if v is None or (isinstance(v, str) and not v.strip()) or (hasattr(v, "isNull") and v.isNull()):
            continue
        seen += 1
        known += fix_class(v) != "unknown"
        if seen >= sample:
            break
    return seen > 0 and known / seen >= share


def check_point(q, max_h, max_v, min_fix, max_pdop, min_sats):
    """q: dict with h_acc, v_acc, fix, pdop, sats -> (ok, [reasons])."""
    reasons = []
    if max_h > 0 and q.get("h_acc") is not None and q["h_acc"] > max_h:
        reasons.append(tr("horizontal {v:.3f} m > {m:.3f} m").format(v=q["h_acc"], m=max_h))
    if max_v > 0 and q.get("v_acc") is not None and q["v_acc"] > max_v:
        reasons.append(tr("vertical {v:.3f} m > {m:.3f} m").format(v=q["v_acc"], m=max_v))
    if min_fix != "unknown" and FIX_ORDER.index(q.get("fix", "unknown")) < FIX_ORDER.index(min_fix):
        reasons.append(tr("solution {f}").format(f=tr(FIX_NAMES[q.get("fix", "unknown")])))
    if max_pdop > 0 and q.get("pdop") is not None and q["pdop"] > max_pdop:
        reasons.append(tr("PDOP {v:.1f} > {m:.1f}").format(v=q["pdop"], m=max_pdop))
    if min_sats > 0 and q.get("sats") is not None and q["sats"] < min_sats:
        reasons.append(tr("{v} satellites < {m}").format(v=int(q["sats"]), m=min_sats))
    return not reasons, reasons


def ensure_egm2008_geoid(feedback=None, fetch=None, target=None):
    """Return the local path of PROJ-data's EGM2008 2.5' geoid grid (us_nga_egm08_25.tif),
    downloading it once through proj_grids.download() when missing. Returns (path_or_None, message)."""
    if target is None:
        installed = proj_grids.installed_grids()
        if EGM2008_GRID in installed and os.path.isfile(installed[EGM2008_GRID]):
            return installed[EGM2008_GRID], ""
    else:
        cand = os.path.join(target, EGM2008_GRID)
        if os.path.isfile(cand):
            return cand, ""
    if fetch is None and os.environ.get("BIRUNI_NO_LIVE") == "1":
        return None, tr("EGM2008 grid is not installed locally and live downloads are disabled.")
    res = proj_grids.download([EGM2008_GRID], feedback=feedback, fetch=fetch, target=target)
    got = res.get(EGM2008_GRID, "")
    if got and os.path.isfile(got):
        return got, ""
    return None, got or tr("EGM2008 grid could not be downloaded.")


def sample_geoid(geoid_layer, xf, pt):
    """Sample geoid undulation N (metres) at QgsPointXY ``pt``, handling 0..360 global grids (like EGM2008)."""
    p = xf.transform(pt)
    x, y = p.x(), p.y()
    ext = geoid_layer.extent()
    if ext.xMinimum() >= -1e-6 and ext.xMaximum() > 180.0 and x < 0.0:
        x += 360.0
    elif ext.xMaximum() <= 180.0 + 1e-6 and x > 180.0:
        x -= 360.0
    v, okv = geoid_layer.dataProvider().sample(QgsPointXY(x, y), 1)
    if okv and math.isfinite(v):
        return float(v)
    return None


class GnssQuality(BiruniAlgorithm):
    ID = "gnssquality"
    NAME = "GNSS quality check"
    GROUP = "GPS & field"
    GROUP_ID = "gps"
    HELP = ("Checks surveyed GNSS points against the accuracy the job needs: horizontal and vertical precision, "
            "solution type (RTK fixed, float, DGPS, single), PDOP and number of satellites. The columns are found "
            "by themselves in exports from Emlid, Trimble, Leica, Topcon, QField, SW Maps and others, with English "
            "or Arabic headers; you can also pick them. Easting and Northing RMS are combined with hypot(E, N) at "
            "the same confidence level as the input columns. Every point gets a verdict and the reasons, and an "
            "Excel report summarises the job. When ellipsoidal heights (or Z values) are present, the default "
            "geoid model is EGM2008 (2.5-minute worldwide grid, us_nga_egm08_25.tif) downloaded once from "
            "OSGeo PROJ-data (cdn.proj.org) to compute orthometric heights H = h - N (minus antenna height). "
            "EGM2008 grid licence: Public domain (Disclaimed, US National Geospatial-Intelligence Agency / NGA, "
            "distributed via OSGeo PROJ-data). You can also choose a custom geoid raster or turn geoid "
            "correction off, or choose EGM96, which comes with Biruni, works without the internet and is good to "
            "about 1 m.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFeatureSource(
            "INPUT", tr("GNSS points"), [QgsProcessing.SourceType.TypeVectorPoint]))
        self.addParameter(QgsProcessingParameterNumber("MAX_H", tr("Required horizontal accuracy (m, 0 = no check)"),
                                                       Qgis.ProcessingNumberParameterType.Double, 0.05, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("MAX_V", tr("Required vertical accuracy (m, 0 = no check)"),
                                                       Qgis.ProcessingNumberParameterType.Double, 0.10, minValue=0))
        self.addParameter(QgsProcessingParameterEnum("MIN_FIX", tr("Required solution"),
                                                     [tr(x) for x in FIX_LEVELS], defaultValue=3))
        self.addParameter(QgsProcessingParameterNumber("MAX_PDOP", tr("Maximum PDOP (0 = no check)"),
                                                       Qgis.ProcessingNumberParameterType.Double, 0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber("MIN_SATS", tr("Minimum satellites (0 = no check)"),
                                                       defaultValue=0, minValue=0))
        for role, label in (("H_FIELD", tr("Horizontal accuracy field")), ("V_FIELD", tr("Vertical accuracy field")),
                            ("FIX_FIELD", tr("Solution type field")),
                            ("HEIGHT_FIELD", tr("Ellipsoidal height field"))):
            self.addParameter(QgsProcessingParameterField(role, label + " " + tr("(empty = find it)"),
                                                          parentLayerParameterName="INPUT", optional=True))
        self.addParameter(QgsProcessingParameterEnum("GEOID_MODE", tr("Geoid model"),
                                                     [tr(x) for x in GEOID_MODES], defaultValue=GEOID_EGM2008))
        self.addParameter(QgsProcessingParameterRasterLayer("GEOID", tr("Custom geoid raster (N in metres, optional)"),
                                                            optional=True))
        self.addParameter(QgsProcessingParameterNumber("ANTENNA", tr("Subtract antenna height (m, 0 = none)"),
                                                       Qgis.ProcessingNumberParameterType.Double, 0, minValue=0))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", tr("Checked points")))
        self.addParameter(QgsProcessingParameterFileDestination("REPORT", tr("Excel report"), "Excel (*.xlsx)",
                                                                optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        src = self.parameterAsSource(parameters, "INPUT", context)
        if src is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, "INPUT"))
        names = [n for n in src.fields().names() if n not in OWN_FIELDS]   # not the verdicts of an earlier run
        roles = detect_fields(names)
        if "fix" in roles and not self.parameterAsString(parameters, "FIX_FIELD", context):
            fix_name = roles["fix"]
            seen = []
            for k, f in enumerate(src.getFeatures()):
                seen.append(f[fix_name])
                if k >= 300:
                    break
            if not looks_like_fix(seen):
                feedback.pushWarning(tr("The column '{c}' does not hold a receiver solution (fixed, float, DGPS, "
                                        "single), so it is not used and the required solution is not checked. "
                                        "Choose the solution column yourself if there is one.").format(c=fix_name))
                roles.pop("fix")
        for role, param in (("h_acc", "H_FIELD"), ("v_acc", "V_FIELD"), ("fix", "FIX_FIELD"),
                            ("height", "HEIGHT_FIELD")):
            chosen = self.parameterAsString(parameters, param, context)
            if chosen:
                roles[role] = chosen
                if role == "h_acc":
                    roles.pop("e_acc", None)
                    roles.pop("n_acc", None)
        column = roles.pop("antenna", None)     # never subtracted per point: not listed as used
        if column:
            feedback.pushWarning(tr("The antenna height column {f} is not applied: type the antenna height in its box "
                                    "if the heights still need it subtracted.").format(f=column))
        found = ", ".join(f"{r}={n}" for r, n in roles.items())
        feedback.pushInfo(tr("Columns used: {c}").format(c=found or tr("none found")))
        if not any(r in roles for r in ("h_acc", "e_acc", "v_acc", "fix", "pdop", "sats")):
            raise QgsProcessingException(tr("No accuracy, solution, PDOP or satellite column was found. Choose "
                                            "the columns yourself."))
        max_h = self.parameterAsDouble(parameters, "MAX_H", context)
        max_v = self.parameterAsDouble(parameters, "MAX_V", context)
        min_fix = LEVEL_MIN[self.parameterAsEnum(parameters, "MIN_FIX", context)]
        max_pdop = self.parameterAsDouble(parameters, "MAX_PDOP", context)
        min_sats = self.parameterAsInt(parameters, "MIN_SATS", context)
        geoid_mode = self.parameterAsEnum(parameters, "GEOID_MODE", context)
        custom_geoid = self.parameterAsRasterLayer(parameters, "GEOID", context)
        antenna = self.parameterAsDouble(parameters, "ANTENNA", context)

        geoid = None
        geoid_name = ""
        egm96 = None                  # the path of the bundled grid, read between its posts by crs.heights
        has_heights = ("height" in roles) or QgsWkbTypes.hasZ(src.wkbType())
        if custom_geoid is not None and geoid_mode != GEOID_NONE:
            geoid = custom_geoid
            geoid_name = custom_geoid.name() or "custom"
        elif geoid_mode == GEOID_EGM2008 and has_heights:
            path, err = ensure_egm2008_geoid(feedback=feedback)
            if path:
                lyr = QgsRasterLayer(path, "EGM2008", "gdal")
                if lyr.isValid():
                    geoid = lyr
                    geoid_name = "EGM2008 (us_nga_egm08_25.tif)"
                    feedback.pushInfo(tr("Geoid model: EGM2008 (us_nga_egm08_25.tif, NGA Public Domain via PROJ-data)."))
                else:
                    feedback.pushWarning(tr("Could not open EGM2008 geoid grid at {p}.").format(p=path))
            elif err:
                feedback.pushWarning(tr("EGM2008 geoid was not applied: {e}").format(e=err))
                feedback.pushWarning(tr("The EGM96 model comes with Biruni and works without the internet (about 1 m): "
                                        "choose it under “Geoid model”."))
        elif geoid_mode == GEOID_EGM96 and has_heights:
            egm96 = heights.grid_path(heights.EGM96)
            if egm96:
                geoid_name = "EGM96 (us_nga_egm96_15.tif)"
                feedback.pushInfo(tr("Geoid model: EGM96, about 1 m (us_nga_egm96_15.tif, NGA Public Domain)."))
            else:
                feedback.pushWarning(tr("The EGM96 grid that comes with Biruni is missing: no orthometric heights."))
        with_geoid = geoid is not None or egm96 is not None

        if antenna and not with_geoid:
            feedback.pushWarning(tr("The antenna height was not applied: it is subtracted only when a geoid model "
                                    "computes the orthometric height."))

        xf = None
        if with_geoid:
            to = geoid.crs() if geoid is not None else QgsCoordinateReferenceSystem("EPSG:4326")
            xf = QgsCoordinateTransform(src.sourceCrs(), to, context.transformContext())

        new = [("gnss_ok", QMetaType.Type.Bool), ("gnss_reasons", QMetaType.Type.QString),
               ("h_acc_m", QMetaType.Type.Double), ("v_acc_m", QMetaType.Type.Double),
               ("fix_class", QMetaType.Type.QString), ("pdop_value", QMetaType.Type.Double),
               ("satellites_n", QMetaType.Type.Int)]
        if with_geoid:
            new += [("geoid_n", QMetaType.Type.Double), ("ortho_h", QMetaType.Type.Double)]
        # a layer that already holds these columns (a second run on the output) gets them replaced, not kept
        replaced = {n for n, _t in new}
        keep = [i for i, fld in enumerate(src.fields()) if fld.name() not in replaced]
        fields = QgsFields()
        for i in keep:
            fields.append(src.fields()[i])
        for n, t in new:
            fields.append(QgsField(n, t))
        sink, dest = self.parameterAsSink(parameters, "OUTPUT", context, fields, src.wkbType(), src.sourceCrs())

        rows, stats = [], {"total": 0, "ok": 0, "by_fix": {}, "reasons": {}}
        total = src.featureCount() or 1
        cancelled = False
        for k, f in enumerate(src.getFeatures()):
            if feedback.isCanceled():
                cancelled = True
                break
            q = {}
            if "h_acc" in roles:
                q["h_acc"] = to_metres(f[roles["h_acc"]], roles["h_acc"])
            elif "e_acc" in roles and "n_acc" in roles:
                e, n = to_metres(f[roles["e_acc"]], roles["e_acc"]), to_metres(f[roles["n_acc"]], roles["n_acc"])
                q["h_acc"] = math.hypot(e, n) if e is not None and n is not None else None
            if "v_acc" in roles:
                q["v_acc"] = to_metres(f[roles["v_acc"]], roles["v_acc"])
            q["fix"] = fix_class(f[roles["fix"]]) if "fix" in roles else "unknown"
            if "pdop" in roles:
                q["pdop"] = to_metres(f[roles["pdop"]])
            if "sats" in roles:
                s = to_metres(f[roles["sats"]])
                q["sats"] = None if s is None else int(s)
            ok, reasons = check_point(q, max_h, max_v, min_fix if "fix" in roles else "unknown", max_pdop,
                                      min_sats)
            attrs = f.attributes()
            vals = [attrs[i] for i in keep] + [ok, "; ".join(reasons) or None, q.get("h_acc"), q.get("v_acc"),
                                           tr(FIX_NAMES[q["fix"]]), q.get("pdop"), q.get("sats")]
            if with_geoid:
                n_val = h_val = None
                g = f.geometry()
                if not g.isNull():
                    try:
                        if egm96:
                            p = xf.transform(g.asPoint())
                            n_val = heights.sample_grid(egm96, p.y(), p.x())
                        else:
                            n_val = sample_geoid(geoid, xf, g.asPoint())
                    except Exception:  # noqa: BLE001 - outside the model
                        n_val = None
                    h = None
                    if "height" in roles:
                        h = to_metres(f[roles["height"]])
                    elif QgsWkbTypes.hasZ(g.wkbType()):
                        h = g.constGet().z()
                    if h is not None and n_val is not None:
                        h_val = h - n_val - antenna
                vals += [n_val, h_val]
            out = QgsFeature(fields)
            out.setGeometry(f.geometry())
            out.setAttributes(vals)
            sink.addFeature(out, QgsFeatureSink.Flag.FastInsert)
            stats["total"] += 1
            stats["ok"] += ok
            stats["by_fix"][q["fix"]] = stats["by_fix"].get(q["fix"], 0) + 1
            for r in reasons:
                kind = r.split(" ")[0]
                stats["reasons"][kind] = stats["reasons"].get(kind, 0) + 1
            rows.append((f.id(), ok, reasons, q))
            feedback.setProgress(100 * k / total)
        if cancelled:
            feedback.pushWarning(tr("Cancelled after {n} points; the result is incomplete.").format(n=stats["total"]))
            return {}
        bad = stats["total"] - stats["ok"]
        feedback.pushInfo(tr("{ok} of {n} points meet the requirement; {bad} do not.").format(
            ok=stats["ok"], n=stats["total"], bad=bad))
        report = self.parameterAsFileOutput(parameters, "REPORT", context)
        if report:
            write_report(report, rows, stats, roles, (max_h, max_v, min_fix, max_pdop, min_sats), geoid_name=geoid_name)
        return {"OUTPUT": dest, "REPORT": report or None, "TOTAL": stats["total"], "PASSED": stats["ok"],
                "FAILED": bad, "GEOID_USED": geoid_name or None}


def _safe_cell(v):
    if isinstance(v, str) and len(v) > 1 and v[0] in ("=", "+", "-", "@"):
        return "'" + v
    return v


def write_report(path, rows, stats, roles, limits, geoid_name=""):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = tr("Summary")[:31]
    ws.sheet_view.rightToLeft = is_rtl()
    bold = Font(bold=True)
    max_h, max_v, min_fix, max_pdop, min_sats = limits
    ws.append([tr("GNSS quality check")])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    summary_rows = [
        (tr("Points"), stats["total"]), (tr("Meet the requirement"), stats["ok"]),
        (tr("Do not meet it"), stats["total"] - stats["ok"]),
        (tr("Share meeting it (%)"), round(100 * stats["ok"] / max(stats["total"], 1), 1)),
        (tr("Required horizontal accuracy (m)"), max_h or "-"),
        (tr("Required vertical accuracy (m)"), max_v or "-"),
        (tr("Required solution"), tr(FIX_NAMES[min_fix]) if min_fix != "unknown" else "-"),
        (tr("Maximum PDOP"), max_pdop or "-"), (tr("Minimum satellites"), min_sats or "-"),
    ]
    if geoid_name:
        summary_rows.append((tr("Geoid model"), geoid_name))
    for label, value in summary_rows:
        ws.append([_safe_cell(label), _safe_cell(value)])
        ws.cell(ws.max_row, 1).font = bold
    ws.append([])
    ws.append([tr("Solution"), tr("Points")])
    for fx in reversed(FIX_ORDER):
        if stats["by_fix"].get(fx):
            ws.append([tr(FIX_NAMES[fx]), stats["by_fix"][fx]])
    ws.append([])
    ws.append([tr("Columns used"), _safe_cell(", ".join(f"{r}={n}" for r, n in roles.items()))])
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 22
    d = wb.create_sheet(tr("Points")[:31])
    d.sheet_view.rightToLeft = is_rtl()
    d.append(["fid", tr("Meets"), tr("Horizontal (m)"), tr("Vertical (m)"), tr("Solution"), "PDOP",
              tr("Satellites"), tr("Reasons")])
    for c in d[1]:
        c.font = bold
    red = PatternFill("solid", fgColor="F8D7DA")
    for fid, ok, reasons, q in rows:
        d.append([fid, tr("Yes") if ok else tr("No"), q.get("h_acc"), q.get("v_acc"), tr(FIX_NAMES[q["fix"]]),
                  q.get("pdop"), q.get("sats"), _safe_cell("; ".join(reasons))])
        if not ok:
            for c in d[d.max_row]:
                c.fill = red
    for col, w in zip("ABCDEFGH", (8, 8, 14, 14, 20, 8, 10, 60)):
        d.column_dimensions[col].width = w
    wb.save(path)
