"""Saved view filters and commands. Only bookmark ids survive the popup."""
from ...i18n import tr
from ..plate import PlateFacts, isolate
from ..spec import MenuSpec, Row, Section

NAMES = ("No colour", "Red", "Orange", "Yellow", "Green", "Teal", "Blue", "Purple", "Pink")


def filter_spec(value, groups):
    rows = tuple(Row(key, tr(label), icon, run="set_filter", args=(key,), checked=value == key)
                 for key, label, icon in (("all", "All", "stack"), ("project", "This project", "folder"),
                                          ("user", "All my projects", "folders")))
    sections = [Section("", rows)]
    if groups:
        items = tuple(Row("group:" + g, isolate(g), "folder", run="set_filter", args=("group:" + g,),
                          checked=value == "group:" + g) for g in groups)
        sections.append(Section(tr("Groups"), items, "folders", len(items) > 16))
    return MenuSpec(tuple(sections))


def more_spec(has, ids):
    return MenuSpec((Section("", (
        Row("all", tr("Export all…"), "file-export", run="_export", args=(None,),
            reason="" if has else tr("No saved views")),
        Row("selected", tr("Export selected…"), "file-export", run="_export", args=(ids,),
            reason="" if ids else tr("Select a saved view.")),
        Row("import", tr("Import…"), "file-import", run="_import"))),
        Section("", (Row("send", tr("Send this view to a phone…"), "device-mobile-pin", run="_send", args=(None,)),
                     Row("options", tr("Options…"), "settings", run="_options")))))


def item_spec(stops, groups, colours):
    ids = tuple(s.id for s in stops)
    one = len(ids) == 1
    single = "" if one else tr("Select one saved view.")
    title = isolate(stops[0].name) if one else tr("{n} selected").format(n=isolate(len(ids)))
    first = tuple(Row(op, tr(label), icon, run="_view_action", args=(ids, op), reason=single)
                  for op, label, icon in (("go", "Go", "focus-2"), ("rename", "Rename", "pencil"),
                                          ("update_view", "Update to current view", "refresh"),
                                          ("update_picture", "New picture", "photo"),
                                          ("duplicate", "Duplicate", "stops/copy-plus"),
                                          ("_send", "Send to a phone…", "device-mobile-pin")))
    group_rows = [Row("new", tr("New group…"), "folder-plus", run="_new_group", args=(ids,))]
    for group in ("", *groups):
        group_rows.append(Row("group:" + group, isolate(group) if group else tr("No group"), "folder",
                              run="_view_action", args=(ids, "group", group),
                              checked=all(s.group == group for s in stops)))
    colour_rows = tuple(Row("colour:" + col, tr(name), run="_view_action", args=(ids, "colour", col),
                            checked=all(s.color == col for s in stops)) for col, name in zip(("", *colours), NAMES))
    middle = (Row("groups", tr("Put in group"), "folder", children=tuple(group_rows)),
              Row("colours", tr("Colour"), "palette", children=colour_rows),
              Row("up", tr("Move up"), "stops/arrow-up", run="_view_action", args=(ids, "move_selected", -1)),
              Row("down", tr("Move down"), "stops/arrow-down", run="_view_action", args=(ids, "move_selected", 1)))
    last = (Row("play", tr("Tour of these"), "stops/player-play", run="play", args=(ids,),
                reason=tr("Select at least two saved views.") if one else ""),
            Row("delete", tr("Delete"), "trash", run="_view_action", args=(ids, "delete_selected")))
    return MenuSpec((Section("", first), Section("", middle), Section("", last)), PlateFacts("map-pin", title), True)
