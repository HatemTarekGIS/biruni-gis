"""Heights: what they are measured from, the geoid grids, and the difference at a place.

Nothing here changes a stored height. The one thing that changes what the engine does is ``ensure_bundled``: once
PROJ can see the EGM96 grid it converts EGM96 heights into ellipsoidal ones when data is moved into a 3D system
(EPSG:4979). A project that holds such data is told once, and ``keep_previous`` gives the old numbers back."""
import hashlib
import math
import os
import shutil
import tempfile

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDatumTransform,
                       QgsMessageLog, QgsProject, QgsRasterLayer, QgsSettings)
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QMessageBox, QPushButton

from .. import proj_grids
from ..i18n import tr
from ..safe_text import bar_text

ELLIPSOID, EGM96, EGM2008, RECEIVER, PHONE, NATIONAL, AS_GIVEN = (
    "ellipsoid", "egm96", "egm2008", "receiver", "phone", "national", "as given")
KINDS = (ELLIPSOID, EGM96, EGM2008, RECEIVER, PHONE, NATIONAL, AS_GIVEN)
MIXED = "mixed"                                   # a layer recorded partly by a phone, partly by a receiver

GRID_NAMES = {EGM96: "us_nga_egm96_15.tif", EGM2008: "us_nga_egm08_25.tif"}
GRID_SIZES = {EGM96: 2710815, EGM2008: 80600000}  # EGM2008: about, for "how big is the download"
EGM96_SHA256 = "db493027562c9b004d7220fa881f5603adada4e1c5029b933fa7de4547b0e78d"
BUNDLED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "proj")

KIND_PROPERTY = "biruni/height-kind"              # on a layer
RASTER_ITEM = "BIRUNI_HEIGHT_REF"                 # inside an elevation raster
SCOPE = "biruni_heights"                          # project entries
TOLD_KEY = "biruni/heights/told"                  # projects (on this PC) that had the notice


def _log(text):
    QgsMessageLog.logMessage(text, "Biruni GIS", Qgis.MessageLevel.Warning)


# ---- grids -----------------------------------------------------------------------------------------------------
def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _whole(path):
    """Is this EGM96 file complete? Biruni's own bytes, or another release that reads to its last pixel."""
    from osgeo import gdal

    try:
        if _sha256(path) == EGM96_SHA256:
            return True
        with gdal.ExceptionMgr(useExceptions=True):
            ds = gdal.Open(path)
            ds.GetRasterBand(1).Checksum()
            ds = None
        return True
    except (OSError, RuntimeError):
        return False


def ensure_bundled():
    """Puts the EGM96 grid where the engine looks for grids. -> True when it is there

    Never raises, and never leaves a half-written grid: the copy is made beside the target under another name,
    checked, and only then given the grid's name."""
    part = None
    try:
        name = GRID_NAMES[EGM96]
        folder = proj_grids.install_dir()
        target = os.path.join(folder, name)
        for d in proj_grids.search_dirs():                       # the installer may carry it in the engine
            path = os.path.join(d, name)
            if os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(target)) \
                    and os.path.isfile(path) and _whole(path):
                return True
        for old in os.listdir(folder):                           # left by a run that was killed while copying
            if old.startswith(".egm96-") and old.endswith(".part"):
                try:
                    os.remove(os.path.join(folder, old))
                except OSError:
                    pass
        if os.path.isfile(target) and _whole(target):
            return True
        source = os.path.join(BUNDLED_DIR, name)
        fd, part = tempfile.mkstemp(prefix=".egm96-", suffix=".part", dir=folder)
        os.close(fd)
        shutil.copyfile(source, part)
        if _sha256(part) != EGM96_SHA256:
            raise OSError("the copy of the EGM96 grid differs from the original")
        os.replace(part, target)
        return True
    except Exception as e:  # noqa: BLE001 - a missing grid leaves the engine as it was
        _log(f"EGM96 grid: {e}")
        return False
    finally:
        if part and os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass


def grid_path(model=EGM96):
    """The grid file of a model on this computer, or None."""
    name = GRID_NAMES.get(model)
    if not name:
        return None
    path = proj_grids.installed_grids().get(name)
    if path and os.path.isfile(path):
        return path
    if model == EGM96:                                  # not copied yet (or could not be): read it where it is
        path = os.path.join(BUNDLED_DIR, name)
        if os.path.isfile(path):
            return path
    return None


def sample_grid(path, lat, lon):
    """Metres of a geoid grid (GeoTIFF, -180..180 or 0..360) at a place, bilinear between its posts; None outside."""
    from osgeo import gdal

    if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0):
        return None
    with gdal.ExceptionMgr(useExceptions=True):
        ds = gdal.Open(path)
        gt, w, h = ds.GetGeoTransform(), ds.RasterXSize, ds.RasterYSize
        period = min(w, int(round(360.0 / gt[1])))       # some grids repeat their first column at the end
        col = ((lon - gt[0] - gt[1] / 2.0) % 360.0) / gt[1]
        row = min(max((lat - gt[3]) / gt[5] - 0.5, 0.0), h - 1.0)
        x0, y0 = math.floor(col), min(int(row), h - 2)
        fx, fy = col - x0, row - y0
        band = ds.GetRasterBand(1)
        v = [[float(band.ReadAsArray((x0 + i) % period, y0 + j, 1, 1)[0][0]) for i in (0, 1)] for j in (0, 1)]
        ds = None
    n = (v[0][0] * (1 - fx) + v[0][1] * fx) * (1 - fy) + (v[1][0] * (1 - fx) + v[1][1] * fx) * fy
    return n if math.isfinite(n) and abs(n) < 200 else None


def undulation(lat, lon, model=EGM96):
    """Metres from the ellipsoid up to the geoid, or None when the grid is not on this computer."""
    path = grid_path(model)
    if not path:
        return None
    try:
        return sample_grid(path, float(lat), float(lon))
    except (RuntimeError, OSError, TypeError, ValueError) as e:
        _log(f"geoid grid {path}: {e}")
        return None


def grids():
    """-> [{"model", "name", "size", "here", "url", "note"}]"""
    installed = proj_grids.installed_grids()
    notes = {EGM96: tr("Comes with Biruni and works without the internet. About 1 m."),
             EGM2008: tr("Downloaded once, or copied from another computer. About 0.1 m where the model is good.")}
    out = []
    for model, name in GRID_NAMES.items():
        path = installed.get(name)
        out.append({"model": model, "name": name,
                    "size": os.path.getsize(path) if path and os.path.isfile(path) else GRID_SIZES[model],
                    "here": bool(path) or (model == EGM96 and grid_path(model) is not None),
                    "url": proj_grids.CDN + name, "note": notes[model]})
    return out


# ---- what a layer's heights are measured from ------------------------------------------------------------------
def _vertical_kind(crs):
    """EGM96, EGM2008, NATIONAL or ELLIPSOID as the coordinate system says it, else None."""
    if crs is None or not crs.isValid():
        return None
    if crs.type() in (Qgis.CrsType.Compound, Qgis.CrsType.Vertical):
        vert = crs.verticalCrs() if crs.type() == Qgis.CrsType.Compound else crs
        ident = f"{vert.authid()} {vert.description()}".upper()
        if "EPSG:5773" in ident or "EGM96" in ident:
            return EGM96
        if "EPSG:3855" in ident or "EGM2008" in ident:
            return EGM2008
        return NATIONAL
    if crs.type() in (Qgis.CrsType.Geographic3d, Qgis.CrsType.Geocentric) or crs.hasVerticalAxis():
        return ELLIPSOID
    return None


def kind_text(kind, crs=None):
    if kind == NATIONAL and crs is not None:
        vert = crs.verticalCrs() if crs.type() == Qgis.CrsType.Compound else crs
        return tr("National height system: {name}").format(name=vert.description() or vert.authid())
    texts = {
        ELLIPSOID: tr("Height above the ellipsoid (GNSS), not above sea level"),
        EGM96: tr("Height above sea level (EGM96)"),
        EGM2008: tr("Height above sea level (EGM2008)"),
        RECEIVER: tr("Height above sea level, receiver's geoid"),
        PHONE: tr("Phone height, reference uncertain"),
        NATIONAL: tr("National height system"),
        MIXED: tr("Height reference differs between tracks"),
        AS_GIVEN: tr("Height as given; the data does not say what it is measured from"),
    }
    return texts.get(kind, texts[AS_GIVEN])


def _raster_item(layer):
    from osgeo import gdal

    if not isinstance(layer, QgsRasterLayer) or layer.providerType() != "gdal" or not os.path.isfile(layer.source()):
        return ""
    try:
        with gdal.ExceptionMgr(useExceptions=True):
            ds = gdal.Open(layer.source())
            value = ds.GetMetadataItem(RASTER_ITEM) or ""
            ds = None
        return value
    except RuntimeError:
        return ""


def mark_raster(path, kind):
    """Writes into an elevation file what its values are measured from (a label: no value changes)."""
    from osgeo import gdal

    try:
        with gdal.ExceptionMgr(useExceptions=True):
            ds = gdal.Open(path, gdal.GA_Update)
            ds.SetMetadataItem(RASTER_ITEM, kind)
            ds = None
        return True
    except RuntimeError as e:
        _log(f"height reference of {path}: {e}")
        return False


def kind_of(layer):
    """-> (one of the kinds above, a short text for the user)"""
    if layer is None:
        return AS_GIVEN, kind_text(AS_GIVEN)
    stored = layer.customProperty(KIND_PROPERTY) or _raster_item(layer)
    if stored == MIXED:
        return AS_GIVEN, kind_text(MIXED)
    if stored in KINDS:
        return stored, kind_text(stored)
    crs = layer.crs3D()
    kind = _vertical_kind(crs)
    if kind:
        return kind, kind_text(kind, crs)
    if layer.customProperty("biruni/gnss-post-points"):
        return ELLIPSOID, kind_text(ELLIPSOID)
    fields = layer.fields().names() if hasattr(layer, "fields") else []
    if "photo_id" in fields and "altitude" in fields:
        return PHONE, kind_text(PHONE)
    return AS_GIVEN, kind_text(AS_GIVEN)


# ---- projects that hold EGM96 heights --------------------------------------------------------------------------
def _ellipsoidal(crs):
    return _vertical_kind(crs) == ELLIPSOID


def egm96_layers(project=None):
    """The layers of a project whose coordinate system says their heights are EGM96."""
    project = project or QgsProject.instance()
    layers = sorted(project.mapLayers().values(), key=lambda lyr: lyr.name())
    return [lyr for lyr in layers if _vertical_kind(lyr.crs3D()) == EGM96]


def _pairs(project):
    """(EGM96 system, ellipsoidal 3D system) pairs the project can meet."""
    used = [lyr.crs3D() for lyr in project.mapLayers().values()] + [project.crs3D()]
    sources, targets = [], [QgsCoordinateReferenceSystem("EPSG:4979"), QgsCoordinateReferenceSystem("EPSG:4978")]
    for crs in used:
        if _vertical_kind(crs) == EGM96 and crs not in sources:
            sources.append(crs)
        elif _ellipsoidal(crs) and crs not in targets:
            targets.append(crs)
    return [(s, t) for s in sources for t in targets]


def _without_grid(src, dst):
    """The operation the engine used before the grid: heights pass as they are. None when there is none."""
    for op in QgsDatumTransform.operations(src, dst):
        if op.isAvailable and op.proj and "vgridshift" not in op.proj:
            return op.proj
    return None


def keeps_previous(project=None):
    return (project or QgsProject.instance()).readBoolEntry(SCOPE, "keep", False)[0]


def _apply_previous(project):
    """Writes the old operation for every pair that has no choice of its own. -> how many were written"""
    context = project.transformContext()
    added = 0
    for src, dst in _pairs(project):
        if context.hasTransform(src, dst):
            continue
        proj = _without_grid(src, dst)
        if proj and context.addCoordinateOperation(src, dst, proj):
            added += 1
    if added:
        project.setTransformContext(context)
    return added


def keep_previous(project=None, on=True):
    """"Keep the previous behaviour in this project": EGM96 heights pass unconverted, as before the grid. Stored in
    the project, so it holds after saving and opening again. ``on=False`` lets the engine convert again."""
    project = project or QgsProject.instance()
    project.writeEntry(SCOPE, "keep", bool(on))
    if on:
        return _apply_previous(project)
    context = project.transformContext()
    removed = 0
    for src, dst in _pairs(project):
        if context.hasTransform(src, dst) and context.calculateCoordinateOperation(src, dst) == _without_grid(src, dst):
            context.removeCoordinateOperation(src, dst)
            removed += 1
    project.setTransformContext(context)
    return removed


def difference_at(layer, project=None):
    """Geoid minus ellipsoid at the middle of a layer (metres), or None."""
    project = project or QgsProject.instance()
    try:
        extent = layer.extent()
        if extent.isNull() or not math.isfinite(extent.center().x()):
            return None
        xf = QgsCoordinateTransform(layer.crs(), QgsCoordinateReferenceSystem("EPSG:4326"),
                                    project.transformContext())
        p = xf.transform(extent.center())
        return undulation(p.y(), p.x(), EGM96)
    except Exception:  # noqa: BLE001 - no number is better than a failed notice
        return None


def notice_text(layer, n):
    text = tr("Heights in “{layer}” (EGM96, sea level) are now converted to ellipsoidal heights.").format(
        layer=layer.name())                       # short: the message bar shows two lines
    if n is not None:
        text += " " + tr("The difference here is {n} m.").format(n=f"\u2066{n:+.1f}\u2069")
    return text


def details_text():
    return tr("Before, these heights passed unchanged into heights above the ellipsoid.\n\nConverted from now on: an elevation profile, a 3D scene, merging layers or reprojecting with “Transform "
              "Z” into a system with heights above the ellipsoid (for example EPSG:4979).\n\nNot changed: the numbers "
              "stored in your files, the map, Identify, the attribute table, and ordinary export or reprojection to a "
              "2D system.\n\nThe EGM96 model is good to about 1 m.")


class _Watcher(QObject):
    """Tells a project that holds EGM96 heights, once, that they are now converted."""

    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin = plugin
        self.widget = None
        self.details = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self.check)
        self.project = QgsProject.instance()
        self.project.readProject.connect(self.changed)
        self.project.layersAdded.connect(self.changed)
        self.project.crsChanged.connect(self.changed)
        self.project.cleared.connect(self.dismiss)
        self.changed()

    def close(self):
        self.timer.stop()
        for signal, slot in ((self.project.readProject, self.changed), (self.project.layersAdded, self.changed),
                             (self.project.crsChanged, self.changed), (self.project.cleared, self.dismiss)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self.dismiss()
        self.deleteLater()

    def changed(self, *_args):
        try:
            if keeps_previous(self.project):
                dirty = self.project.isDirty()
                _apply_previous(self.project)        # a system without a code is not read back from the file
                self.project.setDirty(dirty)
            self.timer.start()
        except Exception as e:  # noqa: BLE001 - a slot of Qt
            _log(f"heights: {e}")

    def dismiss(self, *_args):
        widget, self.widget = self.widget, None
        if widget is not None:
            try:
                self.plugin.iface.messageBar().popWidget(widget)
            except RuntimeError:
                pass                                  # already closed by the user

    def check(self):
        try:
            prj = self.project
            if keeps_previous(prj) or prj.readBoolEntry(SCOPE, "told", False)[0]:
                return
            layers = egm96_layers(prj)
            if not layers or grid_path(EGM96) is None:
                return
            path = os.path.normcase(prj.fileName())
            told = QgsSettings().value(TOLD_KEY, [], type=list)
            if path and path in told:
                return
            self.show_notice(layers[0])
            dirty = prj.isDirty()
            prj.writeEntry(SCOPE, "told", True)
            prj.setDirty(dirty)                       # being told is not a change the user has to save
            if path:
                QgsSettings().setValue(TOLD_KEY, (told + [path])[-200:])
        except Exception as e:  # noqa: BLE001 - a slot of Qt
            _log(f"heights: {e}")

    def show_notice(self, layer):
        bar = self.plugin.iface.messageBar()
        self.dismiss()
        widget = bar.createMessage(tr("Heights"), bar_text(notice_text(layer, difference_at(layer, self.project))))
        details = QPushButton(tr("Details"), widget)
        details.setObjectName("BiruniHeightsDetails")
        details.clicked.connect(self.show_details)
        keep = QPushButton(tr("Keep the previous behaviour in this project"), widget)
        keep.setObjectName("BiruniHeightsKeep")
        keep.clicked.connect(self.keep)
        widget.layout().addWidget(details)
        widget.layout().addWidget(keep)
        self.widget = bar.pushWidget(widget, Qgis.MessageLevel.Warning) or widget

    def show_details(self, *_args):
        try:
            box = QMessageBox(QMessageBox.Icon.Information, tr("Heights"), details_text(),
                              QMessageBox.StandardButton.Close, self.plugin.iface.mainWindow())
            self.details = box
            box.open()
        except Exception as e:  # noqa: BLE001 - a slot of Qt
            _log(f"heights: {e}")

    def keep(self, *_args):
        try:
            keep_previous(self.project, True)
            self.project.setDirty(True)
            self.dismiss()
            self.plugin.iface.messageBar().pushMessage(
                tr("Heights"), tr("EGM96 heights pass unchanged in this project, as before. Save the project to keep "
                                  "this choice."), Qgis.MessageLevel.Info, 8)
        except Exception as e:  # noqa: BLE001 - a slot of Qt
            _log(f"heights: {e}")


def install(plugin):
    """Copies the grid (before anything asks the engine for a height operation: it remembers a missing grid until
    Biruni restarts) and watches projects. -> undo"""
    if not ensure_bundled():
        return None
    watcher = _Watcher(plugin)
    plugin._heights_watcher = watcher
    return watcher.close
