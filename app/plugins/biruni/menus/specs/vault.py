"""Catalogue presentation uses only values already available in the model."""
from ... import icons
from ...i18n import tr
from ..plate import PlateFacts, isolate
from ..spec import MenuSpec, Row, Section


def warm_icons(tokens):
    # Resolve even rarely used SVG aliases outside the context-menu path.
    for icon in ("layout-board map-pin stack-2 license camera tools square-plus stops/eye palette "
                 "info-circle map-search copy shield-check file-text-shield pencil trash x folder-open "
                 "folders git-compare folder-plus").split():
        icons.icon(icon, tokens["icon"], tokens["icon_disabled"])
    icons.icon("file", tokens["accent"])


def add_spec(folder_only=False):
    folder = Row("folder", tr("Add a folder…"), "folder-plus", run="ask_folder")
    if folder_only:
        return MenuSpec((Section("", (folder,)),))
    return MenuSpec((Section("", (folder,
        Row("database", tr("Add a database…"), "database-plus", run="ask_database"),
        Row("new_gpkg", tr("New GeoPackage…"), "database", run="ask_new_gpkg"))),
        Section("", (Row("new", tr("New project folder…"), "folder-open", run="run_action",
                         args=("new_project",)),))))


def entry_row(e, method, text, icon, *args, reason=""):
    return Row(method, tr(text), icon, run="_entry_action", args=(e.key, method, *args), reason=reason)


def item_spec(e, selected, active_id):
    opening, know, trust, files, listing = [], [], [], [], []
    k = e.kind
    if k == "layout" or (k in ("figure", "mapbook") and e.data.get("layout")):
        opening.append(entry_row(e, "open_layout", "Open layout", "layout-board"))
    for kind, method, text, icon in (
            ("stop", "go_to_stop", "Go to this view", "map-pin"),
            ("theme", "show_theme", "Show this map theme", "stack-2"),
            ("charter", "open_charter", "Open the Data Charter", "license"),
            ("photos", "run_action", "Open Field Photos", "camera")):
        if k == kind:
            opening.append(entry_row(e, method, text, icon))
    if e.data.get("alg"):
        opening.append(entry_row(e, "default_action", "Run", "tools"))
    if e.droppable():
        opening.append(entry_row(e, "add_to_map", "Add to map", "square-plus", selected))
        if len(selected) > 1:
            opening.append(entry_row(e, "group", "Add selected as a group", "folders", selected))
        opening.append(entry_row(e, "quick_look", "Quick look", "stops/eye"))
    if k == "style" and e.path:
        opening.append(entry_row(e, "apply_style", "Apply to the selected layer", "palette"))
    if e.path or e.layer_type:
        know.append(entry_row(e, "properties", "Properties", "info-circle"))
    if e.path and k not in ("folder", "photos", "connection"):
        know.append(entry_row(e, "show_where_used", "Where is this used?", "map-search"))
    if e.path:
        files.extend((entry_row(e, "open_folder", "Open its folder", "folder-open"),
                      entry_row(e, "copy_path", "Copy path", "copy")))
    if e.data.get("is_file", "sealed" in e.data) and e.path and not e.data.get("layer_id") and k not in (
            "folder", "photos", "connection") and not e.facts.get("missing"):
        know.append(entry_row(e, "find_duplicates", "Find duplicates", "copy"))
        if e.data.get("sealed"):
            trust.append(entry_row(e, "check_seal", "Check the seal", "shield-check"))
        else:
            trust.append(entry_row(e, "seal", "Add a verification seal…", "file-text-shield"))
        if not e.table:
            files.extend((entry_row(e, "rename", "Rename…", "pencil"), entry_row(e, "delete", "Delete…", "trash")))
    if e.layer_type == "vector" and e.path:
        know.append(entry_row(e, "compare", "Compare with the layer on the map", "git-compare", active_id,
                              reason="" if active_id else tr("Needs a vector layer")))
        if k != "charter":
            trust.append(entry_row(e, "open_charter", "Data Charter…", "license"))
    for flag, method in (("user_folder", "remove_folder"), ("user_db", "remove_database")):
        if e.data.get(flag):
            listing.append(entry_row(e, method, "Remove from the list (nothing is deleted)", "x"))
    groups = (("Open", opening), ("Know", know), ("Trust", trust), ("File", files), ("List", listing))
    detail = e.path or e.subtitle
    header = PlateFacts("file", isolate(e.title), (isolate(detail),) if detail else ())
    return MenuSpec(tuple(Section(tr(title), tuple(rows)) for title, rows in groups if rows), header)
