"""Copying data into a project folder and packaging a project as a ZIP for somebody else.

Two rules shape everything here:

* what is shared must not carry what is private: the field-photo team's consents, device lists, signing keys and
  key backups never go into a ZIP, and the photos themselves go only when the user says so;
* packaging never rewrites the working project: the data is gathered into a temporary copy, the copy's project
  file is edited, and the ZIP is made from the copy.
"""
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile

from qgis.core import QgsProviderRegistry, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer, QgsProject
from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QMessageBox
from qgis.PyQt.QtXml import QDomDocument

from . import stored_layer
from .i18n import is_rtl, tr
from .ui_kit.dialogs import run_dialog
from .version import APP_NAME

# ---- what is private ------------------------------------------------------------------------------------
# The field-photo server's own files (field_photos/server.py, handover.py, archive_drive.py, drive.py, mailbox.py,
# copies.py). They are left out wherever they are found in the project folder, always.
PRIVATE_NAMES = frozenset({
    "consents.jsonl", "devices.json", "blocked_devices.json", "surveyor_keys.json", "rejected.jsonl",
    "handover-p256.key", "drive_archive_pw.dat", "drive_archive.json", "drive_seen.json", "mailbox_seen.json",
    "mailbox_state.json", "copies.jsonl", "positions.journal", "let_in.json"})
PRIVATE_SUFFIXES = (".key", ".pem", ".pfx", ".p12")
PRIVATE_DIRS = frozenset({"keybackup", ".history", ".biruni", "__pycache__"})
LOCAL_DIRS = frozenset({".history", ".biruni", "__pycache__"})   # project versions, recovery journals: stay local
# a folder holding one of these is a field-photos folder
FIELD_MARKERS = ("field_photos.gpkg", "photos.jsonl", "consents.jsonl")
# of a field-photos folder only these may travel, and only when asked: the photos, their layer and their log
FIELD_KEEP_NAMES = frozenset({"field_photos.gpkg", "photos.jsonl"})
FIELD_MEDIA = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".gif", ".tif", ".tiff", ".mp4", ".mov", ".webm",
               ".m4a", ".opus", ".mp3", ".wav", ".3gp")
# files that are compressed already: stored as they are, not deflated a second time
STORED_SUFFIXES = (".tif", ".tiff", ".laz", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".zip", ".gz", ".7z", ".qgz",
                   ".jp2", ".ecw", ".sid", ".mp4", ".mov", ".webm", ".m4a", ".opus", ".mp3", ".copc")
# layers the program keeps writing to while it runs (field photos, GPS recording, the live team layer)
LIVE_PROPERTIES = ("biruni/field-team", "biruni/gps-role")
PANEL_LAYERS = ("biruni/field-team", "biruni/volatile")    # temporary layers a panel fills and rebuilds
LIVE_FILES = frozenset({"field_photos.gpkg"})

# the files that belong to a raster (next to it, named like it)
SIDECARS = (".tfw", ".tfwx", ".wld", ".jgw", ".jgwx", ".jpgw", ".pgw", ".pgwx", ".pngw", ".gfw", ".bpw", ".sdw",
            ".prj", ".aux.xml", ".xml", ".ovr", ".msk", ".aux", ".rpb", ".imd", ".hdr", ".rrd", ".rde", ".ige")


class PackageError(Exception):
    """Packaging failed; the message is for the user."""


class PackageCancelled(Exception):
    """The user cancelled."""


class Progress:
    """What the packager reports to: ``update(done, total, text)``; ``cancelled()`` says the user pressed Cancel."""

    def update(self, done, total, text=""):
        pass

    def cancelled(self):
        return False


# ---- paths ----------------------------------------------------------------------------------------------
def norm(path):
    return os.path.normcase(os.path.abspath(path))


def inside(path, folder):
    try:
        return os.path.commonpath([os.path.abspath(path), os.path.abspath(folder)]) == os.path.abspath(folder)
    except ValueError:  # different drives
        return False


def layer_file(layer):
    """The file a layer reads, or None (memory, web, database layers)."""
    try:
        parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    except Exception:  # noqa: BLE001 - a provider that cannot say
        return None
    path = parts.get("path") or ""
    return path if path and os.path.exists(path) else None


def live_reason(layer, path=None):
    """Why a layer is one the program keeps writing to (so it is never copied or repointed), or ''."""
    for key in LIVE_PROPERTIES:
        if layer.customProperty(key):
            return key
    if path and os.path.basename(path).lower() in LIVE_FILES:
        return "field photos"
    return ""


# ---- copying a raster with its own files ------------------------------------------------------------------
def same_content(a, b):
    """True when two files have the same size and the same SHA-256."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        ha, hb = hashlib.sha256(), hashlib.sha256()
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ca, cb = fa.read(4 << 20), fb.read(4 << 20)
                ha.update(ca)
                hb.update(cb)
                if not ca and not cb:
                    break
        return ha.digest() == hb.digest()
    except OSError:
        return False


def _unique_target(dest_dir, fname, src):
    """(path, reuse): where a file of this name goes in ``dest_dir``. A different file of the same name gets a
    numbered name; the same content under that name is reused instead of copied twice."""
    target = os.path.join(dest_dir, fname)
    if not os.path.exists(target):
        return target, False
    if same_content(src, target):
        return target, True
    stem, ext = os.path.splitext(fname)
    k = 2
    while True:
        cand = os.path.join(dest_dir, f"{stem}_{k}{ext}")
        if not os.path.exists(cand):
            return cand, False
        if same_content(src, cand):
            return cand, True
        k += 1


def sidecars_of(path):
    """[(file in the same folder, what follows the file's name or stem in its name)] for a raster file."""
    src_dir, fname = os.path.split(path)
    stem = os.path.splitext(fname)[0]
    found = []
    try:
        names = os.listdir(src_dir)
    except OSError:
        return found
    for f in names:
        if f == fname:
            continue
        low = f.lower()
        for base in (fname, stem):
            if low.startswith(base.lower() + "."):
                rest = f[len(base):]
                if rest.lower() in SIDECARS and os.path.isfile(os.path.join(src_dir, f)):
                    found.append((f, rest, base))
                    break
    return found


def copy_with_sidecars(path, dest_dir):
    """Copy a raster with the files that belong to it (world file, .prj, .aux.xml, overviews, mask, metadata) into
    ``dest_dir``. A different raster of the same name already there is never reused: the copy gets a numbered
    name, and a file that is identical is shared. Returns (the path of the copy, True when an identical file was
    already there). Other files that merely share the name (ortho.pdf, ortho.gpkg) are not copied."""
    os.makedirs(dest_dir, exist_ok=True)
    src_dir, fname = os.path.split(path)
    target, reuse = _unique_target(dest_dir, fname, path)
    if not reuse:
        shutil.copy2(path, target)
    new_name = os.path.basename(target)
    new_stem = os.path.splitext(new_name)[0]
    for f, rest, base in sidecars_of(path):
        out = os.path.join(dest_dir, (new_name if base == fname else new_stem) + rest)
        if reuse and os.path.exists(out):
            continue
        shutil.copy2(os.path.join(src_dir, f), out)
    return target, reuse


# ---- layers --------------------------------------------------------------------------------------------
class LayerResult:
    """What happened to one layer: status is copied, reused, live, external, failed or inside."""

    def __init__(self, layer_name, status, detail=""):
        self.name, self.status, self.detail = layer_name, status, detail

    def __repr__(self):
        return f"LayerResult({self.name!r}, {self.status!r}, {self.detail!r})"


def is_memory_vector(layer):
    return isinstance(layer, QgsVectorLayer) and layer.providerType() == "memory"


def _unique_table(gpkg, base):
    existing = set()
    if os.path.exists(gpkg):
        md = QgsProviderRegistry.instance().providerMetadata("ogr")
        existing = {d.name().lower() for d in md.querySublayers(gpkg)}
    name = re.sub(r"[^\w]+", "_", base, flags=re.UNICODE).strip("_") or "layer"
    cand, k = name, 2
    while cand.lower() in existing:
        cand, k = f"{name}_{k}", k + 1
    return cand


# ---- questions ------------------------------------------------------------------------------------------
def _window():
    """The program's window, or None (scripts, tests): then nothing is asked."""
    if QGuiApplication.platformName() == "offscreen":
        return None
    return next((w for w in QApplication.topLevelWidgets() if isinstance(w, QMainWindow) and w.isVisible()), None)


def _question(win, text):
    box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, text, QMessageBox.StandardButton.NoButton, win)
    box.setLayoutDirection(Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight)
    return box


def ask_rows(names):
    """Copies of filtered layers: "all" rows (the default), only the "filtered" ones, or None to stop."""
    win = _window()
    if win is None:
        return "all"
    box = _question(win, tr("These layers have a filter: {names}. Copy all their rows, or only the rows the filter "
                            "shows?").format(names=", ".join(names[:8])))
    every = box.addButton(tr("All rows"), QMessageBox.ButtonRole.AcceptRole)
    some = box.addButton(tr("Only the filtered rows"), QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(every)
    run_dialog(box)
    return "all" if box.clickedButton() is every else "filtered" if box.clickedButton() is some else None


def ask_save_edits(name):
    """May the unsaved edits of this layer be saved into its own file before it is copied? No window: no."""
    win = _window()
    if win is None:
        return False
    box = _question(win, tr("{name} has unsaved edits. Save them into its file, then copy it?").format(name=name))
    save = box.addButton(tr("Save and copy"), QMessageBox.ButtonRole.AcceptRole)
    keep = box.addButton(tr("Skip this layer"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(keep)
    run_dialog(box)
    return box.clickedButton() is save


# ---- copying vector layers -------------------------------------------------------------------------------
def write_layer_to_gpkg(layer, gpkg, filtered_only=False):
    """Write a vector layer into a GeoPackage as a new table; the layer itself is not changed. Every stored row is
    written, whatever the layer's filter shows, unless ``filtered_only``. Returns the table."""
    if not filtered_only and stored_layer.has_filter(layer):
        with stored_layer.unfiltered(layer) as whole:
            try:
                return write_layer_to_gpkg(whole, gpkg, True)     # the twin has no filter
            finally:
                whole = None
    table = _unique_table(gpkg, layer.name())
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = table
    opts.fileEncoding = "UTF-8"
    opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                                 if os.path.exists(gpkg) else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, gpkg, QgsProject.instance().transformContext(), opts)
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(msg)
    return table


def _check_filter(gpkg, table, layer):
    """RuntimeError when the copy cannot take the layer's filter."""
    probe = QgsVectorLayer(f"{gpkg}|layername={table}", "probe", "ogr")
    if not probe.setSubsetString(layer.subsetString()):
        raise RuntimeError(tr("The filter of {name} does not work on the copy. Clear the filter and try again.").format(
            name=layer.name()))


def copy_vector_into_gpkg(layer, gpkg, filtered_only=False):
    """Write a vector layer into the project database and repoint the layer. Unless ``filtered_only``, the copy holds
    every row and the layer keeps its filter."""
    keep = "" if filtered_only else layer.subsetString()
    table = write_layer_to_gpkg(layer, gpkg, filtered_only)
    if keep:
        _check_filter(gpkg, table, layer)
    layer.setDataSource(f"{gpkg}|layername={table}", layer.name(), "ogr")
    if keep:
        layer.setSubsetString(keep)
    return table


def commit_edits(layer):
    """Save a layer's pending edits. Returns '' when there is nothing left to save, else why it failed."""
    if not layer.isEditable():
        return ""
    if layer.commitChanges():
        return ""
    return "; ".join(layer.commitErrors()) or tr("the edits could not be saved")


def store_memory_layers(layers, gpkg):
    """Move memory layers into the project database. Returns [LayerResult]."""
    results = []
    for lyr in layers:
        if not is_memory_vector(lyr):
            continue
        live = next((k for k in PANEL_LAYERS if lyr.customProperty(k)), None)
        if live:                                        # a panel's live layer is rebuilt by its panel
            results.append(LayerResult(lyr.name(), "live", live))
            continue
        try:
            why = commit_edits(lyr)
            if why:
                results.append(LayerResult(lyr.name(), "failed", why))
                continue
            copy_vector_into_gpkg(lyr, gpkg)
            results.append(LayerResult(lyr.name(), "copied"))
        except Exception as e:  # noqa: BLE001 - one layer must not stop the others
            results.append(LayerResult(lyr.name(), "failed", str(e)))
    return results


def consolidate_layers(layers, folder, gpkg, data_dir, ask=None, ask_save=None):
    """``ask(names)`` -> "all" | "filtered" | None for layers that have a filter; ``ask_save(name)`` -> True to save a
    layer's unsaved edits into its own file first. Without them a window asks; with no window every row is copied and
    a layer with unsaved edits is left alone.

    Copy the data of layers stored outside the project folder into it and repoint the layers: vectors go into
    the project database, rasters into data/. One layer failing does not stop the others. Layers the program keeps
    writing to are left alone. Returns [LayerResult] (layers already inside the folder are not listed)."""
    results = []
    filtered = [lyr.name() for lyr in layers
                if isinstance(lyr, QgsVectorLayer) and not is_memory_vector(lyr) and stored_layer.has_filter(lyr)
                and layer_file(lyr) and not inside(layer_file(lyr), folder) and not live_reason(lyr, layer_file(lyr))]
    rows = (ask or ask_rows)(filtered) if filtered else "all"
    if rows is None:
        return results
    for lyr in layers:
        name = lyr.name()
        try:
            path = layer_file(lyr)
            reason = live_reason(lyr, path)
            live = next((k for k in PANEL_LAYERS if lyr.customProperty(k)), None) if is_memory_vector(lyr) else None
            if live:
                results.append(LayerResult(name, "live", live))     # rebuilt by its panel
            elif reason and not (path and inside(path, folder)):
                results.append(LayerResult(name, "live", reason))
            elif is_memory_vector(lyr):
                why = commit_edits(lyr)
                if why:
                    results.append(LayerResult(name, "failed", why))
                    continue
                copy_vector_into_gpkg(lyr, gpkg)
                results.append(LayerResult(name, "copied"))
            elif path is None:
                results.append(LayerResult(name, "external", lyr.providerType()))
            elif inside(path, folder):
                continue
            elif isinstance(lyr, QgsVectorLayer):
                if stored_layer.has_unsaved(lyr) and not (ask_save or ask_save_edits)(name):
                    results.append(LayerResult(name, "failed", tr("it has unsaved edits: save or discard them first")))
                    continue
                why = commit_edits(lyr)
                if why:
                    results.append(LayerResult(name, "failed", why))
                    continue
                copy_vector_into_gpkg(lyr, gpkg, rows == "filtered")
                results.append(LayerResult(name, "copied"))
            elif isinstance(lyr, QgsRasterLayer) and lyr.providerType() == "gdal":
                old = lyr.source()
                new, reused = copy_with_sidecars(path, data_dir)
                lyr.setDataSource(new, name, "gdal")
                if not lyr.isValid():
                    lyr.setDataSource(old, name, "gdal")
                    results.append(LayerResult(name, "failed", tr("the copy could not be opened")))
                    continue
                results.append(LayerResult(name, "reused" if reused else "copied", os.path.basename(new)))
            else:
                results.append(LayerResult(name, "external", lyr.providerType()))
        except Exception as e:  # noqa: BLE001 - one layer must not stop the others
            results.append(LayerResult(name, "failed", str(e)))
    return results


# ---- what a ZIP of a project folder holds -----------------------------------------------------------------
class Entry:
    __slots__ = ("src", "arc", "size", "kind")

    def __init__(self, src, arc, size, kind):
        self.src, self.arc, self.size, self.kind = src, arc, size, kind


class Scan:
    """The files of a project folder sorted into what travels (``project``), the photos that travel only on request
    (``field``), and what never does (``private``)."""

    def __init__(self, folder):
        self.folder = folder
        self.root = os.path.basename(os.path.normpath(folder))
        self.project, self.field, self.private = [], [], []
        self.field_roots = []

    @property
    def project_bytes(self):
        return sum(e.size for e in self.project)

    @property
    def field_bytes(self):
        return sum(e.size for e in self.field)

    def field_photo_count(self):
        return sum(1 for e in self.field if e.arc.lower().endswith(FIELD_MEDIA))

    def files(self, include_field):
        return self.project + (self.field if include_field else [])

    def excluded(self, include_field):
        """Absolute (normalised) paths of the files that do not go in the ZIP."""
        out = {norm(e.src) for e in self.private}
        if not include_field:
            out |= {norm(e.src) for e in self.field}
        return out


def is_private_name(name):
    low = name.lower()
    return low in PRIVATE_NAMES or low.endswith(PRIVATE_SUFFIXES) or ".key." in low


def scan(folder, zip_path=None):
    """Sort the files of a project folder. ``zip_path`` (the ZIP being made, if it lies in the folder) is skipped."""
    sc = Scan(folder)
    zip_skip = {norm(zip_path), norm(zip_path) + ".part"} if zip_path else set()
    roots = []
    for dirpath, dirs, files in os.walk(folder):
        for d in list(dirs):
            if d in PRIVATE_DIRS:
                dirs.remove(d)
                if d in LOCAL_DIRS:
                    continue    # local working files: left out without being listed
                for sub, _ds, fs in os.walk(os.path.join(dirpath, d)):
                    for f in fs:
                        full = os.path.join(sub, f)
                        sc.private.append(Entry(full, os.path.relpath(full, os.path.dirname(folder)), _size(full),
                                                "private"))
        if any(os.path.exists(os.path.join(dirpath, m)) for m in FIELD_MARKERS):
            roots.append(norm(dirpath))
        in_field = any(norm(dirpath) == r or norm(dirpath).startswith(r + os.sep) for r in roots)
        for f in files:
            full = os.path.join(dirpath, f)
            low = f.lower()
            if norm(full) in zip_skip or ".autosave." in low or low.endswith(("-wal", "-shm", "-journal")) \
                    or low.endswith(".part"):
                continue    # the ZIP itself, recovery copies, and the side files of a database (it is copied whole)
            arc = os.path.relpath(full, os.path.dirname(folder))
            size = _size(full)
            if is_private_name(f):
                sc.private.append(Entry(full, arc, size, "private"))
            elif in_field:
                if low in FIELD_KEEP_NAMES or low.endswith(FIELD_MEDIA):
                    sc.field.append(Entry(full, arc, size, "field"))
                else:
                    sc.private.append(Entry(full, arc, size, "private"))
            else:
                sc.project.append(Entry(full, arc, size, "project"))
    sc.field_roots = roots
    return sc


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


# ---- the database copy ----------------------------------------------------------------------------------
def snapshot_sqlite(src, dst):
    """A consistent copy of a GeoPackage/SQLite file that QGIS may have open (its write-ahead log is folded in), as one
    single file. A file SQLite cannot read is copied as it is."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        s = sqlite3.connect(src, timeout=20)
        try:
            d = sqlite3.connect(dst)
            try:
                s.backup(d)
                d.execute("PRAGMA journal_mode=DELETE")
                d.commit()
            finally:
                d.close()
        finally:
            s.close()
    except sqlite3.Error:
        if os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
        shutil.copy2(src, dst)
    return dst


# ---- the project file -----------------------------------------------------------------------------------
def _set_text(doc, elem, text):
    while not elem.firstChild().isNull():
        elem.removeChild(elem.firstChild())
    elem.appendChild(doc.createTextNode(text))


def _text_of(elem):
    return elem.text() if not elem.isNull() else ""


def edit_project_xml(text, rewrite, drop):
    """The project XML with layers repointed and some left out, and file paths stored as relative ones.
    ``rewrite``: {layer id: (data source, provider or None)}; ``drop``: set of layer ids. Returns the new XML text."""
    doc = QDomDocument()
    res = doc.setContent(text)
    ok = res[0] if isinstance(res, tuple) else bool(res)
    if not ok:
        raise PackageError(tr("The project file could not be read."))
    root = doc.documentElement()
    layers = doc.elementsByTagName("maplayer")
    found = [layers.at(i).toElement() for i in range(layers.length())]
    for ml in found:
        lid = _text_of(ml.firstChildElement("id"))
        if lid in drop:
            ml.parentNode().removeChild(ml)
        elif lid in rewrite:
            source, provider = rewrite[lid]
            _set_text(doc, ml.firstChildElement("datasource"), source)
            if provider:
                _set_text(doc, ml.firstChildElement("provider"), provider)
    if drop:
        for tag in ("layer-tree-layer", "layer"):
            nodes = doc.elementsByTagName(tag)
            for n in [nodes.at(i).toElement() for i in range(nodes.length())]:
                parent = n.parentNode().toElement().tagName()
                if tag == "layer" and parent not in ("layerorder", "visibility-preset"):
                    continue
                if n.attribute("id") in drop:
                    n.parentNode().removeChild(n)
        items = doc.elementsByTagName("item")
        for n in [items.at(i).toElement() for i in range(items.length())]:
            if n.parentNode().toElement().tagName() == "custom-order" and n.text() in drop:
                n.parentNode().removeChild(n)
    # file paths are stored relative to the project file
    props = root.firstChildElement("properties")
    if props.isNull():
        props = doc.createElement("properties")
        root.appendChild(props)
    paths = props.firstChildElement("Paths")
    if paths.isNull():
        paths = doc.createElement("Paths")
        props.appendChild(paths)
    absolute = paths.firstChildElement("Absolute")
    if absolute.isNull():
        absolute = doc.createElement("Absolute")
        absolute.setAttribute("type", "bool")
        paths.appendChild(absolute)
    _set_text(doc, absolute, "false")
    return doc.toString(2)


def rewrite_project_file(src_path, dst_path, rewrite, drop):
    """Write a copy of a project file (.qgz or .qgs) with the edits of edit_project_xml."""
    if src_path.lower().endswith(".qgz"):
        with zipfile.ZipFile(src_path) as zin:
            names = zin.namelist()
            qgs = next((n for n in names if n.lower().endswith(".qgs")), None)
            if qgs is None:
                raise PackageError(tr("The project file could not be read."))
            new = edit_project_xml(zin.read(qgs).decode("utf-8"), rewrite, drop)
            os.makedirs(os.path.dirname(dst_path), exist_ok=True)
            with zipfile.ZipFile(dst_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for n in names:
                    zout.writestr(n, new.encode("utf-8") if n == qgs else zin.read(n))
    else:
        with open(src_path, encoding="utf-8") as f:
            new = edit_project_xml(f.read(), rewrite, drop)
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        with open(dst_path, "w", encoding="utf-8", newline="") as f:
            f.write(new)
    return dst_path


# ---- the plan for the layers of a package --------------------------------------------------------------------
class LayerPlan:
    """What the package does with one layer: copy-vector, copy-raster, copy-memory, relative (stored inside the
    folder), live, external (stays where it is) or drop (its file does not travel)."""

    def __init__(self, layer, action, path=None, detail=""):
        self.layer, self.action, self.path, self.detail = layer, action, path, detail
        self.id, self.name = layer.id(), layer.name()

    def size(self):
        if self.action == "copy-raster" and self.path:
            return _size(self.path) + sum(_size(os.path.join(os.path.dirname(self.path), f))
                                          for f, _r, _b in sidecars_of(self.path))
        if self.action == "copy-vector" and self.path:
            return _size(self.path)
        return 0


def plan_layers(layers, folder, excluded):
    """[LayerPlan] for the layers of the project; ``excluded`` is the set of normalised file paths that do not go
    in the ZIP (a layer reading one of them is left out of the packaged project)."""
    plans = []
    for lyr in layers:
        path = layer_file(lyr)
        reason = live_reason(lyr, path)
        if path and norm(path) in excluded:
            plans.append(LayerPlan(lyr, "drop", path, tr("its data is not part of the package")))
        elif is_memory_vector(lyr):
            if any(lyr.customProperty(k) for k in PANEL_LAYERS):  # where people and vehicles are now: never packaged
                plans.append(LayerPlan(lyr, "drop", None, reason))
            else:
                plans.append(LayerPlan(lyr, "copy-memory"))
        elif reason and not (path and inside(path, folder)):
            plans.append(LayerPlan(lyr, "live", path, reason))
        elif path is None:
            plans.append(LayerPlan(lyr, "external", None, lyr.providerType()))
        elif inside(path, folder):
            plans.append(LayerPlan(lyr, "relative", path))
        elif isinstance(lyr, QgsVectorLayer):
            plans.append(LayerPlan(lyr, "copy-vector", path))
        elif isinstance(lyr, QgsRasterLayer) and lyr.providerType() == "gdal":
            plans.append(LayerPlan(lyr, "copy-raster", path))
        else:
            plans.append(LayerPlan(lyr, "external", path, lyr.providerType()))
    return plans


def relative_source(layer, folder):
    """The data source of a layer whose file lies in the project folder, with the path relative to the folder."""
    reg = QgsProviderRegistry.instance()
    parts = reg.decodeUri(layer.providerType(), layer.source())
    path = parts.get("path")
    if not path:
        return None
    parts["path"] = "./" + os.path.relpath(path, folder).replace("\\", "/")
    return reg.encodeUri(layer.providerType(), parts)


class Summary:
    """What the confirmation shows before a ZIP is made."""

    def __init__(self, sc, plans, dirty=False, editing=0):
        self.scan, self.plans, self.dirty, self.editing = sc, plans, dirty, editing

    def by_action(self, *actions):
        return [p for p in self.plans if p.action in actions]

    def copy_bytes(self):
        return sum(p.size() for p in self.plans)

    def summary_lines(self, health=None):
        """Readable lines describing what will not travel in a package (web services, outside files, fonts, SVGs)."""
        return preflight_lines(health) if health is not None else []


def preflight_health(folder=None, project=None):
    """Check everything in the open project that will not travel cleanly in a ZIP package:
    web services, files outside the project folder, broken layers, non-standard fonts, and external SVGs."""
    from . import project_doctor as doc

    return doc.travel_health(project=project, project_folder=folder)


def preflight_lines(health):
    """Human-readable list of everything in ``health`` that will not travel."""
    if not health:
        return []
    lines = []
    if health.get("web_services"):
        names = ", ".join(f"{w['name']} ({w['provider']})" for w in health["web_services"])
        lines.append(tr("Web / database services (need a live connection and do not travel offline): {names}").format(
            names=names))
    not_copied = [f for f in health.get("files_outside", []) if not f.get("will_copy")]
    copied_in = [f for f in health.get("files_outside", []) if f.get("will_copy")]
    if not_copied:
        lines.append(tr("Files outside the project that cannot be copied into the ZIP: {names}").format(
            names=", ".join(f["name"] for f in not_copied)))
    if copied_in:
        lines.append(tr("Files outside the project (will be copied into the ZIP): {names}").format(
            names=", ".join(f["name"] for f in copied_in)))
    if health.get("broken"):
        lines.append(tr("Missing data sources (will stay broken on another computer): {names}").format(
            names=", ".join(b["name"] for b in health["broken"])))
    if health.get("fonts"):
        fonts = ", ".join(f"{f['font']} ({', '.join(f['where'][:2])})" for f in health["fonts"])
        lines.append(tr("Non-standard fonts (may fall back on another computer): {fonts}").format(fonts=fonts))
    if health.get("svgs"):
        svgs = ", ".join(f"{os.path.basename(s['path'])} ({s['where']})" for s in health["svgs"])
        lines.append(tr("External SVG files (will not travel unless embedded or copied): {svgs}").format(svgs=svgs))
    return lines


def open_package_health_dialog(plugin, folder=None, parent=None):
    """Show the pre-package health check dialog before packaging; returns True if the user chooses to continue."""
    from . import project_doctor_dialog as pdd

    dlg = pdd.PackageHealthDialog(plugin, folder=folder, parent=parent)
    return run_dialog(dlg) == 1


def package_with_health(plugin):
    """Run the pre-package health check first, then proceed to Package as ZIP when the user confirms."""
    from . import project as bp

    folder = bp.project_folder()
    if open_package_health_dialog(plugin, folder=folder):
        if plugin is not None and getattr(plugin, "project", None) is not None:
            return plugin.project.package()
    return None


def format_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


# ---- building the ZIP ------------------------------------------------------------------------------------
def _is_stored(arc):
    return arc.lower().endswith(STORED_SUFFIXES)


def build_package(folder, zip_path, project_file, layers, include_field=False, progress=None, sc=None, ask=None):
    """Make a ZIP of a project folder without touching the folder: the data that lies outside is gathered into a
    temporary copy, the copy's project file is repointed (relative paths), and the ZIP is made from the copy and the
    unchanged files. Private files are never included; the photos of a field-photos folder only with
    ``include_field``. A filtered layer travels with all its rows and its filter, unless ``ask(names)`` (or the
    window's question) says "filtered". Writes ``zip_path`` only when complete (a partial file is deleted). Returns a dict with
    files, bytes, copied (layer names), dropped, live, external."""
    progress = progress or Progress()
    folder = os.path.normpath(folder)
    sc = sc or scan(folder, zip_path)
    excluded = sc.excluded(include_field)
    plans = plan_layers(layers, folder, excluded)
    filtered = [p for p in plans if p.action in ("copy-memory", "copy-vector") and stored_layer.has_filter(p.layer)]
    rows = (ask or ask_rows)([p.name for p in filtered]) if filtered else "all"
    if rows is None:
        raise PackageCancelled()
    if rows == "all":
        for p in filtered:          # the copy without the filter would not see the edits still being made
            try:
                stored_layer.guard_rewrite(p.layer)
            except stored_layer.UnsavedEdits as e:
                raise PackageError(str(e)) from e
    root = sc.root
    work = tempfile.mkdtemp(prefix="biruni_pkg_")
    part = zip_path + ".part"
    try:
        need = sum(e.size for e in sc.files(include_field) if e.arc.lower().endswith((".gpkg", ".sqlite"))) \
            + sum(p.size() for p in plans)
        if shutil.disk_usage(work).free < need * 1.1 + (64 << 20):
            raise PackageError(tr("There is not enough free space on the drive for the temporary copy ({n}).").format(
                n=format_bytes(need)))
        stage = os.path.join(work, root)
        os.makedirs(stage)
        over, extra = {}, {}

        progress.update(0, 1, tr("Copying the databases…"))
        files = sc.files(include_field)
        # every database is copied whole: its -wal file, left out of the ZIP, can hold the newest rows
        dbs = [e for e in files if e.arc.lower().endswith((".gpkg", ".sqlite", ".db", ".mbtiles"))]
        for k, e in enumerate(dbs):
            if progress.cancelled():
                raise PackageCancelled()
            dst = os.path.join(work, e.arc)
            snapshot_sqlite(e.src, dst)
            over[e.arc] = dst
            e.size = _size(dst)
            progress.update(k + 1, len(dbs), tr("Copying the databases…"))

        # the project database that receives vector layers and temporary layers
        prj_gpkg_arc = os.path.join(root, os.path.splitext(os.path.basename(project_file))[0] + ".gpkg")
        gpkg = over.get(prj_gpkg_arc) or os.path.join(work, prj_gpkg_arc)
        data_dir = os.path.join(stage, "data")
        rewrite, drop, copied, relative_n = {}, set(), [], 0
        for k, p in enumerate(plans):
            if progress.cancelled():
                raise PackageCancelled()
            progress.update(k, max(len(plans), 1), tr("Gathering the data of the layers…"))
            if p.action == "drop":
                drop.add(p.id)
            elif p.action in ("copy-memory", "copy-vector"):
                keep = p.layer.subsetString() if rows == "all" else ""
                table = write_layer_to_gpkg(p.layer, gpkg, rows == "filtered")
                over.setdefault(prj_gpkg_arc, gpkg)
                source = f"./{os.path.basename(gpkg)}|layername={table}"
                if keep:
                    _check_filter(gpkg, table, p.layer)
                    source += f"|subset={keep}"
                rewrite[p.id] = (source, "ogr")
                copied.append(p.name)
            elif p.action == "copy-raster":
                new, _reused = copy_with_sidecars(p.path, data_dir)
                rel = "./data/" + os.path.basename(new)
                rewrite[p.id] = (rel, None)
                copied.append(p.name)
            elif p.action == "relative" and p.layer.providerType() in ("ogr", "gdal"):
                src = relative_source(p.layer, folder)
                if src and p.layer.source() != src:
                    rewrite[p.id] = (src, None)
                    relative_n += 1
        for sub, _d, fs in os.walk(data_dir):
            for f in fs:
                full = os.path.join(sub, f)
                extra[os.path.relpath(full, work)] = full

        if not project_file or not os.path.exists(project_file):
            raise PackageError(tr("The project file was not found."))
        prj_arc = os.path.join(root, os.path.basename(project_file))
        staged_prj = os.path.join(work, prj_arc)
        rewrite_project_file(project_file, staged_prj, rewrite, drop)
        over[prj_arc] = staged_prj

        entries = {e.arc: over.get(e.arc, e.src) for e in files}
        entries.update(extra)
        entries[prj_arc] = staged_prj
        if prj_gpkg_arc in over:
            entries[prj_gpkg_arc] = over[prj_gpkg_arc]
        total = sum(_size(p) for p in entries.values()) or 1

        done = 0
        count = 0
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for arc in sorted(entries):
                src = entries[arc]
                size = _size(src)
                zi = zipfile.ZipInfo(arc.replace("\\", "/"), time.localtime(max(os.path.getmtime(src), 315532800))[:6])
                zi.compress_type = zipfile.ZIP_STORED if _is_stored(arc) else zipfile.ZIP_DEFLATED
                zi.external_attr = 0o600 << 16
                with open(src, "rb") as fin, z.open(zi, "w", force_zip64=size >= (1 << 30)) as fout:
                    while True:
                        if progress.cancelled():
                            raise PackageCancelled()
                        chunk = fin.read(1 << 20)
                        if not chunk:
                            break
                        fout.write(chunk)
                        done += len(chunk)
                        progress.update(done, total, tr("Writing the ZIP…"))
                count += 1
        os.replace(part, zip_path)
        return {"files": count, "bytes": total, "copied": copied, "relative": relative_n,
                "dropped": [p.name for p in plans if p.action == "drop"],
                "live": [p.name for p in plans if p.action == "live"],
                "external": [p.name for p in plans if p.action == "external"],
                "private_left_out": len(sc.private), "field_included": include_field and bool(sc.field)}
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
        shutil.rmtree(work, ignore_errors=True)
