"""Repair missing data sources across the open project and skipped ArcGIS layers.

Finds every project layer whose data file is missing plus any layers skipped as
"data not found" when opening an ArcGIS project/map/layer file. The user points
to one new folder; matches are found by file name and layer/dataset name off the
UI thread, shown for approval, and relinked in one go while keeping styling,
joins and labels.
"""
import os
import re
import threading
from dataclasses import dataclass, field

from qgis.core import (Qgis, QgsDataSourceUri, QgsLayerTreeGroup, QgsMapLayer, QgsProject, QgsProviderRegistry, QgsRasterLayer,
                       QgsSettings, QgsVectorLayer)
from qgis.PyQt.QtCore import Qt, QUrl, QUrlQuery
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                                 QLineEdit, QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import background, project_doctor as doc, theme, widgets
from .i18n import tr
from .version import APP_NAME
from .safe_text import bar_text

_LAST_DIR = "biruni/relink-last-dir"
_MAX_FILES = 200_000
_MAX_CONTAINERS = 500
_VECTOR_EXTS = frozenset({".shp", ".gpkg", ".geojson", ".json", ".fgb", ".tab", ".kml", ".gml", ".dxf", ".csv",
                          ".xlsx", ".xls", ".ods", ".sqlite", ".gdb"})
_RASTER_EXTS = frozenset({".tif", ".tiff", ".img", ".jp2", ".png", ".jpg", ".jpeg", ".bmp", ".asc", ".dem", ".vrt",
                          ".bil", ".nc", ".hdf", ".gpkg", ".gdb"})
_CONTAINER_EXTS = (".gdb", ".gpkg")

# Skipped ArcGIS layers from this session (project-scoped, cleared on project clear or relink).
_ARCGIS_SKIPPED = []
_CLEARS_WITH_PROJECT = False


@dataclass
class Match:
    path: str
    layer_name: str = ""
    provider: str = "ogr"
    reason: str = ""          # "file" | "file+layer" | "layer" | "manual"
    score: tuple = ()

    def label(self):
        return f"{self.path} | {self.layer_name}" if self.layer_name else self.path


@dataclass
class MissingItem:
    kind: str                 # "project" | "arcgis"
    name: str
    old_path: str
    dataset: str = ""
    provider: str = "ogr"
    layer_type: str = "vector"  # "vector" | "raster" | "table"
    layer: object = None        # QgsMapLayer for kind == "project"
    arcgis_source: str = ""
    arcgis_cim: dict = field(default_factory=dict)
    best: Match = None
    alternatives: list = field(default_factory=list)
    choice: Match = None
    approved: bool = False


def _norm(p):
    return os.path.normcase(os.path.abspath(p)) if p else ""


def _missing_prefixes():
    """Prefixes used by arcgis.reader when skipping a layer whose data file is missing."""
    translated = tr("data not found: {path}").split("{path}")[0].strip()
    return tuple({p.lower() for p in ("data not found:", translated) if p})


def extract_missing_path(reason):
    """Return the missing path from a reader.py skip reason, or '' if it is another kind of skip."""
    text = (reason or "").strip()
    low = text.lower()
    for pref in _missing_prefixes():
        if low.startswith(pref):
            return text[len(pref):].strip()
    return ""


def has_missing_data(report):
    """True when an ArcGIS import report has at least one layer skipped because its data was not found."""
    return bool(report and any(extract_missing_path(why) for _name, why in getattr(report, "skipped", ())))


def _collect_cim_by_name(doc_obj):
    """Map layer name -> list of CIM layer dicts in an ArcGIS _Document."""
    by_name = {}
    for cim in (doc_obj.defs or {}).values():
        if isinstance(cim, dict) and cim.get("name") and cim.get("type") in (
                "CIMFeatureLayer", "CIMStandaloneTable", "CIMRasterLayer", "CIMBasicFeatureLayer"):
            by_name.setdefault(cim["name"], []).append(cim)
    return by_name


def _cim_info(cim):
    """(dataset, provider, layer_type) from a CIM layer definition."""
    t = (cim or {}).get("type") or ""
    dc = ((cim or {}).get("featureTable") or {}).get("dataConnection") or (cim or {}).get("dataConnection") or {}
    if dc.get("type") == "CIMRelQueryTableDataConnection":
        dc = dc.get("sourceTable") or {}
    dataset = dc.get("dataset") or ""
    factory = dc.get("workspaceFactory") or ""
    dtype = dc.get("datasetType") or ""
    if t == "CIMRasterLayer" or dtype == "esriDTRasterDataset" or factory == "Raster":
        return dataset, "gdal", "raster"
    if t == "CIMStandaloneTable" or dtype == "esriDTTable":
        return dataset, "ogr", "table"
    return dataset, "ogr", "vector"


def remember_arcgis_report(report):
    """Store any "data not found" entries from an ArcGIS import report so Repair Data Sources can relink them."""
    if not report or not getattr(report, "skipped", None):
        return []
    by_name = {}
    source = getattr(report, "source", "") or ""
    if source and os.path.exists(source):
        try:
            from .arcgis.reader import _Document

            by_name = _collect_cim_by_name(_Document(source))
        except Exception:  # noqa: BLE001 - still remember the skipped names & paths
            by_name = {}
    global _CLEARS_WITH_PROJECT
    if not _CLEARS_WITH_PROJECT:        # one project's list must not be offered in the next
        QgsProject.instance().cleared.connect(clear_arcgis_skipped)
        _CLEARS_WITH_PROJECT = True
    added = []
    seen = {(it.arcgis_source, it.name, it.old_path) for it in _ARCGIS_SKIPPED}
    for name, why in report.skipped:
        missing = extract_missing_path(why)
        if not missing:
            continue
        key = (source, name, missing)
        if key in seen:
            continue
        seen.add(key)
        cims = by_name.get(name) or []
        cim = cims.pop(0) if cims else {}
        dataset, provider, ltype = _cim_info(cim) if cim else ("", "ogr", "vector")
        if not cim and os.path.splitext(missing)[1].lower() in (".tif", ".tiff", ".img", ".jp2", ".png", ".jpg"):
            provider, ltype = "gdal", "raster"
        item = MissingItem(kind="arcgis", name=name, old_path=missing, dataset=dataset, provider=provider,
                           layer_type=ltype, arcgis_source=source, arcgis_cim=cim)
        _ARCGIS_SKIPPED.append(item)
        added.append(item)
    return added


def arcgis_missing_items():
    return list(_ARCGIS_SKIPPED)


def clear_arcgis_skipped():
    _ARCGIS_SKIPPED.clear()


def collect_missing(project=None, extra_items=None):
    """All broken layers of the open project plus remembered ArcGIS skipped missing-data layers."""
    project = project or QgsProject.instance()
    items = []
    valid_names = {lyr.name() for lyr in project.mapLayers().values() if not doc.is_broken(lyr)}
    for b in doc.broken_layers(project):
        lyr = b["layer"]
        parts = doc.source_parts(lyr)
        dataset = parts.get("layerName") or ""
        ltype = "raster" if lyr.type() == Qgis.LayerType.Raster else ("table" if not lyr.isSpatial() else "vector")
        items.append(MissingItem(kind="project", name=b["name"], old_path=b["path"], dataset=dataset,
                                 provider=b["provider"] or ("gdal" if ltype == "raster" else "ogr"),
                                 layer_type=ltype, layer=lyr))
    source_list = list(extra_items) if extra_items is not None else list(_ARCGIS_SKIPPED)
    for it in source_list:
        if it.name not in valid_names:
            items.append(MissingItem(kind=it.kind, name=it.name, old_path=it.old_path, dataset=it.dataset,
                                     provider=it.provider, layer_type=it.layer_type, layer=None,
                                     arcgis_source=it.arcgis_source, arcgis_cim=it.arcgis_cim))
    return items


# ---- folder scanning and matching ------------------------------------------------------------------------
def _sublayers(container_path):
    """List [(sublayer_name, provider_kind)] inside a .gdb or .gpkg."""
    out = []
    try:
        md = QgsProviderRegistry.instance().providerMetadata("ogr")
        if md is not None:
            for d in md.querySublayers(container_path):
                n = d.name()
                if n:
                    out.append(n)
            if out:
                return out
    except Exception:  # noqa: BLE001
        pass
    try:
        from osgeo import gdal, ogr

        with gdal.ExceptionMgr(useExceptions=False):
            ds = ogr.Open(container_path)
            if ds is not None:
                out = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())]
            ds = None
    except Exception:  # noqa: BLE001
        pass
    return out


class FolderIndex:
    """Files, stems and container sublayers found under one folder."""

    def __init__(self):
        self.by_filename = {}     # lower basename -> [path]
        self.by_stem = {}         # lower stem -> [path]
        self.container_layers = {}  # container path -> [sublayer name]
        self.by_sublayer = {}     # lower sublayer name -> [(container path, real sublayer name)]
        self.file_count = 0
        self.truncated = False


def scan_folder(folder, max_files=_MAX_FILES, should_stop=None, progress=None):
    """Index files, .gdb folders and sublayers inside .gdb/.gpkg under ``folder``."""
    idx = FolderIndex()
    if not folder or not os.path.isdir(folder):
        return idx
    containers = []
    stack = [os.path.abspath(folder)]
    while stack:
        d = stack.pop()
        if should_stop and should_stop():
            return idx
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            low = e.name.lower()
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if low.endswith(".gdb"):
                    idx.by_filename.setdefault(low, []).append(e.path)
                    idx.by_stem.setdefault(os.path.splitext(low)[0], []).append(e.path)
                    if len(containers) < _MAX_CONTAINERS:
                        containers.append(e.path)
                elif low not in doc.SKIP_DIRS and not low.startswith("."):
                    stack.append(e.path)
                continue
            ext = os.path.splitext(low)[1]
            if ext in _VECTOR_EXTS or ext in _RASTER_EXTS:
                idx.by_filename.setdefault(low, []).append(e.path)
                idx.by_stem.setdefault(os.path.splitext(low)[0], []).append(e.path)
                if ext == ".gpkg" and len(containers) < _MAX_CONTAINERS:
                    containers.append(e.path)
            idx.file_count += 1
            if progress and idx.file_count % 500 == 0:
                progress(idx.file_count, tr("Scanning folder ({n} files)…").format(n=idx.file_count))
            if idx.file_count >= max_files:
                idx.truncated = True
                stack.clear()
                break
    for k, cpath in enumerate(containers):
        if should_stop and should_stop():
            return idx
        if progress:
            progress(idx.file_count + k, tr("Inspecting geodatabases ({k}/{n})…").format(k=k + 1, n=len(containers)))
        subs = _sublayers(cpath)
        idx.container_layers[cpath] = subs
        for s in subs:
            idx.by_sublayer.setdefault(s.lower(), []).append((cpath, s))
    return idx


def _compatible(path, layer_type):
    ext = os.path.splitext(path.rstrip("\\/"))[1].lower()
    if layer_type == "raster":
        return ext in _RASTER_EXTS
    return ext in _VECTOR_EXTS


def _clean_key(text):
    return re.sub(r"[\s_\-]+", "", (text or "").strip().lower())


def _pick_sublayer(container, wanted_names, idx):
    """Find the matching sublayer inside a container (.gdb/.gpkg) for any of ``wanted_names``."""
    subs = idx.container_layers.get(container)
    if subs is None:
        subs = _sublayers(container)
        idx.container_layers[container] = subs
    if not subs:
        return ""
    by_low = {s.lower(): s for s in subs}
    for w in wanted_names:
        if w and w.lower() in by_low:
            return by_low[w.lower()]
    by_clean = {_clean_key(s): s for s in subs}
    for w in wanted_names:
        k = _clean_key(w)
        if k and k in by_clean:
            return by_clean[k]
    return subs[0] if len(subs) == 1 else ""


def match_items(items, folder, index=None, should_stop=None, progress=None):
    """Find candidate new sources for every MissingItem under ``folder`` by file name and layer name."""
    idx = index if index is not None else scan_folder(folder, should_stop=should_stop, progress=progress)
    moved = {}  # old parent dir -> new parent dir

    def old_base(it):
        return os.path.basename((it.old_path or "").rstrip("\\/")).lower()

    # Items with unique file-name matches go first so they teach where moved folders landed.
    order = sorted(range(len(items)), key=lambda i: len(idx.by_filename.get(old_base(items[i]), [])))
    results = [None] * len(items)
    for pos in order:
        it = items[pos]
        if should_stop and should_stop():
            break
        old_p = it.old_path or ""
        old_dir = _norm(os.path.dirname(old_p)) if old_p else ""
        base = old_base(it)
        old_stem = os.path.splitext(base)[0]
        wanted = [n for n in (it.dataset, it.name, old_stem) if n]
        prov = "gdal" if it.layer_type == "raster" else "ogr"
        cands = {}  # (norm_path, layer_name.lower()) -> Match

        def add_cand(path, layer_name, rank, reason):
            if not _compatible(path, it.layer_type):
                return
            if old_p and _norm(path) == _norm(old_p) and not os.path.exists(path):
                return
            in_moved = 1 if old_dir and old_dir in moved and _norm(os.path.dirname(path)) == moved[old_dir] else 0
            tail = doc._tail_score(old_p, path) if old_p else 0
            score = (-rank, -in_moved, -tail, len(path))
            key = (_norm(path), (layer_name or "").lower())
            prev = cands.get(key)
            if prev is None or score < prev.score:
                cands[key] = Match(path=path, layer_name=layer_name, provider=prov, reason=reason, score=score)

        # 1. Exact file / .gdb name match
        for p in idx.by_filename.get(base, []):
            ext = os.path.splitext(p.rstrip("\\/"))[1].lower()
            if ext in _CONTAINER_EXTS and it.layer_type != "raster":
                sub = _pick_sublayer(p, wanted, idx)
                if sub:
                    add_cand(p, sub, 4, "file+layer")
                elif not it.dataset:
                    add_cand(p, "", 3, "file")
            else:
                add_cand(p, it.dataset if ext in _CONTAINER_EXTS else "", 4, "file")

        # 2. Container sublayer match by dataset name or layer name (handles renamed .gdb/.gpkg)
        if it.layer_type != "raster":
            for w in (it.dataset, it.name):
                if not w:
                    continue
                for cpath, real_sub in idx.by_sublayer.get(w.lower(), []):
                    add_cand(cpath, real_sub, 3 if w == it.dataset else 2, "layer")

        # 3. Standalone file stem match by dataset name or layer name
        for w in (it.dataset, it.name, old_stem):
            if not w:
                continue
            for p in idx.by_stem.get(w.lower(), []):
                ext = os.path.splitext(p.rstrip("\\/"))[1].lower()
                if ext in _CONTAINER_EXTS:
                    continue
                add_cand(p, "", 2 if w != old_stem else 1, "layer")

        ordered = sorted(cands.values(), key=lambda m: m.score)
        best = ordered[0] if ordered else None
        if best and old_dir:
            moved.setdefault(old_dir, _norm(os.path.dirname(best.path)))
        it.best = best
        it.alternatives = ordered[1:8]
        it.choice = best
        it.approved = best is not None
        results[pos] = it
    return [r for r in results if r is not None]


# ---- relinking -------------------------------------------------------------------------------------------
def _build_uri(match, old_layer=None):
    """Build the QGIS data source URI for ``match``."""
    ext = os.path.splitext(match.path.rstrip("\\/"))[1].lower()
    if match.provider == "gdal":
        if ext == ".gdb" and match.layer_name:
            return f'OpenFileGDB:"{match.path}":{match.layer_name}'
        return match.path
    if ext in _CONTAINER_EXTS and match.layer_name:
        return f"{match.path}|layername={match.layer_name}"
    if old_layer is not None and old_layer.providerType() == match.provider:
        parts = dict(doc.source_parts(old_layer))
        parts.pop("subset", None)          # put back after, so a filter that does not fit cannot stop the repair
        if ext not in _CONTAINER_EXTS:
            parts.pop("layerName", None)
            parts.pop("layerId", None)
        parts["path"] = match.path
        uri = QgsProviderRegistry.instance().encodeUri(match.provider, parts)
        if uri:
            return uri
    return match.path


def source_filter(layer):
    """The filter written in the layer's address: a broken layer has no provider to ask."""
    provider = layer.providerType()
    try:
        if provider == "ogr":
            return (QgsProviderRegistry.instance().decodeUri(provider, layer.source()) or {}).get("subset") or ""
        if provider == "delimitedtext":
            query = QUrlQuery(QUrl.fromEncoded(layer.source().encode("utf-8")))
            return query.queryItemValue("subset", QUrl.ComponentFormattingOption.FullyDecoded)
        if provider in ("postgres", "spatialite", "mssql", "oracle", "hana"):
            return QgsDataSourceUri(layer.source()).sql()
    except Exception:  # noqa: BLE001 - a provider that cannot take its address apart
        pass
    return layer.subsetString() if isinstance(layer, QgsVectorLayer) else ""


def _takes_filter(layer, text):
    """Apply ``text`` to ``layer``; False when this data cannot take it. A GeoPackage reads an unknown "name" as a
    plain text and shows nothing instead of failing, so the quoted names are looked up first."""
    bare = re.sub(r"'(?:[^']|'')*'", "''", text)
    names = re.findall(r'"((?:[^"]|"")+)"', bare)
    if any(layer.fields().lookupField(n) < 0 and n.lower() not in ("fid", "rowid") for n in names):
        return False
    return layer.subsetString() == text or layer.setSubsetString(text)


def relink_project_layer(layer, match):
    """Repoint a broken project layer to ``match`` keeping styling, joins, labels, filter and layer-tree position.
    -> (done, why not); done with a text: relinked, but something the user must know."""
    old_source, old_provider = layer.source(), layer.providerType()
    keep = source_filter(layer) if isinstance(layer, QgsVectorLayer) else ""
    uri = _build_uri(match, layer)
    layer.setDataSource(uri, layer.name(), match.provider)
    if layer.isValid():
        note = ""
        if keep and not _takes_filter(layer, keep):
            layer.setCustomProperty("biruni/lost_filter", keep)
            note = tr("the new source cannot take the filter, so all rows are shown. The filter was: {filter}").format(
                filter=keep)
        layer.triggerRepaint()
        return True, note
    layer.setDataSource(old_source, layer.name(), old_provider)
    return False, tr("the file could not be opened")


def relink_arcgis_item(item, match, project=None):
    """Create and add a previously skipped ArcGIS layer from ``match``, applying its CIM style and labels."""
    project = project or QgsProject.instance()
    uri = _build_uri(match)
    if match.provider == "gdal":
        layer = QgsRasterLayer(uri, item.name, "gdal")
    else:
        layer = QgsVectorLayer(uri, item.name, match.provider)
    if not layer.isValid():
        return None, tr("the file could not be opened")
    if item.arcgis_cim:
        try:
            from .arcgis.cim import Converter

            Converter().apply_layer(layer, item.arcgis_cim)
        except Exception:  # noqa: BLE001 - never drop a working layer if styling fails
            pass
    if item.arcgis_source:
        layer.setCustomProperty("biruni/arcgis_source", item.arcgis_source)
    project.addMapLayer(layer, False)
    node = project.layerTreeRoot().addLayer(layer)
    if item.arcgis_cim:
        node.setItemVisibilityChecked(bool(item.arcgis_cim.get("visibility", True)))
    return layer, ""


def relink_items(items, project=None):
    """Apply all approved items at once. Returns {'relinked', 'failed', 'skipped', 'layers'}."""
    project = project or QgsProject.instance()
    relinked, failed, skipped, added_layers, warnings = [], [], [], [], []
    done_arcgis = set()
    for it in items:
        target = it.choice
        if not it.approved or target is None:
            skipped.append(it.name)
            continue
        if it.kind == "project" and it.layer is not None:
            ok, why = relink_project_layer(it.layer, target)
            if ok:
                relinked.append(it.name)
                if why:
                    warnings.append((it.name, why))
            else:
                failed.append((it.name, why))
        elif it.kind == "arcgis":
            lyr, why = relink_arcgis_item(it, target, project)
            if lyr is not None:
                relinked.append(it.name)
                added_layers.append(lyr)
                done_arcgis.add((it.arcgis_source, it.name, it.old_path))
            else:
                failed.append((it.name, why))
        else:
            skipped.append(it.name)
    if done_arcgis:
        _ARCGIS_SKIPPED[:] = [x for x in _ARCGIS_SKIPPED
                              if (x.arcgis_source, x.name, x.old_path) not in done_arcgis]
    if relinked:
        project.setDirty(True)
    return {"relinked": relinked, "failed": failed, "skipped": skipped, "layers": added_layers,
            "warnings": warnings}


# ---- dialog ----------------------------------------------------------------------------------------------
class RelinkDialog(QDialog):
    """Point to one new folder, review matched files/layers, and relink them all at once."""

    def __init__(self, plugin=None, items=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.setObjectName("BiruniRelink")
        self.setWindowTitle(tr("Repair Data Sources"))
        self.resize(860, 560)
        self._cancel = threading.Event()
        self._scanning = False
        self.items = list(items) if items is not None else collect_missing()
        self._result = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        root.addWidget(widgets.title(tr("Repair Data Sources")))
        root.addWidget(widgets.hint(tr(
            "Point to the folder where the moved data lives. Biruni matches missing project layers and skipped "
            "ArcGIS layers by file name and layer name, then relinks them keeping styling, joins and labels.")))

        card, card_lay = widgets.card(root)
        row = QHBoxLayout()
        self.folder = QLineEdit(QgsSettings().value(_LAST_DIR, "") or "")
        self.folder.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.folder.setPlaceholderText(tr("Choose the new folder containing the data…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse_folder)
        self.search_btn = QPushButton(tr("Find Matches"))
        self.search_btn.setObjectName("Primary")
        self.search_btn.clicked.connect(self.start_search)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._cancel_search)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        row.addWidget(self.search_btn)
        row.addWidget(self.cancel_btn)
        card_lay.addLayout(row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        card_lay.addWidget(self.progress)

        self.status = QLabel()
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        card_lay.addWidget(self.status)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Layer"), tr("Source"), tr("Was at"), tr("Found at")])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(2, 230)
        self.tree.itemChanged.connect(self._on_check_changed)
        root.addWidget(self.tree, 1)

        tools = QHBoxLayout()
        pick = QPushButton(tr("Choose file for selected…"))
        pick.clicked.connect(self._pick_manual)
        sel_all = QPushButton(tr("Select all matched"))
        sel_all.clicked.connect(lambda: self._check_matched(True))
        sel_none = QPushButton(tr("Clear selection"))
        sel_none.clicked.connect(lambda: self._check_matched(False))
        tools.addWidget(pick)
        tools.addWidget(sel_all)
        tools.addWidget(sel_none)
        tools.addStretch(1)
        root.addLayout(tools)

        bb = QDialogButtonBox()
        self.apply_btn = bb.addButton(tr("Relink Selected"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_btn.setObjectName("Primary")
        bb.addButton(tr("Close"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self.refresh_theme()
        self._populate()

    def refresh_theme(self):
        tm = getattr(self.plugin, "theme", None) if self.plugin is not None else None
        if tm is not None and hasattr(tm, "tokens"):
            tok = tm.tokens()
        else:
            mode = QgsSettings().value(theme.SETTING, "system")
            tok = theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]
        self.setStyleSheet(widgets.panel_qss(tok, "BiruniRelink"))
        widgets.rtl_labels(self)

    def _browse_folder(self):
        start = self.folder.text().strip() or QgsSettings().value(_LAST_DIR, os.path.expanduser("~"))
        d = QFileDialog.getExistingDirectory(self, tr("Choose the folder where the data is now"), start)
        if d:
            self.folder.setText(os.path.normpath(d))
            QgsSettings().setValue(_LAST_DIR, os.path.normpath(d))
            self.start_search()

    def start_search(self):
        folder = self.folder.text().strip()
        if not folder or not os.path.isdir(folder):
            self.status.setText(tr("Choose an existing folder first."))
            return
        if not self.items:
            self.status.setText(tr("Every layer in the project already finds its data."))
            return
        QgsSettings().setValue(_LAST_DIR, folder)
        self._cancel.clear()
        self._scanning = True
        self.search_btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.progress.setVisible(True)
        self.apply_btn.setEnabled(False)
        self.status.setText(tr("Searching in {folder}…").format(folder=folder))
        # Snapshot pure metadata so the worker thread touches no Qt/QGIS layer objects
        snapshot = [MissingItem(kind=it.kind, name=it.name, old_path=it.old_path, dataset=it.dataset,
                                provider=it.provider, layer_type=it.layer_type, arcgis_source=it.arcgis_source)
                    for it in self.items]
        cancel = self._cancel

        def work():
            idx = scan_folder(folder, should_stop=cancel.is_set)
            if cancel.is_set():
                return None, idx
            matched = match_items(snapshot, folder, index=idx, should_stop=cancel.is_set)
            return matched, idx

        def done(res, error):
            self._scanning = False
            self.search_btn.setEnabled(True)
            self.cancel_btn.setVisible(False)
            self.progress.setVisible(False)
            if error is not None:
                self.status.setText(tr("Search failed: {e}").format(e=error))
                self._update_apply_state()
                return
            matched, idx = res if res is not None else (None, None)
            if matched is None or cancel.is_set():
                self.status.setText(tr("Search cancelled."))
                self._update_apply_state()
                return
            for orig, m in zip(self.items, matched):
                orig.best = m.best
                orig.alternatives = m.alternatives
                orig.choice = m.choice
                orig.approved = m.approved
            self._populate()
            found = sum(1 for it in self.items if it.choice is not None)
            note = tr("Matched {f} of {n} missing layers.").format(f=found, n=len(self.items))
            if idx and idx.truncated:
                note += " " + tr("The folder is very large: only the first {m} files were scanned.").format(
                    m=_MAX_FILES)
            self.status.setText(note)

        background.run(work, done)

    def _cancel_search(self):
        self._cancel.set()
        self.status.setText(tr("Cancelling…"))

    def _populate(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for row_idx, it in enumerate(self.items):
            kind_txt = tr("ArcGIS skipped") if it.kind == "arcgis" else tr("Project layer")
            old_txt = f"{it.old_path} ({it.dataset})" if it.dataset else it.old_path
            item = QTreeWidgetItem([it.name, kind_txt, old_txt, ""])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked if (it.approved and it.choice) else Qt.CheckState.Unchecked)
            item.setToolTip(2, old_txt)
            self.tree.addTopLevelItem(item)

            combo = QComboBox()
            opts = []
            for m in ([it.choice, it.best] + list(it.alternatives)):
                if m is not None and not any(o.label() == m.label() for o in opts):
                    opts.append(m)
            for m in opts:
                combo.addItem(m.label(), m)
            combo.addItem(tr("(skip)"), None)
            if it.choice is None:
                combo.setCurrentIndex(combo.count() - 1)
            combo.currentIndexChanged.connect(lambda _i, r=row_idx, c=combo: self._on_combo_changed(r, c))
            self.tree.setItemWidget(item, 3, combo)
        self.tree.blockSignals(False)
        if not self.items:
            self.status.setText(tr("Every layer in the project already finds its data."))
        elif not self.status.text():
            self.status.setText(tr("{n} missing layers found. Choose a folder to search for matches.").format(
                n=len(self.items)))
        self._update_apply_state()

    def _on_combo_changed(self, row_idx, combo):
        if row_idx >= len(self.items):
            return
        m = combo.currentData()
        self.items[row_idx].choice = m
        self.items[row_idx].approved = m is not None
        tw = self.tree.topLevelItem(row_idx)
        if tw is not None:
            self.tree.blockSignals(True)
            tw.setCheckState(0, Qt.CheckState.Checked if m is not None else Qt.CheckState.Unchecked)
            self.tree.blockSignals(False)
        self._update_apply_state()

    def _on_check_changed(self, tw_item, col):
        if col != 0:
            return
        row_idx = self.tree.indexOfTopLevelItem(tw_item)
        if 0 <= row_idx < len(self.items):
            checked = tw_item.checkState(0) == Qt.CheckState.Checked
            self.items[row_idx].approved = checked and self.items[row_idx].choice is not None
            self._update_apply_state()

    def _check_matched(self, state):
        self.tree.blockSignals(True)
        for i, it in enumerate(self.items):
            tw = self.tree.topLevelItem(i)
            on = bool(state and it.choice is not None)
            it.approved = on
            if tw is not None:
                tw.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._update_apply_state()

    def _pick_manual(self):
        tw = self.tree.currentItem()
        if tw is None:
            return
        idx = self.tree.indexOfTopLevelItem(tw)
        if not (0 <= idx < len(self.items)):
            return
        it = self.items[idx]
        start = self.folder.text().strip() or os.path.dirname(it.old_path or "")
        path, _ = QFileDialog.getOpenFileName(self, tr("Where is {n} now?").format(n=it.name), start)
        if not path:
            return
        prov = "gdal" if it.layer_type == "raster" else "ogr"
        sub = ""
        if os.path.splitext(path)[1].lower() in _CONTAINER_EXTS and prov == "ogr":
            sub = _pick_sublayer(path, [it.dataset, it.name], FolderIndex())
        m = Match(path=path, layer_name=sub, provider=prov, reason="manual")
        it.choice = m
        it.approved = True
        self._populate()

    def _update_apply_state(self):
        approved = sum(1 for it in self.items if it.approved and it.choice is not None)
        self.apply_btn.setEnabled(not self._scanning and approved > 0)

    def _apply(self):
        self._result = relink_items(self.items)
        if self.plugin and getattr(self.plugin, "iface", None):
            bar = self.plugin.iface.messageBar()
            r = self._result
            if r["relinked"]:
                self.plugin.iface.mapCanvas().refreshAllLayers()
            msg = tr("{n} layers relinked.").format(n=len(r["relinked"]))
            if r["skipped"]:
                msg += " " + tr("{n} skipped.").format(n=len(r["skipped"]))
            if r["failed"]:
                msg += " " + tr("Could not open: {names}").format(names=", ".join(n for n, _w in r["failed"]))
            for name, note in r["warnings"]:
                msg += " " + tr("{name}: {note}").format(name=name, note=note)
            if r["failed"] or r["warnings"] or not r["relinked"]:
                bar.pushWarning(APP_NAME, bar_text(msg))
            else:
                bar.pushSuccess(APP_NAME, bar_text(msg))
        self.accept()

    def result_summary(self):
        return self._result


def open_relink_dialog(plugin, items=None, parent=None):
    """Command entry point for ``repair_sources``."""
    dlg = RelinkDialog(plugin, items=items, parent=parent)
    dlg.exec()
    return dlg
