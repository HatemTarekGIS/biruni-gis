"""Catalog-style facts about a layer, shown as the tooltip of its row in the Layers panel: feature count, file size,
last change, path, coordinate system and encoding. Kept cheap: nothing is counted on remote databases or services."""
import datetime
import os
from html import escape

from qgis.core import QgsProject, QgsProviderRegistry, QgsVectorLayer

from .i18n import is_rtl, tr

REMOTE = {"postgres", "oracle", "mssql", "hana", "db2", "wfs", "oapif", "arcgisfeatureserver", "arcgismapserver",
          "virtual", "sensorthings", "WFS"}


def _sidecars(path):
    """A shapefile is several files: count them all in the size."""
    base, ext = os.path.splitext(path)
    if ext.lower() != ".shp":
        return [path]
    folder = os.path.dirname(path) or "."
    stem = os.path.basename(base).lower()
    try:
        return [os.path.join(folder, f) for f in os.listdir(folder) if os.path.splitext(f)[0].lower() == stem]
    except OSError:
        return [path]


def _dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def layer_facts(layer):
    """Facts about a layer, without reading its features where that could be slow."""
    facts = {"name": layer.name(), "provider": layer.providerType(), "crs": "", "count": None, "path": "",
             "size": None, "modified": None, "encoding": "", "geometry": "", "subset": ""}
    crs = layer.crs()
    if crs.isValid():
        facts["crs"] = f"{crs.authid()} - {crs.description()}" if crs.authid() else crs.description()
    if isinstance(layer, QgsVectorLayer) and layer.isValid():
        provider = layer.dataProvider()
        if layer.providerType() not in REMOTE:  # counting a remote table or service can take minutes
            n = layer.featureCount()
            facts["count"] = n if n is not None and n >= 0 else None
        facts["encoding"] = provider.encoding() if layer.providerType() == "ogr" else ""
        from qgis.core import QgsWkbTypes

        facts["geometry"] = QgsWkbTypes.displayString(layer.wkbType())
        facts["subset"] = layer.subsetString()
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    path = parts.get("path") or ""
    if path and os.path.exists(path):
        facts["path"] = os.path.normpath(path)
        try:
            if os.path.isdir(path):  # File Geodatabase
                facts["size"] = _dir_size(path)
                facts["modified"] = max((os.path.getmtime(os.path.join(r, f))
                                         for r, _d, fs in os.walk(path) for f in fs), default=os.path.getmtime(path))
            else:
                files = _sidecars(path)
                facts["size"] = sum(os.path.getsize(f) for f in files if os.path.exists(f))
                facts["modified"] = max(os.path.getmtime(f) for f in files if os.path.exists(f))
        except OSError:
            pass
        if parts.get("layerName"):
            facts["table"] = parts["layerName"]
    elif layer.providerType() == "memory":
        facts["path"] = tr("Temporary layer (in memory only)")
    return facts


def human_size(n):
    if n is None:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def _kind(geometry):
    """"MultiPolygonZ" -> "Polygons (3D)" in the user's language; a kind we have no word for stays as it is."""
    if geometry == "NoGeometry":
        return ""
    word = next((tr(w) for key, w in (("Polygon", "Polygons"), ("Surface", "Polygons"), ("Point", "Points"),
                                      ("Line", "Lines"), ("Curve", "Lines")) if key in geometry), geometry)
    return f"{word} (3D)" if geometry.endswith(("Z", "ZM")) and word != geometry else word


def facts_text(facts):
    """Tooltip text (HTML) for the facts of a layer."""
    rows = []
    side = "right" if is_rtl() else "left"

    def row(label, value):
        if value not in (None, ""):
            rows.append(f"<tr><td align='{side}'>{label}&nbsp;&nbsp;&nbsp;</td><td align='{side}'><b>{escape(str(value))}</b></td></tr>")

    if facts.get("count") is not None:
        row(tr("Features"), f"{facts['count']:,}")
    elif facts.get("provider") in REMOTE:
        row(tr("Features"), tr("not counted (database or service)"))
    row(tr("Geometry"), _kind(facts.get("geometry") or ""))
    row(tr("Size"), human_size(facts.get("size")))
    if facts.get("modified"):
        row(tr("Last changed"), datetime.datetime.fromtimestamp(facts["modified"]).strftime("%Y-%m-%d %H:%M"))
    row(tr("Coordinate system"), facts.get("crs"))
    row(tr("Encoding"), facts.get("encoding"))
    row(tr("Table"), facts.get("table"))
    row(tr("File"), facts.get("path"))
    if facts.get("subset"):
        row(tr("Filter"), facts["subset"][:200])
    return f"<table dir='{'rtl' if is_rtl() else 'ltr'}'>" + "".join(rows) + "</table>"


def set_feature_counts(on, root=None):
    """Show or hide QGIS's feature count after every vector layer name. Returns how many layers changed."""
    root = root or QgsProject.instance().layerTreeRoot()
    n = 0
    for node in root.findLayers():
        if isinstance(node.layer(), QgsVectorLayer):
            node.setCustomProperty("showFeatureCount", bool(on))
            n += 1
    return n


def feature_counts_shown(root=None):
    root = root or QgsProject.instance().layerTreeRoot()
    nodes = [n for n in root.findLayers() if isinstance(n.layer(), QgsVectorLayer)]
    return bool(nodes) and all(bool(n.customProperty("showFeatureCount", False)) for n in nodes)
