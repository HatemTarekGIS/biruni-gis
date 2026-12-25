"""What is behind each door: purposes, ways, the old commands, and the sources of "What is shared now"."""
import importlib

from . import words
from .model import DOORS, WHO_CAN, Facts, Purpose, Way

# id, door, ways in order of preference, picture key, advanced, forward
_PURPOSES = (
    ("f_receive", "field", ("fp_keep", "fp_bridge", "fp_local"), "camera", False, ""),
    ("f_vehicles", "field", ("fleet_start",), "vehicles", False, ""),
    ("f_gps", "field", ("gps_bridge",), "device-mobile-pin", False, ""),
    ("f_edit", "field", ("qfield",), "device-mobile-up", False, ""),
    ("f_show", "field", (), "device-mobile", False, "c_link"),
    ("f_beside", "field", ("phone_beside",), "device-mobile", True, ""),
    ("f_own", "field", ("fp_own_address",), "world-share", True, ""),
    ("f_org", "field", ("fp_org_server",), "world-share", True, ""),
    ("f_codes", "field", ("surveyor_codes",), "tags", True, ""),
    ("t_together", "team", ("room_show", "room_drive", "room_direct", "room_files"), "users", False, ""),
    ("t_join", "team", ("room_join",), "users", False, ""),
    ("t_copy", "team", ("copy_ticket", "copy_plain", "package_zip"), "history", False, ""),
    ("t_review", "team", ("review_page",), "message-2-share", False, ""),
    ("t_whole", "team", ("package_zip",), "file-zip", False, ""),
    ("c_link", "client", ("pub_drive", "pub_file", "web_file"), "file-export", False, ""),
    ("c_live", "client", ("live_view",), "antenna", False, ""),
    ("c_numbers", "client", ("dash_publish", "dash_live", "dash_make"), "presentation-analytics", False, ""),
    ("c_comments", "client", ("review_page",), "message-2-share", False, ""),
    ("c_sales", "client", ("sales_page",), "map-dollar", False, ""),
    ("c_deliver", "client", ("delivery_list",), "certificate", False, ""),
)

# id: needs, old command, who can open it, extra fields
_WAYS = {
    "fp_keep": (("fp_away",), "field_photos", "code", {}),
    "fp_bridge": (("fp_near",), "field_photos", "code", {"breaks_links": True}),
    "fp_local": ((), "field_photos", "code", {"breaks_links": True}),
    "fleet_start": ((), "vehicles", "code", {}),
    "gps_bridge": ((), "phone_gps", "code", {}),
    "qfield": ((), "qfield_send", "file", {"all_columns": True}),
    "phone_beside": ((), "phone_hub", "code", {}),
    "fp_own_address": ((), "field_photos", "code", {}),
    "fp_org_server": ((), "field_photos", "code", {}),
    "surveyor_codes": ((), "field_photos", "code", {}),
    "room_show": (("room",), "team_room", "members", {"sends": False}),
    "room_drive": (("drive_desktop",), "team_room", "members", {"dialog_warns": True}),
    "room_direct": (("lan",), "team_room", "members", {}),
    "room_files": ((), "team_pigeon", "members", {}),
    "room_join": ((), "team_room", "members", {"sends": False}),
    "copy_ticket": (("r4",), "diwan", "file", {}),
    "copy_plain": ((), "diwan", "file", {}),
    "package_zip": ((), "package", "file", {"all_columns": True}),
    "review_page": ((), "review_send", "file", {"dialog_warns": True}),
    "pub_drive": (("pub_online",), "publish_map", "link", {"dialog_warns": True}),
    "pub_file": ((), "publish_map", "file", {}),
    "web_file": ((), "web_map", "file", {"dialog_warns": True}),
    "live_view": ((), "live_share", "approved", {}),
    "dash_publish": (("has_dashboard", "pub_online"), "dashboard", "link", {}),
    "dash_live": (("has_dashboard",), "dashboard", "link", {}),
    "dash_make": ((), "dashboard_builder", "link", {"sends": False}),
    "sales_page": ((), "sales_map", "file", {"dialog_warns": True}),
    "delivery_list": ((), "copies_certificate", "file", {"sends": False}),
}

# every old sharing command, behind its door (the arrow menu of the door button lists them by their old labels).
# review_send is the one command behind two doors.
_COMMANDS = {
    "field": ("field_photos", "vehicles", "phone_gps", "qfield_send", "qfield_back", "phone_hub", "indoor_send",
              "indoor_codes", "live_qr", "export_track"),
    "team": ("team_room", "team_pigeon", "team_vault", "diwan", "package", "review_send", "review_draw",
             "review_mine", "review_results", "light_send", "light_receive", "team_compute", "team_compute_share",
             "copies_private_match", "copies_compare", "copies_package", "copies_apply", "package_health"),
    "client": ("publish_map", "live_share", "web_map", "dashboard", "dashboard_builder", "dashboard_seal_check",
               "review_send", "review_back", "sales_map", "sales_back", "publish_site", "map_service",
               "map_service_check", "portal", "portal_viewer", "export_kmz", "portfolio", "basemap_pack",
               "site_preview", "export_layers", "parcel_bundle", "copies_certificate", "copies_mark",
               "copies_share_hidden", "scrub_file", "seal_files", "delivery_check"),
}
IN_TWO_DOORS = ("review_send",)

SOURCE_MODULES = ("phones", "live", "dashboards", "pubmaps", "rooms", "files", "copies")
WAY_MODULES = DOORS                     # ways/<door>.py lists the way ids it runs in WAYS


def _purpose(row):
    pid, door, ways, picture, advanced, forward = row
    title, hint = words.purpose(pid)
    return Purpose(pid, door, title, hint, picture, ways, advanced, forward)


def purposes(door):
    return tuple(_purpose(row) for row in _PURPOSES if row[1] == door)


def purpose(pid):
    for row in _PURPOSES:
        if row[0] == pid:
            return _purpose(row)
    raise KeyError(pid)


def way(wid):
    needs, old_cid, who, extra = _WAYS[wid]
    title, sentence, steps, stays = words.way(wid)
    return Way(wid, title, sentence, steps, who, stays, needs, old_cid, **extra)


def way_ids():
    return tuple(_WAYS)


def door_of_way(wid):
    """The door whose runner (ways/<door>.py) runs this way: the first that lists it."""
    return next(row[1] for row in _PURPOSES if wid in row[2])


def commands(door):
    """Every old command of the door."""
    return _COMMANDS[door]


def advanced_commands(door):
    """The door's old commands that no main purpose opens: its "Advanced" list, after the advanced purposes."""
    main = {_WAYS[w][1] for row in _PURPOSES if row[1] == door and not row[4] for w in row[2]}
    main |= {_WAYS[w][1] for row in _PURPOSES if row[1] == door and row[4] for w in row[2]
             if _WAYS[w][1] != "field_photos"}
    return tuple(c for c in _COMMANDS[door] if c not in main)


def sources():
    out = []
    for name in SOURCE_MODULES:
        mod = importlib.import_module(f"{__package__}.sources.{name}")
        out.append(mod.SOURCE())
    return tuple(out)


def check():
    """-> [what is wrong]; [] when the tables, the catalogue and the runners agree."""
    from ..commands import CATALOG

    bad = []
    ids = [row[0] for row in _PURPOSES]
    bad += [f"purpose listed twice: {p}" for p in sorted(set(ids)) if ids.count(p) > 1]
    for pid, door, ways, _picture, _advanced, forward in _PURPOSES:
        if door not in DOORS:
            bad.append(f"{pid}: unknown door {door}")
        if forward and forward not in ids:
            bad.append(f"{pid}: forwards to nothing")
        if not ways and not forward:
            bad.append(f"{pid}: no way")
        bad += [f"{pid}: unknown way {w}" for w in ways if w not in _WAYS]
        words.purpose(pid)
    used = {w for row in _PURPOSES for w in row[2]}
    bad += [f"way of no purpose: {w}" for w in _WAYS if w not in used]
    fields = set(Facts.__dataclass_fields__) | {"fp_away", "fp_near"}
    for wid, (needs, old_cid, who, _extra) in _WAYS.items():
        if old_cid not in CATALOG:
            bad.append(f"{wid}: command {old_cid} is not in the catalogue")
        if who not in WHO_CAN:
            bad.append(f"{wid}: unknown class {who}")
        bad += [f"{wid}: unknown fact {n}" for n in needs if n not in fields]
        words.way(wid)
        if wid in used:
            door = door_of_way(wid)
            if old_cid not in _COMMANDS[door]:
                bad.append(f"{wid}: {old_cid} is not behind door {door}")
    listed = [c for door in DOORS for c in _COMMANDS[door]]
    bad += [f"not in the catalogue: {c}" for c in listed if c not in CATALOG]
    bad += [f"behind {listed.count(c)} doors: {c}" for c in sorted(set(listed))
            if listed.count(c) != (2 if c in IN_TWO_DOORS else 1)]
    have = set()
    for name in WAY_MODULES:
        have |= set(importlib.import_module(f"{__package__}.ways.{name}").WAYS)
    bad += [f"way without a runner: {w}" for w in sorted(used - have)]
    return bad
