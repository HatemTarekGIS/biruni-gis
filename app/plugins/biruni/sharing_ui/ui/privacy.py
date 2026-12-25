""""Before it leaves" (lane A): words.who_can, words.columns_line, the way's sentence of what stays. A way with
sends=False has no block; with dialog_warns one line only."""
from .. import words

# the ways whose old tool leaves the columns marked personal out (share.columns.marked); the two with
# Way.all_columns copy everything. Of the others nothing is claimed.
HONOUR_MARKS = ("web_file", "pub_drive", "pub_file", "copy_ticket", "copy_plain", "sales_page")


def block(way, facts):
    """-> [(kind, sentence)]; kind "who", "columns" or "stays"."""
    if not way.sends:
        return []
    rows = [("who", words.who_can(way.who_can))]
    if way.dialog_warns:
        return rows
    if way.all_columns or way.id in HONOUR_MARKS:
        line = words.columns_line(way.all_columns, facts.personal_columns, facts.personal_layers)
        if line:
            rows.append(("columns", line))
    if way.stays:
        rows.append(("stays", way.stays))
    return rows
