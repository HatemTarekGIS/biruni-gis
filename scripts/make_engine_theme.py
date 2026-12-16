"""Generate bimodal Biruni SVG overrides for the QGIS engine icon theme.

Reads Biruni's source icons and ``roles.json`` (never modifying them) and writes
recoloured SVGs into ``app/plugins/biruni/resources/engine_theme/``. Because
QGIS theme icons loaded through ``QgsApplication.getThemeIcon`` cannot react to
a live light/dark switch, every generated SVG uses bimodal tones that pass >= 3:1
graphical contrast against both light and dark surfaces.

Run (needs the engine's Python, the icons are inside its libraries):
    PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen engine/bin/python-qgis.bat scripts/make_engine_theme.py
Also writes ``icon_map.json`` (a 16 px fingerprint of every engine icon -> the file that replaces it), used by
``window_icons.py`` for the icons that the engine's .ui files load from the resource path and that ignore the theme.
"""
import json
import os
import re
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

# Every other engine icon a user can meet in the engine's windows. "engine name = biruni icon [tone]"; a name alone with
# "~" is drawn again from the engine's own glyph in Biruni's two tones (for shapes that only the engine has: alignment,
# digitizing tools, snapping kinds, interpolation curves, field types...). Anything not listed here and not in EXCLUDE is
# redrawn the same way, so no multicolour engine icon is left. Names have no ".svg"; folders are written out.
MORE_ICONS = """
3d = box
copyright_label = license
dbmanager = database
dependencies = link
diagramNone = circle-dashed
downloading_svg = download
extents = zoom-scan
grid = grid-3x3
heatmap = flame
histogram = chart-bar
labelingNone = cancel
labelingObstacle = hand-stop
labelingRuleBased = list-check
labelingSingle = label
legend = list-details
locked = lock
lockedGray = lock
locked_repeating = lock
pin = pin
search = search
text = text-caption
title_label = heading
user = user
relation = circles-relation
vector_grid = grid-3x3
stacked-bar = chart-bar
stacked-diagram = chart-area-line
sort-reverse = sort-descending
symbologyAdd = plus
symbologyEdit = pencil
renderer25dSymbol = box
rendererCategorizedSymbol = category
rendererGraduatedSymbol = sort-ascending-numbers
rendererHeatmapSymbol = flame
rendererInvertedSymbol = arrows-exchange
rendererMergedFeatures = layers-union
rendererNullSymbol = cancel
rendererPointClusterSymbol = circles
rendererPointDisplacementSymbol = dots-circle-horizontal
rendererRuleBasedSymbol = list-check
rendererSingleSymbol = shape
processingAlgorithm = tool
processingModel = pipeline
processingResult = file-description
processingScript = script
providerGdal = biruni/data-raster
providerGrass = plant-2
providerOtb = satellite
providerQgis = tools
providerSaga = mountain
mActionAdd = plus
mActionAdd3DMap = box
mActionAddAfsLayer = world-pin
mActionAddAmsLayer = world-pin
mActionAddArrow = arrow-right
mActionAddBasicCircle = circle
mActionAddBasicRectangle = square
mActionAddBasicShape = shape
mActionAddBasicTriangle = triangle
mActionAddChart = chart-bar
mActionAddDelimitedTextLayer = biruni/file-csv
mActionAddGeoPackageLayer = package
mActionAddGpsLayer = biruni/gps-fix
mActionAddGroup = layers/add-group
mActionAddHanaLayer = biruni/data-database
mActionAddHtml = code
mActionAddImage = photo
mActionAddLayer = biruni/add-data
mActionAddLegend = list-details
mActionAddManualTable = table
mActionAddMap = map
mActionAddMarker = map-pin
mActionAddMeshLayer = biruni/data-mesh
mActionAddMssqlLayer = biruni/data-database
mActionAddNodesItem = vector-bezier-2
mActionAddOgrLayer = vector
mActionAddOracleLayer = biruni/data-database
mActionAddPointCloudLayer = biruni/data-pointcloud
mActionAddPolygon = polygon
mActionAddPolyline = line
mActionAddPostgisLayer = biruni/data-database
mActionAddRasterLayer = biruni/data-raster
mActionAddSensorThingsLayer = antenna
mActionAddSpatiaLiteLayer = biruni/data-database
mActionAddTable = table
mActionAddTiledSceneLayer = biruni/data-tiles
mActionAddVectorTileLayer = biruni/data-tiles
mActionAddVirtualLayer = layers-linked
mActionAddWcsLayer = world
mActionAddWfsLayer = world-share
mActionAddWmsLayer = world-download
mActionAddXyzLayer = grid-3x3
mActionAllEdits = edit
mActionAtlasFirst = stops/player-track-prev
mActionAtlasLast = stops/player-track-next
mActionAtlasNext = stops/chevron-right
mActionAtlasPrev = stops/chevron-left
mActionAtlasSettings = settings
mActionCalculateField = calculator
mActionCancelAllEdits = arrow-back-up
mActionCancelEdits = arrow-back-up
mActionRollbackAllEdits = arrow-back-up
mActionRollbackEdits = arrow-back-up
mActionCaptureLine = line
mActionCapturePoint = point
mActionCapturePolygon = polygon
mActionChamferFillet = edit/fillet
mActionChangeLabelProperties = label
mActionCollapseTree = layers/collapse
mActionExpandTree = layers/expand
mActionExpandNewTree = layers/expand
mActionComposerManager = layout-board
mActionLayoutManager = layout-board
mActionConditionalFormatting = color-swatch
mActionCopyProfileSettings = copy
mActionCreateAnnotationLayer = notes
mActionCreateMemory = memory
mActionCreateTable = table
mActionCustomProjection = biruni/crs
mActionDataSourceManager = biruni/add-data
mActionDecreaseContrast = contrast
mActionIncreaseContrast = contrast
mActionDecreaseBrightness = sun
mActionIncreaseBrightness = sun
mActionDeleteAttribute = square-x
mActionDeleteModelComponent = trash
mActionDeleteSelected = trash
mActionDeleteSelectedFeatures = trash
mActionDeleteTable = trash
mActionDeselectActiveLayer = deselect
mActionDeselectAll = deselect
mActionDeselectAllTree = deselect
mActionDuplicateComposer = duplicate
mActionDuplicateLayout = duplicate
mActionDuplicateLayer = duplicate
mActionEditBold = bold
mActionEditItalic = italic
mActionEditCopy = copy
mActionEditCut = cut
mActionEditPaste = clipboard
mActionEditHelpContent = help
mActionEditHtml = code
mActionEditInsertImage = photo
mActionEditInsertLink = link
mActionEditModelComponent = edit
mActionEditNodesItem = edit/edit-vertices
mActionEditTable = edit
mActionElevationProfile = mountain
mActionNewElevationProfile = mountain
mActionExport = file-export
mActionFileExit = logout
mActionFileNew = file-plus
mActionFileOpen = folder-open
mActionFileSave = device-floppy
mActionFileSaveAs = file-export
mActionFilter = filter
mActionFilter2 = filter
mActionFilterTableFields = filter-cog
mActionFindReplace = replace
mActionReplace = replace
mActionFirst = stops/player-track-prev
mActionLast = stops/player-track-next
mActionNext = stops/chevron-right
mActionPrevious = stops/chevron-left
mActionFormView = forms
mActionHelpAbout = info-circle
mActionHelpContents = help-circle
mActionWhatsThis = help
mActionHideAllLayers = eye-off
mActionHideSelectedLayers = eye-off
mActionShowAllLayers = stops/eye
mActionShowSelectedLayers = stops/eye
mActionHighlightFeature = highlight
mActionHistory = history
mActionIconView = layout-grid
mActionIdentify = biruni/identify
mActionInterfaceCustomization = adjustments
mActionInvertSelection = arrows-exchange
mActionKeyboardShortcuts = keyboard
mActionLabel = label
mActionLabeling = label
mActionLayers = stack-2
mActionLink = link
mActionLockExtent = lock
mActionLockItems = lock
mActionMapIdentification = map-search
mActionMapSettings = settings
mActionMapTips = tooltip
mActionMeasure = ruler-measure
mActionMeasureAngle = biruni/measure-angle
mActionMeasureArea = biruni/measure-area
mActionMeasureBearing = biruni/measure-bearing
mActionMoveLabel = hand-move
mActionMultiEdit = edit
mActionNewAttribute = square-plus
mActionNewBookmark = bookmarks
mActionNewComposer = biruni/layout
mActionNewLayout = biruni/layout
mActionNewReport = report
mActionNewPage = file-plus
mActionNewVectorLayer = file-vector
mActionNewGeoPackageLayer = package
mActionNewFileGeodatabase = database-plus
mActionNewSpatiaLiteLayer = biruni/data-database
mActionNewVirtualLayer = layers-linked
mActionNewMeshLayer = biruni/data-mesh
mActionNewFolder = folder-plus
mActionNew3DMap = box
mActionOpenTable = biruni/attribute-table
mActionOptions = settings
mActionPan = arrows-move
mActionPanTo = crosshair
mActionPanToSelected = crosshair
mActionPinLabels = pin
mActionPlay = stops/player-play
mActionStart = stops/player-play
mActionRunSelected = stops/player-play
mActionStop = stops/player-stop
mActionProjectProperties = adjustments
mActionPropertiesWidget = settings
mActionRedo = arrow-forward-up
mActionUndo = arrow-back-up
mActionRefresh = refresh
mActionReload = refresh
mActionRemoveLayer = layers/remove
mActionReshape = edit/reshape
mActionRotateFeature = rotate
mActionRotateLabel = rotate
mActionRotatePointSymbols = rotate
mActionSaveAllEdits = device-floppy
mActionSaveEdits = device-floppy
mActionSaveAsPDF = biruni/file-pdf
mActionSaveAsPython = file-code
mActionSaveAsSVG = biruni/file-svg
mActionSaveMapAsImage = biruni/file-png
mActionScaleBar = biruni/scale-bar
mActionScriptOpen = file-code
mActionSelect = biruni/select-click
mActionSelectAll = checks
mActionSelectAllTree = checks
mActionSelectFreehand = biruni/select-freehand
mActionSelectPolygon = biruni/select-polygon
mActionSelectRadius = biruni/select-radius
mActionSetProjection = biruni/crs
mActionSetToCanvasExtent = zoom-scan
mActionSharing = share
mActionSharingExport = share-2
mActionShowBookmarks = bookmarks
mActionShowPluginManager = puzzle
mActionShowRasterCalculator = calculator
mActionShowMeshCalculator = calculator
mActionSimplify = edit/generalize
mActionSplitFeatures = edit/split-line
mActionSplitParts = edit/split-parts
mActionStyleManager = brush
mActionSum = sum
mActionTerminal = terminal-2
mActionToggleEditing = pencil
mActionTrimExtendFeature = edit/extend-trim
mActionVertexTool = edit/edit-vertices
mActionZoomFullExtent = maximize
mActionZoomIn = zoom-in
mActionZoomLast = arrow-back
mActionZoomNext = arrow-forward
mActionZoomOut = zoom-out
mActionZoomTo = zoom
mActionZoomToArea = zoom-in-area
mActionZoomToBookmark = bookmark
mActionZoomToLayer = zoom-scan
mActionZoomToSelected = focus-2
mDockify = layout-sidebar
mIconAnnotationLayer = notes
mIconAtlas = map-pins
mIconAutoPlacementSettings = adjustments-horizontal
mIconAuxiliaryStorage = database
mIconBrowserRelations = circles-relation
mIconCamera = camera
mIconCertificate = certificate
mIconCertificateTrusted = shield-check
mIconCesium3dTiles = biruni/data-tiles
mIconCodeEditor = code
mIconDelete = trash
mIconDeselected = deselect
mIconDropDownMenu = chevron-down
mIconEsriI3s = world-pin
mIconEsriRest = world-pin
mIconFieldInteger = number
mIconFieldFloat = decimal
mIconFieldText = abc
mIconFieldDate = calendar
mIconFieldDateTime = calendar
mIconFieldTime = clock-hour-4
mIconFieldGeometry = geometry
mIconFieldJson = json
mIconFonts = abc
mIconGps = biruni/gps-fix
mIconGpx = gps
mIconGPU = cpu
mIconHamburgerMenu = menu-2
mIconHistory = history
mIconHtml = code
mIconImageServer = world-download
mIconLabelingRules = list-check
mIconLayerTree = list-tree
mIconListView = list
mIconTreeView = list-tree
mIconNetworkLogger = network
mIconOws = world
mIconPaintEffects = wand
mIconProjectionEnabled = biruni/crs
mIconProperties = settings
mIconQptFile = file
mIconQueryHistory = history
mIconRenderOnTerrain = mountain
mIconSnapping = magnet
mIconStoredQueries = bookmarks
mIconTemporalRaster = clock-play
mIconTopologicalEditing = topology-ring
mIconVector = vector
mIconVertexCoordinates = biruni/coordinates
mIconZoom = zoom
mIndicatorNonRemovable = lock
mIndicatorTimeFromProject = clock-hour-4
mLayoutItem = layout-board
mLayoutItem3DMap = box
mLayoutItemChart = chart-bar
mLayoutItemElevationProfile = mountain
mLayoutItemHtml = code
mLayoutItemLabel = text-caption
mLayoutItemLegend = list-details
mLayoutItemMap = map
mLayoutItemMarker = map-pin
mLayoutItemPicture = photo
mLayoutItemPolygon = polygon
mLayoutItemPolyline = line
mLayoutItemScaleBar = biruni/scale-bar
mLayoutItemShapeEllipse = circle
mLayoutItemShapeRectangle = square
mLayoutItemShapeTriangle = triangle
mLayoutItemTable = table
mMessageLog = list-details
mSensor = antenna
mShadingRenderer = mountain
mSourceFields = list
mToggleAliases = tag
north_arrow = biruni/north
georeferencer/mActionAddGCPPoint = map-pin-plus
georeferencer/mActionMoveGCPPoint = hand-move
georeferencer/mActionLoadGCPpoints = file-import
georeferencer/mActionSaveGCPpointsAs = file-export
georeferencer/mActionGDALScript = file-code
georeferencer/mGeorefRun = stops/player-play
georeferencer/mPushButtonPencil = pencil
gpsicons/mIconGpsConnect = biruni/gps-fix
gpsicons/mActionAddTrackPoint = map-pin-plus
gpsicons/mActionRecenter = crosshair
gpsicons/barchart = chart-bar
console/mIconRunConsole = stops/player-play
propertyicons/CRS = biruni/crs
propertyicons/attributes = table
propertyicons/colors = palette
propertyicons/database = database
propertyicons/diagram = chart-bar
propertyicons/digitizing = pencil
propertyicons/display = tooltip
propertyicons/editmetadata = notes
propertyicons/elevationscale = mountain
propertyicons/gdal = biruni/data-raster
propertyicons/general = settings
propertyicons/histogram = chart-bar
propertyicons/join = link
propertyicons/labels = label
propertyicons/labeltext = text-caption
propertyicons/labelmask = mask
propertyicons/labelshadow = shadow
propertyicons/labelbackground = background
propertyicons/labelplacement = map-pin
propertyicons/layerconfiguration = adjustments
propertyicons/locale = language
propertyicons/map_tools = arrows-move
propertyicons/metadata = file-description
propertyicons/network_and_proxy = network
propertyicons/notes = notes
propertyicons/plugin = puzzle
propertyicons/plugins = puzzle
propertyicons/plugin-install_from_zip = file-zip
propertyicons/relations = circles-relation
propertyicons/render = adjustments-horizontal
propertyicons/rendering = adjustments-horizontal
propertyicons/sensor = antenna
propertyicons/settings = settings
propertyicons/sourcefieldsandforms = forms
propertyicons/stylepreset = color-swatch
propertyicons/symbology = brush
propertyicons/system = cpu
propertyicons/temporal = clock-play
propertyicons/transparency = contrast
algorithms/mAlgorithmBuffer = biruni/buffer
algorithms/mAlgorithmClip = biruni/clip
algorithms/mAlgorithmDifference = biruni/difference
algorithms/mAlgorithmDissolve = biruni/dissolve
algorithms/mAlgorithmIntersect = biruni/intersect
algorithms/mAlgorithmUnion = biruni/union
algorithms/mAlgorithmCentroids = point
algorithms/mAlgorithmSimplify = edit/generalize
algorithms/mAlgorithmMergeLayers = stack-push
algorithms/mAlgorithmCreateGrid = grid-3x3
algorithms/mAlgorithmRasterCalculator = calculator
algorithms/mAlgorithmSelectLocation = map-search
algorithms/mAlgorithmSelectRandom = dice-5
algorithms/mAlgorithmBasicStatistics = sum
algorithms/mAlgorithmCheckGeometry = shield-check
algorithms/mAlgorithmExtractVertices = edit/edit-vertices
algorithms/mAlgorithmMultiToSingle = edit/explode
algorithms/mAlgorithmSplitLayer = edit/split-line
"""

# not redrawn: mouse cursors are pictures of the pointer, not icons; the rest are bitmaps the theme cannot override by name
EXCLUDE_DIRS = ("cursors/",)
ENGINE_RES = ":/images/themes/default/"
DIGEST_SIDE = 16
ET.register_namespace("", _SVG_NS)


def more_icons():
    out = {}
    for line in MORE_ICONS.strip().splitlines():
        name, _, val = line.partition(" = ")
        out[name.strip() + ".svg"] = (val.strip(), None)
    return out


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


# ---- the engine's own glyphs, redrawn in Biruni's two tones --------------------------------------------------------------
_GREY_ONLY = 0.2


def _parse_color(val):
    val = (val or "").strip().lower()
    named = {"white": "#ffffff", "black": "#000000", "red": "#ff0000", "green": "#008000", "blue": "#0000ff",
             "yellow": "#ffff00", "gray": "#808080", "grey": "#808080", "orange": "#ffa500", "lime": "#00ff00"}
    val = named.get(val, val)
    if val.startswith("#"):
        h = val[1:]
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h[:3])
        if len(h) >= 6:
            try:
                return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
            except ValueError:
                return None
    if val.startswith("rgb("):
        try:
            parts = [float(x.strip().rstrip("%")) for x in val[4:-1].split(",")]
            div = 100.0 if val.endswith("%)") else 255.0
            return tuple(p / div for p in parts[:3])
        except ValueError:
            return None
    return None


def _tone_for(rgb, kind):
    """(bimodal colour or None for 'draw nothing', opacity factor) for one colour of the engine's icon."""
    import colorsys
    h, l, s = colorsys.rgb_to_hls(*rgb)
    if l >= 0.9 and s < 0.5:
        return None, 1.0
    if kind == "stroke" and l >= 0.78 and s < 0.3:
        return None, 1.0
    if s < _GREY_ONLY or l < 0.12:
        tone = "ink"
    else:
        deg = h * 360.0
        if deg < 15 or deg >= 340:
            tone = "danger"
        elif deg < 70:
            tone = "brass"
        elif deg < 170:
            tone = "teal"
        else:
            tone = "ink"
    op = 1.0
    if kind == "fill":
        op = 0.3 if l > 0.5 else (0.6 if l > 0.3 else 1.0)
    return BIMODAL[tone], op


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _gradient_color(root, ref):
    ident = ref[ref.index("#") + 1:ref.rindex(")")].strip("'\"")
    grads = {el.attrib.get("id"): el for el in root.iter() if _local(el.tag) in ("linearGradient", "radialGradient")}
    seen = 0
    el = grads.get(ident)
    while el is not None and seen < 5:
        stops = [c for c in el if _local(c.tag) == "stop"]
        if stops:
            st = stops[len(stops) // 2]
            col = st.attrib.get("stop-color")
            if col is None:
                for decl in st.attrib.get("style", "").split(";"):
                    k, _, v = decl.partition(":")
                    if k.strip() == "stop-color":
                        col = v.strip()
            return col
        href = el.attrib.get("{http://www.w3.org/1999/xlink}href") or el.attrib.get("href")
        el = grads.get((href or "").lstrip("#")) if href else None
        seen += 1
    return None


def _engine_recolour(raw):
    root = ET.fromstring(raw)
    vb = root.attrib.get("viewBox")
    try:
        span = float(vb.replace(",", " ").split()[2]) if vb else float(str(root.attrib.get("width", "24")).rstrip("px"))
    except (ValueError, IndexError):
        span = 24.0
    scale = max(span, 1.0) / 24.0
    for parent in list(root.iter()):
        for child in list(parent):
            if _local(child.tag) in ("filter", "metadata", "namedview", "title", "desc") or not child.tag.startswith("{" + _SVG_NS):
                parent.remove(child)

    def props_of(el):
        out = {}
        for k in ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity"):
            if k in el.attrib:
                out[k] = el.attrib[k]
        for decl in el.attrib.get("style", "").split(";"):
            k, _, v = decl.partition(":")
            if k.strip() in ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity"):
                out[k.strip()] = v.strip()
        return out

    def num(v, default):
        try:
            return float(str(v).rstrip("px%"))
        except (TypeError, ValueError):
            return default

    def walk(el, inh):
        cur = dict(inh)
        cur.update(props_of(el))
        tag = _local(el.tag)
        if tag in _DRAWABLE_TAGS or tag in ("text", "tspan"):
            fill = cur.get("fill", "#000000")
            stroke = cur.get("stroke", "none")
            for kind, val in (("fill", fill), ("stroke", stroke)):
                if val.strip().startswith("url("):
                    val = _gradient_color(root, val) or "#808080"
                if val.strip().lower() == "currentcolor":
                    val = "#000000"
                rgb = _parse_color(val)
                if val.strip().lower() in ("none", "transparent") or rgb is None:
                    colour, op = None, 1.0
                else:
                    colour, op = _tone_for(rgb, kind)
                el.attrib[kind] = colour or "none"
                base = num(cur.get(kind + "-opacity"), 1.0)
                if colour and (op * base) < 0.999:
                    el.attrib[kind + "-opacity"] = "%.2f" % (op * base)
                else:
                    el.attrib.pop(kind + "-opacity", None)
            if el.attrib["stroke"] != "none":
                w = num(cur.get("stroke-width"), 1.0)
                el.attrib["stroke-width"] = "%.2f" % (min(max(w * 1.5, 1.4 * scale), 2.0 * scale))
                el.attrib["stroke-linecap"] = "round"
                el.attrib["stroke-linejoin"] = "round"
            else:
                el.attrib.pop("stroke-width", None)
            style = [d for d in el.attrib.get("style", "").split(";") if d.strip() and not d.strip().startswith("-inkscape") and d.split(":")[0].strip() not in
                     ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "filter")]
            if style:
                el.attrib["style"] = ";".join(style)
            else:
                el.attrib.pop("style", None)
        el.attrib.pop("filter", None)
        for child in el:
            walk(child, cur)

    walk(root, {})
    for parent in list(root.iter()):                 # the gradients are used up: every shape has its colour now
        for child in list(parent):
            if _local(child.tag) in ("linearGradient", "radialGradient"):
                parent.remove(child)
    for el in root.iter():                           # what Inkscape and friends left behind
        for k in [k for k in el.attrib if k.startswith("{") and not k.startswith(("{" + _SVG_NS, "{http://www.w3.org/1999/xlink"))]:
            del el.attrib[k]
    out = ET.tostring(root, encoding="unicode")
    for decl in re.findall(r' xmlns:(ns\d+)="[^"]*"', out):          # editor namespaces nobody uses any more
        if (decl + ":") not in out.replace(' xmlns:' + decl + '=', ''):
            out = re.sub(r' xmlns:%s="[^"]*"' % decl, "", out)
    return out + "\n"


def _qt():
    """The engine's own icons live inside its libraries: reading them needs the engine's Python (python-qgis.bat)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis import core  # noqa: F401  (loads the library that registers ':/images')
    from qgis.PyQt.QtCore import QDir, QFile, QSize
    from qgis.PyQt.QtGui import QGuiApplication, QIcon, QImage
    app = QGuiApplication.instance() or QGuiApplication([])
    return app, QDir, QFile, QSize, QIcon, QImage


def _engine_files(QDir):
    out = []

    def walk(path):
        d = QDir(path)
        for e in d.entryList(QDir.Filter.Files | QDir.Filter.Dirs | QDir.Filter.NoDotAndDotDot):
            full = path.rstrip("/") + "/" + e
            if QDir(full).exists():
                walk(full)
            elif full.endswith(".svg"):
                out.append(full[len(ENGINE_RES):])
    walk(ENGINE_RES.rstrip("/"))
    return sorted(out)


def digest(QIcon, QImage, QSize, path):
    """What the engine's icon looks like at 16 px, as a short hash (window_icons.py computes the same one live)."""
    import hashlib
    pm = QIcon(path).pixmap(QSize(DIGEST_SIDE, DIGEST_SIDE), 1.0)
    if pm.isNull():
        return None
    img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    bits = img.constBits()
    bits.setsize(img.sizeInBytes())
    raw = bytes(bits)
    if not any(raw[3::4]):
        return None
    return hashlib.md5(raw).hexdigest()[:12]


def build(out_dir=OUT_DIR):
    with open(ROLES_PATH, encoding="utf-8") as f:
        roles = json.load(f)
    aliases = {}
    if os.path.exists(ALIASES_PATH):
        with open(ALIASES_PATH, encoding="utf-8") as f:
            aliases = json.load(f)
    _app, QDir, QFile, QSize, QIcon, QImage = _qt()

    explicit = dict(more_icons())
    explicit.update(THEME_ICONS)
    engine = _engine_files(QDir)
    unknown = sorted(set(explicit) - set(engine))
    if unknown:
        print("not in the engine's resources, skipped:", unknown)
    targets = {}
    for rel in engine:
        if rel.startswith(EXCLUDE_DIRS):
            continue
        targets[rel] = explicit.get(rel, ("~", None))

    os.makedirs(out_dir, exist_ok=True)
    for root, _dirs, files in os.walk(out_dir):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), out_dir).replace(os.sep, "/")
            if rel.endswith(".svg") and rel not in targets:
                os.remove(os.path.join(root, fn))

    redrawn = 0
    for rel, (src_name, tone) in sorted(targets.items()):
        if src_name == "~":
            f = QFile(ENGINE_RES + rel)
            f.open(QFile.OpenModeFlag.ReadOnly)
            svg = _engine_recolour(bytes(f.readAll()).decode("utf-8"))
            f.close()
            redrawn += 1
        else:
            svg = _recolour(src_name, tone, roles, aliases)
        out_path = os.path.join(out_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(svg)

    table, clash, live = {}, [], []
    for rel in sorted(targets, key=lambda r: (targets[r][0] == "~", r)):      # a chosen icon wins over a redrawn one
        f = QFile(ENGINE_RES + rel)
        f.open(QFile.OpenModeFlag.ReadOnly)
        has_text = b"<text" in bytes(f.readAll())
        f.close()
        if has_text:                       # letters are drawn with whatever fonts the machine has: window_icons.py looks at these live
            live.append(rel)
            continue
        d = digest(QIcon, QImage, QSize, ENGINE_RES + rel)
        if d is None:
            continue
        if d in table:
            if (targets[table[d]][0] == "~") != (targets[rel][0] == "~") or targets[table[d]] != targets[rel]:
                clash.append((table[d], rel))
            continue
        table[d] = rel
    with open(os.path.join(out_dir, "icon_map.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"side": DIGEST_SIDE, "files": dict(sorted(table.items(), key=lambda kv: kv[1])), "live": sorted(live)}, fh, indent=0)
        fh.write("\n")
    return sorted(targets), redrawn, clash


if __name__ == "__main__":
    files, redrawn, clash = build()
    print(f"Wrote {len(files)} engine theme SVGs ({redrawn} redrawn from the engine's own glyph) to {OUT_DIR}")
    if clash:
        print("same picture, different answer:", clash[:20])
