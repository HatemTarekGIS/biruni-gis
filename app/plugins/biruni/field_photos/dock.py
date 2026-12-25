"""Field photos panel: start, show the QR code, and watch the photos arrive as points."""
import csv
import datetime as dt
import html as html_mod
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from collections import deque
from urllib.parse import quote

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsEditorWidgetSetup, QgsExpression, QgsFeature, QgsFeatureRequest, QgsField, QgsFields,
                       QgsGeometry, QgsPointXY,
                       QgsProject, QgsProperty, QgsRectangle, QgsSettings, QgsSimpleMarkerSymbolLayer, QgsSymbolLayer,
                       QgsVariantUtils, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QEvent, QMetaType, QObject, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QColor, QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDockWidget,
                                 QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                                 QListWidget, QMessageBox, QPushButton, QRadioButton, QScrollArea,
                                 QSizePolicy, QSpinBox,
                                 QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import is_rtl, lang, tr
from .. import row_count
from ..safe_write import safe_output
from ..stored_layer import unfiltered
from . import folders
from .archive_xlsx import step_k
from .folders import default_folder  # noqa: F401 - asked for here by older callers
from .server import PHOTO_ROOM, is_member, known_answers, nameless, read_surveyor_keys
from ..safe_text import bar_text
from ..safe_text import shown as safe_shown

KEY = "biruni/field-photos/"
P_SCOPE = "Biruni"
P_DRIVE = "/field-photos/drive"
P_CLEAN = "/field-photos/drive-clean"   # the surveyors' Drive copies once here: keep (default) / manual / auto
P_NOTICE = "/field-photos/drive-notice"
DRIVE_ROOTS = KEY + "drive-roots"
DRIVE_MADE = KEY + "drive-made"   # the office tags whose Drive folder Biruni already made once (never made again)
KEY_BACKUP = KEY + "key-backup"
PLAIN_TOLD = KEY + "plain-told"   # the office knows it can choose normal pictures (asked once, or chose)
# what a phone sends that goes into the shift's track file, and how TrackStore calls it
TRACK_KINDS = {"pos": "add_pos", "gap": "add_gap", "shev": "add_event", "beat": "add_beat", "walk": "add_walk",
               "still": "add_still"}
READ_S = 0.08       # how long the window may stand still for what the phones sent; the rest follows a moment later
RETRY_S = 15.0      # what the disk refused is tried again after this
LAYER = "field_photos"
GPKG = "field_photos.gpkg"
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
FIELDS = (("photo_id", QMetaType.Type.QString), ("photo", QMetaType.Type.QString),
          ("taken", QMetaType.Type.QString), ("kind", QMetaType.Type.QString), ("note", QMetaType.Type.QString),
          ("accuracy_m", QMetaType.Type.Double), ("altitude", QMetaType.Type.Double),
          ("compass", QMetaType.Type.Double), ("heading", QMetaType.Type.Double),
          ("fix_age_s", QMetaType.Type.Double), ("device", QMetaType.Type.QString),
          ("avg_n", QMetaType.Type.Int), ("avg_sd_m", QMetaType.Type.Double),
          ("level_id", QMetaType.Type.Int), ("unit_id", QMetaType.Type.QString),
          ("surveyor", QMetaType.Type.QString), ("device_id", QMetaType.Type.QString),
          ("job_id", QMetaType.Type.QString), ("job_item", QMetaType.Type.QString),
          ("avg_best_m", QMetaType.Type.Double), ("avg_dur_s", QMetaType.Type.Double),
          # location quality (the phone's `gq` record, page_gnss.py): receiver class, satellites, L5 count, C/N0 and
          # HDOP with the Biruni app; the honest 68% / 95% error estimate (uncalibrated) and flags
          ("gnss_class", QMetaType.Type.QString), ("gnss_sats", QMetaType.Type.Int),
          ("gnss_l5", QMetaType.Type.Int), ("gnss_cn0", QMetaType.Type.Double),
          ("gnss_hdop", QMetaType.Type.Double), ("acc68_m", QMetaType.Type.Double),
          ("acc95_m", QMetaType.Type.Double), ("gnss_flags", QMetaType.Type.QString),
          # a photo the phone placed by steps under a poor sky (estimated; the office moves it when the segment closes)
          ("pos_source", QMetaType.Type.QString), ("est_radius_m", QMetaType.Type.Double),
          ("est_state", QMetaType.Type.QString), ("est_anchors", QMetaType.Type.Int),
          # camera direction (the phone's `hd` record, page_heading.py; heading.fields gives the az_* record fields):
          # magnetic and true azimuth, the declination between them, how it was read, tilt (degrees), accuracy
          # (degrees) and the seconds between the shutter button and the camera file
          ("az_mag", QMetaType.Type.Double), ("az_decl", QMetaType.Type.Double), ("az_true", QMetaType.Type.Double),
          ("az_method", QMetaType.Type.QString), ("az_tilt", QMetaType.Type.Int), ("az_acc", QMetaType.Type.Double),
          ("az_lag", QMetaType.Type.Int),
          # picture quality at capture (the phone's `pq` record, page_quality.py): verdict code and sharpness
          ("pq", QMetaType.Type.QString), ("pq_sharp", QMetaType.Type.Double))
# the arrow's angle: the true direction of the camera when the phone gave one, else what older photos have
ARROW_EXPR = 'coalesce("az_true", "compass", "heading")'
ROOM_URL = "https://photos.biruni-gis.com/r/"
TEAM_LAYER = "field_team_track"
TEAM_FIELDS = (("device", QMetaType.Type.QString), ("name", QMetaType.Type.QString),
               ("seen", QMetaType.Type.QString), ("accuracy_m", QMetaType.Type.Double),
               ("heading", QMetaType.Type.Double))
MAX_GUIDE_FEATURES = 200


# ---- the photo layer (GeoPackage next to the photos: written to disk at once) -------
def _fields(spec=FIELDS):
    f = QgsFields()
    for name, t in spec:
        f.append(QgsField(name, t))
    return f


def _gpkg_tables(path):
    """The layers written in a GeoPackage, whether they open now or not; None when it is only the start of one (the
    computer stopped while it was made). OSError when it cannot be read."""
    import sqlite3
    from contextlib import closing

    from ..safe_files import sqlite_uri

    try:
        with closing(sqlite3.connect(sqlite_uri(path), uri=True, timeout=5)) as con:
            tables = {str(r[0]).lower() for r in con.execute("select name from sqlite_master where type = 'table'")}
            if "gpkg_contents" not in tables:
                return None
            return tables & {str(r[0]).lower() for r in con.execute("select table_name from gpkg_contents")}
    except sqlite3.Error as e:
        raise OSError(f"cannot open {path}: {e}") from e


def _gpkg_layer(path, layer, spec, title, wkb=None):
    """A point (or wkb) layer of the field photos GeoPackage (made when missing; columns added later are added here)."""
    uri = f"{path}|layername={layer}"
    for lyr in QgsProject.instance().mapLayers().values():
        if isinstance(lyr, QgsVectorLayer) and os.path.normcase(lyr.source()) == os.path.normcase(uri):
            missing = [QgsField(n, t) for n, t in spec if lyr.fields().indexOf(n) < 0]
            if missing and lyr.dataProvider().addAttributes(missing):
                lyr.updateFields()
            return lyr, False
    lyr = QgsVectorLayer(uri, title, "ogr") if os.path.exists(path) else None
    if lyr is None or not lyr.isValid():
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = layer
        tables = _gpkg_tables(path) if os.path.exists(path) else None
        if tables is None and os.path.exists(path):     # the start of a file, with nothing in it: kept aside
            os.replace(path, f"{os.path.splitext(path)[0]}-unfinished-{time.strftime('%Y%m%d-%H%M%S')}.gpkg")
        elif tables and layer.lower() in tables:        # it is there but does not open now: never written over
            raise OSError(f"cannot open {path}")
        new = path if tables is not None else os.path.splitext(path)[0] + ".new.gpkg"
        if tables is not None:
            opts.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
        w = QgsVectorFileWriter.create(new, _fields(spec), wkb or Qgis.WkbType.Point, WGS84,
                                       QgsProject.instance().transformContext(), opts)
        err = w.hasError()
        del w
        if err != QgsVectorFileWriter.WriterError.NoError:
            raise OSError(f"cannot create {path}")
        if new != path:         # a whole file or none: a stop half way left one that nothing could be added to
            os.replace(new, path)
        lyr = QgsVectorLayer(uri, title, "ogr")
        if not lyr.isValid():
            raise OSError(f"cannot open {path}")
    missing = [QgsField(n, t) for n, t in spec if lyr.fields().indexOf(n) < 0]
    if missing and lyr.dataProvider().addAttributes(missing):
        lyr.updateFields()
    return lyr, True


COLUMN_TYPES = {"number": QMetaType.Type.Double, "integer": QMetaType.Type.Int, "yesno": QMetaType.Type.Bool}


def form_columns(lyr, form, records=()):
    """Give the layer a column for each question (and for answers of questions removed since),
    with the question as its alias and a matching edit widget on the PC."""
    have = set(lyr.fields().names())
    new = []
    for f in form:
        if f["name"] not in have:
            new.append(QgsField(f["name"], COLUMN_TYPES.get(f["type"], QMetaType.Type.QString)))
            have.add(f["name"])
    for r in records:
        for name in r.get("fields") or ():
            if name not in have:
                new.append(QgsField(name, QMetaType.Type.QString))
                have.add(name)
    if new:
        if not lyr.dataProvider().addAttributes(new):
            raise OSError(lyr.dataProvider().lastError() or "cannot add the form's columns")
        lyr.updateFields()
    for f in form:
        idx = lyr.fields().indexOf(f["name"])
        if idx < 0:
            continue
        lyr.setFieldAlias(idx, f["label"])
        if f["type"] == "choice":
            lyr.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("ValueMap", {"map": [{c: c} for c in f["choices"]]}))
        elif f["type"] == "yesno":
            lyr.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("CheckBox", {}))
        elif f["type"] == "date":
            lyr.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("DateTime", {
                "field_format": "yyyy-MM-dd", "display_format": "yyyy-MM-dd", "calendar_popup": True,
                "allow_null": True}))


def _backfill_unknown_surveyor(lyr):
    """Old photos that had no surveyor name keep all their data and get 'Unknown' in surveyor."""
    s_idx = lyr.fields().indexOf("surveyor")
    if s_idx < 0:
        return
    unk = tr("Unknown")
    with unfiltered(lyr) as all_:     # every stored row, whatever the map shows, also while the layer is being edited
        updates = {f.id(): {s_idx: unk} for f in all_.getFeatures() if not f["surveyor"]}
    if updates:
        lyr.dataProvider().changeAttributeValues(updates)


def open_layer(folder, add=True):
    """The photos layer of this folder (created when missing), added to the project once."""
    os.makedirs(folder, exist_ok=True)
    lyr, new = _gpkg_layer(os.path.join(folder, GPKG), LAYER, FIELDS, tr("Field photos"))
    _backfill_unknown_surveyor(lyr)
    if not new:
        return lyr
    style_layer(lyr)
    if add:
        QgsProject.instance().addMapLayer(lyr)
    return lyr


def style_layer(lyr):
    sym = lyr.renderer().symbol() if hasattr(lyr.renderer(), "symbol") else None
    if sym is not None:
        dot = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, 3.2, 0, Qgis.ScaleMethod.ScaleArea,
                                         QColor("#2CC5B4"), QColor("#0B1F1D"))
        dot.setStrokeWidth(0.5)
        arrow = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Triangle, 2.0, 0, Qgis.ScaleMethod.ScaleArea,
                                           QColor("#0B1F1D"), QColor("#2CC5B4"))
        arrow.setOffset(QgsPointXY(0, -2.6).toQPointF())
        arrow.setDataDefinedProperty(QgsSymbolLayer.Property.Angle,
                                     QgsProperty.fromExpression(ARROW_EXPR))
        arrow.setDataDefinedProperty(QgsSymbolLayer.Property.LayerEnabled,
                                     QgsProperty.fromExpression(ARROW_EXPR + " IS NOT NULL"))
        sym.deleteSymbolLayer(0)
        sym.appendSymbolLayer(arrow)
        sym.appendSymbolLayer(dot)
    idx = lyr.fields().indexOf("photo")
    if idx >= 0:  # the form shows the photo itself
        lyr.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("ExternalResource", {
            "DocumentViewer": 1, "DocumentViewerHeight": 320, "FileWidget": True, "FileWidgetButton": True,
            "RelativeStorage": 0, "StorageMode": 0}))
    lyr.setDisplayExpression('coalesce("kind", \'\') || \' \' || "taken"')
    lyr.setMapTipTemplate('<b>[% "kind" %]</b> [% "taken" %]<br>[% "note" %]<br>'
                          '<img src="file:///[% replace("photo", \'\\\\\', \'/\') %]" width="320">')


def add_records(lyr, records, answers=False):
    """Add the records whose photo_id is not in the layer yet (and update the file path when an original replaces a
    preview); returns the features added. answers: these records got answers just now, fill the cells still empty."""
    if not records:
        return []
    missing = [QgsField(n, t) for n, t in FIELDS if lyr.fields().indexOf(n) < 0]
    if missing and lyr.dataProvider().addAttributes(missing):
        lyr.updateFields()
    with unfiltered(lyr) as all_:     # a filter in the map (or unsaved edits) must not make a photo twice
        existing = {f["photo_id"]: f for f in all_.getFeatures()}
        have = set(existing)
        feats = []
        p_idx = lyr.fields().indexOf("photo")
        s_idx = lyr.fields().indexOf("surveyor")
        d_idx = lyr.fields().indexOf("device_id")
        j_idx = lyr.fields().indexOf("job_id")
        ji_idx = lyr.fields().indexOf("job_item")
        ab_idx = lyr.fields().indexOf("avg_best_m")
        ad_idx = lyr.fields().indexOf("avg_dur_s")
        updates = {}
        for r in records:
            surveyor = r.get("surveyor") or r.get("by") or tr("Unknown")
            dev_id = r.get("device_id") or None
            cap = r.get("cap") if isinstance(r.get("cap"), dict) else None
            job_id = (cap.get("j") or None) if cap else None
            job_item = (cap.get("k") or None) if cap else None
            avg_best = r.get("avg_best")
            avg_dur = r.get("avg_dur")
            gq = r.get("gq") if isinstance(r.get("gq"), dict) else {}   # location quality (page_gnss.py)
            if r["id"] in have:
                old_f = existing.get(r["id"])
                if old_f is not None:
                    chg = {}
                    if p_idx >= 0 and old_f["photo"] != r["photo"]:
                        chg[p_idx] = r["photo"]
                    if s_idx >= 0 and surveyor and old_f["surveyor"] != surveyor:
                        chg[s_idx] = surveyor
                    if d_idx >= 0 and dev_id and old_f["device_id"] != dev_id:
                        chg[d_idx] = dev_id
                    if j_idx >= 0 and job_id and old_f["job_id"] != job_id:
                        chg[j_idx] = job_id
                    if ji_idx >= 0 and job_item and old_f["job_item"] != job_item:
                        chg[ji_idx] = job_item
                    if ab_idx >= 0 and avg_best is not None and old_f["avg_best_m"] != avg_best:
                        chg[ab_idx] = avg_best
                    if ad_idx >= 0 and avg_dur is not None and old_f["avg_dur_s"] != avg_dur:
                        chg[ad_idx] = avg_dur
                    if answers or r.get("f_raw"):       # answers that came, or whose questions came, after the photo
                        cells = [(lyr.fields().indexOf(n), v) for n, v in (r.get("fields") or {}).items()]
                        empty = {i: v for i, v in cells if i >= 0
                                 and (QgsVariantUtils.isNull(old_f[i]) or old_f[i] == "")}
                        if answers or len(empty) == len(cells):     # some are there: what the office cleared stays so
                            chg.update(empty)
                    if chg:
                        updates[old_f.id()] = chg
                continue
            f = QgsFeature(lyr.fields())
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(r["lon"], r["lat"])))
            for name, value in (("photo_id", r["id"]), ("photo", r["photo"]), ("taken", r.get("taken")),
                                ("kind", r.get("kind") or None), ("note", r.get("note") or None),
                                ("accuracy_m", r.get("acc")), ("altitude", r.get("alt")),
                                ("compass", r.get("compass")), ("heading", r.get("heading")),
                                ("fix_age_s", r.get("fix_age")), ("device", r.get("device") or None),
                                ("avg_n", r.get("avg_n")), ("avg_sd_m", r.get("avg_sd")),
                                ("level_id", r.get("level")), ("unit_id", r.get("unit") or None),
                                ("surveyor", surveyor), ("device_id", dev_id),
                                ("job_id", job_id), ("job_item", job_item),
                                ("avg_best_m", avg_best), ("avg_dur_s", avg_dur),
                                ("gnss_class", gq.get("cls") or None), ("gnss_sats", gq.get("su")),
                                ("gnss_l5", gq.get("l5")), ("gnss_cn0", gq.get("cn")),
                                ("gnss_hdop", gq.get("hd")), ("acc68_m", gq.get("r68")),
                                ("acc95_m", gq.get("r95")),
                                ("gnss_flags", ",".join(gq.get("fl") or ()) or None),
                                ("pos_source", r.get("pos_src") or None), ("est_radius_m", r.get("est_r")),
                                ("est_state", r.get("est_state") if r.get("pos_src") else None),
                                ("est_anchors", step_k(r) if r.get("pos_src") else None),
                                ("az_mag", r.get("az_mag")), ("az_decl", r.get("az_decl")),
                                ("az_true", r.get("az_true")), ("az_method", r.get("az_method") or None),
                                ("az_tilt", r.get("az_tilt")), ("az_acc", r.get("az_acc")),
                                ("az_lag", r.get("az_lag")),
                                ("pq", r.get("pq_r") or None), ("pq_sharp", r.get("pq_s"))):
                if f.fields().indexOf(name) >= 0:
                    f[name] = value
            for name, value in (r.get("fields") or {}).items():
                if f.fields().indexOf(name) >= 0:
                    f[name] = value
            feats.append(f)
            have.add(r["id"])
        if updates:
            lyr.dataProvider().changeAttributeValues(updates)
            lyr.triggerRepaint()
        if feats:
            # straight to the file: not part of an edit session, nothing to save, safe from power cuts
            ok, added = lyr.dataProvider().addFeatures(feats)
            if not ok:
                raise OSError(lyr.dataProvider().lastError() or "write failed")
            lyr.updateExtents()
            lyr.triggerRepaint()
            from .. import team

            team.notify_added(lyr, added)  # a layer shared in a team room: the others get the phone's points too
            return added
        return []


def update_photo_positions(lyr, records):
    """Move the features of step-placed photos the office re-placed (PhotoStore.adjust_pos): the point, the error
    radius, the state and the accuracy column. Only features whose record carries pos_src "steps" are touched; the
    others, and every other attribute, stay as they are. Returns how many features changed."""
    recs = {r["id"]: r for r in records or () if isinstance(r, dict) and r.get("pos_src") == "steps"}
    if not recs:
        return 0
    names = ("pos_source", "est_radius_m", "est_state", "est_anchors", "accuracy_m")
    if any(lyr.fields().indexOf(n) < 0 for n in names):
        lyr.dataProvider().addAttributes([QgsField(n, t) for n, t in FIELDS if lyr.fields().indexOf(n) < 0])
        lyr.updateFields()
    with unfiltered(lyr) as all_:     # every stored row, whatever the map shows
        idx = {n: lyr.fields().indexOf(n) for n in names}
        geoms, attrs = {}, {}
        for f in all_.getFeatures():
            r = recs.get(f["photo_id"])
            if r is None:
                continue
            chg = {idx["pos_source"]: "steps", idx["est_radius_m"]: r.get("est_r"), idx["est_state"]: r.get("est_state"),
                   idx["est_anchors"]: step_k(r)}
            if r.get("est_r") is not None:
                chg[idx["accuracy_m"]] = r["est_r"]
            attrs[f.id()] = {k: v for k, v in chg.items() if k >= 0 and f.attribute(k) != v}
            g = f.geometry()
            if g.isNull() or abs(g.asPoint().x() - r["lon"]) > 1e-9 or abs(g.asPoint().y() - r["lat"]) > 1e-9:
                geoms[f.id()] = QgsGeometry.fromPointXY(QgsPointXY(r["lon"], r["lat"]))
        attrs = {k: v for k, v in attrs.items() if v}
        if attrs:
            lyr.dataProvider().changeAttributeValues(attrs)
        if geoms:
            lyr.dataProvider().changeGeometryValues(geoms)
        if attrs or geoms:
            lyr.updateExtents()
            lyr.triggerRepaint()
        return len(set(attrs) | set(geoms))


# ---- the team: where each phone is (live), and the way it went (kept) ------------------------------
# phones in one place often send the very same position (the location comes from the same Wi-Fi), and the map
# then drew only one of the names: phones on the same spot share one label (the "label" field, written by
# update_team; an expression gathering the names while drawing hung the map)
TEAM_LABEL = 'if("label" is null, coalesce(nullif("name", \'\'), \'•\'), "label")'


def _team_live_renderer():
    from qgis.core import QgsCategorizedSymbolRenderer, QgsMarkerSymbol, QgsRendererCategory

    def _make_sym(color_hex):
        sym = QgsMarkerSymbol()
        dot = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, 4.2, 0, Qgis.ScaleMethod.ScaleArea,
                                         QColor(color_hex), QColor("#FFFFFF"))
        dot.setStrokeWidth(0.8)
        sym.deleteSymbolLayer(0)
        sym.appendSymbolLayer(dot)
        return sym

    cats = [
        QgsRendererCategory("on", _make_sym("#2B7FFF"), tr("Connected")),
        QgsRendererCategory("off", _make_sym("#8A8F98"), tr("Offline")),
    ]
    return QgsCategorizedSymbolRenderer("state", cats)


def team_layers(folder):
    """(live, track): the live layer is in memory (one point per phone), the track is in the GeoPackage."""
    from qgis.core import QgsCategorizedSymbolRenderer, QgsPalLayerSettings, QgsTextFormat, QgsVectorLayerSimpleLabeling

    track, new = _gpkg_layer(os.path.join(folder, GPKG), TEAM_LAYER, TEAM_FIELDS, tr("Field team - tracks"))
    if new:
        sym = track.renderer().symbol()
        sym.setColor(QColor("#7FA7E8"))
        sym.setSize(1.4)
        QgsProject.instance().addMapLayer(track)
    live = None
    for lyr in QgsProject.instance().mapLayers().values():
        if lyr.customProperty("biruni/field-team") == folder:
            live = lyr
            lab = lyr.labeling()
            if lab is not None and lab.settings().fieldName == 'coalesce(nullif("name", \'\'), \'•\')':  # older maps
                pal = QgsPalLayerSettings(lab.settings())
                pal.fieldName = TEAM_LABEL
                lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
            missing = []
            if lyr.fields().indexOf("label") < 0:
                missing.append(QgsField("label", QMetaType.Type.QString))
            if lyr.fields().indexOf("state") < 0:
                missing.append(QgsField("state", QMetaType.Type.QString))
            if missing:
                lyr.dataProvider().addAttributes(missing)
                lyr.updateFields()
            if not isinstance(lyr.renderer(), QgsCategorizedSymbolRenderer):
                lyr.setRenderer(_team_live_renderer())
    if live is None:
        live = QgsVectorLayer("Point?crs=EPSG:4326&field=device:string&field=name:string&field=seen:string"
                              "&field=accuracy_m:double&field=heading:double&field=label:string&field=state:string",
                              tr("Field team (live)"), "memory")
        live.setCustomProperty("biruni/field-team", folder)
        live.setRenderer(_team_live_renderer())
        pal = QgsPalLayerSettings()
        pal.fieldName = TEAM_LABEL
        pal.isExpression = True
        fmt = QgsTextFormat()
        fmt.setSize(9)
        fmt.buffer().setEnabled(True)
        pal.setFormat(fmt)
        live.setLabeling(QgsVectorLayerSimpleLabeling(pal))
        live.setLabelsEnabled(True)
        QgsProject.instance().addMapLayer(live)
    return live, track


def _share_labels(live):
    """Phones on the very same spot: the first writes all their names, the others write none (the map drew
    only one of the names there). When tracking is off (`state == 'off'`), appends the last-seen time."""
    col = live.fields().indexOf("label")
    if col < 0:
        return
    has_state = live.fields().indexOf("state") >= 0
    spots = {}
    for f in live.getFeatures():
        g = f.geometry()
        if g.isEmpty():
            continue
        p = g.asPoint()
        spots.setdefault((p.x(), p.y()), []).append(f)
    out = {}
    for group in spots.values():
        group.sort(key=lambda f: str(f["device"]))

        def _feat_label(feat):
            nm = feat["name"] or "•"
            st = feat["state"] if has_state else "on"
            if st == "off":
                seen = feat["seen"]
                t_str = _local_time_str(seen) if seen else ""
                if t_str and t_str != "—":
                    return f"{nm} ({t_str})"
            return nm

        if len(group) > 1:
            names = " · ".join(_feat_label(f) for f in group)
            for i, f in enumerate(group):
                want = names if i == 0 else ""
                if f["label"] != want:
                    out[f.id()] = {col: want}
        else:
            f = group[0]
            st = f["state"] if has_state else "on"
            want = _feat_label(f) if st == "off" else None
            if f["label"] != want:
                out[f.id()] = {col: want}
    if out:
        live.dataProvider().changeAttributeValues(out)


_TRACK_LAST = {}   # phone -> (lon, lat) of its last point on the track


def _moved(pos, last, least=10.0):
    """The phone really moved since its last track point `last`: further than its own accuracy (and 10 m). A phone
    standing indoors wanders ±10-50 m and sends again every 15-30 s: its track became a cloud of dots."""
    import math

    if last is None:
        return True
    k = math.cos(math.radians(pos["lat"]))
    d = math.hypot((pos["lon"] - last[0]) * k, pos["lat"] - last[1]) * 111_320
    return d >= max(least, pos.get("acc") or 0)


def update_team(live, track, pos, state="on"):
    """Move this phone's point (or add it) and keep the position on its track."""
    update_team_many(live, track, [pos], state)


def update_team_many(live, track, positions, state="on", known=()):
    """update_team for a whole batch, in the order they came: each phone's point moves once, to its newest position, and
    the track gets one write. known: {(device, seen)} already on the track, for positions that come a second time.
    OSError when the track did not take them (then none counts as written)."""
    latest = {}
    for pos in positions:
        cur = latest.get(pos["id"])
        if cur is None or not (pos.get("late") and (pos.get("t") or 0) < (cur.get("t") or 0)):
            latest[pos["id"]] = pos

    def values_of(pos):
        return {"device": pos["id"], "name": pos.get("name") or None, "seen": pos["seen"],
                "accuracy_m": pos.get("acc"), "heading": pos.get("heading"), "state": state}

    def feature(layer, pos):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(pos["lon"], pos["lat"])))
        for k, v in values_of(pos).items():
            if f.fields().indexOf(k) >= 0:
                f[k] = v
        return f

    pr = live.dataProvider()
    here = {f["device"]: (f.id(), f["seen"]) for f in live.getFeatures()}
    geoms, attrs, fresh = {}, {}, []
    for dev, pos in latest.items():
        fid, seen = here.get(dev, (None, None))
        if fid is None:
            fresh.append(feature(live, pos))
        elif not (pos.get("late") and seen
                  and str(seen) > pos["seen"]):     # an old position never moves the point back
            geoms[fid] = QgsGeometry.fromPointXY(QgsPointXY(pos["lon"], pos["lat"]))
            attrs[fid] = {live.fields().indexOf(k): v for k, v in values_of(pos).items()
                          if live.fields().indexOf(k) >= 0}
    if fresh:
        pr.addFeatures(fresh)
    if geoms:
        pr.changeGeometryValues(geoms)
        pr.changeAttributeValues(attrs)
    _share_labels(live)
    live.triggerRepaint()
    if state == "off":
        return
    last, steps = {}, []
    for pos in positions:
        dev = pos["id"]
        if pos.get("rp") and (dev, pos["seen"]) in known:
            last[dev] = (pos["lon"], pos["lat"])
        elif _moved(pos, last.get(dev) or _TRACK_LAST.get(dev)):
            last[dev] = (pos["lon"], pos["lat"])
            steps.append(feature(track, pos))
    if steps:
        ok, _added = track.dataProvider().addFeatures(steps)
        if not ok:
            raise OSError(track.dataProvider().lastError() or tr("The track layer did not take the positions."))
        track.triggerRepaint()
    _TRACK_LAST.update(last)


def track_known(track, positions):
    """{(device, seen)} the track already has, among what these positions could repeat. Read past the user's filter."""
    if not positions:
        return set()
    first = min(p["seen"] for p in positions)
    with unfiltered(track) as all_:
        rq = QgsFeatureRequest().setFlags(Qgis.FeatureRequestFlag.NoGeometry)
        rq.setSubsetOfAttributes(["device", "seen"], all_.fields())
        rq.setFilterExpression('"seen" >= ' + QgsExpression.quotedValue(first))
        return {(f["device"], f["seen"]) for f in all_.getFeatures(rq)}


# ---- the team list ------------------------------------------------------------------------------------
def _tracking_mode_text(tm, policy_active=False, heard=False):
    if not tm:
        if policy_active and heard:
            return tr("old page: the policy is not applied")
        return "—"
    if tm == "off":
        return tr("No tracking")
    if tm == "photo":
        return tr("Only with each photo")
    if tm in ("1", "5", "15"):
        return tr("Every {m} min").format(m=tm)
    if tm == "live":
        return tr("Live (continuous)")
    return "—"


def _pos_age_text(pos_at, now):
    if not pos_at:
        return "—"
    ago = max(0, int(round(now - float(pos_at))))
    if ago < 60:
        return tr("{s} s ago").format(s=ago) if ago > 1 else tr("now")
    mins = ago // 60
    if mins < 60:
        return tr("{m} min ago").format(m=mins)
    hrs = mins // 60
    return tr("{h} h ago").format(h=hrs)


def _state_text(ago, lost_after):
    if ago < lost_after:
        return tr("Connected")
    mins = int(ago // 60)
    if mins <= 1:
        return tr("Not heard for a minute")
    if lang() == "ar":
        if mins == 2:
            return tr("Not heard for two minutes")
        if mins <= 10:
            return tr("Not heard for {m} minutes").format(m=mins)
        return tr("Not heard for {m} min").format(m=mins)
    return tr("Not heard for {m} minutes").format(m=mins)


def _net_text(p):
    """Wi-Fi or mobile data: Android's browser tells it, an iPhone's does not."""
    net = p.get("net")
    if net == "wifi":
        return tr("Wi-Fi")
    if net == "cellular":
        return tr("Mobile data") + (f" ({p['eff'].upper()})" if p.get("eff") in ("2g", "3g", "4g") else "")
    if net == "ethernet":
        return tr("Cable")
    return "—"


def link_quality(ping):
    """The link from the time a message takes to the computer and back (ms): the browser gives no signal bars,
    and this is what the photos feel - the whole way, not only the phone's own signal."""
    if ping is None:
        return None
    return 4 if ping < 150 else 3 if ping < 400 else 2 if ping < 1000 else 1


def _lri(text):
    """Wrap a Latin/numeric display run in LRI/PDI when the UI is RTL."""
    return f"\u2066{text}\u2069" if is_rtl() else text


def _link_text(p):
    q = link_quality(p.get("ping"))
    if q is None:
        return "—"
    word = {4: tr("Strong"), 3: tr("Good"), 2: tr("Weak"), 1: tr("Very weak")}[q]
    bars = _lri("▮" * q + "▯" * (4 - q))
    ms_txt = _lri("{ms} ms".format(ms=round(p["ping"])))
    return bars + " " + word + " · " + ms_txt


def _link_tip(p):
    route = {"lan": tr("On the same network as this computer."),
             "direct": tr("Directly over the internet."),
             "relay": tr("Through a relay on the internet (the phone's network does not allow a direct link)."),
             "tunnel": tr("Through the tunnel on the internet."),
             "peer": tr("Carried by a teammate's phone (this phone's network allows no direct link)."),
             "drive": tr("Through the field member's own Google Drive, synced to this computer.")}.get(
        p.get("route"), "")
    parts = [route] if route else []
    if p.get("ping") is not None:
        parts.append(tr("A message takes {ms} ms to reach this computer and come back.").format(ms=round(p["ping"])))
    if p.get("down"):
        parts.append(tr("The phone's own estimate of its speed: {d} Mbit/s.").format(d=p["down"]))
    return "\n".join(parts)


def _battery_text(p):
    if p.get("bat") is None:
        return "—"
    return "{n}%".format(n=round(p["bat"] * 100)) + (" ⚡" if p.get("chg") else "")


def _route_text(route):
    return {
        "direct": tr("Direct link"),
        "relay": tr("Relay"),
        "peer": tr("Teammate"),
        "lan": tr("Local network"),
        "tunnel": tr("Tunnel"),
        "mqtt": tr("Public relay (MQTT)"),
        "org": tr("Your organization's relay"),
        "own": tr("Biruni relay"),
        "drive": tr("Google Drive"),
    }.get(route or "", "—")


def _local_day(iso_str):
    if not iso_str:
        return ""
    try:
        return dt.datetime.fromisoformat(str(iso_str)).astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return str(iso_str)[:10]


def _local_time_str(iso_str):
    if not iso_str:
        return "—"
    try:
        d = dt.datetime.fromisoformat(str(iso_str)).astimezone()
        today = dt.datetime.now().astimezone().strftime("%Y-%m-%d")
        return d.strftime("%H:%M:%S") if d.strftime("%Y-%m-%d") == today else d.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(iso_str).replace("T", " ")[:19]


def daily_report_data(records, day=None):
    """Summary of the day's field photos per surveyor: today's count, first and last photo, waiting originals."""
    day = day or dt.datetime.now().astimezone().strftime("%Y-%m-%d")
    groups = {}
    for r in records or ():
        dev = r.get("device_id") or ""
        name = r.get("surveyor") or r.get("by") or tr("Unknown")
        key = dev if dev else f"name:{name}"
        g = groups.setdefault(key, {
            "key": key, "surveyor": name, "device_id": dev,
            "today_count": 0, "total_count": 0, "waiting_originals": 0,
            "first_photo": None, "last_photo": None, "accs": [], "waiting_ids": [],
        })
        if name and (g["surveyor"] == tr("Unknown") or dev):
            g["surveyor"] = name
        g["total_count"] += 1
        if r.get("preview"):
            g["waiting_originals"] += 1
            g["waiting_ids"].append(r.get("id") or "")
        if r.get("acc") is not None:
            g["accs"].append(float(r["acc"]))
        taken = r.get("taken") or ""
        if _local_day(taken) == day:     # one day only: the local one
            g["today_count"] += 1
            if g["first_photo"] is None or taken < g["first_photo"]:
                g["first_photo"] = taken
            if g["last_photo"] is None or taken > g["last_photo"]:
                g["last_photo"] = taken
    rows = []
    for g in sorted(groups.values(), key=lambda x: (-x["today_count"], -x["total_count"], x["surveyor"].lower())):
        avg_acc = round(sum(g["accs"]) / len(g["accs"]), 1) if g["accs"] else None
        rows.append({
            "surveyor": g["surveyor"],
            "device_id": g["device_id"],
            "today_count": g["today_count"],
            "total_count": g["total_count"],
            "first_photo": _local_time_str(g["first_photo"]) if g["first_photo"] else "—",
            "last_photo": _local_time_str(g["last_photo"]) if g["last_photo"] else "—",
            "first_iso": g["first_photo"] or "",
            "last_iso": g["last_photo"] or "",
            "waiting_originals": g["waiting_originals"],
            "waiting_ids": g["waiting_ids"],
            "avg_accuracy_m": avg_acc,
        })
    return {
        "day": day,
        "surveyors": rows,
        "total_today": sum(r["today_count"] for r in rows),
        "total_all": sum(r["total_count"] for r in rows),
        "waiting_originals": sum(r["waiting_originals"] for r in rows),
    }


def check_whole(path):
    """OSError unless the file at ``path`` is whole: a full disk says nothing while a PDF or a page is drawn."""
    ends = {".pdf": b"%%EOF", ".html": b"</html>"}.get(os.path.splitext(path)[1].lower(), b"")
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 1024))
        tail = f.read()
    if not tail or ends not in tail:
        raise OSError(tr("{file} was not written completely.").format(file=os.path.basename(path)))


def write_daily_report(path, records, day=None):
    """Write the daily report as HTML or PDF; returns the report summary dict. OSError when it could not be
    written whole: the file that was there stays."""
    with safe_output(path, check=check_whole) as out:
        return _daily_report_file(out.tmp, records, day)


def _daily_report_file(path, records, day=None):
    rep = daily_report_data(records, day=day)
    is_rtl = lang() in ("ar", "fa")
    direction = "rtl" if is_rtl else "ltr"
    title = tr("Field Photos Daily Report") + f" — {rep['day']}"
    if path.lower().endswith(".pdf"):
        from qgis.PyQt.QtCore import QMarginsF, QRectF
        from qgis.PyQt.QtGui import QFont, QPageLayout, QPageSize, QPainter, QPdfWriter

        pdf = QPdfWriter(path)
        pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                      QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter))
        pdf.setResolution(300)
        painter = QPainter(pdf)
        if is_rtl:          # AlignLeft then means the leading side: the right
            painter.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        mm = 300 / 25.4
        page_w = (210 - 24) * mm
        y = 4 * mm
        font = QFont("Segoe UI")
        font.setPixelSize(int(6 * mm))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#111111"))
        painter.drawText(QRectF(0, y, page_w, 10 * mm),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)
        y += 12 * mm
        font.setPixelSize(int(3.6 * mm))
        font.setBold(False)
        painter.setFont(font)
        summary = (tr("Photos today: {n}").format(n=rep["total_today"]) + " · "
                   + tr("Total photos: {n}").format(n=rep["total_all"]) + " · "
                   + tr("Originals on the phone: {n}").format(n=rep["waiting_originals"]))
        painter.drawText(QRectF(0, y, page_w, 7 * mm),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), summary)
        y += 10 * mm
        cols = [
            (tr("Field member"), 0.20),
            (tr("Device ID"), 0.15),
            (tr("Photos today"), 0.09),
            (tr("Photos in total"), 0.09),
            (tr("First photo"), 0.14),
            (tr("Last photo"), 0.14),
            (tr("Originals on the phone"), 0.09),
            (tr("Accuracy"), 0.10),
        ]
        font.setBold(True)
        painter.setFont(font)
        x = 0.0
        for label, frac in cols:
            w = page_w * frac
            left = page_w - x - w if is_rtl else x
            painter.drawRect(QRectF(left, y, w, 8 * mm))
            painter.drawText(QRectF(left + 1.5 * mm, y, w - 3 * mm, 8 * mm),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)
            x += w
        y += 8 * mm
        font.setBold(False)
        painter.setFont(font)
        for r in rep["surveyors"]:
            if y > (297 - 36) * mm:
                pdf.newPage()
                y = 4 * mm
            vals = [
                r["surveyor"],
                r["device_id"] or "—",
                str(r["today_count"]),
                str(r["total_count"]),
                r["first_photo"],
                r["last_photo"],
                str(r["waiting_originals"]),
                _lri(f"± {r['avg_accuracy_m']:.1f} m") if r["avg_accuracy_m"] is not None else "—",
            ]
            x = 0.0
            for val, (_label, frac) in zip(vals, cols):
                w = page_w * frac
                left = page_w - x - w if is_rtl else x
                painter.drawRect(QRectF(left, y, w, 7.5 * mm))
                painter.drawText(QRectF(left + 1.5 * mm, y, w - 3 * mm, 7.5 * mm),
                                 int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), str(val))
                x += w
            y += 7.5 * mm
        painter.end()
        return rep
    esc = html_mod.escape
    trs = []
    for r in rep["surveyors"]:
        acc_txt = _lri(f"± {r['avg_accuracy_m']:.1f} m") if r["avg_accuracy_m"] is not None else "—"
        trs.append(
            f"<tr><td><b>{esc(r['surveyor'])}</b></td><td><code>{esc(r['device_id'] or '—')}</code></td>"
            f"<td>{r['today_count']}</td><td>{r['total_count']}</td><td>{esc(r['first_photo'])}</td>"
            f"<td>{esc(r['last_photo'])}</td><td>{r['waiting_originals']}</td><td>{esc(acc_txt)}</td></tr>"
        )
    doc = f"""<!doctype html><html lang="{esc(lang())}" dir="{direction}"><head><meta charset="utf-8">
<title>{esc(title)}</title>
<style>
body{{font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Arabic",Tahoma,sans-serif;margin:28px;color:#14181D;background:#F4F6F8}}
.card{{background:#fff;border:1px solid #E1E6EB;border-radius:14px;padding:20px;max-width:960px;margin:0 auto}}
h1{{margin:0 0 8px;font-size:22px}}
.meta{{color:#5F6B76;margin-bottom:16px;font-weight:600}}
table{{width:100%;border-collapse:collapse;margin-top:10px}}
th,td{{border:1px solid #E1E6EB;padding:9px 11px;text-align:start}}
th{{background:#F4F6F8;font-weight:700}}
code{{font-size:13px;color:#5F6B76}}
</style></head><body><div class="card">
<h1>{esc(title)}</h1>
<div class="meta">{esc(tr("Photos today: {n}").format(n=rep["total_today"]))} · {esc(tr("Total photos: {n}").format(n=rep["total_all"]))} · {esc(tr("Originals on the phone: {n}").format(n=rep["waiting_originals"]))}</div>
<table><thead><tr>
<th>{esc(tr("Field member"))}</th><th>{esc(tr("Device ID"))}</th><th>{esc(tr("Photos today"))}</th><th>{esc(tr("Photos in total"))}</th>
<th>{esc(tr("First photo"))}</th><th>{esc(tr("Last photo"))}</th><th>{esc(tr("Originals on the phone"))}</th><th>{esc(tr("Accuracy"))}</th>
</tr></thead><tbody>{"".join(trs)}</tbody></table>
</div></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return rep


# ---- the guide: features the phones are led to --------------------------------------------------------
def guide_items(layer, features, limit=MAX_GUIDE_FEATURES):
    """Features of a layer as the guide's items (lon/lat), named by the layer's display name."""
    from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils

    xf = QgsCoordinateTransform(layer.crs(), WGS84, QgsProject.instance())
    ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    expr = QgsExpression(layer.displayExpression() or "")
    items = []
    for f in features:
        if len(items) >= limit:
            break
        g = QgsGeometry(f.geometry())
        if g.isEmpty():
            continue
        try:
            g.transform(xf)
        except Exception:  # noqa: BLE001 - a feature outside the projection's area is left out
            continue
        if g.constGet().nCoordinates() > 3000:
            g = g.simplify(0.00001)
        ctx.setFeature(f)
        name = expr.evaluate(ctx) if expr.expression() else None
        name = "" if name is None else str(name)
        kind = g.type()
        if kind == Qgis.GeometryType.Point:
            for pt in (g.asMultiPoint() if g.isMultipart() else [g.asPoint()]):
                items.append({"k": "pt", "n": name, "c": [pt.x(), pt.y()]})
        elif kind == Qgis.GeometryType.Line:
            parts = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
            items.append({"k": "line", "n": name, "c": [[[q.x(), q.y()] for q in part] for part in parts]})
        elif kind == Qgis.GeometryType.Polygon:
            polys = g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]
            items.append({"k": "poly", "n": name, "c": [[[q.x(), q.y()] for q in ring] for poly in polys for ring in poly]})
    return items


# ---- inside a building: the rooms of an indoor map (indoor/), their codes on the doors -------------------
def units_layer(project=None):
    """The rooms layer of an indoor map in the project: the current layer if it is one, else the first."""
    from qgis.utils import iface

    def is_units(lyr):
        return (isinstance(lyr, QgsVectorLayer) and lyr.geometryType() == Qgis.GeometryType.Polygon
                and lyr.fields().indexOf("unit_id") >= 0 and lyr.fields().indexOf("level_id") >= 0)

    cur = iface.activeLayer() if iface is not None else None
    if is_units(cur):
        return cur
    return next((lyr for lyr in (project or QgsProject.instance()).mapLayers().values() if is_units(lyr)), None)


def indoor_items(units):
    """(levels, units) of an indoor map for server.indoor_payload: rooms in longitude / latitude."""
    import math

    xf = QgsCoordinateTransform(units.crs(), WGS84, QgsProject.instance())
    names = {}
    src = units.source().split("|")[0]
    levels_lyr = QgsVectorLayer(f"{src}|layername=levels", "levels", "ogr") if src.lower().endswith(".gpkg") else None
    if levels_lyr is not None and levels_lyr.isValid():
        names = {f["level_id"]: f["name"] or "" for f in levels_lyr.getFeatures()}
    idx = {n: units.fields().indexOf(n) for n in ("name", "number", "category")}
    out, seen = [], set()
    for f in units.getFeatures():
        g = QgsGeometry(f.geometry())
        if g.isEmpty() or f["unit_id"] in (None, ""):
            continue
        inside = g.pointOnSurface().asPoint()
        far = max((math.hypot(v.x() - inside.x(), v.y() - inside.y()) for v in g.vertices()), default=5.0)
        try:
            g.transform(xf)
        except Exception:  # noqa: BLE001 - a room outside the projection's area is left out
            continue
        polys = g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]
        p = g.pointOnSurface().asPoint()
        lv = int(f["level_id"] or 0)
        seen.add(lv)
        out.append({"id": str(f["unit_id"]), "lv": lv, "p": [p.x(), p.y()],
                    "r": 5.0 if units.crs().isGeographic() else far,  # metres only in a projected plan
                    "n": (f["name"] if idx["name"] >= 0 else "") or "",
                    "num": (f["number"] if idx["number"] >= 0 else "") or "",
                    "cat": (f["category"] if idx["category"] >= 0 else "") or "",
                    "c": [[[q.x(), q.y()] for q in ring] for poly in polys for ring in poly]})
    return [{"id": lv, "name": names.get(lv) or ""} for lv in sorted(seen)], out


def room_url(unit_id, label="", level=None):
    from urllib.parse import quote

    return ROOM_URL + f"#u={quote(str(unit_id))}" + (f"&n={quote(label)}" if label else "") + (
        f"&l={level}" if level is not None else "")


def room_labels_pdf(units, path, per_row=3, per_col=5):
    """Sheets of stickers, one per room: its code and its number. The code works with the field photos
    page (it places the photo in the room) and alone (the phone's camera opens the room's page). OSError when
    the file could not be written whole."""
    with safe_output(path, check=check_whole) as out:
        return _room_labels_file(units, out.tmp, per_row, per_col)


def _room_labels_file(units, path, per_row, per_col):
    from qgis.PyQt.QtCore import QMarginsF, QRectF
    from qgis.PyQt.QtGui import QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter

    from ..gps.browser import qr_png
    from ..vendor import ensure_vendor

    ensure_vendor()
    rooms = [f for f in units.getFeatures() if f["unit_id"] not in (None, "")
             and (units.fields().indexOf("category") < 0 or f["category"] not in ("corridor", "shaft"))]
    rooms.sort(key=lambda f: (int(f["level_id"] or 0), str(f["unit_id"])))
    pdf = QPdfWriter(path)
    pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                  QMarginsF(8, 8, 8, 8), QPageLayout.Unit.Millimeter))
    pdf.setResolution(300)
    painter = QPainter(pdf)
    mm = 300 / 25.4
    cell_w, cell_h = (210 - 16) / per_row * mm, (297 - 16) / per_col * mm
    num_i = units.fields().indexOf("number")
    name_i = units.fields().indexOf("name")
    for i, f in enumerate(rooms):
        if i and i % (per_row * per_col) == 0:
            pdf.newPage()
        k = i % (per_row * per_col)
        x, y = (k % per_row) * cell_w, (k // per_row) * cell_h
        number = str(f["number"] or "") if num_i >= 0 else ""
        name = str(f["name"] or "") if name_i >= 0 else ""
        painter.setPen(QColor("#BBBBBB"))
        painter.drawRect(QRectF(x + 2 * mm, y + 2 * mm, cell_w - 4 * mm, cell_h - 4 * mm))
        img = QImage.fromData(qr_png(room_url(f["unit_id"], " ".join(x for x in (number, name) if x),
                                              int(f["level_id"] or 0)), 8))
        side = min(cell_w * 0.62, cell_h - 22 * mm)
        painter.drawImage(QRectF(x + (cell_w - side) / 2, y + 5 * mm, side, side), img)
        painter.setPen(QColor("#111111"))
        font = QFont("Segoe UI")
        font.setPixelSize(int(6 * mm))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRectF(x, y + 6 * mm + side, cell_w, 8 * mm), int(Qt.AlignmentFlag.AlignCenter),
                         number or str(f["unit_id"]))
        font.setPixelSize(int(3.4 * mm))
        font.setBold(False)
        painter.setFont(font)
        painter.drawText(QRectF(x + 3 * mm, y + 14 * mm + side, cell_w - 6 * mm, 5 * mm),
                         int(Qt.AlignmentFlag.AlignCenter), " · ".join(
                             v for v in (name, tr("Level {n}").format(n=int(f["level_id"] or 0))) if v))
    painter.end()
    return len(rooms)


# ---- the panel ---------------------------------------------------------------
TAB_IDS = ("photos", "team", "setup", "safety")


def _fp_qss(t):
    """Extra rules for the field photos panel: the fixed header and the section titles."""
    from ..theme import TOKENS

    return ("#BiruniGps QFrame#FpHeader {{ border-bottom: 1px solid {b}; }}"
            "#BiruniGps QLabel#FpSection {{ font-weight: bold; color: {c}; }}"
            "#BiruniGps QTabWidget::pane {{ border: none; }}").format(
        b=t.get("border", TOKENS["light"]["border"]),
        c=t.get("brass_text", t.get("text", TOKENS["light"]["brass_text"])))


class _WheelGuard(QObject):
    """A combo or spin box that has no focus lets the wheel scroll the page instead of changing its value."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return False


def _grid(buttons, cols=2):
    g = QGridLayout()
    g.setHorizontalSpacing(6)
    g.setVerticalSpacing(6)
    for i, b in enumerate(buttons):
        g.addWidget(b, i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return g


class FieldPhotosDock(QDockWidget):
    def __init__(self, plugin):
        super().__init__(tr("Field Photos"), plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.setObjectName("BiruniFieldPhotos")
        self.server = self.tunnel = self.bridge = self.drive = self.mailbox = self._bridge_tunnel = None
        self._drive_last = None
        self._bridge_since = 0
        self._relays_up = 0
        self.layer = None
        self.received = 0
        self._downloading = None
        self._own = None  # (token, host) of the user's own tunnel while it is used
        self.team = {}  # device -> its last position message and when it came (the team list)
        self._presence = None
        self._photo_records = {}  # photo_id -> record (for surveyor stats in the table)
        self._base_qr_url = ""
        self._base_qr_tip = ""
        self._active_surveyor_filter = None
        self._active_today_filter = False
        self.team_live = self.team_track = None
        self._last_photo = None
        self._jobs_dlg = None
        self._progress_dlg = None
        self._status_problem = False
        self._backlog = deque()      # (kind, item): positions and shift records taken from the server, not written yet
        self._retry = []             # ... that the disk or the layer refused, tried again after RETRY_S
        self._retry_at = 0.0
        self._write_error = ""       # why, for the panel
        self._disk_at = 0.0
        self._team_shown = 0.0
        self._poll_since = 0.0
        self._told_bare = False
        self._joined = []           # names of phones that joined, told together when the rush is over
        self._poll = QTimer(self)
        self._poll.setInterval(400)
        self._poll.timeout.connect(self._read_events)
        self._build()

    def _build(self):
        s = QgsSettings()
        root = QWidget()
        root.setObjectName("BiruniGps")
        rv = QVBoxLayout(root)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName("FpHeader")
        hv = QVBoxLayout(self.header)
        hv.setContentsMargins(10, 8, 10, 8)
        hv.setSpacing(6)
        rv.addWidget(self.header)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("FpTabs")
        self.tabs.setDocumentMode(True)
        rv.addWidget(self.tabs, 1)
        self.pages = {}
        pl = {}
        for tid, title in (("photos", tr("Photos")), ("team", tr("Team")),
                           ("setup", tr("Setup")), ("safety", tr("Safety"))):
            area = QScrollArea()
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            page = QWidget()
            page.setObjectName("FpPage")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(8)
            area.setWidget(page)
            self.tabs.addTab(area, title)
            self.pages[tid] = area
            pl[tid] = lay

        def card_in(tid, title=None):
            c = QFrame()
            c.setObjectName("GpsCard")
            lay = QVBoxLayout(c)
            lay.setSpacing(6)
            if title:
                t = QLabel(title)
                t.setObjectName("FpSection")
                lay.addWidget(t)
            pl[tid].addWidget(c)
            return lay

        cv = hv
        self.mode = QComboBox()
        self.mode.addItem(tr("Phone nearby (same Wi-Fi or the phone's hotspot)"), "local")
        self.mode.addItem(tr("Phone anywhere (recommended)"), "bridge")
        self.mode.addItem(tr("Phone anywhere, through my own address (advanced)"), "own")
        mode = s.value(KEY + "mode", "local")
        if mode == "internet":
            mode = "bridge"
            s.setValue(KEY + "mode", mode)
        self.mode.setCurrentIndex(max(0, self.mode.findData(mode)))
        self.mode_label = QLabel(tr("Phone connection:"))
        self.mode_label.setBuddy(self.mode)
        cv.addWidget(self.mode_label)
        cv.addWidget(self.mode)
        from .tunnel import unprotect

        self.own = QFrame()
        ov = QVBoxLayout(self.own)
        ov.setContentsMargins(0, 0, 0, 0)
        self.own_token = QLineEdit(unprotect(s.value(KEY + "own-token", "")))
        self.own_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.own_token.setPlaceholderText(tr("Cloudflare tunnel token (you can paste the whole command)"))
        self.own_token.setToolTip(self.own_token.placeholderText())
        self.own_host = QLineEdit(s.value(KEY + "own-host", ""))
        self.own_host.setPlaceholderText(tr("Tunnel address, e.g. photos.mydomain.com"))
        self.own_host.setToolTip(self.own_host.placeholderText())
        how = QPushButton(tr("How do I get these?"))
        how.clicked.connect(self._own_help)
        ov.addWidget(self.own_token)
        ov.addWidget(self.own_host)
        ov.addWidget(how)
        cv.addWidget(self.own)
        from .drive_guide import DriveGuide

        self.drive_guide = None   # _refresh_guide may be asked for before the panel is whole
        guide = DriveGuide(self._guide_state, {
            "desktop": self._guide_desktop, "on": lambda: self.drive_box.setChecked(True),
            "roots": self._add_drive_root, "office": self._make_office_folder, "shared": self._show_office_folder,
            "bridge": self._guide_bridge}, self._guide_shared)
        cv.addWidget(guide)
        self.drive_box = QCheckBox(tr("Receive photos through Google Drive (this project)"))
        self.drive_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.drive_box.setToolTip(self.drive_box.text())
        self.drive_box.toggled.connect(self._on_drive_toggled)
        cv.addWidget(self.drive_box)
        self.drive_info = QFrame()
        div = QVBoxLayout(self.drive_info)
        div.setContentsMargins(18, 0, 0, 0)
        div.setSpacing(4)
        dirow = QHBoxLayout()
        self.drive_state = QLabel()
        self.drive_state.setObjectName("GpsHint")
        self.drive_state.setWordWrap(True)
        self.drive_setup_btn = QPushButton(tr("Drive folders…"))
        self.drive_setup_btn.setToolTip(tr("Google Drive folders on this computer"))
        self.drive_setup_btn.clicked.connect(self._open_drive_setup)
        dirow.addWidget(self.drive_state, 1)
        dirow.addWidget(self.drive_setup_btn, 0, Qt.AlignmentFlag.AlignTop)
        div.addLayout(dirow)
        self.drive_mode_note = QLabel(tr("Phones can send through Google Drive only with «Phone anywhere "
                                         "(recommended)». Photos already in the office's folder are still "
                                         "received."))
        self.drive_mode_note.setObjectName("GpsHint")
        self.drive_mode_note.setWordWrap(True)
        div.addWidget(self.drive_mode_note)
        self.drive_info.hide()
        cv.addWidget(self.drive_info)
        conn = card_in("setup", tr("Connection"))
        self.conn_card = conn.parentWidget()
        cv = conn
        self.new_code = QPushButton(tr("Replace QR code"))
        self.new_code.setToolTip(tr("Makes a new code. Phones that scanned the old one can no longer send to "
                                    "this computer."))
        self.new_code.clicked.connect(self._new_code)
        cv.addWidget(self.new_code)
        self.org_relay_btn = QPushButton(tr("My organization's relay server…"))
        self.org_relay_btn.setToolTip(tr("Deploy or clear your own organization relay on Cloudflare."))
        self.org_relay_btn.clicked.connect(self._open_org_relay)
        cv.addWidget(self.org_relay_btn)
        self.brand_btn = QPushButton(tr("Company name and logo…"))
        self.brand_btn.setToolTip(tr("Set your company name, welcome line, logo and accent colour for phones and reports."))
        self.brand_btn.clicked.connect(self._open_brand)
        cv = card_in("photos")
        self.mb_state = QLabel()
        self.mb_state.setObjectName("GpsHint")
        self.mb_state.setWordWrap(True)
        self.mb_state.hide()
        cv.addWidget(self.mb_state)
        self.qr_mode = QComboBox()
        self.qr_mode.addItem(tr("One QR code for all field members (each writes their name)"), "shared")
        self.qr_mode.addItem(tr("Separate QR code per field member (name verified, one code can be cancelled alone)"), "per_surveyor")
        init_qrm = read_surveyor_keys(self._folder()).get("qr_mode", s.value(KEY + "qr-mode", "shared"))
        self.qr_mode.setCurrentIndex(max(0, self.qr_mode.findData(init_qrm)))
        self.qr_mode.currentIndexChanged.connect(self._on_qr_mode_changed)
        cv.addWidget(self.qr_mode)
        qmrow = QHBoxLayout()
        self.surveyor_qr_btn = QPushButton(tr("Field member QR code…"))
        self.surveyor_qr_btn.setToolTip(tr("Create or show a personal QR code with a secret key for one field member."))
        self.surveyor_qr_btn.clicked.connect(self._surveyor_qr_dialog)
        self.shared_qr_btn = QPushButton(tr("Team QR code"))
        self.shared_qr_btn.setToolTip(tr("Show the shared team QR code."))
        self.shared_qr_btn.clicked.connect(self.show_shared_qr)
        qmrow.addWidget(self.surveyor_qr_btn, 1)
        qmrow.addWidget(self.shared_qr_btn)
        cv.addLayout(qmrow)
        dv = card_in("setup", tr("Google Drive"))
        self.drive_frame = dv.parentWidget()
        lbl = QLabel(tr("Google Drive folders on this computer"))
        lbl.setWordWrap(True)
        dv.addWidget(lbl)
        self.drive_list = QListWidget()
        self.drive_list.setMaximumHeight(54)
        dv.addWidget(self.drive_list)
        drow = QHBoxLayout()
        self.drive_add_btn = QPushButton(tr("Add…"))
        self.drive_add_btn.clicked.connect(self._add_drive_root)
        self.drive_remove_btn = QPushButton(tr("Remove"))
        self.drive_remove_btn.clicked.connect(self._remove_drive_root)
        drow.addWidget(self.drive_add_btn)
        drow.addWidget(self.drive_remove_btn)
        drow.addStretch(1)
        dv.addLayout(drow)
        self._office_path = None
        self.drive_share = QLabel()
        self.drive_share.setObjectName("GpsHint")
        self.drive_share.setWordWrap(True)
        self.drive_share.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.drive_share.hide()
        dv.addWidget(self.drive_share)
        orow = QHBoxLayout()
        self.drive_show_btn = QPushButton(tr("Show folder"))
        self.drive_show_btn.clicked.connect(self._show_office_folder)
        self.drive_copy_btn = QPushButton(tr("Copy name"))
        self.drive_copy_btn.clicked.connect(self._copy_office_name)
        self.drive_make_btn = QPushButton(tr("Create the office folder in Google Drive"))
        self.drive_make_btn.clicked.connect(self._make_office_folder)
        for b in (self.drive_show_btn, self.drive_copy_btn, self.drive_make_btn):
            b.hide()
            orow.addWidget(b)
        orow.addStretch(1)
        dv.addLayout(orow)
        clean_lbl = QLabel(tr("Once a photo is on this computer, its copy in the field member's Google Drive:"))
        clean_lbl.setWordWrap(True)
        dv.addWidget(clean_lbl)
        self.drive_clean_box = QComboBox()
        for key, text in (("keep", tr("is kept")),
                          ("manual", tr("goes to the bin when the field member taps “Free space”")),
                          ("auto", tr("goes to the bin at once"))):
            self.drive_clean_box.addItem(text, key)
        self.drive_clean_box.currentIndexChanged.connect(self._on_drive_clean_changed)
        dv.addWidget(self.drive_clean_box)
        self.key_backup_btn = QPushButton(tr("Back up keys…"))
        self.key_backup_btn.clicked.connect(self._backup_key)
        dv.addWidget(self.key_backup_btn)
        self.key_hint = QLabel()
        self.key_hint.setObjectName("GpsHint")
        self.key_hint.setWordWrap(True)
        dv.addWidget(self.key_hint)
        self.drive_guide = guide
        self.drive_frame.hide()
        phone = card_in("setup", tr("Phone options"))
        cv = phone
        cv.addWidget(QLabel(tr("Kinds of things to photograph (optional):")))
        self.kinds = QLineEdit(s.value(KEY + "kinds", ""))
        self.kinds.setPlaceholderText(tr("Example: light pole, manhole, valve"))
        self.kinds.setToolTip(tr("Write them with a comma between them. Each one becomes a button on the phone, and the "
                                 "one that was pressed is saved with the photo. It applies the next time you press «Start receiving photos»."))
        cv.addWidget(self.kinds)
        frow = QHBoxLayout()
        self.form_info = QLabel()
        self.form_info.setObjectName("GpsHint")
        self.form_btn = QPushButton(tr("Photo questions…"))
        self.form_btn.setToolTip(tr("Questions the phone asks with each photo: choices, numbers, yes / no, dates."))
        self.form_btn.clicked.connect(self._edit_form)
        self.jobs_btn = QPushButton(tr("Jobs and templates…"))
        self.jobs_btn.setToolTip(tr("Create and manage capture jobs and checklist templates sent to the phones."))
        self.jobs_btn.clicked.connect(self._open_jobs)
        self.tracking_btn = QPushButton(tr("Location tracking…"))
        self.tracking_btn.setToolTip(tr("Set tracking mode, work hours, and per-member or per-job tracking rules."))
        self.tracking_btn.clicked.connect(self._open_tracking)
        self.import_bundle_btn = QPushButton(tr("Import phone backup…"))
        self.import_bundle_btn.setToolTip(tr("Import a sealed backup bundle (.bfx) exported from a phone."))
        self.import_bundle_btn.clicked.connect(self._import_bundle_dialog)
        frow.addWidget(self.form_info, 1)
        cv.addLayout(frow)
        cv.addLayout(_grid([self.form_btn, self.jobs_btn, self.tracking_btn, self.import_bundle_btn,
                            self.brand_btn]))
        cv = card_in("setup", tr("Folders"))
        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        pick = QPushButton(tr("Change…"))
        pick.clicked.connect(self._pick_folder)
        show = QPushButton(tr("Open"))
        show.clicked.connect(self._open_folder)
        row.addWidget(self.folder, 1)
        row.addWidget(pick)
        row.addWidget(show)
        cv.addWidget(QLabel(tr("Photos are saved in")))
        cv.addLayout(row)
        self.folder_note = QLabel()
        self.folder_note.setObjectName("GpsHint")
        self.folder_note.setWordWrap(True)
        self.folder_note.hide()
        cv.addWidget(self.folder_note)
        mrow = QHBoxLayout()
        self.mirror_folder = QLineEdit()
        self.mirror_folder.setReadOnly(True)
        self.mirror_folder.setPlaceholderText(tr("Second copy folder on another disk or drive"))
        self.mirror_pick_btn = QPushButton(tr("Change…"))
        self.mirror_pick_btn.clicked.connect(self._pick_mirror_folder)
        self.mirror_clear_btn = QPushButton(tr("Stop second copy"))
        self.mirror_clear_btn.setToolTip(tr("Forget this folder. New photos are no longer copied to it; the copies already there stay."))
        self.mirror_clear_btn.clicked.connect(self._clear_mirror_folder)
        mrow.addWidget(self.mirror_folder, 1)
        mrow.addWidget(self.mirror_pick_btn)
        mrow.addWidget(self.mirror_clear_btn)
        cv.addWidget(QLabel(tr("Second copy folder (another volume)")))
        cv.addLayout(mrow)
        self.mirror_warn = QLabel()
        self.mirror_warn.setObjectName("GpsHint")
        self.mirror_warn.setWordWrap(True)
        self.mirror_warn.hide()
        cv.addWidget(self.mirror_warn)
        arow = QHBoxLayout()
        self.archive_root = QLineEdit()
        self.archive_root.setReadOnly(True)
        self.archive_pick_btn = QPushButton(tr("Change…"))
        self.archive_pick_btn.clicked.connect(self._pick_archive_root)
        self.archive_open_btn = QPushButton(tr("Open"))
        self.archive_open_btn.clicked.connect(self._open_archive_root)
        self.archive_root.setToolTip(tr("Where «Build job archive» puts each job: its photos sorted by section, the PDF report and an Excel index."))
        arow.addWidget(self.archive_root, 1)
        arow.addWidget(self.archive_pick_btn)
        arow.addWidget(self.archive_open_btn)
        cv.addWidget(QLabel(tr("Office archive folder")))
        cv.addLayout(arow)
        from .archive_drive import DriveArchiveBox

        self.drive_archive_box = DriveArchiveBox(self, self._folder())
        cv.addWidget(self.drive_archive_box)
        pv = phone
        prow = QVBoxLayout()
        prow.setSpacing(2)
        prow.addWidget(QLabel(tr("Improve photo position (several readings):")))
        self.gps_avg_box = QComboBox()
        for key, text in (("off", tr("No: one quick reading")), ("opt", tr("The field member chooses (Average button)")),
                          ("auto", tr("Automatic when standing still")), ("req", tr("Before every photo (the report notes a skip)"))):
            self.gps_avg_box.addItem(text, key)
        init_avg = str(s.value(KEY + "gps-avg", "opt") or "opt")
        avg_idx = self.gps_avg_box.findData(init_avg)
        self.gps_avg_box.setCurrentIndex(avg_idx if avg_idx >= 0 else self.gps_avg_box.findData("opt"))
        self.gps_avg_box.currentIndexChanged.connect(self._on_phone_options_changed)
        self.gps_avg_box.setToolTip(tr("How the phone fixes the position of a photo. With several readings it records them while it stays still and uses their average, which is steadier than one reading.\n- No: one reading per photo.\n- The field member chooses: the phone shows an Average button.\n- Automatic: when the phone has already been still for a few seconds, the average is used without asking.\n- Before every photo: the phone asks to hold still until the average is ready. The photo can still be taken at once, and the report notes it.\nThis is the default; a template or an item can set its own."))
        prow.addWidget(self.gps_avg_box, 1)
        pv.addLayout(prow)
        self.nav_maps_box = QCheckBox(tr("Allow opening an external maps app for directions"))
        self.nav_maps_box.setChecked(s.value(KEY + "nav-maps", True, type=bool))
        self.nav_maps_box.toggled.connect(self._on_phone_options_changed)
        pv.addWidget(self.nav_maps_box)
        erow = QHBoxLayout()
        erow.addWidget(QLabel(tr("Remind phones to send photos at:")))
        self.eod_spin = QSpinBox()
        self.eod_spin.setRange(0, 23)
        self.eod_spin.setSuffix(":00")
        self.eod_spin.setValue(int(s.value(KEY + "eod-hour", 18) or 18))
        self.eod_spin.valueChanged.connect(self._on_eod_hour_changed)
        self.eod_spin.setToolTip(tr("At this hour, a phone that still holds photos not yet safe on this computer shows a reminder to keep the page open or connect to Wi-Fi."))
        erow.addWidget(self.eod_spin)
        erow.addStretch(1)
        pv.addLayout(erow)
        # no-loss P3: the keys that keep the field work openable if this computer is lost
        cv = card_in("safety", tr("Photo encryption"))
        self.seal_off = QRadioButton(tr("Normal pictures, no encryption (recommended)"))
        self.seal_on = QRadioButton(tr("Encrypted pictures"))
        self._seal_group = QButtonGroup(self)
        self.seal_hint = QLabel()
        self.seal_hint.setObjectName("GpsHint")
        self.seal_hint.setWordWrap(True)
        for b in (self.seal_off, self.seal_on):
            self._seal_group.addButton(b)
            cv.addWidget(b)
        cv.addWidget(self.seal_hint)
        self.seal_card = self.seal_off.parentWidget()
        self._show_seal_choice()
        self.seal_off.toggled.connect(self._seal_chosen)
        cv = card_in("safety", tr("Keys and recipients"))
        self.keys_backup_btn = QPushButton(tr("Back up keys…"))
        self.keys_backup_btn.setToolTip(tr("One file, locked with a strong password, that brings this office back on "
                                           "a new computer with the same QR codes."))
        self.keys_backup_btn.clicked.connect(self._backup_key)
        self.key_restore_btn = QPushButton(tr("Restore keys from backup…"))
        self.key_restore_btn.setToolTip(tr("Brings back this office's keys from a file made with «Back up keys». Phones must scan the QR code again."))
        self.key_restore_btn.clicked.connect(self._restore_key)
        self.backup_pc_btn = QPushButton(tr("Backup computer…"))
        self.backup_pc_btn.setToolTip(tr("Another computer that can open the photos too."))
        self.backup_pc_btn.clicked.connect(self._backup_pc_dialog)
        self.emergency_btn = QPushButton(tr("Emergency key…"))
        self.emergency_btn.setToolTip(tr("A key split among 5 people: any 3 of them can open the photos."))
        self.emergency_btn.clicked.connect(self._emergency_dialog)
        self.recipients_btn = QPushButton(tr("Who can open the photos"))
        self.recipients_btn.setToolTip(tr("Who can open what the phones send."))
        self.recipients_btn.clicked.connect(self._recipients_dialog)
        self.health_btn = QPushButton(tr("Office safety check…"))
        self.health_btn.setToolTip(tr("Check keys, second copy, field member queues, account owners and print the emergency sheet."))
        self.health_btn.clicked.connect(self._open_system_health)
        cv.addLayout(_grid([self.keys_backup_btn, self.key_restore_btn, self.backup_pc_btn, self.emergency_btn,
                            self.recipients_btn, self.health_btn], 1))
        self.keys_hint = QLabel()
        self.keys_hint.setObjectName("GpsHint")
        self.keys_hint.setWordWrap(True)
        cv.addWidget(self.keys_hint)
        cv = hv
        self.start_btn = QPushButton(tr("Start receiving photos"))
        self.start_btn.setObjectName("GpsPrimary")
        self.start_btn.clicked.connect(self.toggle)
        cv.addWidget(self.start_btn)
        self.new_work_btn = QPushButton(tr("Start new work"))
        self.new_work_btn.clicked.connect(self._new_work)
        self._allow_new_work(True)
        cv.addWidget(self.new_work_btn)
        self.state = QLabel(tr("Not started"))
        self.state.setObjectName("GpsHint")
        self.state.setWordWrap(True)
        cv.addWidget(self.state)
        self.disk_note = QLabel()       # the disk took nothing: stays until there is room again
        self.disk_note.setObjectName("GpsHint")
        self.disk_note.setWordWrap(True)
        self.disk_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.disk_note.hide()
        cv.addWidget(self.disk_note)

        qr_card = QFrame()
        qr_card.setObjectName("GpsCard")
        qv = QVBoxLayout(qr_card)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.url = QLabel()
        self.url.setObjectName("GpsHint")
        self.url.setWordWrap(True)
        self.url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.url.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint = QLabel()
        self.hint.setObjectName("GpsHint")
        self.hint.setWordWrap(True)
        qv.addWidget(self.qr)
        qv.addWidget(self.url)
        # the QR code leaves this computer as a picture: saved, copied, or sent over WhatsApp
        self.qr_actions = QWidget()
        qa = QHBoxLayout(self.qr_actions)
        qa.setContentsMargins(0, 0, 0, 0)
        qa.setSpacing(6)
        self.qr_save_btn = QPushButton(tr("Save image"))
        self.qr_save_btn.setToolTip(tr("Save the QR code as a picture on this computer"))
        self.qr_save_btn.clicked.connect(self._qr_save)
        self.qr_copy_btn = QPushButton(tr("Copy image"))
        self.qr_copy_btn.setToolTip(tr("Copy the QR code picture, then paste it in any chat or document"))
        self.qr_copy_btn.clicked.connect(self._qr_copy)
        self.qr_wa_btn = QPushButton(tr("Share on WhatsApp"))
        self.qr_wa_btn.setToolTip(tr("Opens WhatsApp with the link written; the picture is copied - paste it "
                                     "in the chat if you want it too"))
        self.qr_wa_btn.clicked.connect(self._qr_whatsapp)
        try:
            from .. import icons
            from ..theme import TOKENS

            ic_col = self.plugin.theme.tokens().get("icon", TOKENS["light"]["icon"])
            for b, n in ((self.qr_save_btn, "device-floppy"), (self.qr_copy_btn, "copy"),
                         (self.qr_wa_btn, "brand-whatsapp")):
                if icons.exists(n):
                    b.setIcon(icons.icon(n, ic_col))
        except Exception:  # noqa: BLE001 - a missing icon never blocks the buttons
            pass
        for b in (self.qr_save_btn, self.qr_copy_btn, self.qr_wa_btn):
            qa.addWidget(b, 1)
        self.qr_actions.setVisible(False)
        self._qr_url = ""
        self._qr_who = ""
        qv.addWidget(self.qr_actions)
        qv.addWidget(self.hint)
        pl["photos"].addWidget(qr_card)

        last = QFrame()
        last.setObjectName("GpsCard")
        lv = QVBoxLayout(last)
        self.count = QLabel(tr("Photos received: {n}").format(n=0))
        self.count.setObjectName("GpsValue")
        self.thumb = QLabel()
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setMinimumHeight(40)
        self.last_info = QLabel()
        self.last_info.setObjectName("GpsHint")
        self.last_info.setWordWrap(True)
        lv.addWidget(self.count)
        lv.addWidget(self.thumb)
        lv.addWidget(self.last_info)
        self.place_btn = QPushButton(tr("Place this photo on the map (a sketch or a plan)"))
        self.place_btn.setToolTip(tr("Lays the selected photo (or the last one) over the map to fit it by hand or "
                                     "by pairs of points - for a sketch drawn on paper or a photographed plan."))
        self.place_btn.clicked.connect(self._place_photo)
        lv.addWidget(self.place_btn)
        pl["photos"].addWidget(last)

        team = QFrame()
        team.setObjectName("GpsCard")
        tv = QVBoxLayout(team)
        self.team_info = QLabel(tr("Field team: no phone yet"))
        self.team_info.setObjectName("GpsHint")
        self.team_info.setWordWrap(True)
        tv.addWidget(self.team_info)
        self.team_list = QTreeWidget()
        self.team_list.setRootIsDecorated(False)
        self.team_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.team_list.setHeaderLabels([
            tr("Name"), tr("State"), tr("Network type"), tr("Link quality"), tr("GPS accuracy"),
            tr("Battery"), tr("Arrives via"), tr("Photos today"), tr("Photos in total"),
            tr("Originals on the phone"), tr("Last seen"), tr("Tracking"), tr("Last position"),
        ])
        self.team_list.setToolTip(tr("Double-click a phone to see it on the map."))
        for col, text in (
            (3, tr("How quickly a message goes from the phone to this computer and back. Four bars: strong, good, weak, very weak.")),
            (4, tr("Average error, in metres, of the positions of this member's photos (smaller is better).")),
            (9, tr("Photos for which this computer received only the small preview. The full-size original is still on the phone and arrives when it reaches Wi-Fi or this computer.")),
            (12, tr("How long ago the last position of this phone arrived on this computer."))):
            self.team_list.headerItem().setToolTip(col, text)
        self.team_list.itemDoubleClicked.connect(self._go_to_phone)
        self.team_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.team_list.customContextMenuRequested.connect(self._team_menu)
        self.team_list.setMinimumHeight(140)
        self.team_list.itemSelectionChanged.connect(self._update_member_box)
        self.team_list.hide()
        tv.addWidget(self.team_list, 100)
        srow1 = QHBoxLayout()
        self.filter_surveyor_btn = QPushButton(tr("Show only this member's photos"))
        self.filter_surveyor_btn.clicked.connect(self._filter_selected_surveyor)
        self.show_all_btn = QPushButton(tr("Show all photos"))
        self.show_all_btn.clicked.connect(self.show_all_photos)
        self.zoom_surveyor_btn = QPushButton(tr("Zoom to this member's photos"))
        self.zoom_surveyor_btn.clicked.connect(self._zoom_selected_surveyor)
        self.today_btn = QPushButton(tr("Only today's photos"))
        self.today_btn.setCheckable(True)
        self.today_btn.clicked.connect(self._toggle_today_filter)
        srow2 = QHBoxLayout()
        self.export_surveyor_btn = QPushButton(tr("Export this member's photos…"))
        self.export_surveyor_btn.clicked.connect(self._export_selected_surveyor)
        self.unify_name_btn = QPushButton(tr("Merge name spellings…"))
        self.unify_name_btn.clicked.connect(self._unify_selected_surveyor)
        self.block_dev_btn = QPushButton(tr("Block device…"))
        self.block_dev_btn.clicked.connect(self._block_selected_device)
        self.report_btn = QPushButton(tr("Daily report…"))
        self.report_btn.clicked.connect(self._save_daily_report_dialog)
        self.member_box = QFrame()
        mv = QVBoxLayout(self.member_box)
        mv.setContentsMargins(0, 4, 0, 4)
        self.member_title = QLabel()
        self.member_title.setObjectName("FpSection")
        mv.addWidget(self.member_title)
        mv.addLayout(_grid([self.filter_surveyor_btn, self.zoom_surveyor_btn, self.export_surveyor_btn,
                            self.unify_name_btn, self.block_dev_btn]))
        self.member_box.hide()
        tv.addWidget(self.member_box)
        tv.addLayout(_grid([self.today_btn, self.show_all_btn, self.report_btn]))
        self._team_tick = QTimer(self)
        self._team_tick.setInterval(5000)
        self._team_tick.timeout.connect(self._show_team)
        grow = QHBoxLayout()
        self.guide_btn = QPushButton(tr("Guide the phones to the selection"))
        self.guide_btn.setToolTip(tr("The selected features of the current layer go to every phone: points to reach, "
                                     "lines and boundaries to walk. The phone shows them with its own position, the "
                                     "distance and the direction."))
        self.guide_btn.clicked.connect(self._send_guide)
        self.guide_clear = QPushButton(tr("Stop guiding"))
        self.guide_clear.clicked.connect(lambda: self._set_guide([], tr("The phones' guide is cleared.")))
        grow.addWidget(self.guide_btn, 1)
        grow.addWidget(self.guide_clear)
        tv.addLayout(grow)
        tv.addStretch(1)  # no phone yet (list hidden): the spare space goes below the buttons
        pl["team"].addWidget(team, 1)
        for tid in TAB_IDS:
            if tid != "team":
                pl[tid].addStretch(1)
        self.setWidget(root)
        self.setMinimumWidth(340)
        guard = self._wheel_guard = _WheelGuard(self)
        for w in root.findChildren(QComboBox) + root.findChildren(QSpinBox):
            w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            w.installEventFilter(guard)
        for c in (self.mode, self.qr_mode, self.gps_avg_box, self.drive_clean_box):
            self._fit_combo(c)
        for c in (self.drive_archive_box.fmt, self.drive_archive_box.level):   # side by side: each a little narrower
            self._fit_combo(c)
            c.setMinimumContentsLength(9)
        want = str(s.value(KEY + "tab", "photos") or "photos")
        self.tabs.setCurrentIndex(TAB_IDS.index(want) if want in TAB_IDS else 0)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.mode.currentIndexChanged.connect(self._show_hint)
        self._show_hint()
        self._show_form()
        self.mirror_folder.setText(self._mirror_folder())
        self.after_folder_change()
        self._sync_drive()
        self._show_keys_state()

    def refresh_theme(self):
        from ..widgets import rtl_labels

        rtl_labels(self)
        from ..tracking import panel_qss

        t = self.plugin.theme.tokens()
        self.widget().setStyleSheet(panel_qss(t) + _fp_qss(t))
        try:
            from .. import icons
            from ..theme import TOKENS

            ic_col = t.get("icon", TOKENS["light"]["icon"])
            for b, n in ((self.qr_save_btn, "device-floppy"), (self.qr_copy_btn, "copy"),
                         (self.qr_wa_btn, "brand-whatsapp")):
                if icons.exists(n):
                    b.setIcon(icons.icon(n, ic_col))
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _fit_combo(combo):
        """Long choices: the box keeps a sensible width and the list opens wide enough to read them."""
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(14)
        fm = combo.fontMetrics()
        widest = max((fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0)
        combo.view().setMinimumWidth(widest + 40)
        combo.setToolTip(combo.currentText())
        combo.currentIndexChanged.connect(lambda _i, c=combo: c.setToolTip(c.currentText()))

    def _on_tab_changed(self, i):
        if 0 <= i < len(TAB_IDS):
            QgsSettings().setValue(KEY + "tab", TAB_IDS[i])

    def show_tab(self, name):
        if name in TAB_IDS:
            self.tabs.setCurrentIndex(TAB_IDS.index(name))

    def _update_member_box(self):
        items = self.team_list.selectedItems()
        if not items:
            self.member_box.hide()
            return
        if len(items) == 1:
            self.member_title.setText(safe_shown(tr("Field member: {name}").format(name=items[0].text(0))))
        else:
            self.member_title.setText(tr("{n} field members selected").format(n=len(items)))
        self.member_box.show()

    def _folder(self):
        return folders.folder_for()

    def after_folder_change(self):
        """Another folder is in use (chosen, new work, another project): show it, with its team."""
        running = self.server is not None
        self.folder.setText(self._active_folder())
        self.folder.setToolTip(self._active_folder())
        own = folders.own_folder()
        text = tr("This project has its own photo folder") if own else ""
        if running and os.path.normcase(self._folder()) != os.path.normcase(self._active_folder()):
            text = tr("Photos keep going to {folder} until receiving is stopped").format(
                folder=f"\u2066{self._active_folder()}\u2069")
        self.folder_note.setText(text)
        self.folder_note.setVisible(bool(text))
        self.archive_root.setText(self._archive_root())
        self._update_mirror_warning()
        if not running:
            self._photo_records = {}
            self._show_team()

    def _mirror_folder(self):
        return str(QgsSettings().value(KEY + "mirror-folder", "") or "").strip()

    def set_mirror_folder(self, path, allow_same_volume=False):
        from .copies import different_volume

        p = str(path or "").strip()
        if p and not allow_same_volume and not different_volume(self._folder(), p):
            self.mirror_warn.setText(tr("Choose a folder on a different volume or disk from the main photo folder."))
            self.mirror_warn.show()
            return False
        QgsSettings().setValue(KEY + "mirror-folder", p)
        self.mirror_folder.setText(p)
        self._update_mirror_warning()
        if self.server is not None and hasattr(self.server, "store"):
            self.server.store.set_mirror_folder(p, sync=False)
        self._sync_second_copy()
        return True

    def _sync_second_copy(self):
        """Copy to the second folder, on a thread, what it does not have yet: photos taken in before it was chosen or
        while it was away, and the day tracks. Works with receiving on or off."""
        from .copies import CopyLedger, MirrorSync
        from .server import read_log
        from .shift_tracks import keep_days

        old = getattr(self, "_mirror_job", None)
        if old is not None:
            old.cancel.set()
        self._mirror_job = None
        self._tracks_copied = time.monotonic()
        mirror = self._mirror_folder()
        if not mirror:
            return None
        try:
            if self.server is not None:
                ledger = self.server.store.ledger
                with self.server.store.lock:
                    records = list(self.server.store.records.values())
                folder = self.server.store.folder
            else:
                folder = self._active_folder()
                records = read_log(folder)
                if not records and not os.path.isdir(os.path.join(folder, "tracks")):
                    return None
                ledger = CopyLedger(folder, mirror_folder=mirror)
            job = self._mirror_job = MirrorSync(ledger, records, keep_days(folder))
        except OSError as e:
            self.mirror_warn.setText(tr("It could not be done: {e}").format(e=e))
            self.mirror_warn.show()
            return None
        job.start()
        self._watch_second_copy()
        return job

    def _watch_second_copy(self):
        job = getattr(self, "_mirror_job", None)
        self._update_mirror_warning()
        if job is not None and job.is_alive():
            QTimer.singleShot(500, self._watch_second_copy)

    def _one_copy_only(self):
        """How many photos this computer holds once and only once: the phones keep those."""
        if self.server is None:
            return 0
        store = self.server.store
        with store.lock:
            ids = [r["id"] for r in store.records.values() if not r.get("preview")]
        return sum(1 for i in ids if store.ledger.count(i) < 2)

    def _update_mirror_warning(self):
        from .copies import different_volume

        mf = self._mirror_folder()
        job = getattr(self, "_mirror_job", None)
        text = ""
        if not mf:
            text = tr("No second copy folder is set. Set one on another disk so every photo has 2 copies.")
            held = self._one_copy_only()
            if held:
                text += " " + tr("Photos with one copy only, which the phones therefore keep: {n}.").format(n=held)
        elif job is not None and job.is_alive():
            if job.total:
                text = tr("Copying the earlier photos to the second copy folder: {done} of {total}.").format(
                    done=job.done, total=job.total)
        elif job is not None and (job.failed or job.track_failed):
            text = tr("Files that could not be copied to the second copy folder: {n}. Check that it is connected and "
                      "has free space, then choose it again.").format(n=job.failed + job.track_failed)
        elif not different_volume(self._folder(), mf):
            text = tr("The second copy folder is on the same volume as the main photo folder.")
        self.mirror_warn.setText(text)
        self.mirror_warn.setVisible(bool(text))

    def _pick_mirror_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("Second copy folder (another volume)"),
                                             self._mirror_folder() or self._folder())
        if d:
            self.set_mirror_folder(d)

    def _clear_mirror_folder(self):
        self.set_mirror_folder("")

    def _archive_root(self):
        from .archive import get_archive_root

        return get_archive_root(self._folder())

    def set_archive_root(self, path):
        from .archive import set_archive_root

        set_archive_root(path)
        self.archive_root.setText(self._archive_root())
        return self._archive_root()

    def _pick_archive_root(self):
        d = QFileDialog.getExistingDirectory(self, tr("Office archive folder"), self._archive_root())
        if d:
            self.set_archive_root(d)

    def _open_archive_root(self):
        folder = self._archive_root()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self._say(tr("It could not be done: {e}").format(e=e), "warn")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def eod_hour(self):
        return int(self.eod_spin.value())

    def _on_eod_hour_changed(self, val):
        h = int(val)
        QgsSettings().setValue(KEY + "eod-hour", h)
        if self.server is not None:
            self.server.eod_hour = h

    def phone_options(self):
        avg = self.gps_avg_box.currentData()
        if avg not in ("off", "opt", "auto", "req"):
            avg = "opt"
        return {
            "gps": {"avg": avg, "n": 10, "t": 20},
            "nav": bool(self.nav_maps_box.isChecked()),
        }

    def _publish_options(self):
        if self.server is not None:
            self.server.set_options(self.phone_options())

    def _on_phone_options_changed(self, *_a):
        opts = self.phone_options()
        s = QgsSettings()
        s.setValue(KEY + "gps-avg", opts["gps"]["avg"])
        s.setValue(KEY + "nav-maps", opts["nav"])
        self._publish_options()

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("Folder for the field photos"), self._folder())
        if d:
            folders.set_folder(d)
            self.after_folder_change()

    def form(self):
        from .server import clean_form

        try:
            return clean_form(json.loads(QgsSettings().value(KEY + "form", "") or "[]"))
        except ValueError:
            return []

    def _show_form(self):
        n = len(self.form())
        self.form_info.setText(tr("Photo questions: {n}").format(n=n) if n else tr("No questions - photo, kind and note only"))

    def _edit_form(self):
        from .form_dialog import FormDialog

        d = FormDialog(self.form(), self)
        if d.exec():
            QgsSettings().setValue(KEY + "form", json.dumps(d.form, ensure_ascii=False))
            self._show_form()
            if self.server is not None:
                self._say(tr("The form is saved. Press Stop, then «Start receiving photos», to send it to the phone."), "ok")

    def _publish_capture(self):
        from .capture import MAX_CAP
        from .capture_jobs import JobStore

        if self.server is None:
            return
        try:
            payload = JobStore(self._active_folder()).payload()
        except ValueError:
            message = tr("Too many open jobs to send to the phones (exceeds {kb} KB). Close finished jobs first.").format(
                kb=MAX_CAP // 1000
            )
            self.server.set_capture(None)
            if self.iface is not None:
                from ..version import APP_NAME

                self.iface.messageBar().pushWarning(APP_NAME, bar_text(message))
            return
        if payload:
            self.server.set_capture(payload)

    def _open_jobs(self):
        from .capture_jobs import JobStore, JobsDialog

        store = JobStore(self._active_folder())
        dlg = JobsDialog(store, server=self.server, iface=self.iface,
                         records=self._all_photo_records(from_disk=True), parent=self)
        self._jobs_dlg = dlg
        try:
            dlg.exec()
        finally:
            self._jobs_dlg = None

    def _open_tracking(self):
        from .tracking_dialog import open_tracking_dialog

        return open_tracking_dialog(self)

    def import_bundle_files(self, paths):
        """Import one or more sealed `.bfx` bundle files into the active PhotoStore and update the map layer."""
        from . import bundle, export_manifest
        from .handover import HandoverKey
        from .server import PhotoStore

        if isinstance(paths, str):
            paths = [paths]
        store = self.server.store if self.server is not None else PhotoStore(
            self._active_folder(), self.form(), mirror_folder=self._mirror_folder()
        )
        hk = self.server.handover if self.server is not None else HandoverKey(self._cert_folder())
        if self.server is None:
            from . import bridge, plain

            pas = plain.remember(self._cert_folder(), bridge.load_key(QgsSettings()))
            hk.plain_auths, hk.plain_codes = lambda: pas, lambda: plain.codes(read_surveyor_keys(store.folder))
        total = imported = skipped = unseal_failed = damaged = unverified = 0
        refused = []
        new_records = []
        failed_files = []
        set_ids = []        # the export sets whose manifest this import read (a set is often several files)
        sets_unverified = 0
        # each file on its own: a broken second file must not hide what the first one already imported
        for p in paths or ():
            try:
                res = bundle.import_bundle(p, store, hk)
            except (bundle.BfxError, OSError, ValueError) as e:
                failed_files.append((os.path.basename(str(p)), str(e)))
                continue
            total += res["total"]
            imported += res["imported"]
            skipped += res["skipped"]
            unseal_failed += int(res.get("unseal_failed") or 0)
            damaged += int(res.get("damaged") or 0)
            unverified += int(res.get("unverified") or 0)
            refused.extend(res["refused"])
            new_records.extend(res["records"])
            for s in res.get("sets") or ():
                if s.get("unverified"):
                    sets_unverified += 1
                elif s.get("set") and s["set"] not in set_ids:
                    set_ids.append(s["set"])
        if new_records:
            self._on_photos(new_records)
        if imported or new_records:
            self._refresh_jobs_views()
            self._show_team(include_disk=True)
        # asked once all the files are in, so a set that came as three files is counted as one
        sets = export_manifest.status(store, store.folder, set_ids) if set_ids else []
        return {
            "sets": sets,
            "sets_unverified": sets_unverified,
            "total": total,
            "imported": imported,
            "skipped": skipped,
            "unseal_failed": unseal_failed,
            "damaged": damaged,
            "unverified": unverified,
            "refused": refused,
            "records": new_records,
            "failed_files": failed_files,
        }

    def _import_bundle_dialog(self):
        from . import bundle

        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Import phone backup…"), self._active_folder(),
            tr("Biruni sealed bundle (*.bfx);;All files (*)"),
        )
        if not paths:
            return
        try:
            res = self.import_bundle_files(paths)
        except (bundle.BfxError, OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Import phone backup…"), tr("The bundle could not be imported: {e}").format(e=e))
            return
        msg = tr("Imported {n} items from bundle ({s} already present).").format(
            n=res["imported"], s=res["skipped"]
        )
        notes = []
        unseal_n = int(res.get("unseal_failed") or 0)
        if unseal_n > 0:
            notes.append(tr("{n} items could not be opened with this office's keys").format(n=unseal_n))
        damaged_n = int(res.get("damaged") or 0)
        if damaged_n > 0:
            notes.append(tr("{n} items were changed or damaged after sealing and were not imported").format(n=damaged_n))
        unver_n = int(res.get("unverified") or 0)
        if unver_n > 0:
            notes.append(tr("{n} items: sender not verified").format(n=unver_n))
        other_n = len(res.get("refused") or ()) - unseal_n - damaged_n
        if other_n > 0:
            notes.append(tr("{n} items were refused").format(n=other_n))
        # what the phone said about the set it exported: which files are still missing, what it could not read
        for s in res.get("sets") or ():
            msg += " " + tr("Export set from {dev}: {p} of {n} file(s) imported; {k} of {m} items are now at the office.").format(
                dev=s.get("by") or s.get("dev") or "", p=len(s.get("seen") or ()), n=s.get("parts") or 0,
                k=s.get("here") or 0, m=s.get("items") or 0)
            if s.get("missing"):
                notes.append(tr("Still missing: part(s) {list}.").format(list=", ".join(str(p) for p in s["missing"])))
            if s.get("left"):
                notes.append(tr("{x} item(s) could not be read on the phone and are not in the file.").format(x=s["left"]))
        if int(res.get("sets_unverified") or 0) > 0:
            notes.append(tr("The set list could not be verified."))
        for name, err in res.get("failed_files") or ():
            notes.append(tr("The bundle could not be imported: {e}").format(e=f"{name}: {err}"))
        if notes:
            details = [f"{i}: {why}" for i, why in (res.get("refused") or ())[:8]]
            QMessageBox.warning(self, tr("Import phone backup…"), safe_shown("\n".join([msg] + notes + details)))
            msg = f"{msg} " + " ".join(notes)
        self._say(msg, "warn" if notes else "ok", 10 if notes else 6)

    def _refresh_jobs_views(self):
        from qgis.PyQt import sip

        recs = self._all_photo_records(from_disk=True)
        if self._jobs_dlg is not None and not sip.isdeleted(self._jobs_dlg):
            self._jobs_dlg.set_records(recs)
        if self._progress_dlg is not None and not sip.isdeleted(self._progress_dlg):
            self._progress_dlg.set_records(recs)

    def _status(self, text, problem=False):
        """The session's status line: the only writer of self.state."""
        self._status_problem = problem
        self.state.setText(text)

    def _say(self, text, level="info", secs=6):
        """The answer to a button: shown above the map for a few seconds, then gone (the status line stays about
        the session)."""
        from ..version import APP_NAME

        bar = self.iface.messageBar()
        lv = {"ok": Qgis.MessageLevel.Success, "warn": Qgis.MessageLevel.Warning,
              "warning": Qgis.MessageLevel.Warning}.get(level, Qgis.MessageLevel.Info)
        bar.pushWidget(bar.createMessage(APP_NAME, bar_text(text)), lv, secs)

    def _show_drive_ui(self, on):
        self.drive_frame.setVisible(on)
        self.drive_info.setVisible(on)
        self.drive_mode_note.setVisible(on and self.mode.currentData() != "bridge")

    # ---- the guide to Google Drive (drive_guide.py) --------------------------------------------------------
    def _room_tag(self):
        from . import bridge, drive

        k = bridge.load_key(QgsSettings())
        return drive.room_tag(k) if k else ""

    def _guide_state(self):
        from . import drive, drive_guide

        roots, office = self._drive_roots(), getattr(self, "_office_path", None)
        office = office if office and os.path.isdir(office) else None
        return {"desktop": drive.desktop_found(roots), "on": self.drive_enabled(), "roots": bool(roots),
                "office": bool(office), "shared": bool(office) and drive_guide.is_shared(office, self._room_tag()),
                "bridge": self.mode.currentData() == "bridge"}

    def _guide_desktop(self):
        from .drive_guide import open_download

        open_download()

    def _guide_shared(self):
        from .drive_guide import set_shared

        set_shared(self._room_tag())

    def _guide_bridge(self):
        if self.server is not None:
            self._say(tr("Stop receiving photos first, then change the phone connection."), "warn")
            return
        self.mode.setCurrentIndex(self.mode.findData("bridge"))

    def _refresh_guide(self):
        if getattr(self, "drive_guide", None) is not None:
            self.drive_guide.refresh()

    def _tell_drive(self):
        """Phones hear over the authenticated line whether this project takes photos through Google Drive."""
        if self.server is not None:
            self.server.drive_on = bool(self.drive_enabled() and self._drive_roots())
        self._refresh_guide()

    def _open_drive_setup(self):
        self.show_tab("setup")
        self.pages["setup"].ensureWidgetVisible(self.drive_frame)

    def _show_hint(self):
        self._refresh_guide()
        self.own.setVisible(self.mode.currentData() == "own")
        self.conn_card.setVisible(self.mode.currentData() == "bridge")
        self.new_code.setVisible(self.mode.currentData() == "bridge")
        self.org_relay_btn.setVisible(self.mode.currentData() == "bridge")
        if self.mode.currentData() == "bridge":
            self.hint.setText(tr("Works wherever the phone has mobile data, with nothing to download or set up. "
                                 "The phone and this computer find each other through public relays, encrypted, "
                                 "then the photos go directly from the phone to this computer - they are not kept "
                                 "anywhere on the way. The code stays the same, so the phone can keep the page as a "
                                 "bookmark. A few mobile networks block direct links: then use another way."))
        elif self.mode.currentData() == "own":
            self.hint.setText(tr("Your own tunnel in your Cloudflare account: the same address every time, so the "
                                 "phone can keep it as a bookmark. Made once, in about ten minutes, and it needs a "
                                 "domain of your own. The photos only pass through it and are saved on this "
                                 "computer only."))
        else:
            self.hint.setText(tr("The phone and this computer must be on the same Wi-Fi, or the computer connected to "
                                 "the phone's hotspot. Nothing leaves your network. The first time the phone warns "
                                 "that the connection is not private: choose Advanced, then Continue."))
        self._show_drive_ui(self.drive_box.isChecked())
        self.mode_label.setToolTip(self.hint.text())
        if self._status_problem and self.server is None:
            self._status(tr("Not started"))

    def _new_code(self):
        from .bridge import load_key

        if self.server is not None:
            return
        from . import new_work

        extra = (tr("Photos still waiting in Google Drive under the old code will not be received.")
                 if self.drive_enabled() else "")
        shared = self._office_folder_now()      # under the old code: replacing the code does not end its sharing
        dlg = new_work.ReplaceCodeDialog(self.plugin, self._get_presence().rows(), extra, self)
        dlg.exec()
        if dlg.choice in ("new", "same") and shared:
            self._remind_unshare(folder=shared)
        if dlg.choice == "new":
            new_work.start(self, new_code=True)
        elif dlg.choice == "same":
            load_key(QgsSettings(), fresh=True)
            self._say(tr("A new code is made. Press «Start receiving photos» to show it."), "ok")

    def _new_work(self):
        from . import new_work

        new_work.start(self)

    def _allow_new_work(self, on):
        self.new_work_btn.setEnabled(on)
        self.new_work_btn.setToolTip(tr("A new photo folder and a new layer for this project. The old ones stay as they "
                                        "are.") if on else tr("Stop receiving first"))

    def _own_help(self):
        from .server import PHOTO_PORT

        steps = [tr("Make a free account at dash.cloudflare.com and add your domain to it (Cloudflare guides you)."),
                 tr("Open Zero Trust, then Networks, then Tunnels, and create a tunnel of the Cloudflared kind. "
                    "Name it Biruni, for example."),
                 tr("Cloudflare shows a command with a long token to install the connector. Do not run it: copy it "
                    "and paste it here in the token box."),
                 tr("Go on to the public hostname (application route): choose a name such as photos and your "
                    "domain. Service type HTTPS, URL localhost:{p}.").format(p=PHOTO_PORT),
                 tr("In its TLS settings turn on \"No TLS Verify\", then save."),
                 tr("Write the address (for example photos.mydomain.com) here and press «Start receiving photos». That is all - "
                    "next time just press «Start receiving photos».")]
        box = QMessageBox(self)
        box.setWindowTitle(tr("My own Cloudflare tunnel"))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText("<ol>" + "".join(f"<li style='margin-bottom:6px'>{x}</li>" for x in steps) + "</ol>"
                    "<p><a href='https://dash.cloudflare.com'>dash.cloudflare.com</a></p>")
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.exec()

    # ---- start / stop --------------------------------------------------------
    def toggle(self):
        from . import resume

        if self.server is not None or self._downloading is not None:
            self.stop()
            resume.remember(False)
        else:
            self.start()
            if self.server is not None:   # left running, it starts again with the project
                resume.remember(True, self.mode.currentData())

    def start(self):
        from ..gps.source import local_addresses
        from ..vendor import ensure_vendor
        from .server import PHOTO_PORT, PhotoServer, all_phone_texts, read_log

        ensure_vendor()  # certificate and QR code libraries
        s = QgsSettings()
        mode = self.mode.currentData()
        self._own = None
        # receiving goes on when another project is opened: "What is shared now" names the one it belongs to
        self.started_for = QgsProject.instance().absoluteFilePath()
        if mode == "own":
            from . import tunnel

            token, host = tunnel.token_from(self.own_token.text()), tunnel.host_from(self.own_host.text())
            if token is None:
                self._status(tr("The tunnel token is not right. Copy the command Cloudflare shows again and "
                        "paste it."), problem=True)
                return
            if host is None:
                self._status(tr("Write the tunnel's address, for example photos.mydomain.com."), problem=True)
                return
            self.own_token.setText(token)
            self.own_host.setText(host)
            s.setValue(KEY + "own-token", tunnel.protect(token))
            s.setValue(KEY + "own-host", host)
            self._own = (token, host)
        s.setValue(KEY + "mode", mode)
        s.setValue(KEY + "kinds", self.kinds.text())
        folder = self._folder()
        form = self.form()
        try:
            self.layer = open_layer(folder)
            records = read_log(folder)
            for r in records:       # answers that came while this form was not known here
                known_answers(form, r)
            self._photo_records = {r["id"]: r for r in records}
            form_columns(self.layer, form, records)
            add_records(self.layer, records)  # photos saved while the map was not updated
        except OSError as e:
            self._status(tr("It could not be done: {e}").format(e=e), problem=True)
            return
        texts = all_phone_texts()
        kinds = [k for k in self.kinds.text().replace("،", ",").split(",") if k.strip()]
        cert_folder = self._cert_folder()
        bridged = mode == "bridge"  # then only the hidden receiver on this PC talks to the server
        self._default_seal_choice()
        try:
            self.server = PhotoServer(folder, cert_folder, texts, lang(), kinds, PHOTO_PORT,
                                      ["127.0.0.1"] if bridged else local_addresses(),
                                      bind="127.0.0.1" if bridged else "0.0.0.0", form=form,
                                      mirror_folder=self._mirror_folder(), eod_hour=self.eod_hour())
            self.server.keep_journal()       # positions are on the disk before a phone is told they are here
            from . import bridge as _bridge

            self.server.set_plain_auth(_bridge.load_key(QgsSettings()), local=not bridged)
            self.server.drive_clean = self.drive_clean()
            self._tell_drive()
            self._publish_capture()
            self._publish_options()
        except OSError as e:
            self._status(tr("Port {p} is busy ({e}).").format(p=PHOTO_PORT, e=e), problem=True)
            return
        self.received = 0
        self.count.setText(tr("Photos received: {n}").format(n=0))
        self.start_btn.setText(tr("Stop receiving photos"))
        self.show_tab("photos")
        self.mode.setEnabled(False)
        self.own.setEnabled(False)
        self.new_code.setEnabled(False)
        self._allow_new_work(False)
        self._poll_since = time.time()
        self._poll.start()
        self._start_drive()
        if bridged:
            self._start_bridge()
            self._start_mailbox()
        elif mode == "own":
            self._start_tunnel()
        else:
            ips = local_addresses()
            if not ips:
                self._status(tr("No network found. Connect this computer to the Wi-Fi or the phone's hotspot."))
            else:
                self._base_qr_url = self.server.url(ips[0])
                self._base_qr_tip = "\n".join(self.server.url(ip) for ip in ips)
                try:   # the certificate's fingerprint, to compare with what the phone's warning shows (optional)
                    from ..gps import browser as _gb

                    fpf = getattr(_gb, "cert_fingerprint", None)
                    fp = fpf(self.server.cert) if callable(fpf) else ""
                    if fp:
                        self._base_qr_tip += "\n" + tr("Certificate SHA-256: {f}").format(f=fp)
                except Exception:  # noqa: BLE001 - only a hint
                    pass
                self._show_qr(self._base_qr_url, self._base_qr_tip)
                self._status(tr("Scan the code with the phone's camera."))
        self.set_qr_mode(self.qr_mode.currentData() or "shared")
        lost = int(getattr(self.server.store, "secrets_lost", 0) or 0)
        if lost and not getattr(self, "_told_secrets_lost", False):
            self._told_secrets_lost = True   # once: the personal QR codes came from another computer or user
            self._say(tr("The personal QR codes of {n} field members cannot be read on this computer (the list came "
                         "from another computer). Issue new ones in the team list.").format(n=lost), "warn", 15)
        self.plugin.activity.log("field_photos", "started", mode, mode, 1)
        self._nag_keys_once()
        self._offer_second_copy()
        self._sync_second_copy()
        self._offer_indoor()
        self._offer_plain()

    def _offer_second_copy(self):
        """Once, at the first start with no second copy: without one the phones never free a photo."""
        s = QgsSettings()
        if self._mirror_folder() or s.value(KEY + "second-copy-asked", ""):
            return
        s.setValue(KEY + "second-copy-asked", "1")
        from ..version import APP_NAME

        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, tr(
            "Choose a second copy folder on another disk. Until a photo has 2 copies, the phone keeps it and fills "
            "up."))
        btn = QPushButton(tr("Choose the folder…"))
        btn.clicked.connect(self._pick_mirror_folder)
        item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)

    # ---- photo encryption: the office's choice (plain.py, recipients.set_plain) ---------------------------------
    def _show_seal_choice(self):
        from . import recipients

        on = recipients.is_plain(self._cert_folder())
        for b, v in ((self.seal_off, on), (self.seal_on, not on)):
            b.blockSignals(True)
            b.setChecked(v)
            b.blockSignals(False)
        what = (tr("Photos arrive and are kept as normal picture files. Anyone who can open the office's Google Drive "
                   "folder can see them, and nothing depends on a key.") if on else
                tr("Each photo is locked on the phone; only this computer and the computers you add can open it. If the "
                   "keys are lost without a backup, photos still on their way cannot be opened."))
        self.seal_hint.setText(what + " " + tr(
            "This applies to photos taken from now on, as soon as each phone hears from this computer. Photos already "
            "waiting on a phone or in Google Drive stay as they are and still arrive."))

    def _seal_chosen(self, plain_on):
        from . import plain, recipients

        s = QgsSettings()
        try:
            recipients.set_plain(self._cert_folder(), bool(plain_on))
        except OSError as e:
            self._say(tr("It could not be done: {e}").format(e=e), "warn", 12)
            self._show_seal_choice()
            return
        s.setValue(PLAIN_TOLD, "1")
        if plain_on:   # encrypted photos may still be on their way: the keys keep mattering for a while
            s.setValue(plain.LAST_SEALED, str(int(time.time())))
        if self.server is not None:
            self.server.refresh_recipients()
        self._show_seal_choice()
        self._show_keys_state()

    def _default_seal_choice(self):
        """A new office starts with normal pictures. One that already works keeps encrypting until it chooses."""
        from . import recipients

        cert = self._cert_folder()
        try:
            if recipients.load(cert)["seq"]:
                return
            from ..health import checks
            from ..health.dialog import make_ctx

            if checks.office_in_use(make_ctx()):
                return
            recipients.set_plain(cert, True, auto=True)
        except Exception as e:  # noqa: BLE001 - no default written: photos stay encrypted, as before
            self.plugin.activity.log("field_photos", "plain-default", "failed", str(e), 0)
            return
        self._show_seal_choice()
        self._show_keys_state()

    def _offer_plain(self):
        """Once, for an office that encrypts since before there was a choice."""
        from . import recipients

        s = QgsSettings()
        if s.value(PLAIN_TOLD, "") or recipients.is_plain(self._cert_folder()):
            return
        s.setValue(PLAIN_TOLD, "1")
        from ..version import APP_NAME

        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, tr(
            "New: photos can now be sent as normal pictures, without encryption (recommended). This office still "
            "encrypts its photos; nothing changed."))
        btn = QPushButton(tr("Choose…"))
        btn.clicked.connect(self._open_seal_choice)
        item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 0)

    def _open_seal_choice(self):
        self.show()
        self.raise_()
        self.show_tab("safety")
        self.pages["safety"].ensureWidgetVisible(self.seal_card)

    def _keep_last_sealed(self):
        from . import plain

        at = self.server.handover.last_sealed if self.server is not None else 0
        if at and at - getattr(self, "_sealed_kept", 0) > 3600:
            self._sealed_kept = at
            QgsSettings().setValue(plain.LAST_SEALED, str(int(at)))

    def _keys_quiet(self):
        from . import plain

        return plain.keys_quiet(self._cert_folder(), QgsSettings().value, time.time())

    def _offer_indoor(self):
        """A project with an indoor map: its rooms are not on the phones after every start, so offer to send them."""
        if units_layer() is None:
            return
        from ..version import APP_NAME

        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, tr("This project has an indoor map. Its rooms are not on the phones yet."))
        btn = QPushButton(tr("Send the indoor map"))
        btn.clicked.connect(self._send_indoor_now)
        item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 12)

    def _send_indoor_now(self):
        units = units_layer()
        if self.server is None or units is None:
            return
        n, levels = self.send_indoor(units)
        self._say(tr("{n} rooms on {l} levels sent to the phones.").format(n=n, l=levels), "ok")

    def _start_bridge(self):
        from . import bridge, ladder

        key = bridge.load_key(QgsSettings())
        age = bridge.key_age_days(QgsSettings())
        if age is not None and age >= bridge.KEY_OLD_DAYS and not getattr(self, "_told_key_old", False):
            self._told_key_old = True
            self._say(tr("The phone code is {n} days old. Make a new code for everyone (Replace QR code) so that old copies of "
                         "the QR code stop working.").format(n=age), "warn", 15)
        self.server.set_ladder(key)
        self.server.org_host = bridge.org_host()
        try:
            self.bridge = bridge.BridgeHost(self.server.url("127.0.0.1") + "bridge#" + bridge.host_frag(key))
        except OSError as e:
            self._status(tr("It could not be done: {e}").format(e=e))
            return
        if not getattr(self.bridge, "sandboxed", True) and not getattr(self, "_told_no_sandbox", False):
            self._told_no_sandbox = True   # once: the engine lacks the sandbox libraries (an older installation)
            self._say(tr("This installation runs the phone link without the browser sandbox. Reinstall Biruni to fix it."),
                      "warn", 15)
        self._bridge_tunnel = ladder.TunnelLink(self.server.port, self.server.ladder.topic)
        self._bridge_since = time.monotonic()
        self._relays_up = 0
        url = bridge.phone_url(key, lang(), self._drive_pk())
        from ..secure.door import door_ok

        if not door_ok(self, url):   # the phone page on the site is not the released one: no link, no QR
            self._bridge_tunnel.stop()
            self._bridge_tunnel = None
            self.bridge.stop()
            self.bridge = None
            self._status(tr("The phone page could not be trusted: no link was shown."))
            return
        self._base_qr_url = url
        self._base_qr_tip = url
        self._show_qr(url, url)
        self.url.setText(bridge.PAGE_URL.split("://", 1)[1])
        from ..secure import door as _door

        if (_door.LAST.get("p/index.html") or {}).get("state") == "offline":
            self._say(tr("The phone page could not be checked (no internet): the link is shown without the check."),
                      "warn", 10)
        self._status(tr("Connecting to the internet…"))

    BRIDGE_TRIES = 10      # in an hour
    BRIDGE_WAIT_MS = 3000

    def _bridge_ended(self, why):
        """The hidden receiver died: it is started again by itself; the phones and the QR code notice nothing."""
        now = time.monotonic()
        self._bridge_falls = [t for t in getattr(self, "_bridge_falls", []) if now - t < 3600] + [now]
        n = len(self._bridge_falls)
        if n > self.BRIDGE_TRIES:
            self._clear_qr()
            self._status(tr("The connection stopped ({e}). Press Stop, then «Start receiving photos».").format(e=why))
            return
        dead = self.bridge
        QTimer.singleShot(min(60000, self.BRIDGE_WAIT_MS * 2 ** (n - 1)), lambda: self._bridge_again(dead))

    def _bridge_again(self, dead):
        from qgis.PyQt import sip

        from . import bridge

        if sip.isdeleted(self) or self.server is None or self.bridge is not dead or dead is None:
            return   # stopped, or started anew, meanwhile
        try:
            self.bridge = bridge.BridgeHost(self.server.url("127.0.0.1") + "bridge#"
                                            + bridge.host_frag(bridge.load_key(QgsSettings())))
        except OSError as e:
            self._bridge_ended(str(e))
            return
        self._bridge_since = time.monotonic()
        self._relays_up = 0

    def _start_mailbox(self):
        from . import bridge, mailbox

        self._stop_mailbox()
        if self.server is None:
            return
        host = bridge.org_host()
        if not mailbox.enabled() or not host:
            self.server.set_mailbox(None)
            return
        secret = mailbox.load_secret()
        days = mailbox.load_days()
        if not secret:
            self.server.set_mailbox(None)
            return
        pv = mailbox.probe(host)
        if pv is None:
            mailbox.save_state(self._cert_folder(), {
                "at": time.time(), "ok": False, "err": "old-relay",
                "rel": None, "mb": False, "bytes": 0, "count": 0,
                "month_puts": 0, "new": 0, "refused": 0, "days": days, "host": host,
            })
            self.server.set_mailbox(None)
            self.mb_state.setText(tr("This relay is an older version. Press Deploy again to update it."))
            self.mb_state.show()
            return
        if not pv.get("mb"):
            mailbox.save_state(self._cert_folder(), {
                "at": time.time(), "ok": True, "err": "",
                "rel": pv.get("rel", 2), "mb": False, "bytes": 0, "count": 0,
                "month_puts": 0, "new": 0, "refused": 0, "days": days, "host": host,
            })
            self.server.set_mailbox(None)
            self.mb_state.hide()
            return
        k = bridge.load_key(QgsSettings())
        desc = mailbox.descriptor(k, host, secret, days)
        self.server.set_mailbox(desc)
        self.mailbox = mailbox.MailboxIntake(
            host, secret, self.server.store, self.server.handover, k,
            self.server.events, self._cert_folder(), days=days,
        )
        self.mailbox.start()

    def _stop_mailbox(self):
        if self.mailbox is not None:
            self.mailbox.stop()
            self.mailbox = None
        if hasattr(self, "mb_state"):
            self.mb_state.hide()

    def _on_mailbox(self, ev):
        if not isinstance(ev, dict):
            return
        if ev.get("error"):
            self.mb_state.setText(tr("Cloud mailbox: {e}").format(e=ev["error"]))
        else:
            self.mb_state.setText(
                tr("Cloud mailbox: {n} new, {r} refused").format(
                    n=int(ev.get("new") or 0), r=int(ev.get("refused") or 0)
                )
            )
        self.mb_state.show()

    def _start_tunnel(self):
        from . import tunnel

        exe = tunnel.find_exe()
        if exe is None:
            self._status(tr("Downloading the tunnel program (once)…"))
            box = {"done": None, "error": None, "pct": 0, "cancel": False}
            self._downloading = box

            def work():
                try:
                    box["done"] = tunnel.download(progress=lambda d, t: box.update(pct=int(100 * d / t)),
                                                  cancelled=lambda: box["cancel"])
                except RuntimeError as e:
                    box["error"] = str(e)

            threading.Thread(target=work, daemon=True).start()
            return
        try:
            token, host = self._own
            self.tunnel = tunnel.Tunnel(exe, self.server.port, token, host)
        except OSError as e:
            self._status(tr("It could not be done: {e}").format(e=e))
            return
        self._status(tr("Opening the secure address…"))

    def stop(self):
        if self._presence is not None:
            try:
                self._presence.save(force=True)
            except Exception:  # noqa: BLE001
                pass
        self._stop_drive()
        self._stop_mailbox()
        self._poll.stop()
        if self._downloading is not None:
            self._downloading["cancel"] = True
            self._downloading = None
        if self._bridge_tunnel is not None:
            self._bridge_tunnel.stop()
            self._bridge_tunnel = None
        if self.tunnel is not None:
            self.tunnel.stop()
            self.tunnel = None
        if self.bridge is not None:
            self.bridge.stop()
            self.bridge = None
        if self.server is not None:
            try:
                self.server.stop()
            except OSError:
                pass
            self._drain()
            self.server = None
        self._backlog.clear()       # what was not written is in the journal and comes back at the next start
        self._retry = []
        self._write_error = ""
        self._joined = []
        self.disk_note.hide()
        self._clear_qr()
        self.start_btn.setText(tr("Start receiving photos"))
        self.team = {}
        self._photo_records = {}
        self._team_tick.stop()
        self._show_team()
        self.mode.setEnabled(True)
        self.own.setEnabled(True)
        self.new_code.setEnabled(True)
        self._allow_new_work(True)
        self._status(tr("Stopped. {n} photos received - they are in the folder and on the map.")
                     .format(n=self.received))
        self._sync_second_copy()

    def shutdown(self):
        self.stop()

    def _show_qr(self, url, tooltip=""):
        from ..gps.browser import qr_png

        pm = QPixmap()
        pm.loadFromData(qr_png(url, 5))
        self.qr.setPixmap(pm)
        self.url.setText(url)
        self.url.setToolTip(tooltip or url)
        self._qr_url = url
        self._qr_who = ""
        self.qr_actions.setVisible(True)

    def _clear_qr(self):
        self.qr.clear()
        self.url.clear()
        self._qr_url = ""
        self._qr_who = ""
        self.qr_actions.setVisible(False)

    def _qr_card(self, vehicles=False):
        """The QR code as a clean picture to hand on: title, the member's name if it is personal, the code,
        and one line saying what to do with it."""
        from qgis.PyQt.QtCore import QRectF
        from qgis.PyQt.QtGui import QFont, QImage, QPainter

        from ..gps.browser import qr_png

        code = QImage.fromData(qr_png(self._qr_url, 12))
        w = max(760, code.width() + 120)
        top, gap = 150 if self._qr_who else 110, 30
        h = top + code.height() + gap + 120
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(QColor("#ffffff"))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.fillRect(QRectF(0, 0, w, 8), QColor("#1f6f5c"))
        f = QFont("Segoe UI")
        f.setPixelSize(38)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#111111"))
        center = int(Qt.AlignmentFlag.AlignCenter)
        p.drawText(QRectF(20, 30, w - 40, 56), center,
                   tr("Biruni - vehicle tracking") if vehicles else tr("Biruni - field photos"))
        if self._qr_who:
            f.setPixelSize(28)
            f.setBold(False)
            p.setFont(f)
            p.setPen(QColor("#1f6f5c"))
            p.drawText(QRectF(20, 88, w - 40, 44), center, self._qr_who)
        p.drawImage(int((w - code.width()) / 2), top, code)
        f.setPixelSize(24)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#444444"))
        p.drawText(QRectF(30, top + code.height() + gap, w - 60, 80), center | int(Qt.TextFlag.TextWordWrap),
                   tr("Install the Biruni Field app, scan this code with the phone's camera, then press «Start shift».") if vehicles else
                   tr("Scan this code with the phone's camera to send photos to the office."))
        p.end()
        return img

    def _qr_save(self, _checked=False, vehicles=False):
        if not self._qr_url:
            return
        pics = os.path.join(os.path.expanduser("~"), "Pictures")
        name = "Biruni-QR" + ("-" + "".join(c for c in self._qr_who if c.isalnum() or c in " -_").strip()
                              if self._qr_who else "") + ".png"
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the QR code"),
                                              os.path.join(pics if os.path.isdir(pics) else "", name),
                                              tr("PNG image (*.png)"))
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if self._qr_card(vehicles).save(path, "PNG"):
            self._say(tr("The QR code was saved: {p}").format(p=path))
        else:
            self._say(tr("The picture could not be saved there. Choose another folder."), "warning")

    def _qr_copy(self, quiet=False):
        if not self._qr_url:
            return False
        QApplication.clipboard().setImage(self._qr_card())
        if not quiet:
            self._say(tr("The QR code picture is copied. Paste it (Ctrl+V) in the chat or document."))
        return True

    def _qr_whatsapp(self):
        if not self._qr_url:
            return
        self._qr_copy(quiet=True)
        text = tr("Open this link on your phone to join the Biruni field team:") + "\n" + self._qr_url
        q = quote(text, safe="")
        # the WhatsApp program on this computer if there is one, otherwise WhatsApp in the browser
        if not QDesktopServices.openUrl(QUrl("whatsapp://send?text=" + q)):
            QDesktopServices.openUrl(QUrl("https://wa.me/?text=" + q))
        self._say(tr("WhatsApp opens with the link written. The QR picture is copied too: paste it (Ctrl+V) "
                     "in the chat if you want to send it."), secs=10)

    # ---- events ----------------------------------------------------------------
    # day tracks reach the second copy this often while phones are received (and once more at Stop)
    TRACKS_COPY_S = 600

    def _read_events(self):
        self._keep_last_sealed()
        if self.server is not None and time.monotonic() - getattr(self, "_tracks_copied", 0) > self.TRACKS_COPY_S:
            self._sync_second_copy()
        box = self._downloading
        if box is not None:
            if box["done"]:
                self._downloading = None
                self._start_tunnel()
            elif box["error"]:
                self._downloading = None
                self._status(tr("The tunnel program could not be downloaded ({e}). Use \"Phone nearby\" "
                                "or try again.").format(e=box["error"]))
            else:
                self._status(tr("Downloading the tunnel program (once)… {p}%").format(p=box["pct"]))
        if self.tunnel is not None:
            while not self.tunnel.events.empty():
                kind, value = self.tunnel.events.get_nowait()
                if kind == "url" and self.server is not None:
                    self._base_qr_url = value + self.server.path()
                    self._base_qr_tip = self._base_qr_url
                    self._show_qr(self._base_qr_url)
                    self._status(tr("Ready. Scan the code with the phone's camera - it works on mobile data "
                                    "too."))
                    self._check_own(value + self.server.path() + "ping")
                elif kind == "check":
                    self._status(tr("The tunnel is connected but its address does not reach this computer. "
                                    "In Cloudflare check the address, and that its service is HTTPS "
                                    "localhost:{p} with \"No TLS Verify\" on.").format(p=self.server.port))
                elif kind == "error":
                    self._status(tr("Cloudflare did not accept the tunnel token. Copy it again from your "
                                    "tunnel's page."))
                elif kind == "ended" and self.server is not None:
                    self._clear_qr()
                    self._status(tr("The internet address closed. Press Stop, then «Start receiving photos», for a new one."))
        if self._bridge_tunnel is not None and self.server is not None and self.bridge is not None:
            from . import bridge

            while True:
                ev = self._bridge_tunnel.poll()
                if ev is None:
                    break
                if ev[0] in ("url", "down"):
                    host = ev[1] if ev[0] == "url" else ""
                    self.server.set_tunnel(host)
                    host = self.server.tunnel_host
                    if not host:
                        self._status(tr("The secure address closed. Biruni opens a new one, and the phones learn it by themselves."))
                    key = bridge.load_key(QgsSettings())
                    url = bridge.phone_url(key, lang(), self._drive_pk()) + (f"&t={host}" if host else "")
                    self._base_qr_url = self._base_qr_tip = url
                    if self._qr_who and "&sk=" in self._qr_url:
                        who, label = self._qr_who, self.url.text()
                        personal = url + "&sk=" + self._qr_url.split("&sk=", 1)[1]
                        self._show_qr(personal, f"{who} — {personal}")
                        self._qr_who = who
                        self.url.setText(label)
                    elif self.qr_mode.currentData() != "per_surveyor" or self._qr_url:
                        self._show_qr(url, url)
                        self.url.setText(bridge.PAGE_URL.split("://", 1)[1])
        if self.bridge is not None:
            while not self.bridge.events.empty():
                kind, value = self.bridge.events.get_nowait()
                if kind == "ended" and self.server is not None:
                    self._bridge_ended((self.bridge.log or [str(value)])[-1][-160:])
            if (self._relays_up == 0 and self.bridge is not None and self.bridge.running()
                    and time.monotonic() - self._bridge_since > 30):
                self._status(tr("This computer is not connected to the internet now. Phones keep what they take "
                                "and send it later."))
        if self.server is None:
            return
        more = self._take_events(READ_S)
        self._check_disk()
        if more:        # the rest after the window has answered the mouse
            QTimer.singleShot(30, self._read_events)

    def _take_events(self, budget):
        """What came from the phones, for about `budget` seconds: True when some still waits. Thousands of positions can
        come at once after an outage; the window must not stand still for them."""
        began = time.monotonic()
        photos, jobs, heard = [], False, False
        q = self.server.events
        if self._retry and began >= self._retry_at:
            self._backlog.extendleft(reversed(self._retry))
            self._retry = []
        while len(photos) < 40:
            try:
                kind, value = q.get_nowait()
            except queue.Empty:
                break
            if kind == "phone":
                self._status(tr("A phone opened the page."))
            elif kind == "photo":
                photos.append(value)
            elif kind == "answers":
                self._on_answers(value)
            elif kind == "job":
                jobs = True
            elif kind == "bridge":
                self._on_bridge(value)
            elif kind in TRACK_KINDS:
                self._backlog.append((kind, value))
            elif kind == "hs":
                self._note_hs(value)
                heard = True
            elif kind == "drive":
                self._on_drive(value)
            elif kind == "mailbox":
                self._on_mailbox(value)
            elif kind == "full":
                self.server.took_nothing(value.get("error") or "")      # Drive and the mailbox say it only here
                self._disk_at = 0.0
            elif kind == "rejected":
                self._say(tr("Refused a photo from blocked device {d} ({r}).").format(
                    d=value.get("device_id", ""), r=value.get("reason", "")), "warn")
            if time.monotonic() - began > budget:
                break
        if photos:
            self._on_photos(photos)
        if photos or jobs:
            self._refresh_jobs_views()
        if self._backlog:
            heard |= self._write_tracks(max(began + budget, time.monotonic() + budget / 3))
        more = bool(self._backlog) or not q.empty()
        if heard and (not more or time.monotonic() - self._team_shown > 1.0):
            self._team_shown = time.monotonic()
            self._show_team()
        if self._joined and not more:
            self._tell_joined()
        if heard and not self._team_tick.isActive():
            self._team_tick.start()
        return more

    def _write_tracks(self, until):
        """Write what waits in the backlog until the time is up, then tell the journal what is written. An item the
        disk refused is tried again later and stays in the journal; True when a position was shown."""
        points, done, files = [], [], set()
        with self._track_store().batch():
            failed = self._write_shift_files(until, points, done, files)
        if points:
            error = self._on_positions(points)
            held = [p for p in points if not p.get("sh")]        # a shift's own positions are in its track file already
            if error:
                failed = failed or error
                self._retry.extend(("pos", dict(p, rp=True)) for p in held)
            else:
                done.extend(p["jn"] for p in held if p.get("jn"))
                gpkg = os.path.join(self.server.store.folder, GPKG)
                files.update((gpkg, gpkg + "-wal"))
        if failed:
            self._retry_at = time.monotonic() + RETRY_S
        if failed != self._write_error and (failed or not self._retry):
            self._write_error = failed
            self._disk_at = 0.0
        journal = getattr(self.server, "journal", None)
        if done and journal is not None:
            journal.done(done, files)
        return bool(points)

    def _write_shift_files(self, until, points, done, files):
        """The part of _write_tracks that goes into the shift files; positions for the map are put into `points`."""
        while self._backlog and len(points) < 1000:
            kind, item = self._backlog.popleft()
            if kind == "pos" and not item.get("rp"):
                self._get_presence().note_pos(item)
            what = TRACK_KINDS[kind]
            if kind != "pos" or item.get("sh"):
                failed = self._shift_store(what, item, files)
                if failed:
                    self._retry.append((kind, dict(item, rp=True)))
                    self._retry.extend(self._backlog)       # the disk refused one: the rest waits as well
                    self._backlog.clear()
                    return failed
                if kind not in ("walk", "still"):
                    # a walker's steps are never handed to the Vehicles panel (it is about vehicles)
                    self._fleet_feed(kind, item)
                if kind != "pos":
                    self._note_walk(kind, item)
                if item.get("jn"):
                    done.append(item["jn"])
            if kind == "pos":
                points.append(item)
            if time.monotonic() > until:
                break
        return ""

    def _drain(self, seconds=2.0):
        """At the end: write what came and close the journal. What does not fit in is there at the next start."""
        until = time.monotonic() + seconds
        try:
            while self._take_events(READ_S) and time.monotonic() < until:
                pass
        except Exception as e:  # noqa: BLE001 - the program is closing: the journal keeps what was not written
            self.plugin.activity.log("field_photos", "stop", "failed", str(e), 0)
        journal = getattr(self.server, "journal", None)
        if journal is not None:
            journal.close()

    def _check_disk(self):
        """This computer takes nothing in, or cannot write what it took: said in the panel until it is over."""
        now = time.monotonic()
        if now - self._disk_at < 10 or self.server is None:
            return
        self._disk_at = now
        text = ""
        if self.server.is_full():
            import tempfile

            folder = self.server.store.folder
            for place, least in ((folder, PHOTO_ROOM), (tempfile.gettempdir(), 1 << 30)):
                try:
                    free = shutil.disk_usage(place).free
                except OSError:
                    continue
                if free < least:
                    text = tr("The disk {d} of this computer is almost full ({n} GB free), so photos may not be taken "
                              "in. Nothing is lost: they stay on the phones and are sent again when there is room. "
                              "Free some space on this disk.").format(
                                  d=_lri(os.path.splitdrive(os.path.abspath(place))[0] or place),
                                                            n=f"{free / 1024 ** 3:.1f}")
                    break
            else:
                text = tr("Nothing can be written in the photo folder, so photos and positions are not taken in. "
                          "Nothing is lost: they stay on the phones and are sent again. "
                          "Check this folder: {f} ({e})").format(
                              f=_lri(folder), e=self.server.full_error or "?")
        elif self._write_error:
            text = tr("Positions arrived but could not be written yet ({e}). They are kept on this computer and tried "
                      "again.").format(e=self._write_error)
        was = self.disk_note.text() if not self.disk_note.isHidden() else ""
        if text:
            from ..theme import TOKENS

            color = self.plugin.theme.tokens().get("danger", TOKENS["light"]["danger"])
            self.disk_note.setStyleSheet(f"QLabel {{ color: {color}; font-weight: 600; }}")
        self.disk_note.setText(text)
        self.disk_note.setVisible(bool(text))
        if text and not was:
            self._say(text, "warn", 15)

    def _on_bridge(self, ev):
        from . import relay_pool

        t = ev.get("type")
        if t == "relays":
            was, self._relays_up = self._relays_up, int(ev.get("up") or 0)
            host_str = relay_pool.format_hosts(ev.get("hosts"))
            self.state.setToolTip(tr("Relays connected: {list}").format(list=host_str) if host_str else "")
            if self._relays_up and not was:
                self._status(tr("Ready. Scan the code with the phone's camera - it works on mobile data too."))
            elif not self._relays_up:
                self._status(tr("Connecting to the internet…"))
        elif t == "phone":
            self._status(tr("A phone is connected through the bridge's secure address.")
                         if ev.get("relay") and self.server.tunnel_host else
                         tr("A phone is connected through the relays (previews now, originals on Wi-Fi).")
                         if ev.get("relay") else
                         tr("A phone is connected through a teammate's phone.") if ev.get("via")
                         else tr("A phone is connected directly."))
        elif t == "p2pfail":
            self._status(tr("A phone's network blocked a direct link: its photos come through the bridge's secure address.")
                         if self.server.tunnel_host else
                         tr("A phone's network blocked a direct link: receiving encrypted previews over the "
                            "relays; full originals wait for Wi-Fi."))

    def _check_own(self, url):
        """Your own tunnel works only when its address leads here: try it once from this computer."""
        import urllib.request

        events = self.tunnel.events

        def work():
            for _ in range(3):  # a new route can take a few seconds to spread
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Biruni-GIS"})
                    with urllib.request.urlopen(req, timeout=15) as r:
                        if r.status == 200:
                            return
                except OSError:
                    pass
                threading.Event().wait(5)
            events.put(("check", None))

        threading.Thread(target=work, daemon=True).start()

    def _live_layer(self):
        """The photos layer if it is still on the map (the user may have removed it - then it is deleted)."""
        from qgis.PyQt import sip

        lyr = self.layer
        if lyr is None or sip.isdeleted(lyr) or QgsProject.instance().mapLayer(lyr.id()) is None:
            self.layer = None
            return None
        return lyr

    def _on_pos(self, pos):
        self._get_presence().note_pos(pos)
        self._on_positions([pos])
        self._tell_joined()
        self._show_team()
        if not self._team_tick.isActive():
            self._team_tick.start()

    def _on_positions(self, positions):
        """Put these positions on the map and in the team list; the reason when the layers refused them, else ''."""
        from qgis.PyQt import sip

        try:
            if (self.team_live is None or sip.isdeleted(self.team_live)
                    or QgsProject.instance().mapLayer(self.team_live.id()) is None
                    or sip.isdeleted(self.team_track) or QgsProject.instance().mapLayer(self.team_track.id()) is None):
                self.team_live, self.team_track = team_layers(self.server.store.folder)
            again = [p for p in positions if p.get("rp")]
            update_team_many(self.team_live, self.team_track, positions, known=track_known(self.team_track, again))
        except (OSError, RuntimeError) as e:
            self.team_info.setText(tr("It could not be done: {e}").format(e=e))
            return str(e) or type(e).__name__
        for pos in positions:
            old = self.team.get(pos["id"])
            t = (pos.get("t") or 0) / 1000
            if pos.get("rp"):       # from before this start: where the phone was, not that it is connected now
                if old is None:
                    self.team[pos["id"]] = {"pos": pos, "at": t}
                elif t >= (old["pos"].get("t") or 0) / 1000:
                    old["pos"] = pos
                continue
            if not pos.get("route"):   # over the bridge this computer measured it; otherwise the way is the mode's
                pos["route"] = {"local": "lan", "own": "tunnel"}.get(self.mode.currentData(), "")
            if old is None or old["at"] < self._poll_since:
                self._joined.append(pos.get("name") or tr("a phone"))
            elif pos.get("late") and t * 1000 < (old["pos"].get("t") or 0):
                old["at"] = time.time()     # heard now, but this is where it was earlier
                continue
            self.team[pos["id"]] = {"pos": pos, "at": time.time()}
        return ""

    def _tell_joined(self):
        joined, self._joined = self._joined, []
        if len(joined) > 3:
            self._notify(tr("{n} phones joined the field team.").format(n=len(joined)), self.team_live)
        else:
            for who in joined:
                self._notify(tr("{who} joined the field team.").format(who=who), self.team_live)

    # a phone sends a position or coordinate-free `hs` beat every 60 s while its page is open
    LOST_AFTER = 150

    def _track_store(self):
        from .shift_tracks import TrackStore, keep_days

        folder = self.server.store.folder
        st = getattr(self, "_tracks", None)
        if st is None or st.folder != folder:
            st = self._tracks = TrackStore(folder)
            st.purge(keep_days(folder))     # days past the office's retention setting go first
        return st

    def _shift_store(self, what, item, files=None):
        """Keep a shift record (position, gap or start/end) in the day's track file of this folder. The reason when the
        disk did not take it, else ''; files: gets the file it is in."""
        from .shift_tracks import _day

        st = self._track_store()
        try:
            new = getattr(st, what)(item)
            day = _day(item["t"]) if item.get("t") else ""
            if files is not None and day:
                files.add(st.path(item["id"], day))
        except OSError as e:
            return str(e) or type(e).__name__
        except (KeyError, TypeError, ValueError, OverflowError):
            return ""           # not a record this version can keep: trying again would change nothing
        if not new or not day:
            return ""
        if what == "add_walk" and item.get("e") == 1:
            self._reconcile_steps(item.get("id"), item.get("sh"))     # a segment was closed: its photos may move
        dirty = self.__dict__.setdefault("_shift_dirty", {})
        dirty[(item["id"], day)] = item.get("name") or ""
        if not hasattr(self, "_shift_timer"):
            self._shift_timer = QTimer(self)
            self._shift_timer.setSingleShot(True)
            self._shift_timer.setInterval(5000)     # a burst of positions redraws once
            self._shift_timer.timeout.connect(self._redraw_shifts)
        if not self._shift_timer.isActive():
            self._shift_timer.start()
        return ""

    def _reconcile_steps(self, device_id=None, sh=None, ids=None):
        """Photos the phone placed by steps are moved to where the closed segment says (either order: the closing
        chunk after the photo, or the photo after the chunk). The layer and the table follow."""
        from .shift_tracks import reconcile_photos

        st = getattr(self, "_tracks", None)
        if st is None or self.server is None:
            return []
        try:
            moved = reconcile_photos(st, self.server.store, device_id, sh, ids)
        except (OSError, KeyError, TypeError, ValueError):
            return []
        if moved:
            lyr = self._live_layer()
            if lyr is not None:
                try:
                    update_photo_positions(lyr, moved)
                except OSError:
                    pass
            for r in moved:
                if r["id"] in self._photo_records:
                    self._photo_records[r["id"]] = r
        return moved

    def _note_walk(self, kind, item):
        """What the team list says about a walker: standing ("here", no GPS) until a later item shows movement, and
        the saving mode its phone announced. Kept in memory only; a new shift starts clean."""
        info = self.__dict__.setdefault("_walk_info", {})
        dev, t = item.get("id"), item.get("t") or 0
        if not isinstance(dev, str) or (dev not in info and len(info) >= 512):
            return
        cur = info.setdefault(dev, {"here": 0, "saver": False})
        if kind == "still":
            cur["here"] = max(cur["here"], t)
        elif kind == "walk" and t >= cur["here"]:
            cur["here"] = 0
        elif kind == "shev":
            ev = item.get("ev")
            if ev == "saver":
                cur["saver"] = True
            elif ev in ("saveroff", "start", "end"):
                cur["saver"] = False
                if ev != "saveroff":
                    cur["here"] = 0

    def _walk_text(self, key):
        """The team list's words for a walker's state: '' when there is nothing to say."""
        cur = getattr(self, "_walk_info", {}).get(key)
        if not cur:
            return ""
        parts = []
        if cur["here"]:
            parts.append(tr("Here (standing, no GPS)"))
        if cur["saver"]:
            parts.append(tr("Saving mode"))
        return " · ".join(parts)

    def _fleet_feed(self, kind, item):
        """Hand a shift item to the Vehicles panel, only once that panel has been opened (its module is then loaded)."""
        import sys

        mod = sys.modules.get(f"{__package__.rpartition('.')[0]}.fleet.dock")
        if mod is not None:
            mod.feed(self.plugin, kind, item, self.server.store.folder)

    def _redraw_shifts(self):
        """Redraw each device-day that got shift records since the last redraw."""
        from qgis.PyQt import sip

        from .shift_layer import photo_anchors, redraw, shift_layer

        dirty = getattr(self, "_shift_dirty", {})
        if self.server is None:
            dirty.clear()
        if not dirty:
            return
        folder = self.server.store.folder
        try:
            lyr = getattr(self, "_shift_lyr", None)
            if (lyr is None or sip.isdeleted(lyr) or QgsProject.instance().mapLayer(lyr.id()) is None
                    or getattr(self, "_shift_lyr_folder", None) != folder):
                lyr = self._shift_lyr = shift_layer(os.path.join(folder, GPKG), _gpkg_layer)
                self._shift_lyr_folder = folder
            photos = self._live_layer()
            began = time.monotonic()
            while dirty and time.monotonic() - began < READ_S:
                (dev, day), name = dirty.popitem()
                redraw(lyr, self._tracks, dev, day, name, photo_anchors(photos, dev, day))
        except (OSError, RuntimeError) as e:
            dirty.clear()
            self.team_info.setText(tr("It could not be done: {e}").format(e=e))
        if dirty:       # a whole team came back at once: the others after the window has answered the mouse
            QTimer.singleShot(50, self._redraw_shifts)

    def _get_presence(self):
        from .presence import Presence

        folder = self._active_folder()
        if self._presence is None or self._presence.folder != folder:
            self._presence = Presence(folder)
        return self._presence

    def _on_hs(self, hs):
        self._note_hs(hs)
        self._show_team()
        if not self._team_tick.isActive():
            self._team_tick.start()

    def _note_hs(self, hs):
        self._get_presence().note_hs(hs)
        dev = hs.get("d") or hs.get("id") or ""
        if dev and dev in self.team:
            self.team[dev]["at"] = time.time()
            if hs.get("name") or hs.get("n"):
                self.team[dev]["pos"]["name"] = hs.get("name") or hs.get("n")
            if hs.get("tm"):
                self.team[dev]["pos"]["tm"] = hs["tm"]

    def _active_folder(self):
        if self.server is not None and hasattr(self.server, "store"):
            return self.server.store.folder
        return self._folder()

    def _all_photo_records(self, from_disk=False):
        from .server import read_log

        if self.server is not None and hasattr(self.server.store, "records"):
            return list(self.server.store.records.values())
        if self._photo_records and not from_disk:
            return list(self.photo_records.values()) if hasattr(self, "photo_records") else list(self._photo_records.values())
        if from_disk or self._live_layer() is not None:
            recs = read_log(self._active_folder())
            if recs:
                return recs
        return []

    def _surveyor_rows(self, include_disk=False):
        from . import policy
        from .server import read_blocked

        now = time.time()
        today = dt.datetime.now().astimezone().strftime("%Y-%m-%d")
        active = bool(self.server is not None or self.team or self._photo_records or include_disk)
        blocked = read_blocked(self._active_folder()) if active else {}
        skeys = read_surveyor_keys(self._active_folder()).get("surveyors", {}) if active else {}
        p_rows = {r["dev"]: r for r in self._get_presence().rows(now)} if active else {}
        try:
            pol_seq = policy.load(self._cert_folder()).get("seq", 0)
        except Exception:  # noqa: BLE001
            pol_seq = 0
        groups = {}
        for sid, s in skeys.items():
            nm = s.get("name") or sid
            pr = p_rows.get(sid) or {}
            groups[sid] = {
                "key": sid, "device_id": sid,
                "name": nm,
                "names": {nm} if nm else set(),
                "pos": {}, "at": pr.get("heard"),
                "pos_at": pr.get("pos_at"),
                "tm": pr.get("tm") or "",
                "cs": pr.get("cs"),
                "sf": pr.get("sf") or 0,
                "route": "",
                "today_count": 0, "total_count": 0, "waiting_originals": 0,
                "accs": [pr["acc"]] if pr.get("acc") is not None else [],
                "last_photo": "",
                "blocked": bool(s.get("revoked") or sid in blocked),
            }
        for dev, pr in p_rows.items():
            if dev in groups:
                continue
            s_entry = skeys.get(dev)
            nm = (s_entry.get("name") if s_entry else None) or pr.get("name") or tr("(no name)")
            p_fake = {}
            if pr.get("lat") is not None and pr.get("lon") is not None:
                p_fake = {"id": dev, "name": nm, "lat": pr["lat"], "lon": pr["lon"], "acc": pr.get("acc"), "tm": pr.get("tm") or ""}
            groups[dev] = {
                "key": dev, "device_id": dev,
                "name": nm,
                "names": {nm} if nm and nm != tr("(no name)") else set(),
                "pos": p_fake, "at": pr.get("heard"),
                "pos_at": pr.get("pos_at"),
                "tm": pr.get("tm") or "",
                "cs": pr.get("cs"),
                "sf": pr.get("sf") or 0,
                "route": "",
                "today_count": 0, "total_count": 0, "waiting_originals": 0,
                "accs": [pr["acc"]] if pr.get("acc") is not None else [],
                "last_photo": "",
                "blocked": bool((s_entry and s_entry.get("revoked")) or dev in blocked),
            }
        for dev, x in self.team.items():
            p = x["pos"]
            s_entry = skeys.get(dev)
            pr = p_rows.get(dev) or {}
            heard_at = x["at"] if x["at"] is not None else pr.get("heard")
            p_t = p.get("t")
            pos_at = (float(p_t) / 1000.0) if isinstance(p_t, (int, float)) and p_t > 0 else (pr.get("pos_at") or x["at"])
            if pr.get("pos_at") and (not pos_at or pr["pos_at"] > pos_at):
                pos_at = pr["pos_at"]
            tm_val = p.get("tm") or pr.get("tm") or ""
            groups[dev] = {
                "key": dev, "device_id": dev,
                "name": (s_entry.get("name") if s_entry else None) or p.get("name") or pr.get("name") or tr("(no name)"),
                "names": {p["name"]} if p.get("name") else set(),
                "pos": p, "at": heard_at,
                "pos_at": pos_at,
                "tm": tm_val,
                "cs": pr.get("cs"),
                "sf": pr.get("sf") or 0,
                "route": p.get("route") or "",
                "today_count": 0, "total_count": 0, "waiting_originals": 0,
                "accs": [], "last_photo": "",
                "blocked": bool((s_entry and s_entry.get("revoked")) or dev in blocked),
            }
        recs = self._all_photo_records(from_disk=include_disk) if (self._photo_records or include_disk) else []
        for r in recs:
            dev = r.get("device_id") or ""
            s_name = r.get("surveyor") or r.get("by") or tr("Unknown")
            key = dev if dev else f"name:{s_name}"
            g = groups.get(key)
            if g is None:
                pr = p_rows.get(dev) if dev else None
                g = groups[key] = {
                    "key": key, "device_id": dev,
                    "name": s_name, "names": set(),
                    "pos": {}, "at": pr.get("heard") if pr else None,
                    "pos_at": pr.get("pos_at") if pr else None,
                    "tm": (pr.get("tm") if pr else "") or "",
                    "cs": pr.get("cs") if pr else None,
                    "route": "",
                    "today_count": 0, "total_count": 0, "waiting_originals": 0,
                    "accs": [], "last_photo": "",
                    "blocked": bool(dev and dev in blocked),
                }
            if s_name:
                g["names"].add(s_name)
                if g["name"] in (tr("(no name)"), tr("Unknown")) or dev:
                    g["name"] = s_name
            g["total_count"] += 1
            if r.get("plain"):
                g["bare_count"] = g.get("bare_count", 0) + 1
            if r.get("preview"):
                g["waiting_originals"] += 1
            if r.get("acc") is not None:
                g["accs"].append(float(r["acc"]))
            taken = r.get("taken") or ""
            if _local_day(taken) == today:
                g["today_count"] += 1
            if taken > g["last_photo"]:
                g["last_photo"] = taken
            if not g["route"] and r.get("route"):
                g["route"] = r["route"]
            elif not g["route"] and r.get("preview"):
                g["route"] = "relay"
        out = []
        for g in sorted(groups.values(), key=lambda x: (x["name"] or "~").lower()):
            g["avg_acc"] = (sum(g["accs"]) / len(g["accs"])) if g["accs"] else g["pos"].get("acc")
            g["connected"] = bool(g["at"] is not None and (now - g["at"] < self.LOST_AFTER) and not g["blocked"])
            g["policy_active"] = bool(pol_seq > 0)
            out.append(g)
        return out

    def _sync_live_layer_states(self, rows, now):
        from qgis.PyQt import sip

        live = self.team_live
        if live is None or sip.isdeleted(live) or QgsProject.instance().mapLayer(live.id()) is None:
            return
        st_col = live.fields().indexOf("state")
        seen_col = live.fields().indexOf("seen")
        if st_col < 0:
            return
        by_dev = {r["device_id"]: r for r in rows if r.get("device_id")}
        updates = {}
        for f in live.getFeatures():
            dev = f["device"]
            r = by_dev.get(dev)
            if r is not None:
                 is_on = bool(r["connected"] and r.get("tm") != "off")
            else:
                x = self.team.get(dev)
                is_on = bool(x and (now - x["at"] < self.LOST_AFTER))
            want_st = "on" if is_on else "off"
            chg = {}
            if f["state"] != want_st:
                chg[st_col] = want_st
            if r is not None and r.get("at") and seen_col >= 0:
                seen_iso = dt.datetime.fromtimestamp(r["at"], dt.timezone.utc).isoformat(timespec="seconds")
                if f["seen"] != seen_iso:
                    chg[seen_col] = seen_iso
            if chg:
                updates[f.id()] = chg
        if updates:
            live.dataProvider().changeAttributeValues(updates)
            _share_labels(live)
            live.triggerRepaint()

    def _show_team(self, include_disk=False):
        """The surveyors table: name, state, network, link, average accuracy, battery, route, today/total/preview counts, last seen, tracking, position age."""
        now = time.time()
        rows = self._surveyor_rows(include_disk=include_disk)
        self._sync_live_layer_states(rows, now)
        on = sum(1 for r in rows if r["connected"])
        from ..statusbar import feed

        if on:
            feed.publish("phones", {"count": on, "photos_today": sum(int(r.get("today_count") or 0) for r in rows)})
        else:
            feed.clear("phones")
        if not rows:
            self.team_info.setText(tr("Field team: no phone yet"))
        else:
            self.team_info.setText(tr("Field team: {n} phones, {k} connected now").format(n=len(rows), k=on))
        self.team_list.setVisible(bool(rows))
        encrypts = any(r.get("bare_count") for r in rows) and self._office_encrypts()
        keep = {it.data(0, Qt.ItemDataRole.UserRole) for it in self.team_list.selectedItems()}
        scroll = self.team_list.verticalScrollBar().value()
        self.team_list.blockSignals(True)
        self.team_list.clear()
        for r in rows:
            p = r["pos"]
            ago = (now - r["at"]) if r["at"] is not None else None
            if r["blocked"]:
                st_txt = tr("Blocked")
            elif ago is not None:
                st_txt = _state_text(ago, self.LOST_AFTER)
            else:
                st_txt = tr("Offline")
            if r["at"] is not None:
                seen_iso = dt.datetime.fromtimestamp(r["at"], dt.timezone.utc).isoformat(timespec="seconds")
                if r["last_photo"] and r["last_photo"] > seen_iso:
                    seen_iso = r["last_photo"]
            else:
                seen_iso = r["last_photo"]
            acc_txt = _lri("± {m} m".format(m=round(r["avg_acc"]))) if r["avg_acc"] is not None else "—"
            trk_txt = _tracking_mode_text(r.get("tm"), policy_active=r.get("policy_active", False), heard=bool(r["at"]))
            if r.get("sf") in (1, 2) and r["connected"]:
                trk_txt += " · " + (tr("Shift recording (page, screen on)") if r["sf"] == 1 else tr("Shift recording (Biruni app)"))
            if r["connected"]:
                wt = self._walk_text(r["key"])
                if wt:
                    trk_txt += " · " + wt
            age_txt = _pos_age_text(r.get("pos_at"), now)
            it = QTreeWidgetItem([
                r["name"],
                st_txt,
                _net_text(p),
                _link_text(p),
                acc_txt,
                _battery_text(p),
                _route_text(r["route"]),
                str(r["today_count"]),
                str(r["total_count"]),
                str(r["waiting_originals"]),
                _local_time_str(seen_iso),
                trk_txt,
                age_txt,
            ])
            it.setData(0, Qt.ItemDataRole.UserRole, r["key"])
            it.setData(0, Qt.ItemDataRole.UserRole + 1, r)
            it.setToolTip(3, _link_tip(p))
            if encrypts and r.get("bare_count"):
                it.setToolTip(0, tr("Photos that arrived without encryption: {n}").format(n=r["bare_count"]))
            if not r["connected"]:
                from ..theme import TOKENS

                dim = QColor(self.plugin.theme.tokens().get("text_dim", TOKENS["light"]["text_dim"]))
                for c in range(it.columnCount()):
                    it.setForeground(c, dim)
            self.team_list.addTopLevelItem(it)
            if r["key"] in keep:
                it.setSelected(True)
        for c in range(self.team_list.columnCount()):
            self.team_list.resizeColumnToContents(c)
        self.team_list.verticalScrollBar().setValue(scroll)
        self.team_list.blockSignals(False)
        self._update_member_box()

    def _go_to_phone(self, item, _col):
        key = item.data(0, Qt.ItemDataRole.UserRole)
        x = self.team.get(key)
        if x is None:
            self.zoom_to_surveyor(key)
            return
        canvas = self.iface.mapCanvas()
        pt = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), canvas.mapSettings().destinationCrs(),
                                    QgsProject.instance()).transform(QgsPointXY(x["pos"]["lon"], x["pos"]["lat"]))
        canvas.setCenter(pt)
        canvas.refresh()
        if self.team_live is not None:
            canvas.flashGeometries([QgsGeometry.fromPointXY(QgsPointXY(x["pos"]["lon"], x["pos"]["lat"]))],
                                   QgsCoordinateReferenceSystem("EPSG:4326"))

    def _selected_surveyors(self):
        out = []
        for it in self.team_list.selectedItems():
            r = it.data(0, Qt.ItemDataRole.UserRole + 1)
            if isinstance(r, dict):
                out.append(r)
        if not out and self.team_list.currentItem() is not None:
            r = self.team_list.currentItem().data(0, Qt.ItemDataRole.UserRole + 1)
            if isinstance(r, dict):
                out.append(r)
        return out

    def _resolve_target(self, target):
        """Return (device_id, surveyor_name, names_set) for a key, name, device_id or row dict."""
        if isinstance(target, dict):
            return (target.get("device_id") or "", target.get("name") or target.get("surveyor") or "",
                    set(target.get("names") or ()))
        s = str(target or "").strip()
        if not s:
            return "", "", set()
        if s.startswith("name:"):
            return "", s[5:], {s[5:]}
        for r in self._surveyor_rows(include_disk=True):
            if r["key"] == s or r["device_id"] == s or r["name"] == s or s in r["names"]:
                return r["device_id"], r["name"], set(r["names"]) | ({r["name"]} if r["name"] else set())
        return s, s, {s}

    def _apply_layer_filter(self):
        lyr = self._live_layer()
        if lyr is None:
            return ""
        q = lambda v: "'" + str(v).replace("'", "''") + "'"
        clauses = []
        if self._active_surveyor_filter:
            dev_id, s_name, names = self._resolve_target(self._active_surveyor_filter)
            parts = []
            if dev_id:
                parts.append(f'"device_id" = {q(dev_id)}')
            for n in sorted(names | ({s_name} if s_name else set())):
                if n and not nameless(n):
                    parts.append(f'"surveyor" = {q(n)}')
                elif n and not dev_id:      # "Unknown" is nobody's name: only the photos without a device
                    parts.append(f'("surveyor" = {q(n)} AND ("device_id" IS NULL OR "device_id" = \'\'))')
            if parts:
                clauses.append("(" + " OR ".join(parts) + ")")
        if self._active_today_filter:
            now_local = dt.datetime.now().astimezone()
            start_utc = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(
                dt.timezone.utc).isoformat(timespec="seconds")
            end_utc = now_local.replace(hour=23, minute=59, second=59, microsecond=0).astimezone(
                dt.timezone.utc).isoformat(timespec="seconds")
            day_str = now_local.strftime("%Y-%m-%d")
            clauses.append(
                f'(("taken" >= {q(start_utc)} AND "taken" <= {q(end_utc)})'
                # a time written without a zone is already local; one with a zone is judged by the range above only
                f' OR ("taken" LIKE {q(day_str + "%")} AND LENGTH("taken") <= 19))'
            )
        expr = " AND ".join(clauses)
        lyr.setSubsetString(expr)
        lyr.triggerRepaint()
        self.iface.mapCanvas().refresh()
        return expr

    def filter_by_surveyor(self, surveyor_or_dev, only_today=None):
        """Show only one surveyor's photos on the map and layer (display filter only; nothing is deleted)."""
        self._active_surveyor_filter = surveyor_or_dev
        if only_today is not None:
            self._active_today_filter = bool(only_today)
            self.today_btn.setChecked(self._active_today_filter)
        return self._apply_layer_filter()

    def filter_today(self, only_today=True, surveyor_or_dev=False):
        """Filter the layer to today's photos (for one surveyor or for all)."""
        self._active_today_filter = bool(only_today)
        self.today_btn.setChecked(self._active_today_filter)
        if surveyor_or_dev is not False:
            self._active_surveyor_filter = surveyor_or_dev
        return self._apply_layer_filter()

    def show_all_photos(self):
        """Clear surveyor and date filters so all photos are shown again."""
        self._active_surveyor_filter = None
        self._active_today_filter = False
        self.today_btn.setChecked(False)
        return self._apply_layer_filter()

    def zoom_to_surveyor(self, surveyor_or_dev=None):
        """Zoom the map canvas to the selected surveyor's photos."""
        lyr = self._live_layer()
        if lyr is None:
            return None
        dev_id, s_name, names = self._resolve_target(surveyor_or_dev)
        with unfiltered(lyr) as all_:
            pts = [f.geometry().asPoint() for f in all_.getFeatures()
                   if is_member(f["device_id"], (f["surveyor"],), {dev_id} - {""}, names | {s_name})
                   and not f.geometry().isEmpty()]
        if not pts:
            return None
        xs = [p.x() for p in pts]
        ys = [p.y() for p in pts]
        rect = QgsRectangle(min(xs), min(ys), max(xs), max(ys))
        if rect.width() < 0.0005 or rect.height() < 0.0005:
            rect.grow(0.001)
        else:
            rect.scale(1.25)
        canvas = self.iface.mapCanvas()
        xf = QgsCoordinateTransform(WGS84, canvas.mapSettings().destinationCrs(), QgsProject.instance())
        try:
            rect = xf.transformBoundingBox(rect)
        except Exception:  # noqa: BLE001
            pass
        canvas.setExtent(rect)
        canvas.refresh()
        return rect

    def export_surveyor_work(self, surveyor_or_dev, out_path):
        """Export a surveyor's photos and attribute table (GeoPackage or CSV/Excel) with a folder of their photos."""
        lyr = self._live_layer()
        if lyr is None:
            lyr = open_layer(self._active_folder(), add=False)
        dev_id, s_name, names = self._resolve_target(surveyor_or_dev)
        with unfiltered(lyr) as all_:
            feats = [f for f in all_.getFeatures()
                     if is_member(f["device_id"], (f["surveyor"],), {dev_id} - {""}, names | {s_name})]
            fields = QgsFields(all_.fields())
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        stem = os.path.splitext(os.path.basename(out_path))[0]
        photos_dir = os.path.join(os.path.dirname(os.path.abspath(out_path)), f"{stem}_photos")
        os.makedirs(photos_dir, exist_ok=True)
        copied_feats = []
        taken = {}                  # name in the folder -> the photo it holds: two days can use one file name
        for f in feats:
            nf = QgsFeature(fields)
            nf.setGeometry(f.geometry())
            nf.setAttributes(f.attributes())
            src = f["photo"] or ""
            if src and os.path.isfile(src):
                key = os.path.normcase(os.path.abspath(src))
                base, end = os.path.splitext(os.path.basename(src))
                name, k = base + end, 2
                while taken.setdefault(name.lower(), key) != key:
                    name, k = f"{base} ({k}){end}", k + 1
                dst = os.path.join(photos_dir, name)
                if key != os.path.normcase(os.path.abspath(dst)):
                    shutil.copy2(src, dst)
                nf["photo"] = dst
            copied_feats.append(nf)
        driver = {".gpkg": "GPKG", ".xlsx": "XLSX"}.get(os.path.splitext(out_path)[1].lower())
        with safe_output(out_path) as out:
            if driver is None:
                self._write_csv_export(out.tmp, fields, copied_feats)
            else:
                opts = QgsVectorFileWriter.SaveVectorOptions()
                opts.driverName = driver
                opts.layerName = LAYER
                w = QgsVectorFileWriter.create(out.tmp, fields, Qgis.WkbType.Point, WGS84,
                                               QgsProject.instance().transformContext(), opts)
                ok = w.hasError() == QgsVectorFileWriter.WriterError.NoError
                ok = ok and (not copied_feats or w.addFeatures(copied_feats)) and w.flushBuffer()
                why = w.errorMessage()
                del w
                if not ok:
                    raise OSError(" ".join(x for x in (tr("{file} was not written completely.").format(
                        file=os.path.basename(out_path)), why) if x))
        return {"path": out_path, "photos_dir": photos_dir, "count": len(copied_feats)}

    def _write_csv_export(self, out_path, fields, feats):
        from .archive_xlsx import guard_csv_cell

        names = [fields.at(i).name() for i in range(fields.count())]
        with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["lon", "lat"] + names)
            for feat in feats:
                pt = feat.geometry().asPoint() if not feat.geometry().isEmpty() else QgsPointXY(0, 0)
                # phone text must never become a spreadsheet formula (=, +, -, @ ...); numbers stay numbers
                w.writerow([pt.x(), pt.y()] + [guard_csv_cell(v)
                                               for v in (feat[n] if feat[n] is not None else "" for n in names)])

    def unify_surveyor_name(self, new_name, device_id=None, old_names=(), devices=()):
        """Unify surveyor name across the GeoPackage layer, photos.jsonl, and the live team table."""
        from .server import PhotoStore

        new_name = str(new_name or "").strip()[:40]
        if not new_name:
            return 0
        old_set = {str(x).strip()[:40] for x in (old_names or ()) if str(x).strip()}
        devices = {d for d in (device_id, *devices) if d}
        if self.server is not None and hasattr(self.server.store, "unify_name"):
            self.server.store.unify_name(new_name, old_names=old_set, devices=devices)
        else:
            PhotoStore(self._active_folder(), self.form()).unify_name(new_name, old_names=old_set, devices=devices)
        for r in self._photo_records.values():
            if is_member(r.get("device_id"), (r.get("surveyor"), r.get("by")), devices, old_set):
                r["surveyor"] = new_name
                r["by"] = new_name
        for dev, x in self.team.items():
            if is_member(dev, (x["pos"].get("name"),), devices, old_set):
                x["pos"]["name"] = new_name
        lyr = self._live_layer()
        changed = 0
        if lyr is not None:
            s_idx = lyr.fields().indexOf("surveyor")
            if s_idx >= 0:
                with unfiltered(lyr) as all_:
                    updates = {f.id(): {s_idx: new_name} for f in all_.getFeatures()
                               if is_member(f["device_id"], (f["surveyor"],), devices, old_set)}
                    if updates:
                        all_.dataProvider().changeAttributeValues(updates)
                        changed = len(updates)
                if changed:
                    lyr.triggerRepaint()
        if self._active_surveyor_filter in old_set:
            self._active_surveyor_filter = new_name
            self._apply_layer_filter()
        self._show_team(include_disk=True)
        return changed

    def block_device(self, device_id, reason="", name=""):
        """Block a device_id so future photos from it are refused and logged; existing photos stay untouched."""
        from .server import PhotoStore

        device_id = str(device_id or "").strip()[:64]
        if not device_id:
            return
        if self.server is not None and hasattr(self.server.store, "block_device"):
            self.server.store.block_device(device_id, reason=reason, name=name)
        else:
            PhotoStore(self._active_folder(), self.form()).block_device(device_id, reason=reason, name=name)
        self._show_team(include_disk=bool(self._photo_records))
        self._remind_unshare(name)

    def unblock_device(self, device_id):
        from .server import PhotoStore

        device_id = str(device_id or "").strip()[:64]
        if not device_id:
            return
        if self.server is not None and hasattr(self.server.store, "unblock_device"):
            self.server.store.unblock_device(device_id)
        else:
            PhotoStore(self._active_folder(), self.form()).unblock_device(device_id)
        self._show_team(include_disk=bool(self._photo_records))
        self._drive_retry()

    def save_daily_report(self, out_path, day=None):
        """Write the daily report (HTML or PDF) for all photos in the folder."""
        recs = self._all_photo_records(from_disk=True)
        return write_daily_report(out_path, recs, day=day)

    def _filter_selected_surveyor(self):
        sel = self._selected_surveyors()
        if not sel:
            self._say(tr("Select a field member in the list first."), "warn")
            return
        self.filter_by_surveyor(sel[0])
        self._say(tr("Showing only photos from {who}.").format(who=sel[0]["name"]))

    def _zoom_selected_surveyor(self):
        sel = self._selected_surveyors()
        if not sel:
            self._say(tr("Select a field member in the list first."), "warn")
            return
        if self.zoom_to_surveyor(sel[0]) is None:
            self._say(tr("No photos on the map for {who}.").format(who=sel[0]["name"]), "warn")

    def _toggle_today_filter(self, checked=False):
        self.filter_today(bool(checked))

    def _export_selected_surveyor(self):
        sel = self._selected_surveyors()
        if not sel:
            self._say(tr("Select a field member in the list first."), "warn")
            return
        who = sel[0]["name"]
        safe = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in who).strip("_") or "surveyor"
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export this member's photos…"),
            os.path.join(self._active_folder(), f"{safe}.gpkg"),
            "GeoPackage (*.gpkg);;CSV / Excel (*.csv *.xlsx)",
        )
        if path:
            try:
                res = self.export_surveyor_work(sel[0], path)
            except OSError as e:
                self._say(str(e), "warning")
                return
            self._say(tr("Exported {n} photos for {who}.").format(n=res["count"], who=who), "ok")

    def _unify_selected_surveyor(self):
        sel = self._selected_surveyors()
        if not sel:
            self._say(tr("Select a field member in the list first."), "warn")
            return
        names = set()
        devices = {r["device_id"] for r in sel if r.get("device_id")}
        for r in sel:
            names.update(r.get("names") or ())
            if r.get("name"):
                names.add(r["name"])
        new_name, ok = QInputDialog.getText(self, tr("Merge name spellings…"), tr("Unified field member name:"),
                                            text=sel[0]["name"])
        if ok and new_name.strip():
            n = self.unify_surveyor_name(new_name.strip(), old_names=names, devices=devices)
            self._say(tr("Unified name to {who} ({n} photos).").format(who=new_name.strip(), n=n), "ok")

    def _block_selected_device(self):
        sel = self._selected_surveyors()
        if not sel or not sel[0].get("device_id"):
            self._say(tr("Select a field member with a device ID in the list first."), "warn")
            return
        r = sel[0]
        if r.get("blocked"):
            self.unblock_device(r["device_id"])
            self._say(tr("Device {d} is unblocked.").format(d=r["device_id"]), "ok")
            return
        reason, ok = QInputDialog.getText(self, tr("Block device…"),
                                          tr("Reason for blocking {who}:").format(who=r["name"]),
                                          text=tr("Lost phone or left the team"))
        if ok:
            self.block_device(r["device_id"], reason=reason.strip(), name=r["name"])
            self._say(tr("Blocked device {d} ({who}). Existing photos are kept.").format(
                d=r["device_id"], who=r["name"]), "ok")

    def _device_store(self):
        from .server import PhotoStore

        if self.server is not None and hasattr(self.server.store, "approve_device"):
            return self.server.store
        return PhotoStore(self._active_folder(), self.form())

    def _approve_selected_device(self):
        sel = self._selected_surveyors()
        key = str(sel[0].get("device_id") or "") if sel else ""
        if not key:
            self._say(tr("Select a field member in the list first."), "warn")
            return
        if self._device_store().approve_device(key):
            self._say(tr("{who}: the new phone is approved. Their photos are accepted again.").format(
                who=sel[0].get("name") or key), "ok")
        else:
            self._say(tr("{who}: no new phone is waiting for approval.").format(who=sel[0].get("name") or key), "info")

    def _forget_selected_device(self):
        sel = self._selected_surveyors()
        key = str(sel[0].get("device_id") or "") if sel else ""
        if not key:
            self._say(tr("Select a field member in the list first."), "warn")
            return
        if self._device_store().forget_device(key):
            self._say(tr("{who}: the phone key is forgotten. The next phone that signs becomes the member's phone.").format(
                who=sel[0].get("name") or key), "ok")
        else:
            self._say(tr("{who}: no phone key was kept.").format(who=sel[0].get("name") or key), "info")

    def _save_daily_report_dialog(self):
        day = dt.datetime.now().astimezone().strftime("%Y-%m-%d")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Daily report…"),
            os.path.join(self._active_folder(), f"daily_report_{day}.pdf"),
            "PDF (*.pdf);;HTML (*.html)",
        )
        if path:
            try:
                self.save_daily_report(path, day=day)
            except OSError as e:
                self._say(str(e), "warning")
                return
            self._say(tr("Daily report saved: {p}").format(p=path), "ok")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _team_menu(self, pos):
        it = self.team_list.itemAt(pos)
        if it is not None and not it.isSelected():
            it.setSelected(True)
        from ..menus.panels import Popup
        from ..menus.specs.panels import field_spec

        menu = Popup(self, field_spec(self._field_subjects(), self._active_today_filter))
        menu.popup(self.team_list.viewport().mapToGlobal(pos))

    def _field_subjects(self):
        return tuple((r.get("device_id") or "", r.get("name") or "") for r in self._selected_surveyors())

    def _field_action(self, subjects, method, checked):
        if method == "_toggle_today_filter":
            self._toggle_today_filter(checked)
        elif method in ("show_all_photos", "_save_daily_report_dialog") or subjects == self._field_subjects():
            getattr(self, method)()
        else:
            self._say(tr("Select a field member in the list first."), "warn")

    def qr_mode_value(self):
        return self.qr_mode.currentData() or "shared"

    def set_qr_mode(self, mode):
        from .server import PhotoStore

        mode = "per_surveyor" if mode == "per_surveyor" else "shared"
        idx = self.qr_mode.findData(mode)
        if idx >= 0 and self.qr_mode.currentIndex() != idx:
            self.qr_mode.blockSignals(True)
            self.qr_mode.setCurrentIndex(idx)
            self.qr_mode.blockSignals(False)
        QgsSettings().setValue(KEY + "qr-mode", mode)
        if self.server is not None and hasattr(self.server.store, "set_qr_mode"):
            self.server.store.set_qr_mode(mode)
        else:
            PhotoStore(self._active_folder(), self.form()).set_qr_mode(mode)
        self.shared_qr_btn.setVisible(mode == "shared")
        return mode

    def _on_qr_mode_changed(self):
        mode = self.set_qr_mode(self.qr_mode.currentData() or "shared")
        if mode == "per_surveyor":
            self._say(tr("Per-member QR mode: each field member needs their own QR code (Field member QR code…)."))
        else:
            self.show_shared_qr()
        self._drive_retry()

    def _current_base_url(self):
        if self._base_qr_url:
            return self._base_qr_url
        if self.server is not None:
            from ..gps.source import local_addresses

            ips = local_addresses()
            return self.server.url(ips[0] if ips else "127.0.0.1")
        from . import bridge

        return bridge.phone_url(bridge.load_key(QgsSettings()), lang(), self._drive_pk())

    def _drive_pk(self):
        """This computer's handover public key for the phone link when this project takes photos through Google
        Drive, else None (the link stays as it was)."""
        if not self.drive_enabled():
            return None
        if self.server is not None:
            return self.server.handover.public
        from .handover import HandoverKey

        return HandoverKey(self._cert_folder()).public

    def _refresh_drive_link(self):
        """The bridge link with or without &d=1&pk= after the box changes, while the bridge is up."""
        from . import bridge

        self._tell_drive()
        if self.bridge is None or not self._base_qr_url.startswith(bridge.PAGE_URL):
            return
        url = bridge.phone_url(bridge.load_key(QgsSettings()), lang(), self._drive_pk())
        if self.server is not None and getattr(self.server, "tunnel_host", ""):
            url += f"&t={self.server.tunnel_host}"
        self._base_qr_url = self._base_qr_tip = url
        self._show_qr(url, url)
        self.url.setText(bridge.PAGE_URL.split("://", 1)[1])

    def _refresh_org_link(self):
        from . import bridge

        if self.server is not None and self.bridge is not None:
            self.server.org_host = bridge.org_host()
            self._start_mailbox()
        if self.bridge is None or not self._base_qr_url.startswith(bridge.PAGE_URL):
            return
        url = bridge.phone_url(bridge.load_key(QgsSettings()), lang(), self._drive_pk())
        if self.server is not None and getattr(self.server, "tunnel_host", ""):
            url += f"&t={self.server.tunnel_host}"
        self._base_qr_url = self._base_qr_tip = url
        if self.qr_mode.currentData() != "per_surveyor":
            self._show_qr(url, url)
            self.url.setText(bridge.PAGE_URL.split("://", 1)[1])

    def _open_org_relay(self):
        from .org_relay_dialog import OrgRelayDialog

        dlg = OrgRelayDialog(self, on_changed=self._refresh_org_link)
        dlg.exec()

    def _open_brand(self):
        from .brand_dialog import BrandDialog

        dlg = BrandDialog(self, self)
        dlg.exec()

    def show_shared_qr(self):
        base = self._current_base_url()
        if base:
            self._show_qr(base, self._base_qr_tip or base)
            self._say(tr("Showing the shared team QR code."))
        return base

    def issue_surveyor_qr(self, name, surveyor_id=None, rotate=False):
        from .server import PhotoStore

        name = str(name or "").strip()[:40]
        if not name:
            raise ValueError("surveyor name required")
        if self.server is not None and hasattr(self.server.store, "issue_surveyor_key"):
            entry = self.server.store.issue_surveyor_key(name, surveyor_id=surveyor_id, rotate=rotate)
        else:
            entry = PhotoStore(self._active_folder(), self.form()).issue_surveyor_key(
                name, surveyor_id=surveyor_id, rotate=rotate
            )
        base = self._current_base_url()
        frag = f"sk={entry['secret']}&sn={quote(entry['name'])}"
        url = f"{base}&{frag}" if "#" in base else f"{base}#{frag}"
        self._show_qr(url, f"{entry['name']} — {url}")
        self._qr_who = entry["name"]
        self.url.setText(f"{entry['name']} ({entry['id']})")
        self._show_team(include_disk=True)
        self._drive_retry()
        return {"id": entry["id"], "name": entry["name"], "secret": entry["secret"], "url": url}

    def revoke_surveyor_qr(self, target, reason=""):
        from .server import PhotoStore

        dev_id, s_name, _names = self._resolve_target(target)
        key = dev_id or s_name or str(target or "").strip()
        if self.server is not None and hasattr(self.server.store, "revoke_surveyor_key"):
            res = self.server.store.revoke_surveyor_key(key, reason=reason)
        else:
            res = PhotoStore(self._active_folder(), self.form()).revoke_surveyor_key(key, reason=reason)
        self._show_team(include_disk=True)
        if res:
            self._say(tr("To end access completely, also make a new code for everyone (Replace QR code) once you stop."),
                      "warn", 12)
            self._remind_unshare(res.get("name") if isinstance(res, dict) else s_name)
        return res

    def _office_folder_now(self):
        """The office's Drive folder under the code of now, "" when Drive is off or it is not on this computer."""
        from . import bridge, drive

        if not self.drive_enabled():
            return ""
        try:
            return next(iter(drive.office_folders(self._drive_roots(), bridge.load_key(QgsSettings()))), "")
        except OSError:
            return ""

    def _remind_unshare(self, who="", folder=None):
        """Someone was removed here, but their Google account still opens the office's Drive folder: only the person who
        shares the folder can end that, so say it and open the folder. folder: another one than that of now."""
        if folder is None:
            if not self.drive_enabled():
                return
            folder = self._office_folder_now()
        from ..version import APP_NAME

        who = "" if nameless(who) else str(who)
        text = (tr("{who} may still open the office's folder in Google Drive, and see or delete the photos in it. "
                   "Remove {who} from the sharing of this folder in Google Drive.").format(who=who) if who else
                tr("Whoever the office's folder in Google Drive is shared with can still see or delete the photos in "
                   "it. Remove those who left from the sharing of this folder in Google Drive."))
        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(text))
        if folder:
            btn = QPushButton(tr("Open folder"))
            btn.clicked.connect(lambda: self._show_in_explorer(folder))
            item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)      # stays until it is closed

    def _surveyor_qr_dialog(self):
        sel = self._selected_surveyors()
        default_name = sel[0]["name"] if sel and sel[0].get("name") not in (None, "", tr("Unknown"), tr("(no name)")) else ""
        sid = sel[0].get("device_id") if sel and str(sel[0].get("device_id") or "").startswith("srv_") else None
        name, ok = QInputDialog.getText(self, tr("Field member QR code…"), tr("Field member name:"), text=default_name)
        if ok and name.strip():
            info = self.issue_surveyor_qr(name.strip(), surveyor_id=sid, rotate=False)
            self._say(tr("QR code ready for {who}.").format(who=info["name"]), "ok")
            self.show_tab("photos")

    def _replace_selected_surveyor_qr(self):
        sel = self._selected_surveyors()
        if not sel or not sel[0].get("name"):
            self._say(tr("Select a field member in the list first."), "warn")
            return
        r = sel[0]
        sid = r.get("device_id") if str(r.get("device_id") or "").startswith("srv_") else None
        info = self.issue_surveyor_qr(r["name"], surveyor_id=sid, rotate=True)
        self._say(tr("Issued a new QR code for {who}; their old QR code is now invalid.").format(who=info["name"]), "ok")


    def photo_to_place(self):
        """The selected photo of the photos layer, else the last one received."""
        lyr = self._live_layer()
        if lyr is not None:
            for f in lyr.getSelectedFeatures():
                if f["photo"] and os.path.isfile(f["photo"]):
                    return f["photo"]
        return self._last_photo if self._last_photo and os.path.isfile(self._last_photo) else None

    def _place_photo(self):
        from .. import quick_align

        path = self.photo_to_place()
        if path is None:
            self._say(tr("Select a photo on the map, or take one first."), "warn")
            return
        quick_align.start(self.plugin, path)

    def _send_guide(self):
        lyr = self.iface.activeLayer()
        if self.server is None:
            self._say(tr("Press «Start receiving photos» first."), "warn")
            return
        if not isinstance(lyr, QgsVectorLayer) or not lyr.isSpatial():
            self._say(tr("Choose a layer of points, lines or polygons in the Layers panel first."), "warn")
            return
        feats = list(lyr.getSelectedFeatures())
        if not feats:
            if row_count.more_than(lyr, MAX_GUIDE_FEATURES):
                self._say(tr("Select the features to send (at most {n}).").format(n=MAX_GUIDE_FEATURES), "warn")
                return
            feats = list(lyr.getFeatures())
        cut = None
        if len(feats) > MAX_GUIDE_FEATURES:
            cut = tr("Only the first {n} of the {total} selected features were sent to the phones' guide.").format(
                n=MAX_GUIDE_FEATURES, total=len(feats))
        self._set_guide(guide_items(lyr, feats), cut)

    def send_indoor(self, units):
        """The rooms of the indoor map go to the phones (needs a started session): (rooms sent, levels)."""
        from .server import indoor_payload

        levels, rooms = indoor_items(units)
        n = self.server.set_indoor(indoor_payload(levels, rooms))
        return n, len(levels)

    def _set_guide(self, items, message):
        if self.server is None:
            return
        n = self.server.set_guide(items)
        self._say(message or tr("{n} features sent to the phones' guide.").format(n=n), "ok")

    def _answers(self, r):
        labels = {f["name"]: f["label"] for f in (self.server.store.form if self.server is not None else [])}
        yes_no = {True: tr("Yes"), False: tr("No")}
        return "".join(f"\n{labels.get(k, k)}: {yes_no.get(v, v) if isinstance(v, bool) else v}"
                       for k, v in (r.get("fields") or {}).items())

    def _open_folder(self):
        """The photos folder is made when Start is pressed; Open makes it too, so it always opens."""
        folder = self._folder()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self._say(tr("It could not be done: {e}").format(e=e), "warn")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _notify(self, text, layer=None):
        """Tell the user something arrived from a phone: a message above the map (with a button to see it)
        and, when Biruni is not the window in front, a Windows notification."""
        from ..version import APP_NAME

        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(text))
        if layer is not None:
            btn = QPushButton(tr("Show"))
            btn.clicked.connect(lambda: (self.iface.setActiveLayer(layer), self.iface.zoomToActiveLayer()))
            item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Success, 6)
        mw = self.iface.mainWindow()
        if not mw.isActiveWindow() or mw.isMinimized():
            from qgis.PyQt.QtWidgets import QSystemTrayIcon

            if QSystemTrayIcon.isSystemTrayAvailable():
                if getattr(self, "_tray", None) is None:
                    from .. import icons

                    self._tray = QSystemTrayIcon(icons.app_icon(), self)
                self._tray.show()
                self._tray.showMessage(APP_NAME, text, QSystemTrayIcon.MessageIcon.Information, 6000)

    def _office_encrypts(self):
        from . import recipients

        return not recipients.is_plain(self._cert_folder())

    def _on_answers(self, rec):
        """A photo that is on the map already got answers it did not have."""
        self._photo_records[rec["id"]] = rec
        lyr = self._live_layer()
        if lyr is None:
            return
        try:
            form_columns(lyr, self.server.store.form, [rec])
            add_records(lyr, [rec], answers=True)
        except OSError as e:
            self._say(tr("It could not be done: {e}").format(e=e), "warn")

    def _on_photos(self, records):
        lyr = self._live_layer()
        if lyr is None:  # removed from the map: bring it back
            try:
                self.layer = lyr = open_layer(self._folder() if self.server is None else self.server.store.folder)
                form_columns(lyr, self.server.store.form if self.server is not None else self.form())
            except OSError as e:
                self._say(tr("It could not be done: {e}").format(e=e), "warn")
                return
        try:
            form_columns(lyr, self.server.store.form if self.server is not None else [], records)
            added = add_records(lyr, records)
        except OSError as e:
            self._say(tr("Photo saved, but not added to the map ({e}). It is added next time.").format(e=e), "warn")
            return
        steps = [r["id"] for r in records if r.get("pos_src") == "steps"]
        if steps:       # a step-placed photo that comes after its segment was closed is placed at once
            if getattr(self, "_tracks", None) is None and self.server is not None:
                from .shift_tracks import TrackStore

                self._tracks = TrackStore(self.server.store.folder)
            self._reconcile_steps(ids=set(steps))
        seen_ids = getattr(self, "_seen_photo_ids", None)
        if seen_ids is None:
            self._seen_photo_ids = seen_ids = set()
        new_recs = [r for r in records if r["id"] not in seen_ids]
        for r in new_recs:
            seen_ids.add(r["id"])
        for r in records:
            if not r.get("route"):
                r["route"] = ("relay" if r.get("preview")
                              else {"local": "lan", "bridge": "direct", "own": "tunnel"}
                              .get(self.mode.currentData(), ""))
            self._photo_records[r["id"]] = r
            dev = r.get("device_id") or ""
            if dev and dev in self.team:
                self.team[dev]["at"] = time.time()
                if r.get("by"):
                    self.team[dev]["pos"]["name"] = r["by"]
                if not self.team[dev]["pos"].get("route") and r.get("route"):
                    self.team[dev]["pos"]["route"] = r["route"]
        self._show_team()
        self.received += len(new_recs)
        self.count.setText(tr("Photos received: {n}").format(n=self.received))
        if self.server is not None:   # how much this session has taken (the drive can fill up)
            mb = getattr(self.server, "session_bytes", 0) / (1024 * 1024)
            self.count.setToolTip(tr("Received in this session: {s} MB").format(s=f"{mb:.0f}"))
        # a full original replacing its preview is the same photo: told once, when the first copy came
        if new_recs:
            senders = sorted({r.get("by") or r.get("device") or tr("a phone") for r in new_recs})
            self._notify(tr("{n} photos received from {who}.").format(n=len(new_recs), who=", ".join(senders))
                         if len(new_recs) > 1 else tr("A photo was received from {who}.").format(who=senders[0]), lyr)
        r = records[-1]
        self._last_photo = r["photo"]
        pm = QPixmap(r["photo"])
        if not pm.isNull():
            self.thumb.setPixmap(pm.scaled(280, 200, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        acc = (" · " + _lri(f"± {r['acc']:.0f} m")) if r.get("acc") is not None else ""
        prev_tag = (" · " + tr("preview")) if r.get("preview") else ""
        bare = [x for x in records if x.get("plain")]
        if bare and self._office_encrypts():
            if r.get("plain"):
                prev_tag += " · " + tr("not encrypted")
            if not self._told_bare:
                self._told_bare = True      # once a session
                self._say(tr("A photo from {who} arrived without encryption, although this office encrypts its photos. "
                             "It was kept. The choice may not have reached the phone yet: ask them to open the page "
                             "while this computer is receiving.").format(
                                 who=bare[-1].get("by") or tr("a phone")), "warn", 20)
        self.last_info.setText(safe_shown(" · ".join(x for x in (r.get("kind"), r.get("taken", "").replace("T", " ")[:19]) if x)
                               + acc + prev_tag + (f"\n{r['note']}" if r.get("note") else "") + self._answers(r)))
        canvas = self.iface.mapCanvas()
        xf = QgsCoordinateTransform(WGS84, canvas.mapSettings().destinationCrs(), QgsProject.instance())
        geoms = []
        for f in added:
            g = QgsGeometry(f.geometry())
            try:
                g.transform(xf)
            except Exception:  # noqa: BLE001 - a flash is only a courtesy
                continue
            geoms.append(g)
            if not canvas.extent().contains(g.asPoint()):
                canvas.setCenter(g.asPoint())
                canvas.refresh()
        if geoms:
            canvas.flashGeometries(geoms, canvas.mapSettings().destinationCrs(), QColor("#2CC5B4"),
                                   QColor("#FFFFFF"), 3, 300)

    # ---- Google Drive intake & handover key backup -------------------------------------------------------------------
    def _cert_folder(self):
        return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni")

    def drive_enabled(self):
        return bool(QgsProject.instance().readBoolEntry(P_SCOPE, P_DRIVE, False)[0])

    def _drive_roots(self):
        try:
            raw = json.loads(QgsSettings().value(DRIVE_ROOTS, "") or "[]")
        except (TypeError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        out, seen = [], set()
        for p in raw:
            p = str(p or "").strip()
            if not p:
                continue
            key = os.path.normcase(os.path.normpath(p))
            if key not in seen:
                seen.add(key)
                out.append(p)
        return out

    def _fill_drive_list(self, roots):
        """The folders of Google Drive: a path reads from left to right, at the panel's own side."""
        self.drive_list.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.drive_list.clear()
        self.drive_list.addItems(roots)
        if is_rtl():
            for i in range(self.drive_list.count()):
                self.drive_list.item(i).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _set_drive_roots(self, roots):
        out, seen = [], set()
        for p in roots or ():
            p = str(p or "").strip()
            if not p:
                continue
            key = os.path.normcase(os.path.normpath(p))
            if key not in seen:
                seen.add(key)
                out.append(p)
        QgsSettings().setValue(DRIVE_ROOTS, json.dumps(out))
        self._fill_drive_list(out)
        if self.drive is not None:
            self.drive.roots = list(out)
        if not out:
            self.drive_state.setText(tr("Add the folder Google Drive for desktop syncs to, for example G:\\My Drive."))
            self.drive_state.setToolTip("")
        elif self.server is None:
            self.drive_state.setText(tr("Google Drive is checked while Field Photos is started."))
            self.drive_state.setToolTip("")
        self._office_folder_state(create=False)
        self._tell_drive()

    def _add_drive_root(self):
        d = QFileDialog.getExistingDirectory(self, tr("Google Drive folder on this computer"), os.path.expanduser("~"))
        if not d:
            return
        self._set_drive_roots(self._drive_roots() + [d])
        if self.server is not None and self.drive is None and self.drive_enabled():
            self._start_drive()

    def _remove_drive_root(self):
        rows = sorted({idx.row() for idx in self.drive_list.selectedIndexes()}, reverse=True)
        if not rows:
            r = self.drive_list.currentRow()
            if r >= 0:
                rows = [r]
        if not rows:
            return
        roots = self._drive_roots()
        for r in rows:
            if 0 <= r < len(roots):
                roots.pop(r)
        self._set_drive_roots(roots)

    def _show_drive_idle_state(self, roots=None):
        if roots is None:
            roots = self._drive_roots()
        if not roots:
            self.drive_state.setText(tr("Add the folder Google Drive for desktop syncs to, for example G:\\My Drive."))
        else:
            self.drive_state.setText(tr("Google Drive is checked while Field Photos is started."))
        self.drive_state.setToolTip("")

    def _drive_made(self):
        raw = QgsSettings().value(DRIVE_MADE, "")
        if isinstance(raw, list):
            return [str(x) for x in raw if x]
        try:
            data = json.loads(raw or "[]")
        except (TypeError, ValueError):
            return []
        return [str(x) for x in data if x] if isinstance(data, list) else []

    def _record_drive_made(self, tag):
        if not tag:
            return
        made = self._drive_made()
        if tag not in made:
            made.append(tag)
            QgsSettings().setValue(DRIVE_MADE, json.dumps(made))

    @staticmethod
    def _office_not_found_text(name):
        return tr(
            "The office folder ({name}) is not in Google Drive on this computer. If Google Drive is still starting, "
            "wait; otherwise make it and share it again."
        ).format(name=name)

    def _office_folder_state(self, create=False):
        from . import bridge, drive

        roots = self._drive_roots()
        k = bridge.load_key(QgsSettings()) if self.drive_enabled() and roots else ""
        if not self.drive_enabled() or not k or not roots:
            self._office_path = None
            for w in (self.drive_share, self.drive_show_btn, self.drive_copy_btn, self.drive_make_btn):
                w.hide()
            return None
        name = drive.folder_name(k)
        if create:
            path, _ = drive.ensure_office_folder(roots, k)
        else:
            found = drive.office_folders(roots, k)
            path = found[0] if found else None
        if path:
            self._office_path = path
            self.drive_share.setText(tr(
                "Office folder: {path}. Share it with each field member's Google account as Editor "
                "(right-click → Google Drive → Share, or from drive.google.com). "
                "The field member then chooses it once on the phone."
            ).format(path=_lri(path)))
            self.drive_share.show()
            self.drive_show_btn.show()
            self.drive_copy_btn.show()
            self.drive_make_btn.hide()
            return path
        self._office_path = None
        self.drive_share.setText(self._office_not_found_text(name))
        self.drive_share.show()
        self.drive_show_btn.hide()
        self.drive_copy_btn.hide()
        self.drive_make_btn.show()
        return None

    def _show_office_folder(self):
        path = self._office_path
        if not path or not os.path.isdir(path):
            path = self._office_folder_state(create=False)
        if path:
            self._show_in_explorer(path)

    @staticmethod
    def _show_in_explorer(path):
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _copy_office_name(self):
        from . import bridge, drive

        if self._office_path:
            name = os.path.basename(self._office_path)
        else:
            k = bridge.load_key(QgsSettings())
            name = drive.folder_name(k) if k else ""
        cb = QApplication.clipboard()
        if cb is not None and name:
            cb.setText(name)

    def _make_office_folder(self):
        from . import bridge, drive

        path = self._office_folder_state(create=True)
        if path:
            k = bridge.load_key(QgsSettings())
            if k:
                self._record_drive_made(drive.room_tag(k))
        self._refresh_guide()

    def _on_drive_toggled(self, on):
        proj = QgsProject.instance()
        if on:
            if not proj.readBoolEntry(P_SCOPE, P_NOTICE, False)[0]:
                if not self._confirm_drive():
                    self.drive_box.blockSignals(True)
                    self.drive_box.setChecked(False)
                    self.drive_box.blockSignals(False)
                    return
            proj.writeEntryBool(P_SCOPE, P_DRIVE, True)
            proj.writeEntryBool(P_SCOPE, P_NOTICE, True)
            proj.setDirty(True)
            if not self._drive_roots():
                from . import drive

                suggested = drive.suggest_roots()
                if suggested:
                    self._set_drive_roots(suggested)
            roots = self._drive_roots()
            self._fill_drive_list(roots)
            self._show_drive_ui(True)
            if self.server is None:
                self._open_drive_setup()
            self._show_key_state()
            if not self._is_key_backed_up():
                self._nudge_backup()
            from . import bridge, drive

            k = bridge.load_key(QgsSettings())
            tag = drive.room_tag(k) if k else ""
            should_create = bool(tag and tag not in self._drive_made())
            path = self._office_folder_state(create=should_create)
            if should_create and path:
                self._record_drive_made(tag)
            if self.server is not None:
                self._start_drive()
            if self.drive is None:
                self._show_drive_idle_state(roots)
        else:
            proj.removeEntry(P_SCOPE, P_DRIVE)
            proj.setDirty(True)
            self._show_drive_ui(False)
            self._stop_drive()
            self._office_folder_state(create=False)
        self._refresh_drive_link()

    def _confirm_drive(self):
        self._default_seal_choice()     # a new office may come here before its first start: say what will really happen
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Google Drive for this project"))
        box.setText(
            tr("Use the organisation's email for this account, not a personal one.")
            + "\n\n"
            + (tr(
                "With this on, phones may send this project's photos through Google Drive.\n\n"
                "This office receives photos as normal pictures: anyone who can open the office's Google Drive folder can "
                "see them, with their location and notes. To lock them instead, choose Encrypted pictures on the Safety "
                "tab.\n\n"
                "The files are kept in the Google account the phone signs in to, on Google's servers, which may be outside "
                "Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and counts against the "
                "storage of, the field member's Google account. If this project's data must stay in the Kingdom (GEOSA "
                "rules), get approval from whoever is responsible first.\n\n"
                "This is for this project only; it stays off for every other project."
            ) if self.seal_off.isChecked() else tr(
                "With this on, phones may send this project's photos through Google Drive.\n\n"
                "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
                "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
                "hidden.\n\n"
                "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
                "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
                "counts against the storage of, the field member's Google account. If this project's data must stay in the "
                "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
                "This is for this project only; it stays off for every other project."
            ))
        )
        on_btn = box.addButton(tr("Turn on"), QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec()
        if box.clickedButton() is not on_btn:
            return False
        self._ask_drive_owner()
        return True

    def _ask_drive_owner(self):
        from ..health import owners

        cur = (owners.load(self._cert_folder()).get("services") or {}).get("drive") or {}
        name, ok = QInputDialog.getText(
            self,
            tr("Google Drive account owner"),
            tr("Who is responsible for the Google Drive account the office uses? It is kept on this computer only, so the team knows whom to ask if the account is locked or that person leaves. You can skip it.")
            + "\n\n" + tr("Full name of the person responsible:"),
            text=cur.get("owner") or "",
        )
        if not ok:
            return
        email, ok2 = QInputDialog.getText(
            self,
            tr("Google Drive account owner"),
            tr("The email of that Google Drive account. Better the organisation's email than a personal one, so the "
               "account stays with the office.")
            + "\n\n" + tr("Email:"),
            text=cur.get("email") or "",
        )
        if not ok2:
            return
        if name.strip() or email.strip():
            owners.set_owner(self._cert_folder(), "drive", name.strip(), email.strip())

    def _nudge_backup(self):
        if self._keys_quiet():
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(tr("Back up this computer's key"))
        box.setText(tr(
            "Photos sent through Google Drive are locked for this computer's key. If the key is lost (Windows "
            "reinstalled, disk replaced, another user account), photos still waiting in Google Drive can never be "
            "opened by anyone. The backup is one small file protected by a password you choose. Keep it away from "
            "this computer."
        ))
        now_btn = box.addButton(tr("Back up now…"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Later"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(now_btn)
        box.exec()
        if box.clickedButton() is now_btn:
            self._backup_key()

    def drive_clean(self):
        v = QgsProject.instance().readEntry(P_SCOPE, P_CLEAN, "keep")[0]
        return v if v in ("manual", "auto", "keep") else "keep"

    def _on_drive_clean_changed(self, _i=None):
        v = self.drive_clean_box.currentData()
        if v == "keep":
            QgsProject.instance().removeEntry(P_SCOPE, P_CLEAN)
        else:
            QgsProject.instance().writeEntry(P_SCOPE, P_CLEAN, v)
        if self.server is not None:
            self.server.drive_clean = v

    def _sync_drive(self):
        v = self.drive_clean()
        self.drive_clean_box.blockSignals(True)
        self.drive_clean_box.setCurrentIndex(max(0, self.drive_clean_box.findData(v)))
        self.drive_clean_box.blockSignals(False)
        if self.server is not None:
            self.server.drive_clean = v
        on = self.drive_enabled()
        self.drive_box.blockSignals(True)
        self.drive_box.setChecked(on)
        self.drive_box.blockSignals(False)
        self._show_drive_ui(on)
        roots = self._drive_roots()
        self._fill_drive_list(roots)
        if on:
            self._show_key_state()
        self._office_folder_state(create=False)
        if self.server is not None:
            if on and roots:
                self._start_drive()
            else:
                self._stop_drive()
                if on:
                    self._show_drive_idle_state(roots)
        elif on:
            self._show_drive_idle_state(roots)
        self._refresh_drive_link()

    def _start_drive(self):
        from . import bridge, drive

        roots = self._drive_roots()
        if not self.drive_enabled() or not roots or self.server is None or self.drive is not None:
            return
        self._office_folder_state(create=False)
        k = bridge.load_key(QgsSettings())
        self._drive_last = {"new": 0, "refused": 0, "reasons": []}
        self.drive = drive.DriveIntake(
            roots, self.server.store, self.server.handover, k, self.server.events, interval=drive.INTERVAL
        )
        self.drive.start()
        self.drive_state.setText(tr("Checking Google Drive…"))
        self.drive_state.setToolTip("")

    def _stop_drive(self):
        if self.drive is not None:
            self.drive.stop()
            self.drive = None
        if self.drive_enabled():
            self._show_drive_idle_state(self._drive_roots())

    def _drive_retry(self):
        if self.drive is not None:
            self.drive.retry_refused()
        else:
            from . import drive

            drive.forget_refused(self._active_folder())

    def _on_drive(self, ev):
        if "error" in ev:
            self.drive_state.setText(tr("Google Drive could not be checked: {e}").format(e=ev.get("error") or ""))
            self.drive_state.setToolTip("")
            return
        if int(ev.get("folders") or 0) == 0:
            from . import bridge, drive

            k = self.drive.k if self.drive is not None else bridge.load_key(QgsSettings())
            self.drive_state.setText(self._office_not_found_text(drive.folder_name(k)))
            self.drive_state.setToolTip("")
            return
        if self._drive_last is None:
            self._drive_last = {"new": 0, "refused": 0, "reasons": []}
        st = self._drive_last
        st["new"] += int(ev.get("new") or 0)
        if ev.get("new"):
            self._refresh_guide()   # a phone wrote into the office folder: it is shared
        refused = ev.get("refused") or []
        st["refused"] += len(refused)
        for item in refused:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                st["reasons"].append(f"{item[0]}: {item[1]}")
            else:
                st["reasons"].append(str(item))
        st["reasons"] = st["reasons"][-10:]
        at = ev.get("at")
        t = time.strftime("%H:%M", time.localtime(at if at is not None else time.time()))
        self.drive_state.setText(
            tr("Google Drive checked at {t}. Received: {n}. Refused: {r}.").format(t=t, n=st["new"], r=st["refused"])
        )
        self.drive_state.setToolTip("\n".join(st["reasons"]))

    def _pc_kid(self):
        from . import drive
        from .handover import HandoverKey

        pub = self.server.handover.public if self.server is not None else HandoverKey(self._cert_folder()).public
        return drive.key_id(pub)

    def _key_backup_info(self):
        try:
            d = json.loads(QgsSettings().value(KEY_BACKUP, "") or "{}")
        except (TypeError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _record_key_backup(self, kid, at=None, v=2):
        QgsSettings().setValue(KEY_BACKUP, json.dumps({"kid": kid, "at": at or time.strftime("%Y-%m-%d"), "v": v}))

    def _is_keys_backed_up_v2(self):
        info = self._key_backup_info()
        return self._is_key_backed_up() and info.get("v") == 2

    def _show_keys_state(self):
        from . import recipients

        if not hasattr(self, "keys_hint"):
            return
        try:
            d = recipients.load(self._cert_folder())
        except Exception:  # noqa: BLE001
            d = {"r": []}
        roles = [e["role"] for e in d["r"]]
        parts = []
        if self._is_keys_backed_up_v2():
            parts.append(tr("Keys backed up on {date}.").format(date=self._key_backup_info().get("at") or ""))
        elif self._keys_quiet():
            parts.append(tr("Photos are not encrypted, so they do not depend on the keys. A key backup still keeps the "
                            "same QR codes working on a new computer."))
        elif recipients.is_plain(self._cert_folder()):
            parts.append(tr("Encrypted photos taken before may still be on their way: keep the keys until they "
                            "arrive. The keys are not backed up."))
        else:
            parts.append(tr("The keys are not backed up: if this computer is lost, photos on their way cannot be "
                            "opened and every phone must scan a new code."))
        parts.append(tr("Backup computers: {n}.").format(n=roles.count("backup")))
        parts.append(tr("Emergency key: made.") if "emergency" in roles else tr("Emergency key: not made."))
        self.keys_hint.setText(" ".join(parts))

    def _nag_keys_once(self):
        """From the first day: until a v2 key backup exists, remind once per session when Field Photos starts."""
        if getattr(self, "_keys_nagged", False) or self._is_keys_backed_up_v2() or self._keys_quiet():
            return
        self._keys_nagged = True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(tr("Back up keys…"))
        box.setText(tr(
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, photos still on "
            "their way can never be opened and every field member must scan a new code. The backup is one small file "
            "locked with a strong password; keep it away from this computer."))
        now_btn = box.addButton(tr("Back up now…"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Later"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(now_btn)
        box.setWindowModality(Qt.WindowModality.NonModal)   # a reminder: it never blocks starting Field Photos
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def done(btn):
            if btn is now_btn:
                self._backup_key()

        box.buttonClicked.connect(done)
        self._keys_nag_box = box
        box.show()

    def _backup_pc_dialog(self):
        from .keys_dialogs import backup_pc_dialog

        backup_pc_dialog(self)

    def _emergency_dialog(self):
        from .keys_dialogs import emergency_dialog

        emergency_dialog(self)

    def _recipients_dialog(self):
        from .keys_dialogs import recipients_dialog

        recipients_dialog(self)

    def _open_system_health(self):
        from ..health.dialog import open_health_dialog

        open_health_dialog(self.plugin)

    def _is_key_backed_up(self):
        info = self._key_backup_info()
        return bool(info.get("kid") and info.get("kid") == self._pc_kid())

    def _show_key_state(self):
        if not self.drive_enabled():
            return
        info = self._key_backup_info()
        self.key_backup_btn.setVisible(info.get("kid") != self._pc_kid())
        if info.get("kid") == self._pc_kid():
            self.key_hint.setText(tr("Key backed up on {date}.").format(date=info.get("at") or ""))
        elif self._keys_quiet():
            self.key_hint.setText("")
        else:
            self.key_hint.setText(tr(
                "This computer's key is not backed up. If it is lost, photos waiting in Google Drive can never be "
                "opened."
            ))

    def _secure_plugin(self):
        try:
            t = self.plugin.theme.tokens()
            if isinstance(t, dict) and "window" in t and "icon_disabled" in t:
                return self.plugin
        except Exception:  # noqa: BLE001
            pass
        return None

    def _ask_backup_password(self):
        from ..secure import passwords, widgets

        p = self._secure_plugin()
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Back up this computer's key"))
        widgets.style_dialog(dlg, p)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(8)
        v.addWidget(widgets.header(tr("Back up this computer's key"),
                                   tr("Nobody can recover this password."), "key", p))
        v.addWidget(widgets.label(tr("Password"), "SecSub"))
        pw1 = widgets.PasswordField(tr("Password"), p)
        v.addWidget(pw1)
        meter = widgets.StrengthMeter(passwords.MIN_ADMIN)
        v.addWidget(meter)
        v.addWidget(widgets.label(tr("Repeat the password"), "SecSub"))
        pw2 = widgets.PasswordField(tr("Repeat the password"), p)
        v.addWidget(pw2)
        err = widgets.label("", "SecError")
        err.hide()
        v.addWidget(err)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        ok = widgets.primary(tr("Back up…"))
        ok.setEnabled(False)
        row.addWidget(cancel)
        row.addWidget(ok)
        v.addLayout(row)

        def refresh(*_):
            good = meter.update_for(pw1.text())
            same = bool(pw1.text()) and pw1.text() == pw2.text()
            if pw2.text() and not same:
                err.setText(tr("The two passwords do not match."))
                err.show()
            else:
                err.hide()
            ok.setEnabled(bool(good and same))

        pw1.changed.connect(refresh)
        pw2.changed.connect(refresh)
        cancel.clicked.connect(dlg.reject)
        ok.clicked.connect(dlg.accept)
        dlg.resize(440, 0)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return pw1.text()

    def _backup_key(self):
        from . import drive, handover

        pw = self._ask_backup_password()
        if not pw:
            return
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        base_dir = docs if os.path.isdir(docs) else os.path.expanduser("~")
        kid = self._pc_kid()
        default_path = os.path.join(base_dir, f"biruni-office-keys-{kid}.biruni-key")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Back up this computer's key"), default_path, tr("Biruni key backup (*.biruni-key)")
        )
        if not path:
            return
        try:
            pub = handover.backup_v2(self._cert_folder(), path, pw)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Back up this computer's key"), tr("It could not be done: {e}").format(e=e))
            return
        self._record_key_backup(drive.key_id(pub))
        self._show_key_state()
        self._show_keys_state()
        self._say(tr("Key backed up."), "ok")

    def _restore_key(self):
        from . import drive, handover
        from ..secure import widgets

        if self.server is not None:
            QMessageBox.warning(self, tr("Restore keys from backup…"), tr("Stop Field Photos first."))
            return
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        base_dir = docs if os.path.isdir(docs) else os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Restore keys from backup…"), base_dir, tr("Biruni key backup (*.biruni-key);;All files (*)")
        )
        if not path:
            return
        try:
            info = handover.backup_info(path)
        except ValueError:
            QMessageBox.warning(self, tr("Restore keys from backup…"), tr("Wrong password, or not a Biruni key backup."))
            return
        pw = widgets.ask_password(self, tr("Restore keys from backup…"), os.path.basename(path), self._secure_plugin())
        if pw is None:
            return
        cur_pub = handover.HandoverKey(self._cert_folder()).public
        if info["pub"] != cur_pub:
            ans = QMessageBox.question(
                self, tr("Restore keys from backup…"),
                tr("This replaces this computer's key. Phones must scan the code again; the present key is kept "
                   "beside it as a file.")
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        try:
            pub = handover.restore(self._cert_folder(), path, pw)
        except ValueError:
            QMessageBox.warning(self, tr("Restore keys from backup…"), tr("Wrong password, or not a Biruni key backup."))
            return
        drive.forget_refused(self._active_folder())
        self._record_key_backup(drive.key_id(pub), v=info.get("v") or 1)
        self._show_key_state()
        self._show_keys_state()
        self._say(tr("Key restored."), "ok")


_DOCK = {}


def open_dock(plugin):
    d = _DOCK.get(id(plugin))
    if d is None:
        d = FieldPhotosDock(plugin)
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
        d.refresh_theme()
        _DOCK[id(plugin)] = d
        QgsApplication.instance().aboutToQuit.connect(d.shutdown)
    if d.isFloating():
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
    d.show()
    d.raise_()
    return d


def resume_receiving(plugin):
    """The open project was left receiving: go on, and say so. The panel does not come to the front."""
    from ..version import APP_NAME

    d = _DOCK.get(id(plugin))
    if d is None:
        d = open_dock(plugin)
    if d.server is not None:
        return False
    d.start()
    if d.server is None:
        return False
    item = plugin.iface.messageBar().createMessage(
        APP_NAME, tr("Receiving photos started again, as it was left on in this project."))
    btn = QPushButton(tr("Stop"))
    btn.clicked.connect(lambda: (d.toggle() if d.server is not None else None, item.dismiss()))
    item.layout().addWidget(btn)
    plugin.iface.messageBar().pushWidget(item, Qgis.MessageLevel.Info, 12)
    return True


def _indoor_units(plugin):
    """The rooms layer of the open indoor map, or None after telling the user to open one."""
    units = units_layer()
    if units is None:
        from ..version import APP_NAME

        plugin.iface.messageBar().pushWarning(
            APP_NAME, tr("Open an indoor map first (Floor plan to indoor map) - its rooms layer is needed."))
    return units


def send_indoor(plugin):
    """Ribbon: send the indoor map to the phones. Without a started session the message bar offers to open the panel."""
    from ..version import APP_NAME

    units = _indoor_units(plugin)
    if units is None:
        return None
    bar = plugin.iface.messageBar()
    d = _DOCK.get(id(plugin))
    if d is None or d.server is None:
        item = bar.createMessage(APP_NAME, tr("Field Photos is not started. Press «Start receiving photos» there, then send the indoor "
                                              "map again."))
        btn = QPushButton(tr("Open Field Photos"))
        btn.clicked.connect(lambda: open_dock(plugin))
        item.layout().addWidget(btn)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 10)
        return None
    n, levels = d.send_indoor(units)
    bar.pushSuccess(APP_NAME, tr("{n} rooms on {l} levels sent to the phones.").format(n=n, l=levels))
    return n


def room_codes(plugin):
    """Ribbon: the sheets of room codes (PDF) to stick on the doors; needs only the rooms layer."""
    from ..version import APP_NAME

    units = _indoor_units(plugin)
    if units is None:
        return None
    folder = folders.folder_for()
    path, _ = QFileDialog.getSaveFileName(plugin.iface.mainWindow(), tr("Room codes (PDF)…"),
                                          os.path.join(folder, "room_codes.pdf"), "PDF (*.pdf)")
    if not path:
        return None
    try:
        n = room_labels_pdf(units, path)
    except OSError as e:
        plugin.iface.messageBar().pushWarning(APP_NAME, bar_text(str(e)))
        return None
    plugin.iface.messageBar().pushSuccess(
        APP_NAME, tr("{n} room codes written. Print them and stick each on its room's door.").format(n=n))
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    return path


def close_dock(plugin):
    d = _DOCK.pop(id(plugin), None)
    if d is not None:
        d.shutdown()
        plugin.iface.mainWindow().removeDockWidget(d)
        d.deleteLater()


def on_project_changed(plugin):
    d = _DOCK.get(id(plugin))
    if d is not None:
        d._sync_drive()
        d.after_folder_change()
