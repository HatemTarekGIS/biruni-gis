"""Engine 4.2 table actions, including the unnamed search and sort menus."""
import os
from functools import lru_cache

from qgis.PyQt.QtGui import QIcon, QIconEngine
from qgis.PyQt.QtWidgets import QLineEdit

from .. import engine_icons, icons


class _Glyph(QIconEngine):
    """Leave SVG loading and recolouring to the icon kit on first paint."""
    def __init__(self, args):
        super().__init__()
        self.args = args

    def paint(self, painter, rect, mode, state):
        icons.icon(*self.args).paint(painter, rect, mode=mode, state=state)

    def pixmap(self, size, mode, state):
        return icons.icon(*self.args).pixmap(size, mode, state)

    def actualSize(self, size, mode, state):
        return size

    def clone(self):
        return _Glyph(self.args)


@lru_cache(maxsize=256)
def glyph_icon(name, ink, disabled, active):
    return QIcon(_Glyph((name, ink, disabled, active)))


LOCAL = os.path.join(os.path.dirname(__file__), "icons", "")
SHARED = engine_icons.action_icon_map()
ACTIONS = {
    "SearchForm": ("file-search", "Search by form"),
    "ToggleEditing": (SHARED["mActionToggleEditing"], "Toggle editing"),
    "ToggleMultiEdit": ("forms", "Edit multiple features"),
    "SaveEdits": (SHARED["mActionSaveEdits"], "Save edits"),
    "Reload": ("refresh", "Reload table"),
    "AddFeature": (SHARED["mActionAddFeature"], "Add feature"),
    "DeleteSelected": (SHARED["mActionDeleteSelected"], "Delete selected features"),
    "ExpressionSelect": (LOCAL + "expression", "Select by expression"),
    "SelectAll": (SHARED["mActionSelectAll"], "Select all"),
    "InvertSelection": (SHARED["mActionInvertSelection"], "Invert selection"),
    "RemoveSelection": ("deselect", "Clear selection"),
    "SelectedToTop": (LOCAL + "rows-top", "Move selection to top"),
    "PanMapToSelectedRows": ("hand-move", "Pan to selection"),
    "ZoomMapToSelectedRows": ("zoom-in-area", "Zoom to selection"),
    "CutSelectedRows": ("cut", "Cut"),
    "CopySelectedRows": ("copy", "Copy"),
    "PasteFeatures": (SHARED["mActionPasteFeatures"], "Paste"),
    "RemoveAttribute": (LOCAL + "column-minus", "Delete field"),
    "AddAttribute": (LOCAL + "column-plus", "New field"),
    "OpenFieldCalculator": ("calculator", "Field calculator"),
    "SetStyles": ("color-swatch", "Conditional formatting"),
    "OrganizeColumns": ("columns-3", "Organize columns"),
    "AddFeatureViaAttributeForm": ("file-plus", "Add by form"),
    "ExpressionPreview": (LOCAL + "expression", "Expression"),
    "PreviewColumnsMenu": ("columns", "Columns"),
    "ApplyFilter": ("check", "Apply"),
    "FilterColumnsMenu": ("filters", "Field filter"),
    "EditStoredFilterExpression": ("edit", "Edit expression"),
    "SaveAsStoredFilterExpression": ("file-plus", "Save expression as"),
    "HandleStoreFilterExpression": ("bookmark", "Save expression"),
    "StoredFilterExpressions": ("bookmarks", "Saved filters"),
    "ShowAllFilter": ("table", "Show all features"),
    "AdvancedFilter": ("filter-cog", "Advanced filter"),
    "SelectedFilter": ("select", "Show selected features"),
    "VisibleFilter": ("map", "Visible on map"),
    "InvalidFilter": ("alert-triangle", "Invalid features"),
    "EditedFilter": ("pencil", "Edited and new features"),
}
UNNAMED = {
    "clear": ("x", "Clear"),
    "Select Features": ("select", "Select features"),
    "Add to Current Selection": ("square-plus", "Add to selection"),
    "Remove from Current Selection": ("deselect", "Remove from selection"),
    "Filter Current Selection": ("filter", "Filter selection"),
    "Sort": ("sort-descending", "Sort"),
    "By Display Name (Ascending)": ("sort-ascending-numbers", "Sort by name ascending"),
    "By Display Name (Descending)": ("sort-descending", "Sort by name descending"),
    "By Custom Expression": (LOCAL + "expression", "Sort by expression"),
}
BUTTONS = {
    "mTableViewButton": ("table", "Table view"),
    "mAttributeViewButton": ("forms", "Form view"),
    "mFlashButton": ("bulb", "Highlight current feature"),
    "mAutoPanButton": ("hand-move", "Pan automatically"),
    "mAutoZoomButton": ("zoom-scan", "Zoom automatically"),
    "mBackButton": ("arrow-back", "Back"),
    "mMenuButton": ("menu-2", "Actions"),
    "mNewButton": ("plus", "New rule"),
    "mRunFieldCalc": ("", "Update all"),
    "mRunFieldCalcSelected": ("", "Update selected"),
    "fieldRadio": ("", "Field"),
    "rowRadio": ("", "Full row"),
    "qt_toolbar_ext_button": ("dots", ""),
}
SEARCH = {
    "Reset Form": ("refresh", "Reset form"),
    "Flash Features": ("bulb", "Flash features"),
    "Show in Table": ("table", "Show in table"),
    "Zoom to Features": ("zoom-in-area", "Zoom to features"),
    "Select Features": ("select", "Select features"),
    "Filter Features": ("filter", "Filter features"),
}


def button_spec(button):
    name = button.objectName()
    if name in BUTTONS:
        return BUTTONS[name]
    for step, reverse in (("First", "Last"), ("Previous", "Next"), ("Next", "Previous"), ("Last", "First")):
        if name == "m" + step + "FeatureButton":
            return LOCAL + (reverse if button.isRightToLeft() else step).lower(), step + " feature"
    parent = button.parentWidget().objectName()
    if parent == "searchButtonBox":
        return SEARCH.get(button.text().replace("&", ""))
    if parent == "mToolbar" and button.text() == "Actions":
        return "tool", "Actions"
    if button.text().replace("&", "") == "Case sensitive":
        return "", "Case sensitive"
    if button.toolTip() == "Close":
        return "x", "Close"
    if not name and isinstance(button.parentWidget(), QLineEdit) and not button.icon().isNull() and not button.text():
        return "x", ""
