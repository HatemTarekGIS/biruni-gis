"""Value-only descriptions of the smaller panel menus."""
from ...i18n import tr
from ..plate import PlateFacts, isolate, isolate_codes
from ..spec import MenuSpec, Row, Section


def simple(rows):
    return MenuSpec((Section("", tuple(rows)),))


def tool_spec(key, favorite, modify=False):
    if modify:
        label = "Remove from favourites" if favorite else "Add to favourites"
        return simple((Row("favorite", tr(label), "star", run="toggle_favourite", args=(key,)),))
    label = "Remove from favorites" if favorite else "Add to favorites"
    return simple((Row("open", tr("Open tool"), "tools", run="run", args=(key,)),
                   Row("favorite", tr(label), "star", run="toggle_favorite", args=(key,))))


def member_spec(member, layers, unlimited):
    mid = member["id"]
    rights = member.get("rights") or {}
    choices = (("edit", "Full editing: add, change, delete", "pencil"),
               ("nodelete", "Add and change, but not delete", "plus"),
               ("data", "Change attribute values only", "table"), ("view", "Can only view", "stops/eye"))
    rows = []
    for key, name in layers:
        actions = tuple(Row(right, tr(label), icon, run="_member_action", args=(mid, "rights", key, right),
                            checked=rights.get(key, "edit") == right) for right, label, icon in choices)
        rows.append(Row(key, isolate(name), "stack", children=actions))
    sections = []
    if rows:
        sections.append(Section(tr("Layer rights"), tuple(rows), "stack", len(rows) > 6))
    zone = Row("zone", tr("Area of work"), "map-2", children=(
        Row("limit", tr("Limit to the selected features"), "select", run="_member_action", args=(mid, "limit")),
        Row("clear", tr("No limit (anywhere)"), "world", run="_member_action", args=(mid, "clear"),
            checked=unlimited)))
    back = Row("back", tr("Take back this member's work"), "arrow-back", children=tuple(
        Row(str(seconds), tr(label), "clock-hour-4", run="_member_action", args=(mid, "back", seconds))
        for label, seconds in (("of the last hour", 3600), ("of today", None), ("all of it", 0))))
    remove = Row("remove", tr("Remove from the room"), "x", run="_member_action", args=(mid, "remove"))
    sections.extend((Section("", (zone,)), Section("", (back, remove))))
    return MenuSpec(tuple(sections), PlateFacts("user", isolate(member.get("name") or mid)), True)


FIELD = (
    ("Photos", (("Show only this member's photos", "filter", "_filter_selected_surveyor"),
                ("Show all photos", "photo", "show_all_photos"),
                ("Zoom to this member's photos", "zoom", "_zoom_selected_surveyor"),
                ("Only today's photos", "clock-hour-4", "_toggle_today_filter"))),
    ("Phone", (("Field member QR code…", "scan", "_surveyor_qr_dialog"),
               ("New QR code for this field member", "refresh", "_replace_selected_surveyor_qr"),
               ("Approve this member's new phone", "shield-check", "_approve_selected_device"),
               ("Reset this member's registered phone", "device-mobile", "_forget_selected_device"))),
    ("Reports", (("Export this member's photos…", "file-export", "_export_selected_surveyor"),
                 ("Merge name spellings…", "tags", "_unify_selected_surveyor"),
                 ("Daily report…", "report", "_save_daily_report_dialog"))),
    ("Access", (("Block device…", "lock", "_block_selected_device"),)))


def field_spec(subjects, today):
    sections = []
    for title, commands in FIELD:
        rows = []
        for label, icon, method in commands:
            toggle = method == "_toggle_today_filter"
            shared = toggle or method in ("show_all_photos", "_save_daily_report_dialog")
            reason = "" if shared or subjects else tr("Select a field member in the list first.")
            rows.append(Row(method, tr(label), icon, run="_field_action", args=(subjects, method, not today),
                            checked=today if toggle else None, reason=reason))
        sections.append(Section(tr(title), tuple(rows)))
    name = isolate(subjects[0][1]) if subjects else tr("Field photos")
    return MenuSpec(tuple(sections), PlateFacts("user", name), True)


def tree_spec(ref):
    commands = [("Duplicate", "copy", "duplicate"), ("Move up", "chevron-up", "up"),
                ("Move down", "chevron-down", "down")]
    if ref[0] == "node":
        commands.extend((("Move out of its group", "arrow-left", "outdent"),
                         ("Move into the item above", "arrow-right", "indent")))
    rows = tuple(Row(op, tr(label), icon, run="_tree_action", args=(ref, op)) for label, icon, op in commands)
    remove = Row("remove", tr("Remove"), "trash", run="_tree_action", args=(ref, "remove_selected"))
    return MenuSpec((Section("", rows), Section("", (remove,))))


def templates(names):
    return simple(Row(name, tr(name), "template", run="apply_template", args=(name,)) for name in names)


def extensions(actions):
    return simple(Row(a[0], tr(a[1]), a[2] or "tools", run="_extension", args=(a[0],))
                  for a in actions if len(a) >= 4)


def history_spec(history):
    if not history:
        return simple((Row("empty", tr("No command yet"), "history", reason=tr("No command yet")),))
    return simple(Row(str(index), isolate(text if len(text) < 90 else text[:88] + "…"), "history",
                      run="_history_action", args=(index, text))
                  for index, (_, text) in enumerate(reversed(history[-8:])))


FIXES = {"repair": "replace", "save": "device-floppy", "scale": "ruler", "simplify": "adjustments",
         "overviews": "stack", "add": "plus", "remove": "trash", "crs": "world",
         "truth": "arrows-exchange"}


def health_spec(lid, problems):
    sections = []
    for title, fixes in problems:
        rows = tuple(Row(key, isolate_codes(label), FIXES[key], run="run_fix", args=(lid, key))
                     for label, key in fixes)
        sections.append(Section(title, rows, problem=True))
    return MenuSpec(tuple(sections))
