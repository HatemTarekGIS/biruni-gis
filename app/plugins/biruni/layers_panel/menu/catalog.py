"""Match native action names without changing shared or unrecognised actions."""
import re
from functools import lru_cache

from qgis.PyQt.QtCore import QCoreApplication

from ... import i18n

SECTIONS = ("Next for this layer", "Look", "Edit", "Data", "Hand over", "Add-ons", "Layer")
CONTEXTS = ("QgsAppLayerTreeViewMenuProvider", "QgsLayerTreeViewDefaultActions", "MainWindow", "QgisApp")
OBJECTS = {"mActionToggleEditing": "editing", "mActionAllEdits": "review", "mActionSaveLayerEdits": "save",
           "mActionOpenTable": "table", "mActionZoomToLayer": "zoom", "mActionZoomToSelected": "selection"}
ICONS = {
    "zoom": "zoom", "selection": "zoom-in-area", "overview": "focus-2", "labels": "tag", "styles": "palette",
    "scale_range": "ruler", "stretch": "adjustments", "native": "zoom-scan", "group_zoom": "zoom",
    "selected_actions": "select", "filter": "filter", "count": "list-numbers", "table": "table",
    "crs_menu": "world", "source": "replace", "notes": "note", "vat": "table-import", "group_crs": "world",
    "wms": "world-cog", "permanent": "device-floppy", "export": "download", "copy": "copy",
    "rename": "cursor-text", "duplicate": "stack", "remove_layer": "trash", "properties": "settings",
    "copy_group": "copy", "rename_group": "cursor-text", "new_group": "folder-plus", "remove_group": "trash",
    "group": "folders", "top": "stack-push", "bottom": "arrows-move-vertical",
}
ROWS = {
    "zoom": ("Look", "&Zoom to Layer(s)", "Zoom to layer"),
    "selection": ("Look", "Zoom to &Selection", "Zoom to selection"),
    "overview": ("Look", "Show in &Overview", "Show in overview"),
    "labels": ("Look", "Show &Labels", "Show labels"),
    "styles": ("Look", "Styles", "Styles"),
    "scale_range": ("Look", "Set Layer Scale &Visibility…", "Set visible scales…"),
    "stretch": ("Look", "&Stretch Using Current Extent", "Stretch to current view"),
    "native": ("Look", "Zoom to Nat&ive Resolution (100%)", "Zoom to native resolution"),
    "group_zoom": ("Look", "&Zoom to Group", "Zoom to group"),
    "editing": ("Edit", "Toggle &Editing", "Toggle editing"),
    "review": ("Edit", "Current Edits", "Review edits"),
    "save": ("Edit", "Save Layer Edits", "Save edits"),
    "selected_actions": ("Edit", "Actions on Selection (%1)", "Selection tools"),
    "filter": ("Edit", "&Filter…", "Filter…"),
    "count": ("Edit", "Show Feature &Count", "Show feature count"),
    "table": ("Data", "Open &Attribute Table", "Attribute table"),
    "crs_menu": ("Data", "Layer CRS", "Coordinate system"),
    "source": ("Data", "C&hange Data Source…", "Change data source…"),
    "repair": ("Data", "Repair Data Source…", "Repair data source…"),
    "notes": ("Data", "Add Layer Notes…", "Add layer notes…"),
    "vat": ("Data", "Load Raster Attribute Table from VAT.DBF", "Load table from VAT.DBF"),
    "group_crs": ("Data", "Set Group &CRS…", "Set group CRS…"),
    "wms": ("Data", "Set Group &WMS Properties…", "Group WMS settings…"),
    "permanent": ("Hand over", "Make Permanent…", "Make permanent…"),
    "export": ("Hand over", "E&xport", "Export"),
    "copy": ("Layer", "Copy Layer(s)", "Copy layers"),
    "rename": ("Layer", "Re&name Layer", "Rename layer"),
    "duplicate": ("Layer", "&Duplicate Layer", "Duplicate layer"),
    "remove_layer": ("Layer", "&Remove Layer…", "Remove layer…"),
    "top": ("Layer", "Move to &Top", "Move to top"),
    "bottom": ("Layer", "Move to &Bottom", "Move to bottom"),
    "properties": ("Layer", "&Properties…", "Properties…"),
    "copy_group": ("Layer", "Co&py Group", "Copy group"),
    "rename_group": ("Layer", "Re&name Group", "Rename group"),
    "new_group": ("Layer", "&Add Group", "Add group"),
    "remove_group": ("Layer", "&Remove Group…", "Remove group…"),
    "exclusive": ("Layer", "&Mutually Exclusive Group", "Show one layer at a time"),
    "uncheck": ("Layer", "Uncheck and All its Children (Ctrl-click)", "Uncheck group and children"),
    "group": ("Layer", "&Group Selected", "Group selected layers"),
}


def normalize(text):
    return re.sub(r"\([\d, .\u202f]+\)", "(%1)", text.replace("&", "").replace("…", "...").strip())


@lru_cache(maxsize=1)
def reverse_map():
    result = {}
    for key, (_, source, _) in ROWS.items():
        for variant in {source, source.replace("&", ""), source.replace("…", "...")}:
            result[normalize(variant)] = key
            for context in CONTEXTS:
                translated = QCoreApplication.translate(context, variant)
                if translated:
                    result[normalize(translated)] = key
    return result


def classify(action):
    return OBJECTS.get(action.objectName()) or reverse_map().get(normalize(action.text()))


def label(key, stock, selected=False):
    text = "Export selected…" if key == "export" and selected else ROWS[key][2]
    if i18n.lang() != "en" and text not in i18n._strings:
        return stock
    return i18n.tr(text)
