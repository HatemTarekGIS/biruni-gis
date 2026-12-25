"""GNSS post-processing dialog: raw phone log or RINEX -> RTKLIB via QgsTask -> honest result card
and "Add as a point" into the project GeoPackage."""
import datetime as dt
import http.client
import math
import os
import shutil
import zlib

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields,
                       QgsGeometry, QgsMarkerSymbol, QgsPointXY, QgsProject, QgsSingleSymbolRenderer, QgsTask,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, Qt, QTime
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                                 QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                                 QVBoxLayout, QWidget)

from ..crs import heights
from ..i18n import tr
from ..project import project_gpkg
from ..theme import TOKENS
from ..widgets import card, hint, panel_qss, rtl_labels, title
from . import rawlog, rtklib, solve
from ..safe_text import shown as safe_shown

ROOT_NAME = "BiruniGnssPost"
LAYER_ROLE = "biruni/gnss-post-points"
TABLE_NAME = "gnss_post_points"
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")

# Columns written when adding a post-processed point. Names align with algorithms/gnss_quality.py.
POINT_FIELDS = [
    ("name", QMetaType.Type.QString),
    ("created_at", QMetaType.Type.QDateTime),
    ("method", QMetaType.Type.QString),
    ("path", QMetaType.Type.QString),
    ("lat", QMetaType.Type.Double),
    ("lon", QMetaType.Type.Double),
    ("ellipsoidal_height", QMetaType.Type.Double),
    ("h_acc_r68_m", QMetaType.Type.Double),
    ("acc95_m", QMetaType.Type.Double),
    ("v_acc_m", QMetaType.Type.Double),
    ("solution_status", QMetaType.Type.QString),
    ("phone_diff_m", QMetaType.Type.Double),
    ("epochs_used", QMetaType.Type.Int),
    ("epochs_total", QMetaType.Type.Int),
    ("duration_s", QMetaType.Type.Double),
    ("systems", QMetaType.Type.QString),
    ("nav_source", QMetaType.Type.QString),
    ("products", QMetaType.Type.QString),
    ("source_file", QMetaType.Type.QString),
    ("uncalibrated", QMetaType.Type.Bool),
    ("warnings", QMetaType.Type.QString),
    ("base_source", QMetaType.Type.QString),
    ("base_acc_r68_m", QMetaType.Type.Double),
]

_SOLUTION_STATUS = {
    "code": "Single",
    "ppp": "Float",
    "ppk_float": "Float",
    "ppk_fixed": "Fixed",
}


def translate_error(code, message=""):
    """Plain-language translated explanation for a SolveError / RtklibError / RawLogError."""
    texts = {
        "bad_input": tr("Choose a valid raw phone GNSS log or RINEX observation file."),
        "too_short": tr("The file has too few usable GNSS epochs to compute a position."),
        "base_too_short": tr("The base station log has too few usable epochs."),
        "offline": tr("Offline mode is on and the broadcast navigation file is not cached. Choose a navigation file "
                      "by hand, or switch offline mode off."),
        "no_nav": tr("Broadcast navigation data could not be downloaded for this date. Check your internet "
                     "connection or choose a navigation file by hand."),
        "no_products": tr("Precise orbits and clocks are not available for this date."),
        "no_solutions": tr("RTKLIB could not compute a position from these files."),
        "cancelled": tr("Post-processing was cancelled."),
        "cut_off": tr("A download or a file was cut off before its end. Check the internet connection and the files, "
                      "then try again."),
        "no_rtklib": tr("RTKLIB (rnx2rtkp.exe) is not installed."),
        "base_no_position": tr("The base file has no position of its own. Enter the latitude, longitude and height "
                               "of the base point."),
        "no_geoid": tr("The base height above sea level could not be converted: no geoid grid could be read. "
                       "Enter the ellipsoidal height."),
    }
    base = texts.get(code)
    if base and message and code in ("no_nav", "no_solutions", "bad_input"):
        return f"{base}\n{message}"
    return base or message or tr("Post-processing failed.")


def translate_warning(code):
    texts = {
        "base_position_from_header": tr("Base coordinates were taken from the base RINEX header."),
        "relative_phone_base": tr("RELATIVE result: no base coordinates were entered, so the base phone's own GPS "
                                  "fix was used. The position is only as good as that fix."),
        "relative_header_base": tr("RELATIVE result: no base coordinates were entered, so the position in the base "
                                   "RINEX header was used, which is often a single GPS fix."),
        "base_not_used": tr("The base station was not used: the carrier phase is missing or the session is too "
                            "short."),
        "no_antenna_file": tr("Satellite antenna file was not available; PPP height may be less accurate."),
        "no_precise_products": tr("Precise orbits and clocks were not available; fell back to broadcast orbits."),
        "ppp_on_broadcast_orbits": tr("PPP ran with broadcast orbits instead of precise products."),
    }
    return texts.get(code, str(code))


def translate_method(method):
    return {
        "code": tr("Code (single-point average)"),
        "ppp": tr("PPP (static)"),
        "ppk_float": tr("PPK (float)"),
        "ppk_fixed": tr("PPK (fixed)"),
    }.get(method, str(method))


class Separation(float):
    """A geoid height that says which model it came from."""

    def __new__(cls, value, model):
        self = super().__new__(cls, value)
        self.model = model
        return self


def geoid_separation(lat, lon, offline=False):
    """Geoid height N (metres above the ellipsoid) at a place, h = H + N: from EGM2008 when its grid is here or can
    be downloaded, else from the EGM96 grid that comes with Biruni (about 1 m); None when neither can be read."""
    from .. import proj_grids
    from ..algorithms.gnss_quality import EGM2008_GRID, ensure_egm2008_geoid

    path = proj_grids.installed_grids().get(EGM2008_GRID)
    if not (path and os.path.isfile(path)):
        path = None if offline else ensure_egm2008_geoid()[0]
    if path:
        n = heights.sample_grid(path, lat, lon)
        return None if n is None else Separation(n, heights.EGM2008)
    n = heights.undulation(lat, lon, heights.EGM96)
    return None if n is None else Separation(n, heights.EGM96)


def base_height_note(n, model):
    """What to say about a base height that was converted from sea level."""
    if model == heights.EGM96:
        return tr("The EGM2008 grid is not on this computer, so the base height was converted from sea level with the "
                  "EGM96 geoid (N = {n:.2f} m): the heights may be wrong by about 1 m.").format(n=n)
    return tr("The base height was converted from sea level with the EGM2008 geoid (N = {n:.2f} m).").format(n=n)


def parse_base_llh(lat_text, lon_text, alt_text):
    """Parse optional base coordinates -> (lat, lon, height) or None when all are blank; raises ValueError when
    incomplete/invalid. A blank height is not 0 m: in Riyadh that is 600 m of error."""
    vals = [s.strip() for s in (lat_text, lon_text, alt_text)]
    if not any(vals):
        return None
    if not all(vals):
        raise ValueError(tr("Enter the latitude, longitude and height of the base station, or leave all three "
                            "blank."))
    try:
        lat = float(vals[0].replace(",", "."))
        lon = float(vals[1].replace(",", "."))
        alt = float(vals[2].replace(",", "."))
    except ValueError as e:
        raise ValueError(tr("Base station coordinates must be numbers (WGS 84 degrees and metres).")) from e
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and math.isfinite(alt)):
        raise ValueError(tr("Base station coordinates are out of range."))
    return (lat, lon, alt)


def _format_duration(seconds):
    s = max(0, int(round(seconds or 0)))
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return tr("{h} h {m} min").format(h=h, m=m) if m else tr("{h} h").format(h=h)
    if m:
        return tr("{m} min {s} s").format(m=m, s=sec) if sec else tr("{m} min").format(m=m)
    return tr("{s} s").format(s=sec)


def _utc_qdt(when=None):
    t = when or dt.datetime.now(dt.timezone.utc)
    if t.tzinfo is not None:
        t = t.astimezone(dt.timezone.utc)
    return QDateTime(QDate(t.year, t.month, t.day), QTime(t.hour, t.minute, t.second), Qt.TimeSpec.UTC)


def _point_fields():
    flds = QgsFields()
    for name, kind in POINT_FIELDS:
        flds.append(QgsField(name, kind))
    return flds


def ensure_points_layer(prj=None):
    """Return (layer, stored_in_gpkg) for post-processed GNSS points."""
    prj = prj or QgsProject.instance()
    for lyr in prj.mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and lyr.customProperty(LAYER_ROLE) and lyr.isValid():
            return lyr, lyr.providerType() == "ogr"
    gpkg = project_gpkg(prj)
    title_name = tr("Post-processed GNSS points")
    layer = None
    stored = False
    if gpkg:
        cand = QgsVectorLayer(f"{gpkg}|layername={TABLE_NAME}", title_name, "ogr")
        if not cand.isValid():
            mem = QgsVectorLayer("Point?crs=EPSG:4326", TABLE_NAME, "memory")
            mem.dataProvider().addAttributes(_point_fields().toList())
            mem.updateFields()
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "GPKG"
            opts.layerName = TABLE_NAME
            opts.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            QgsVectorFileWriter.writeAsVectorFormatV3(mem, gpkg, prj.transformContext(), opts)
            cand = QgsVectorLayer(f"{gpkg}|layername={TABLE_NAME}", title_name, "ogr")
        if cand.isValid():
            layer = cand
            stored = True
    if layer is None:
        layer = QgsVectorLayer("Point?crs=EPSG:4326", title_name, "memory")
        layer.dataProvider().addAttributes(_point_fields().toList())
        layer.updateFields()
    layer.setCustomProperty(LAYER_ROLE, "points")
    sym = QgsMarkerSymbol.createSimple({
        "name": "cross_fill", "color": "#0E7C74", "outline_color": "#FFFFFF", "outline_width": "0.5", "size": "3.8",
    })
    layer.setRenderer(QgsSingleSymbolRenderer(sym))
    root = prj.layerTreeRoot()
    group = root.findGroup(tr("GPS")) or root.insertGroup(0, tr("GPS"))
    prj.addMapLayer(layer, False)
    group.insertLayer(0, layer)
    return layer, stored


def add_result_point(result, name="", source_file="", prj=None):
    """Add an accepted post-processing result as a point feature. Refuses unaccepted results."""
    if not result or not result.get("ok"):
        raise ValueError(tr("A refused result cannot be added as a surveyed point."))
    layer, stored = ensure_points_layer(prj)
    feat = QgsFeature(layer.fields())
    feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(float(result["lon"]), float(result["lat"]))))
    method = result.get("method", "code")
    warns = [translate_warning(w) for w in (result.get("warnings") or [])]
    if result.get("base_geoid_model") == heights.EGM96:     # the point itself has to say its base was rough
        warns.append(base_height_note(result["base_geoid_n"], heights.EGM96))
    warns = "; ".join(warns)
    values = {
        "name": name or os.path.splitext(os.path.basename(source_file or ""))[0] or tr("GNSS point"),
        "created_at": _utc_qdt(),
        "method": result.get("label", method),
        "path": result.get("path", ""),
        "lat": float(result["lat"]),
        "lon": float(result["lon"]),
        "ellipsoidal_height": float(result["alt"]) if result.get("alt") is not None else None,
        "h_acc_r68_m": round(float(result["r68"]), 4),
        "acc95_m": round(float(result["r95"]), 4),
        "v_acc_m": round(float(result["sigma_u"]), 4) if result.get("sigma_u") is not None else None,
        # a relative fix is no better than the single fix its base came from
        "solution_status": "Single" if result.get("relative") else _SOLUTION_STATUS.get(method, "Single"),
        "phone_diff_m": round(float(result["dist_to_phone_m"]), 3) if result.get("dist_to_phone_m") is not None else None,
        "epochs_used": int(result.get("n_used") or 0),
        "epochs_total": int(result.get("n_epochs") or 0),
        "duration_s": round(float(result.get("duration_s") or 0.0), 1),
        "systems": result.get("systems") or "",
        "nav_source": result.get("nav_source") or "",
        "products": result.get("products") or "",
        "source_file": os.path.basename(source_file or ""),
        "uncalibrated": bool(result.get("uncalibrated", True)),
        "warnings": warns or None,
        "base_source": result.get("base_source"),
        "base_acc_r68_m": result.get("base_r68"),
    }
    for k, v in values.items():
        if layer.fields().indexOf(k) >= 0:
            feat.setAttribute(k, v)
    ok, _added = layer.dataProvider().addFeatures([feat])
    if not ok:
        raise RuntimeError(tr("Could not write the point into the layer."))
    layer.updateExtents()
    layer.triggerRepaint()
    return layer, stored


class GnssSolveTask(QgsTask):
    """Runs RTKLIB download (if explicitly consented) and solve.improve() off the UI thread."""

    def __init__(self, rover_paths, base_path="", base_llh=None, manual_nav="", offline=False,
                 download_rtklib=False, opener=None, solver=None, sea_level=False, geoid=None):
        super().__init__(tr("GNSS post-processing"), QgsTask.Flag.CanCancel)
        self.rover_paths = list(rover_paths)
        self.base_path = base_path or ""
        self.base_llh = base_llh
        self.sea_level = bool(sea_level)          # base_llh[2] is above sea level, not above the ellipsoid
        self.geoid = geoid or geoid_separation
        self.geoid_n = None
        self.manual_nav = manual_nav or ""
        self.offline = bool(offline)
        self.download_rtklib = bool(download_rtklib)
        self.opener = opener
        self.solver = solver or solve.improve
        self.result = None
        self.error_code = None
        self.error_message = ""
        self.status_text = tr("Starting…")

    def _on_progress(self, frac, text):
        self.status_text = text or self.status_text
        self.setProgress(max(0.0, min(100.0, float(frac) * 100.0)))

    def run(self):
        work = None
        try:
            if not self.rover_paths:
                raise solve.SolveError("bad_input", "no input file")
            for p in self.rover_paths:
                if not os.path.isfile(p):
                    raise solve.SolveError("bad_input", p)
                if os.path.getsize(p) > solve.MAX_INPUT_BYTES:
                    raise solve.SolveError("bad_input", "file is too large")
            if self.isCanceled():
                raise solve.SolveError("cancelled", "cancelled")

            exe = rtklib.locate(download=False)
            if not exe:
                if not self.download_rtklib:
                    raise solve.SolveError("no_rtklib", "rnx2rtkp.exe is not installed")
                self._on_progress(0.02, tr("Downloading RTKLIB…"))
                exe = rtklib.locate(download=True)
                if not exe:
                    raise solve.SolveError("no_rtklib", "rnx2rtkp.exe could not be installed")

            if self.isCanceled():
                raise solve.SolveError("cancelled", "cancelled")

            work = rtklib.ascii_workdir(prefix="biruni_gnss_")
            log = None
            rover_obs = None
            if len(self.rover_paths) == 1 and solve.is_rinex_obs(self.rover_paths[0]):
                rover_obs = self.rover_paths[0]
            else:
                self._on_progress(0.03, tr("Reading raw GNSS log…"))
                log = rawlog.parse_files(self.rover_paths)
                if len(log) == 0:
                    raise solve.SolveError("too_short", "the log contains no Raw GNSS lines")

            base_log = None
            base_obs = None
            if self.base_path:
                if not os.path.isfile(self.base_path):
                    raise solve.SolveError("bad_input", self.base_path)
                if solve.is_rinex_obs(self.base_path):
                    base_obs = self.base_path
                else:
                    base_log = rawlog.parse_file(self.base_path)

            base_llh = self.base_llh
            if base_llh and self.sea_level and self.base_path:
                self._on_progress(0.04, tr("Getting the geoid height at the base…"))
                self.geoid_n = self.geoid(base_llh[0], base_llh[1], offline=self.offline)
                if self.geoid_n is None:
                    raise solve.SolveError("no_geoid", "no geoid grid")
                base_llh = (base_llh[0], base_llh[1], base_llh[2] + float(self.geoid_n))

            self.result = self.solver(
                log=log,
                rover_obs=rover_obs,
                workdir=work,
                base_log=base_log,
                base_obs=base_obs,
                base_llh=base_llh,
                manual_nav=self.manual_nav or None,
                offline=self.offline,
                progress=self._on_progress,
                cancelled=self.isCanceled,
                opener=self.opener,
            )
            if self.result is not None and self.geoid_n is not None:
                self.result["base_geoid_n"] = float(self.geoid_n)
                self.result["base_geoid_model"] = getattr(self.geoid_n, "model", heights.EGM2008)
            return True
        except solve.SolveError as e:
            self.error_code = e.code
            self.error_message = e.message
            return False
        except (http.client.HTTPException, EOFError, zlib.error) as e:
            # a cut-off download or file: the solver is not to blame
            self.error_code = "cut_off"
            self.error_message = type(e).__name__
            return False
        except (rawlog.RawLogError, rtklib.RtklibError, ValueError, OSError) as e:
            self.error_code = "no_solutions" if isinstance(e, rtklib.RtklibError) else "bad_input"
            self.error_message = str(e)
            return False
        finally:
            if work and os.path.isdir(work):
                shutil.rmtree(work, ignore_errors=True)


def _dialog_qss(t):
    return panel_qss(t, ROOT_NAME) + f"""
#{ROOT_NAME} QLabel#OkBanner {{ background: {t['accent_soft']}; color: {t['text']}; border: 1px solid {t['accent']};
    border-radius: 6px; padding: 8px 10px; font-weight: 600; }}
#{ROOT_NAME} QLabel#WarnBanner {{ background: {t['parchment']}; color: {t['warning']}; border: 1px solid {t['warning']};
    border-radius: 6px; padding: 8px 10px; font-weight: 600; }}
#{ROOT_NAME} QLabel#RefusedBanner {{ background: {t['panel']}; color: {t['danger']}; border: 1px solid {t['danger']};
    border-radius: 6px; padding: 8px 10px; font-weight: 600; }}
"""


class GnssPostDialog(QDialog):
    """GNSS post-processing window (command ``gnss_post``)."""

    def __init__(self, plugin=None, parent=None, confirm_download=None, opener=None, solver=None, geoid=None):
        mw = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(mw)
        self.plugin = plugin
        self._confirm_download = confirm_download
        self._opener = opener
        self._solver = solver
        self._geoid = geoid
        self._rover_paths = []
        self._task = None
        self._result = None
        self.setObjectName(ROOT_NAME)
        self.setWindowTitle(tr("GNSS Post-Processing"))
        self.setMinimumWidth(560)
        self.resize(620, 660)
        self._build()
        self.refresh_theme()

    def _tokens(self):
        if self.plugin and getattr(self.plugin, "theme", None):
            return self.plugin.theme.tokens()
        return TOKENS["light"]

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QWidget()
        body.setObjectName(ROOT_NAME)
        v = QVBoxLayout(body)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        v.addWidget(title(tr("Post-process raw GNSS observations")))
        v.addWidget(hint(tr("Turns a phone's raw GNSS log or a RINEX observation file into one static position "
                            "using RTKLIB-EX, with an honest accuracy estimate. Source files are never changed.")))

        # ---- Inputs card -------------------------------------------------------------------------
        _, in_lay = card(v)
        in_form = QFormLayout()
        in_form.setContentsMargins(0, 0, 0, 0)
        in_form.setSpacing(6)

        rover_row = QHBoxLayout()
        self.rover_edit = QLineEdit()
        self.rover_edit.setPlaceholderText(tr("Raw phone log (.txt, .gz, .bgl) or RINEX (.obs, .rnx)"))
        self.rover_edit.textChanged.connect(self._on_rover_text_changed)
        rover_btn = QPushButton(tr("Browse…"))
        rover_btn.clicked.connect(self._browse_rover)
        rover_row.addWidget(self.rover_edit, 1)
        rover_row.addWidget(rover_btn)
        in_form.addRow(tr("Rover log / RINEX"), rover_row)

        nav_row = QHBoxLayout()
        self.nav_edit = QLineEdit()
        self.nav_edit.setPlaceholderText(tr("Optional: broadcast navigation file (.rnx, .nav, .gz)"))
        nav_btn = QPushButton(tr("Browse…"))
        nav_btn.clicked.connect(self._browse_nav)
        nav_row.addWidget(self.nav_edit, 1)
        nav_row.addWidget(nav_btn)
        in_form.addRow(tr("Navigation file"), nav_row)

        self.offline_box = QCheckBox(tr("Work offline (do not download navigation or orbit files)"))
        in_form.addRow("", self.offline_box)
        in_lay.addLayout(in_form)

        # ---- Optional base station card ----------------------------------------------------------
        _, base_lay = card(v)
        self.base_check = QCheckBox(tr("Use a base station (PPK)"))
        self.base_check.toggled.connect(self._toggle_base)
        base_lay.addWidget(self.base_check)

        self.base_box = QWidget()
        bf = QFormLayout(self.base_box)
        bf.setContentsMargins(0, 4, 0, 0)
        bf.setSpacing(6)
        base_row = QHBoxLayout()
        self.base_edit = QLineEdit()
        self.base_edit.setPlaceholderText(tr("Base RINEX observation or second raw phone log"))
        base_btn = QPushButton(tr("Browse…"))
        base_btn.clicked.connect(self._browse_base)
        base_row.addWidget(self.base_edit, 1)
        base_row.addWidget(base_btn)
        bf.addRow(tr("Base file"), base_row)

        coord_row = QHBoxLayout()
        self.base_lat = QLineEdit()
        self.base_lat.setPlaceholderText(tr("Lat (deg)"))
        self.base_lon = QLineEdit()
        self.base_lon.setPlaceholderText(tr("Lon (deg)"))
        self.base_alt = QLineEdit()
        self.base_alt.setPlaceholderText(tr("Height (m)"))
        self.base_height_kind = QComboBox()
        self.base_height_kind.addItem(tr("Ellipsoidal height (GNSS)"), False)
        self.base_height_kind.addItem(tr("Height above sea level"), True)
        coord_row.addWidget(self.base_lat, 1)
        coord_row.addWidget(self.base_lon, 1)
        coord_row.addWidget(self.base_alt, 1)
        bf.addRow(tr("Known base (WGS 84)"), coord_row)
        bf.addRow(tr("The height is"), self.base_height_kind)
        bf.addRow("", hint(tr("Enter all three for a surveyed base point. Left blank, the result is only relative "
                              "to the base, as uncertain as the base's own GPS fix.")))
        base_lay.addWidget(self.base_box)
        self.base_box.setVisible(False)

        # ---- Run / progress bar ------------------------------------------------------------------
        act_row = QHBoxLayout()
        self.run_btn = QPushButton(tr("Compute position"))
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self.start_solve)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_solve)
        act_row.addWidget(self.run_btn)
        act_row.addWidget(self.cancel_btn)
        act_row.addStretch(1)
        v.addLayout(act_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        v.addWidget(self.progress)

        self.status_lbl = hint("")
        v.addWidget(self.status_lbl)

        # ---- Result card -------------------------------------------------------------------------
        self.result_card, res_lay = card(v)
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        res_lay.addWidget(self.banner)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        self._fields = {}
        rows = [
            ("method", tr("Method")),
            ("accuracy", tr("Estimated accuracy (68% / 95%)")),
            ("position", tr("Position (WGS 84)")),
            ("height", tr("Ellipsoidal height")),
            ("phone_diff", tr("Difference from phone position")),
            ("epochs", tr("Epochs and duration")),
        ]
        for idx, (k, label) in enumerate(rows):
            kl = QLabel(label)
            kl.setObjectName("Key")
            vl = QLabel("—")
            vl.setObjectName("Value")
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(kl, idx, 0)
            grid.addWidget(vl, idx, 1)
            self._fields[k] = vl
        grid.setColumnStretch(1, 1)
        res_lay.addLayout(grid)

        self.notes_lbl = hint("")
        res_lay.addWidget(self.notes_lbl)

        add_row = QHBoxLayout()
        self.point_name = QLineEdit()
        self.point_name.setPlaceholderText(tr("Point name"))
        self.add_btn = QPushButton(tr("Add as a point"))
        self.add_btn.setObjectName("Primary")
        self.add_btn.setEnabled(False)
        self.add_btn.clicked.connect(self.add_as_point)
        add_row.addWidget(self.point_name, 1)
        add_row.addWidget(self.add_btn)
        res_lay.addLayout(add_row)
        self.result_card.setVisible(False)

        v.addStretch(1)

        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setWidget(body)
        outer.addWidget(area, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(14, 8, 14, 10)
        foot.addStretch(1)
        close_btn = QPushButton(tr("Close"))
        close_btn.clicked.connect(self.reject)
        foot.addWidget(close_btn)
        outer.addLayout(foot)

    def refresh_theme(self):
        t = self._tokens()
        self.setStyleSheet(_dialog_qss(t))
        rtl_labels(self)

    def _toggle_base(self, on):
        self.base_box.setVisible(bool(on))

    def _on_rover_text_changed(self, text):
        parts = [p.strip() for p in text.split(";") if p.strip()]
        self._rover_paths = parts
        if parts and not self.point_name.text().strip():
            self.point_name.setText(os.path.splitext(os.path.basename(parts[0]))[0])

    def _browse_rover(self):
        filt = (tr("GNSS logs and RINEX") + " (*.txt *.gz *.bgl *.bgn *.obs *.rnx *.*o *.*O);;"
                + tr("All files") + " (*.*)")
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Choose raw GNSS log or RINEX file"), "", filt)
        if paths:
            self._rover_paths = paths
            self.rover_edit.setText("; ".join(paths))
            self.point_name.setText(os.path.splitext(os.path.basename(paths[0]))[0])

    def _browse_base(self):
        filt = (tr("RINEX and GNSS logs") + " (*.obs *.rnx *.*o *.*O *.txt *.gz *.bgl);;"
                + tr("All files") + " (*.*)")
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose base station observation or log"), "", filt)
        if path:
            self.base_edit.setText(path)

    def _browse_nav(self):
        filt = (tr("Broadcast navigation") + " (*.rnx *.nav *.gz *.*n *.*N *.*p *.*P);;"
                + tr("All files") + " (*.*)")
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose broadcast navigation file"), "", filt)
        if path:
            self.nav_edit.setText(path)

    def _ask_rtklib_download(self):
        if self._confirm_download is not None:
            return bool(self._confirm_download())
        ans = QMessageBox.question(
            self,
            tr("Download RTKLIB-EX"),
            tr("RTKLIB-EX (rnx2rtkp.exe, BSD-2 open-source licence) is needed for GNSS post-processing and is not "
               "installed yet. Download the verified release once from the internet now?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return ans == QMessageBox.StandardButton.Yes

    def _set_busy(self, busy):
        self.run_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)

    def start_solve(self):
        if self._task is not None:
            return
        rover = [p.strip() for p in self.rover_edit.text().split(";") if p.strip()]
        if not rover:
            self.show_error(translate_error("bad_input"))
            return
        for p in rover:
            if not os.path.isfile(p):
                self.show_error(tr("File not found: {p}").format(p=p))
                return
        base_path = self.base_edit.text().strip() if self.base_check.isChecked() else ""
        base_llh = None
        if self.base_check.isChecked() and not base_path:
            self.show_error(tr("Choose the base station file, or untick the base station."))
            return
        if base_path:
            if not os.path.isfile(base_path):
                self.show_error(tr("Base file not found: {p}").format(p=base_path))
                return
            try:
                base_llh = parse_base_llh(self.base_lat.text(), self.base_lon.text(), self.base_alt.text())
            except ValueError as e:
                self.show_error(str(e))
                return
        manual_nav = self.nav_edit.text().strip()
        if manual_nav and not os.path.isfile(manual_nav):
            self.show_error(tr("Navigation file not found: {p}").format(p=manual_nav))
            return
        offline = self.offline_box.isChecked()

        download_rtklib = False
        if not rtklib.locate(download=False):
            if offline:
                self.show_error(tr("RTKLIB (rnx2rtkp.exe) is not installed and offline mode is on. Turn off offline "
                                   "mode to download it once."))
                return
            if not self._ask_rtklib_download():
                self.status_lbl.setText(tr("RTKLIB download was not approved; post-processing did not start."))
                return
            download_rtklib = True

        self._result = None
        self.result_card.setVisible(False)
        self.add_btn.setEnabled(False)
        self._set_busy(True)
        self.status_lbl.setText(tr("Running GNSS post-processing…"))

        task = GnssSolveTask(
            rover_paths=rover,
            base_path=base_path,
            base_llh=base_llh,
            manual_nav=manual_nav,
            offline=offline,
            download_rtklib=download_rtklib,
            opener=self._opener,
            solver=self._solver,
            sea_level=bool(self.base_height_kind.currentData()),
            geoid=self._geoid,
        )
        task.progressChanged.connect(self._on_task_progress)
        task.taskCompleted.connect(self._on_task_finished)
        task.taskTerminated.connect(self._on_task_finished)
        self._task = task
        QgsApplication.taskManager().addTask(task)

    def cancel_solve(self):
        if self._task is not None:
            self.status_lbl.setText(tr("Cancelling…"))
            self._task.cancel()

    def _on_task_progress(self, value):
        self.progress.setValue(int(value))
        if self._task is not None and self._task.status_text:
            self.status_lbl.setText(self._task.status_text)

    def _on_task_finished(self):
        task = self._task
        self._task = None
        self._set_busy(False)
        if task is None:
            return
        if task.result is not None:
            self.show_result(task.result)
        else:
            code = task.error_code or ("cancelled" if task.isCanceled() else "no_solutions")
            self.show_error(translate_error(code, task.error_message))

    def show_error(self, text):
        self._result = None
        self.status_lbl.setText("")
        self.result_card.setVisible(True)
        self.banner.setObjectName("RefusedBanner")
        self.banner.setText(text)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        for vl in self._fields.values():
            vl.setText("—")
        self.notes_lbl.setText("")
        self.add_btn.setEnabled(False)

    def show_result(self, res):
        """Populate the result card honestly from a solve.improve() dict."""
        self._result = res
        self.status_lbl.setText("")
        self.result_card.setVisible(True)
        ok = bool(res.get("ok"))
        agr = res.get("agreement") or {}
        if not ok:
            self.banner.setObjectName("RefusedBanner")
            dist = res.get("dist_to_phone_m")
            allowed = agr.get("allowed_m")
            if dist is not None and allowed is not None:
                self.banner.setText(
                    tr("Not improved: the result is {d:.1f} m from the phone's own position (limit {lim:.1f} m), "
                       "so it is refused.").format(d=dist, lim=allowed))
            else:
                self.banner.setText(tr("Not improved: the result disagrees with the phone's position."))
        else:
            relative = bool(res.get("relative"))
            self.banner.setObjectName("WarnBanner" if relative else "OkBanner")
            text = (tr("Relative position computed ({m}): the base point is not surveyed.") if relative
                    else tr("Position computed ({m})."))
            self.banner.setText(text.format(m=translate_method(res.get("method"))))
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)

        r68 = float(res["r68"])
        r95 = float(res["r95"])
        self._fields["method"].setText(translate_method(res.get("method")))
        self._fields["accuracy"].setText(
            tr("±{r68:.2f} m (68%) · ±{r95:.2f} m (95%)").format(r68=r68, r95=r95))
        self._fields["position"].setText(f"{res['lat']:.7f}, {res['lon']:.7f}")
        self._fields["height"].setText(tr("{d:.2f} m").format(d=res["alt"]))
        if agr.get("checked") and res.get("dist_to_phone_m") is not None:
            self._fields["phone_diff"].setText(tr("{d:.2f} m").format(d=res["dist_to_phone_m"]))
        else:
            self._fields["phone_diff"].setText(tr("Not checked (no phone fix in file)"))
        self._fields["epochs"].setText(
            tr("{used} of {total} epochs ({dur})").format(
                used=res.get("n_used", 0), total=res.get("n_epochs", 0), dur=_format_duration(res.get("duration_s", 0))))

        notes = []
        if res.get("uncalibrated"):
            notes.append(tr("Accuracy figures are conservative estimates from epoch scatter and formal noise "
                            "(uncalibrated defaults)."))
        for w in res.get("warnings") or []:
            notes.append(translate_warning(w))
        if res.get("relative"):
            notes.append(tr("From the base point: ±{rel:.2f} m (68%). The base point itself: ±{base:.1f} m.").format(
                rel=res["relative_r68"], base=res["base_r68"]))
        if res.get("base_geoid_n") is not None:
            notes.append(base_height_note(res["base_geoid_n"], res.get("base_geoid_model")))
        if not ok:
            notes.append(tr("A refused result cannot be added as a point. Check the base coordinates, navigation "
                            "file or antenna environment."))
        self.notes_lbl.setText("\n".join(notes))
        self.add_btn.setEnabled(ok)
        rtl_labels(self.result_card)

    def add_as_point(self):
        if not self._result or not self._result.get("ok"):
            return
        src = self._rover_paths[0] if self._rover_paths else ""
        try:
            layer, stored = add_result_point(self._result, name=self.point_name.text().strip(), source_file=src)
        except Exception as e:  # noqa: BLE001
            self.status_lbl.setText(str(e))
            return
        if stored:
            self.status_lbl.setText(safe_shown(tr("Added to project GeoPackage layer '{name}'.").format(name=layer.name())))
        else:
            self.status_lbl.setText(
                safe_shown(tr("Added to temporary layer '{name}' (save the project to store it in the project GeoPackage).").format(
                    name=layer.name())))
        QgsProject.instance().setDirty(True)

    def reject(self):
        if self._task is not None:
            self._task.cancel()
        super().reject()


def open_dialog(plugin):
    dlg = GnssPostDialog(plugin)
    dlg.exec()
    return dlg
