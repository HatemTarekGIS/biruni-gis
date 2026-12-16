"""Generate bimodal Biruni SVG overrides for the QGIS engine icon theme.

Reads Biruni's source icons and ``roles.json`` (never modifying them) and writes
recoloured SVGs into ``app/plugins/biruni/resources/engine_theme/``. Because
QGIS theme icons loaded through ``QgsApplication.getThemeIcon`` cannot react to
a live light/dark switch, every generated SVG uses bimodal tones that pass >= 3:1
graphical contrast against both light and dark surfaces.

Run:  python scripts/make_engine_theme.py
"""
import json
import os
import xml.etree.ElementTree as ET

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ICON_DIR = os.path.join(REPO, "app", "plugins", "biruni", "resources", "icons")
ROLES_PATH = os.path.join(ICON_DIR, "roles.json")
ALIASES_PATH = os.path.join(ICON_DIR, "aliases.json")
OUT_DIR = os.path.join(REPO, "app", "plugins", "biruni", "resources", "engine_theme")

_SVG_NS = "http://www.w3.org/2000/svg"
_DRAWABLE_TAGS = frozenset({"path", "circle", "rect", "ellipse", "line", "polyline", "polygon"})
_LITERAL_TEAL = "#12a594"

# Bimodal tones from identity_plan_1215.md (contrast >= 3.3 on both light and dark)
BIMODAL = {
    "ink": "#74808B",
    "brass": "#B07E1A",
    "teal": "#109085",
    "info": "#3B82C4",
    "warning": "#D96B1B",
    "danger": "#D6453A",
    "success": "#2F944D",
}

# target QGIS theme SVG filename -> (biruni icon name, optional semantic tone override)
# Every target filename exists in QGIS's built-in :/images/themes/default/ resource tree.
THEME_ICONS = {
    # ---- Layer types (13) ----
    "mIconPointLayer.svg": ("biruni/data-point", None),
    "mIconLineLayer.svg": ("biruni/data-line", None),
    "mIconPolygonLayer.svg": ("biruni/data-polygon", None),
    "mIconRaster.svg": ("biruni/data-raster", None),
    "mIconRasterLayer.svg": ("biruni/data-raster", None),
    "mIconRasterGroup.svg": ("biruni/data-group", None),
    "mIconTableLayer.svg": ("biruni/data-table", None),
    "mIconMeshLayer.svg": ("biruni/data-mesh", None),
    "mIconPointCloudLayer.svg": ("biruni/data-pointcloud", None),
    "mIconVectorTileLayer.svg": ("biruni/data-tiles", None),
    "mIconTiledSceneLayer.svg": ("biruni/data-tiles", None),
    "mIconVirtualLayer.svg": ("layers-linked", None),
    "mIconGeometryCollectionLayer.svg": ("geometry", None),
    # ---- Layers-panel tree indicators & layer status (10) ----
    "mIndicatorMemory.svg": ("memory", None),
    "mIndicatorFilter.svg": ("filter", None),
    "mIndicatorNoCRS.svg": ("layers/health-crs", None),
    "mIndicatorBadLayer.svg": ("layers/health-broken", "danger"),
    "mIndicatorLayerError.svg": ("alert-octagon", "danger"),
    "mIndicatorTemporal.svg": ("clock-play", None),
    "mIndicatorNotes.svg": ("notes", None),
    "mIndicatorEmbedded.svg": ("link", None),
    "mIndicatorLowAccuracy.svg": ("alert-triangle", "warning"),
    "mIconEditableEdits.svg": ("pencil", None),
    # ---- Browser / files / databases / services (25) ----
    "mIconFolder.svg": ("folder", None),
    "mActionFolder.svg": ("folder", None),      # a group of layers
    "mIconFolderOpen.svg": ("folder-open", None),
    "mIconFolderHome.svg": ("home", None),
    "mIconFolderProject.svg": ("biruni/data-group", None),
    "mIconFavorites.svg": ("star", None),
    "mIconZip.svg": ("file-zip", None),
    "mIconFile.svg": ("file", None),
    "mIconPythonFile.svg": ("file-code", None),
    "mIconQgsProjectFile.svg": ("map-2", None),
    "mGeoPackage.svg": ("package", None),
    "mIconDbSchema.svg": ("biruni/data-database", None),
    "mIconPostgis.svg": ("biruni/data-database", None),
    "mIconSpatialite.svg": ("biruni/data-database", None),
    "mIconWms.svg": ("world-download", None),
    "mIconWfs.svg": ("world-share", None),
    "mIconXyz.svg": ("grid-3x3", None),
    "mIconMssql.svg": ("biruni/data-database", None),
    "mIconOracle.svg": ("biruni/data-database", None),
    "mIconHana.svg": ("biruni/data-database", None),
    "mIconAfs.svg": ("world-pin", None),
    "mIconAms.svg": ("world-pin", None),
    "mIconWcs.svg": ("world", None),
    "mIconStac.svg": ("stack-2", None),
    "mIconSensorThings.svg": ("antenna", None),
    "mItemBookmark.svg": ("bookmark", None),
    # ---- Message levels & common engine glyphs (7) ----
    "mIconInfo.svg": ("info-circle", "info"),
    "mIconWarning.svg": ("alert-triangle", "warning"),
    "mIconCritical.svg": ("alert-octagon", "danger"),
    "mIconSuccess.svg": ("check", "success"),
    "mIconLayout.svg": ("biruni/layout", None),
    "mIconReport.svg": ("report", None),
    "mIconDelimitedText.svg": ("biruni/file-csv", None),
}

ET.register_namespace("", _SVG_NS)


def _is_drawable(el):
    tag = el.tag.rsplit("}", 1)[-1]
    if tag not in _DRAWABLE_TAGS:
        return False
    if tag == "path" and el.attrib.get("stroke") == "none":
        d = " ".join(el.attrib.get("d", "").split())
        if d == "M0 0h24v24H0z":
            return False
    return True


def _recolour(src_name, tone, roles, aliases):
    resolved = aliases.get(src_name, src_name)
    path = os.path.join(ICON_DIR, resolved + ".svg")
    if not os.path.exists(path):
        resolved = src_name
        path = os.path.join(ICON_DIR, resolved + ".svg")
    with open(path, encoding="utf-8") as f:
        raw = f.read()

    root = ET.fromstring(raw)
    drawables = [el for el in root.iter() if _is_drawable(el)]

    if tone is not None:
        ink_c = BIMODAL[tone]
        acc_c = BIMODAL[tone]
        accent_indices = []
    else:
        entry = roles.get(resolved) or {}
        role = entry.get("role")
        accent_indices = list(entry.get("accent") or [])
        if role == "teal" or (_LITERAL_TEAL in raw.lower() and role is None):
            acc_c = BIMODAL["teal"]
        else:
            acc_c = BIMODAL["brass"]
        ink_c = BIMODAL["ink"]

    for el in root.iter():
        for attr in ("stroke", "fill"):
            val = el.attrib.get(attr)
            if val is None:
                continue
            low = val.strip().lower()
            if low == "currentcolor":
                el.attrib[attr] = ink_c
            elif low == _LITERAL_TEAL:
                el.attrib[attr] = acc_c

    for idx in accent_indices:
        if 0 <= idx < len(drawables):
            el = drawables[idx]
            st = el.attrib.get("stroke")
            fl = el.attrib.get("fill")
            if st != "none":
                el.attrib["stroke"] = acc_c
            if fl not in (None, "none"):
                el.attrib["fill"] = acc_c
            elif st == "none":
                el.attrib["fill"] = acc_c

    if "stroke-width" in root.attrib:
        root.attrib["stroke-width"] = "1.9"

    return ET.tostring(root, encoding="unicode") + "\n"


def build(out_dir=OUT_DIR):
    with open(ROLES_PATH, encoding="utf-8") as f:
        roles = json.load(f)
    aliases = {}
    if os.path.exists(ALIASES_PATH):
        with open(ALIASES_PATH, encoding="utf-8") as f:
            aliases = json.load(f)

    os.makedirs(out_dir, exist_ok=True)
    written = []
    expected = set(THEME_ICONS)
    for existing in os.listdir(out_dir):
        if existing.endswith(".svg") and existing not in expected:
            os.remove(os.path.join(out_dir, existing))

    for target, (src_name, tone) in sorted(THEME_ICONS.items()):
        svg = _recolour(src_name, tone, roles, aliases)
        out_path = os.path.join(out_dir, target)
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(svg)
        written.append(target)
    return written


if __name__ == "__main__":
    files = build()
    print(f"Wrote {len(files)} engine theme SVGs to {OUT_DIR}")
