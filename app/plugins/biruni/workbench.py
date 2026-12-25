"""Workspaces: a smaller ribbon for each kind of user.

The full ribbon has more than 300 buttons; a surveyor, an engineering office, a student and a GIS analyst
each use a different part of it. A workspace hides the tabs, groups and buttons its user does not need, so
every page fits on the screen. Nothing is taken away: every command is still found by the ribbon's search
(learn/locator.py search_commands), and "Everything" brings the whole ribbon back.

A workspace names what it hides, by the keys and English titles used in plugin.build_ribbon:

* ``tabs``     a tab key                                  "quality"
* ``groups``   "tab/Group title"                          "data/From ArcGIS"
* ``buttons``  a command id (hidden on every tab)         "add_postgis"
               or "tab/Group title/command id" (one place) "home/Inquiry/statistics"

A new button added to the ribbon shows in every workspace until a workspace hides it. The CORE commands are
never hidden, whatever a workspace says.
"""
from collections import namedtuple

KEY = "biruni/workbench"
DEFAULT = "all"

# never hidden: the project, moving around the map, adding data, selecting, identifying, the edit session,
# and help (the search box sits in the ribbon's header and is always there)
CORE = frozenset({
    "new_project", "open", "save", "project_folder",
    "pan", "zoom_in", "zoom_out", "full_extent", "zoom_layer", "zoom_selection", "zoom_prev", "zoom_next",
    "refresh",
    "add_data",
    "select", "select_expr", "select_location", "select_all", "invert_selection", "clear_selection",
    "identify", "measure", "attribute_table",
    "toggle_edit", "save_edits", "review_save", "undo", "redo",
    "learn", "report_problem", "check_updates", "about", "options",
})

Workbench = namedtuple("Workbench", "title icon tip tabs groups buttons")

# Groups of the old ribbon whose tools moved into another group (the doors of sharing). A workspace hides the new
# group only when it hid every group that moved into it: hiding one of them never takes the doors away.
GROUP_MOVED = {"team/Publish Services": "share/Share with", "share/Interactive Map": "share/Share with"}

# hidden in every workspace but "Everything": niche helpers that are a search away, and the View tab's
# settings that the ribbon's header (Theme, Language) or Options already give
_LEAN_GROUPS = ("view/Appearance", "view/Performance")
_LEAN = (
    "map_stops", "new_stop", "manage_stops", "rename_project", "select_previous", "select_next", "map_tips",
    "panel_overview",
    "shortcuts", "view/Interface/plugins",
    "home/Selection/spatial_filter", "home/Selection/spatial_filter_clear", "home/Selection/feature_counts",
)

WORKBENCHES = {
    "all": Workbench(
        "Everything", "layout-grid", "Every tool of Biruni (the full ribbon)",
        tabs=(), groups=(), buttons=()),

    "surveyor": Workbench(
        "Surveyor", "ruler-measure", "CAD and DXF, traverse and COGO, parcels, coordinates, field work and GPS, "
        "editing and delivery to the authorities",
        tabs=(),
        groups=_LEAN_GROUPS + (
            "data/From ArcGIS", "data/Project Data",
            "edit/Attributes", "edit/Data Charter", "team/Protect",
            "analysis/Spatial Statistics", "analysis/Networks & Water", "analysis/Automation",
            "share/Map Design", "share/Reports",
        ),
        buttons=_LEAN + (
            "history_versions", "activity_report", "project_doctor", "who_locks", "saved_selections",
            "home/Inquiry/statistics",
            # data: the drawings, files and coordinates of the survey, not web services
            "public_services", "custom_cadastre", "package_health", "repair_sources",
            "add_postgis", "add_wms", "add_wfs", "add_xyz", "open_arcgis", "open_data", "osm_download",
            "overture", "dem_download", "quick_align", "indoor_map", "indoor_route", "indoor_send", "indoor_codes",
            "las_profile",
            # team: the room stays, the agencies' exchanges are a search away
            "review_send",
            # analysis: the office's parcel and delivery tools only
            "spatial_join", "centroids", "multi_join", "sales_map", "setbacks",
            "arabic_join", "quantities", "raster_calc",
            # quality
            "charter_health", "clean_table", "convert_dates", "hijri_dates", "spell_values", "remove_null",
            "validation_panel", "compare_layers",
            # share: the sheet, the drawing and the files for the authority
            "map_studio", "map_book", "new_report", "four_colors", "label_cluster", "map_index",
            "tabular_labels", "movable_labels", "parcel_atlas",
            "web_map", "publish_site", "live_share", "portfolio", "earth_tour", "export_photos",
        )),

    "office": Workbench(
        "Engineering office", "briefcase", "Projects, editing, maps and layouts, sharing, quantities and "
        "delivery checks",
        tabs=(),
        groups=_LEAN_GROUPS + (
            "data/From ArcGIS",
            "edit/Data Charter", "team/Protect",
            "analysis/Spatial Statistics", "analysis/Networks & Water", "analysis/Automation",
            "quality/Topology",
        ),
        buttons=_LEAN + (
            "saved_selections", "home/Inquiry/statistics", "home/Inquiry/coords",
            # data
            "add_postgis", "add_wms", "add_wfs", "add_xyz", "open_arcgis", "open_data", "overture", "public_services", "package_health",
            "dem_download", "indoor_map", "indoor_route", "indoor_send", "indoor_codes", "import_track", "gnss_quality",
            "export_track", "gnss_post",
            "store_temporary",
            # edit: the office draws and divides parcels; the field side stays with the surveyor
            "tracing", "add_ring", "add_part",
            "attribute_rules", "field_order", "highlight_table", "natural_sort",
            # the office works in one place: pigeons and shared computing are the GIS side
            "team_pigeon", "light_send", "light_receive", "team_compute", "team_compute_share", "team_vault",
            "traverse_table", "field_to_finish", "ground_grid", "localization",
            # analysis
            "centroids", "multi_join", "las_profile", "profile_chart", "raster_calc",
            # quality
            "charter_health", "convert_dates", "hijri_dates", "spell_values", "remove_duplicates",
            "remove_null",
            # share
            "four_colors", "label_cluster", "map_index", "tabular_labels", "contour_style", "movable_labels",
            "arabic_labels_fix",
            "color_preview", "terrain_style", "map_caption", "place_icons", "symbols_by_scale",
            "install_symbols", "bilingual_labels", "label_priorities", "hidden_labels", "live_qr",
            "export_photos", "landxml_out", "publish_site", "portfolio", "earth_tour",
            "copies_package", "copies_apply",      # syncing copies: the GIS side; the certificate and proofs stay
            "copies_totals_proof", "copies_totals_check",     # agency-scale proofs and exchanges
            "basemap_pack", "site_preview", "geoai_model", "dashboard_seal_check", "portal_viewer", "map_service_check", "scrub_file",
            "team/Review & Match/conflate_match",
            "sales_back",
        )),

    "student": Workbench(
        "Student / researcher", "school", "Analysis and statistics, open data and maps",
        tabs=(),
        groups=_LEAN_GROUPS + (
            "data/From ArcGIS",
            "edit/Precision", "edit/Data Charter", "team/Protect", "edit/Survey",
            "analysis/Engineering Office",
            "quality/Topology", "quality/Peer Review",
            "team/Review & Match", "share/Reports", "team/Team Room", "team/Publish Services",
        ),
        buttons=_LEAN + (
            "history_versions", "activity_report", "project_doctor", "who_locks", "saved_selections",
            # data: open data and tables, not CAD or company servers
            "add_postgis", "add_wfs", "open_arcgis", "custom_cadastre", "repair_sources", "export_gdb", "package_health",
            "cad_to_gis", "dwg_import", "cad_georef", "quick_align", "lines_to_plots", "scan_parcels",
            "indoor_map", "indoor_route", "indoor_send", "indoor_codes", "cad_more",
            "gnss_quality", "gnss_post", "export_track", "whatsapp_points", "store_temporary", "qfield_send", "qfield_back",
            # edit: simple drawing
            "team_room", "rotate", "cut", "copy", "paste", "offset", "trim_extend", "simplify", "add_ring",
            "add_part", "topological", "tracing", "snapping_options",
            "attribute_rules", "field_order", "highlight_table", "natural_sort",
            # analysis
            "multi_join", "session_script", "las_volume", "las_profile", "profile_chart", "dem_contours_slope", "import_fieldbook",
            # quality
            "charter_health", "delivery_check", "delivery_spec", "compare_layers", "convert_dates",
            "hijri_dates",
            # share
            "map_book", "new_report", "four_colors", "arabic_labels_fix", "label_cluster", "map_index",
            "tabular_labels", "contour_style", "movable_labels", "parcel_atlas",
            "place_icons", "symbols_by_scale", "install_symbols", "label_priorities", "hidden_labels", "live_qr",
            "export_dxf", "export_photos", "landxml_out",
            "publish_site", "live_share",
        )),

    "analyst": Workbench(
        "GIS analyst", "chart-dots-3", "Data, analysis and processing, and quality",
        tabs=(),
        groups=_LEAN_GROUPS + (
            "data/Field work",
            "edit/Precision", "team/Protect", "edit/Survey",
            "analysis/Engineering Office",
            "team/Review & Match", "share/Reports",
        ),
        buttons=_LEAN + (
            "history_versions", "activity_report", "project_doctor", "who_locks",
            # data: services and files, no survey or CAD drawing tools
            "custom_cadastre",
            "cad_georef", "georef_pdf", "quick_align", "lines_to_plots", "scan_parcels",
            "dwg_open", "dwg_save", "dwg_save_dxf", "geoai_model", "basemap_pack", "site_preview", "dashboard_seal_check", "scrub_file",
            "team_pigeon", "light_send", "light_receive",      # field and air-gapped exchange: the surveyor's side
            "indoor_map", "indoor_route", "indoor_send", "indoor_codes", "cad_more",
            "export_mapx", "export_lyrx", "import_pagx", "arcgis_sync", "arcgis_signin",
            # edit
            "highlight_table", "natural_sort",
            "charter_learn", "charter_fields", "charter_lists", "charter_kinds", "charter_rules",
            "charter_links", "charter_dictionary",
            "las_volume", "las_profile", "profile_chart", "dem_contours_slope", "import_fieldbook",
            # quality
            "convert_dates", "hijri_dates", "delivery_check", "delivery_spec",
            # share
            "map_sheet", "four_colors", "label_cluster", "map_index", "tabular_labels", "contour_style",
            "movable_labels", "parcel_atlas", "arabic_labels_fix",
            "place_icons", "symbols_by_scale", "install_symbols", "label_priorities", "hidden_labels",
            "map_caption", "live_qr",
            "export_dxf", "export_photos", "landxml_out",
            "live_share", "portfolio", "earth_tour",
        )),
}


class Hidden:
    """What one workspace hides, asked for each place of the ribbon while it is built."""

    def __init__(self, name):
        wb = WORKBENCHES.get(name) or WORKBENCHES[DEFAULT]
        self.tabs = set(wb.tabs)
        self.groups = set(wb.groups)
        self.buttons = set(wb.buttons)

    def place(self, tab, group):
        """True when the whole group (or its tab) is hidden."""
        key = f"{tab}/{group}"
        if tab in self.tabs or key in self.groups:
            return True
        old = [was for was, now in GROUP_MOVED.items() if now == key]
        return bool(old) and all(was in self.groups for was in old)

    def button(self, tab, group, cid):
        """True when the button ``cid`` of the group ``tab/group`` is hidden. CORE commands never are."""
        if cid in CORE:
            return False
        return self.place(tab, group) or cid in self.buttons or f"{tab}/{group}/{cid}" in self.buttons

    def nothing(self):
        return not (self.tabs or self.groups or self.buttons)


def current():
    """The workspace chosen by the user ("all" when none was chosen or it no longer exists)."""
    from qgis.core import QgsSettings

    name = QgsSettings().value(KEY, DEFAULT, type=str)
    return name if name in WORKBENCHES else DEFAULT


def set_current(name):
    from qgis.core import QgsSettings

    QgsSettings().setValue(KEY, name if name in WORKBENCHES else DEFAULT)


def command_ids(name):
    """Every command id a workspace names (in ``buttons``), for checking them against the catalog."""
    return {b.rsplit("/", 1)[-1] for b in WORKBENCHES[name].buttons}
