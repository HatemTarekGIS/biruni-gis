""""Before it leaves" (lane A): words.who_can, words.columns_line, the way's sentence of what stays. A way with
sends=False has no block; with dialog_warns one line only."""
from .. import words

# the ways whose old tool leaves the columns marked personal out (share.columns.marked); the two with
# Way.all_columns copy everything. Of the others nothing is claimed.
HONOUR_MARKS = ("web_file", "pub_drive", "pub_file", "copy_ticket", "copy_plain", "sales_page", "qfield")
# the ways by which a phone sends photos here: how they are locked and where others can see them is said
PHOTO_WAYS = ("fp_keep", "fp_bridge", "fp_local", "fp_own_address", "fp_org_server", "surveyor_codes", "fleet_start")
_LIVE = {"approve": "approved", "code": "link_code", "open": "link"}


def who_class(way, facts):
    """Who can open it: of a live map that is already running, what that share really lets in."""
    if way.id == "live_view":
        return _LIVE.get(facts.live_entry, way.who_can)
    return way.who_can


def block(way, facts):
    """-> [(kind, sentence)]; kind "who", "photos", "open_photos", "columns" or "stays"."""
    if not way.sends:
        return []
    rows = [("who", words.who_can(who_class(way, facts), way.id))]
    if way.id in PHOTO_WAYS:
        own = way.id == "fp_own_address" or (way.id != "fp_org_server" and way.id != "fp_local"
                                             and facts.fp_mode == "own")
        rows += words.photos_lines(facts.fp_plain, facts.fp_others, facts.drive_project, facts.mailbox, own)
    if way.dialog_warns:
        return rows
    if way.all_columns or way.id in HONOUR_MARKS:
        line = words.columns_line(way.all_columns, facts.personal_columns, facts.personal_layers)
        if line:
            rows.append(("columns", line))
    if way.stays:
        rows.append(("stays", way.stays))
    return rows
