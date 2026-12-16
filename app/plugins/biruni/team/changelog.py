"""The room's change log as a CSV file, safe to open in a spreadsheet.

A member's name, a layer's name or a note can start with = + - or @ (or a tab or a return before them): Excel and
Calc read such a cell as a FORMULA, so a name like  =HYPERLINK("http://...", "click")  in a shared room's log would
run when the owner opens the exported file. ``cell`` puts a quote in front of such text, which makes it text.
"""
import csv
import datetime as dt

HEAD = ["seq", "time", "member", "layer", "feature", "change", "note", "signature"]
_DANGER = ("=", "+", "-", "@", "\t", "\r")


def cell(value):
    """``value`` as a CSV cell: numbers as they are, text that a spreadsheet could read as a formula with a quote in front."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = str(value)
    if text.startswith(_DANGER):
        return "'" + text
    return text


def write_log(node, path):
    """Write the change log of ``node``'s room to ``path`` (UTF-8 with a mark, so Excel reads Arabic). -> rows written."""
    count = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(HEAD)
        seq = 0
        while True:
            rows = node.store.since(seq, 2000)
            if not rows:
                break
            for e in rows:
                lyr = node.layers.get(e["layer"])
                w.writerow([cell(x) for x in (
                    e["seq"], dt.datetime.fromtimestamp(e["ts"]).isoformat(timespec="seconds"), e["name"],
                    lyr.name() if lyr else e["layer"], e["fid"], e["kind"], e["note"] or "", e["sig"] or "")])
                count += 1
            seq = rows[-1]["seq"]
    return count
