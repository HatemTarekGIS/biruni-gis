"""Geotagged photos to points: read EXIF GPS position, time, direction and altitude
from a folder of photos or a WhatsApp ZIP export. Photos without a GPS position are
counted and listed honestly, never dropped in silence."""
import datetime as dt
import math
import os
import shutil
import tempfile

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsFeature, QgsFeatureSink, QgsField, QgsFields,
                       QgsGeometry, QgsPointXY, QgsProcessingException, QgsProcessingParameterBoolean,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFile,
                       QgsProcessingUtils)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, QTime

from ..i18n import tr
from ..safe_files import UnsafeFile, bomb_errors, image_limits, open_image, safe_extract
from .base import BiruniAlgorithm

PHOTO_EXTS = (".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".png")
MAX_PHOTOS = 10000
MAX_PHOTO_BYTES = 100 * 1024 * 1024     # 100 MB per single image
MAX_ZIP_BYTES = 1024 * 1024 * 1024      # 1 GB uncompressed total limit for a photo ZIP
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


def _rat(v):
    """Convert an EXIF rational / IFDRational / (num, den) / number to float, or None."""
    if v is None:
        return None
    if isinstance(v, (tuple, list)) and len(v) == 2:
        num, den = v
        try:
            den = float(den)
            return float(num) / den if den != 0 else None
        except (TypeError, ValueError, ZeroDivisionError):
            return None
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _dms_to_deg(vals, ref):
    if not vals or len(vals) < 3:
        return None
    d, m, s = _rat(vals[0]), _rat(vals[1]), _rat(vals[2])
    if d is None or m is None or s is None:
        return None
    deg = d + m / 60.0 + s / 3600.0
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", "ignore")
    r = str(ref or "").strip().upper()
    if r in ("S", "W"):
        deg = -abs(deg)
    return deg if math.isfinite(deg) else None


def _parse_exif_dt(text):
    if not text:
        return None
    if isinstance(text, bytes):
        text = text.decode("ascii", "ignore")
    s = str(text).strip().strip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M"):
        try:
            return dt.datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def _gps_datetime(gps):
    dstr = gps.get(29)
    tvals = gps.get(7)
    if not dstr:
        return None
    if isinstance(dstr, bytes):
        dstr = dstr.decode("ascii", "ignore")
    dstr = str(dstr).strip().strip("\x00")
    try:
        d = dt.datetime.strptime(dstr[:10], "%Y:%m:%d").date()
    except ValueError:
        try:
            d = dt.datetime.strptime(dstr[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    if tvals and len(tvals) >= 3:
        h, m, s = _rat(tvals[0]), _rat(tvals[1]), _rat(tvals[2])
        if h is not None and m is not None and s is not None:
            try:
                return dt.datetime(d.year, d.month, d.day, int(h) % 24, int(m) % 60, int(s) % 60)
            except ValueError:
                pass
    return dt.datetime(d.year, d.month, d.day)


def _clean_str(v):
    if v is None:
        return ""
    if isinstance(v, bytes):
        v = v.decode("utf-8", "ignore")
    return str(v).strip().strip("\x00")


def read_photo_exif(path):
    """Read EXIF GPS position, time, direction, altitude and camera from one image file.
    Returns dict(lat, lon, alt, direction, direction_ref, taken_at, camera, error)."""
    from PIL import UnidentifiedImageError

    image_limits()
    try:
        if os.path.getsize(path) > MAX_PHOTO_BYTES:
            return {"error": tr("file exceeds {mb} MB").format(mb=MAX_PHOTO_BYTES // (1024 * 1024))}
        with open_image(path) as img:
            exif = img.getexif()
    except (*bomb_errors(), UnidentifiedImageError, OSError, ValueError) as e:
        return {"error": str(e)}

    if not exif:
        return {"lat": None, "lon": None, "alt": None, "direction": None, "direction_ref": "",
                "taken_at": None, "camera": "", "error": ""}

    gps = exif.get_ifd(0x8825) or {}
    sub = exif.get_ifd(0x8769) or {}

    lat = _dms_to_deg(gps.get(2), gps.get(1))
    lon = _dms_to_deg(gps.get(4), gps.get(3))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        lat = lon = None

    alt = _rat(gps.get(6))
    alt_ref = gps.get(5)
    if alt is not None:
        if isinstance(alt_ref, bytes):
            alt_ref = alt_ref[0] if alt_ref else 0
        if alt_ref == 1:
            alt = -abs(alt)

    direction = _rat(gps.get(17))
    if direction is not None and not (0.0 <= direction <= 360.0):
        direction = direction % 360.0
    dir_ref = _clean_str(gps.get(16)).upper()[:1]
    if dir_ref not in ("T", "M"):
        dir_ref = ""

    taken = (_parse_exif_dt(sub.get(0x9003)) or _parse_exif_dt(sub.get(0x9004))
             or _parse_exif_dt(exif.get(0x0132)) or _gps_datetime(gps))

    make = _clean_str(exif.get(0x010F))
    model = _clean_str(exif.get(0x0110))
    if make and model and model.lower().startswith(make.lower()):
        camera = model
    else:
        camera = " ".join(p for p in (make, model) if p)

    return {"lat": lat, "lon": lon, "alt": alt, "direction": direction, "direction_ref": dir_ref,
            "taken_at": taken, "camera": camera, "error": ""}


def _collect_folder(folder, recursive=True):
    found = []
    if recursive:
        for root, _dirs, files in os.walk(folder):
            for name in sorted(files):
                if name.lower().endswith(PHOTO_EXTS):
                    full = os.path.join(root, name)
                    rel = os.path.relpath(full, folder)
                    found.append((rel, full, full))
                    if len(found) > MAX_PHOTOS:
                        raise ValueError(tr("More than {n} photos in the folder.").format(n=MAX_PHOTOS))
    else:
        for name in sorted(os.listdir(folder)):
            full = os.path.join(folder, name)
            if os.path.isfile(full) and name.lower().endswith(PHOTO_EXTS):
                found.append((name, full, full))
                if len(found) > MAX_PHOTOS:
                    raise ValueError(tr("More than {n} photos in the folder.").format(n=MAX_PHOTOS))
    return found


def _qdt(when):
    if when is None:
        return None
    return QDateTime(QDate(when.year, when.month, when.day), QTime(when.hour, when.minute, when.second))


class PhotosToPoints(BiruniAlgorithm):
    ID = "photostopoints"
    NAME = "Geotagged photos to points"
    GROUP = "GPS & field"
    GROUP_ID = "gps"
    HELP = ("Creates a point layer from geotagged photos in a folder or a WhatsApp ZIP export, reading each "
            "photo's EXIF GPS position, capture time, compass direction and altitude. Photos without a GPS "
            "position (or unreadable files) are counted and listed in the log and optional table, never dropped "
            "in silence. Note: WhatsApp strips EXIF GPS from normal photo shares unless sent as a document.")

    FOLDER = "FOLDER"
    ZIP_FILE = "ZIP_FILE"
    RECURSIVE = "RECURSIVE"
    OUTPUT = "OUTPUT"
    MISSING = "MISSING"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFile(
            self.FOLDER, tr("Photos folder"),
            behavior=QgsProcessingParameterFile.Behavior.Folder, optional=True))
        self.addParameter(QgsProcessingParameterFile(
            self.ZIP_FILE, tr("Or WhatsApp / photos ZIP archive (.zip)"),
            fileFilter=tr("ZIP archive") + " (*.zip *.ZIP)", optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.RECURSIVE, tr("Include subfolders"), defaultValue=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, tr("Geotagged photos"), Qgis.ProcessingSourceType.VectorPoint))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.MISSING, tr("Photos without GPS position (table)"),
            Qgis.ProcessingSourceType.Vector, optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        folder = (self.parameterAsFile(parameters, self.FOLDER, context) or "").strip()
        zip_path = (self.parameterAsFile(parameters, self.ZIP_FILE, context) or "").strip()
        recursive = self.parameterAsBool(parameters, self.RECURSIVE, context)

        # Convenience: if a .zip file path was supplied in FOLDER programmatically, treat it as ZIP_FILE.
        if folder and os.path.isfile(folder) and folder.lower().endswith(".zip") and not zip_path:
            zip_path, folder = folder, ""

        if not folder and not zip_path:
            raise QgsProcessingException(tr("Choose a photos folder or a ZIP archive."))
        if folder and not os.path.isdir(folder):
            raise QgsProcessingException(tr("Photos folder not found: {p}").format(p=folder))
        if zip_path and not os.path.isfile(zip_path):
            raise QgsProcessingException(tr("ZIP archive not found: {p}").format(p=zip_path))

        tmp = None
        items = []
        try:
            if folder:
                try:
                    items.extend(_collect_folder(folder, recursive=recursive))
                except ValueError as e:
                    raise QgsProcessingException(str(e)) from e
            if zip_path:
                tmp = tempfile.mkdtemp(prefix="biruni_photos_")
                try:
                    members = safe_extract(zip_path, tmp, max_total=MAX_ZIP_BYTES, max_files=MAX_PHOTOS)
                except UnsafeFile as e:
                    raise QgsProcessingException(tr("ZIP archive refused: {e}").format(e=e)) from e
                for rel in sorted(members):
                    if rel.lower().endswith(PHOTO_EXTS):
                        full = os.path.join(tmp, *rel.split("/"))
                        if os.path.isfile(full):
                            items.append((rel, full, f"{zip_path}!{rel}"))
                            if len(items) > MAX_PHOTOS:
                                raise QgsProcessingException(
                                    tr("More than {n} photos in the input.").format(n=MAX_PHOTOS))

            if not items:
                raise QgsProcessingException(tr("No photos were found in the chosen folder or ZIP archive."))

            fields = QgsFields()
            for name, kind in (
                ("filename", QMetaType.Type.QString),
                ("photo_path", QMetaType.Type.QString),
                ("taken_at", QMetaType.Type.QDateTime),
                ("lat", QMetaType.Type.Double),
                ("lon", QMetaType.Type.Double),
                ("altitude_m", QMetaType.Type.Double),
                ("direction_deg", QMetaType.Type.Double),
                ("direction_ref", QMetaType.Type.QString),
                ("camera", QMetaType.Type.QString),
            ):
                fields.append(QgsField(name, kind))

            mfields = QgsFields()
            for name, kind in (("filename", QMetaType.Type.QString), ("photo_path", QMetaType.Type.QString),
                               ("reason", QMetaType.Type.QString)):
                mfields.append(QgsField(name, kind))

            geotagged = []
            missing_rows = []
            unreadable = 0
            total = len(items)
            for idx, (rel, disk_path, display_path) in enumerate(items):
                if feedback.isCanceled():
                    break
                info = read_photo_exif(disk_path)
                if info.get("error"):
                    unreadable += 1
                    missing_rows.append((rel, display_path, tr("unreadable: {e}").format(e=info["error"])))
                elif info["lat"] is None or info["lon"] is None:
                    missing_rows.append((rel, display_path, tr("no EXIF GPS position")))
                else:
                    geotagged.append((rel, display_path, info))
                feedback.setProgress(100 * (idx + 1) / max(total, 1))

            no_gps_names = [r[0] for r in missing_rows]
            if missing_rows:
                feedback.pushWarning(
                    tr("{n} of {tot} photos have no valid GPS position (or could not be read) and were not added "
                       "to the map:").format(n=len(missing_rows), tot=total))
                for rel, _dp, why in missing_rows[:50]:
                    feedback.pushWarning(f"  {rel} - {why}")
                if len(missing_rows) > 50:
                    feedback.pushWarning(tr("  … and {more} more.").format(more=len(missing_rows) - 50))

            msink, mid = self.parameterAsSink(parameters, self.MISSING, context, mfields, Qgis.WkbType.NoGeometry)
            if msink is not None:
                for rel, dp, why in missing_rows:
                    mf = QgsFeature(mfields)
                    mf.setAttributes([rel, dp, why])
                    msink.addFeature(mf, QgsFeatureSink.Flag.FastInsert)

            if not geotagged:
                raise QgsProcessingException(
                    tr("None of the {tot} photos had a valid EXIF GPS position. (WhatsApp removes GPS tags unless "
                       "photos are sent as documents.)").format(tot=total))

            sink, dest = self.parameterAsSink(parameters, self.OUTPUT, context, fields, Qgis.WkbType.Point, WGS84)
            for rel, dp, info in geotagged:
                feat = QgsFeature(fields)
                feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(info["lon"], info["lat"])))
                feat.setAttributes([
                    os.path.basename(rel),
                    dp,
                    _qdt(info["taken_at"]),
                    info["lat"],
                    info["lon"],
                    info["alt"],
                    info["direction"],
                    info["direction_ref"] or None,
                    info["camera"] or None,
                ])
                sink.addFeature(feat, QgsFeatureSink.Flag.FastInsert)

            self._points = dest
            feedback.pushInfo(tr("{ok} geotagged photo(s) added; {miss} photo(s) had no GPS position.").format(
                ok=len(geotagged), miss=len(missing_rows)))
            return {
                self.OUTPUT: dest,
                self.MISSING: mid if msink is not None else None,
                "PHOTO_COUNT": len(geotagged),
                "NO_GPS_COUNT": len(missing_rows),
                "UNREADABLE_COUNT": unreadable,
                "TOTAL_SCANNED": total,
                "NO_GPS_FILES": no_gps_names,
            }
        finally:
            if tmp and os.path.isdir(tmp):
                shutil.rmtree(tmp, ignore_errors=True)

    def postProcessAlgorithm(self, context, feedback):  # noqa: N802
        """Labels the height as the camera wrote it: a phone does not say what it is measured from."""
        try:
            layer = QgsProcessingUtils.mapLayerFromString(getattr(self, "_points", ""), context)
            if layer is not None:
                index = layer.fields().indexOf("altitude_m")
                if index >= 0:
                    layer.setFieldAlias(index, tr("Photo height (m), reference uncertain"))
        except Exception as e:  # noqa: BLE001 - a label must never break a finished run
            feedback.pushDebugInfo(str(e))
        return {}
