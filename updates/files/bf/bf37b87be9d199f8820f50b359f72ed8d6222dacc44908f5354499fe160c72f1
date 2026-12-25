"""Diwan branches. Lane C.

The sync itself stays in diwan/branch.py (it merges each feature through the engine's room road). What the engine
adds is here: the columns and tables that exist on one side only (they never travelled, and nothing said so), and
bringing one column across when the user asks for it. Both run on the caller's thread and read or write the two
GeoPackages only."""
import base64
import unicodedata

from .. import values
from ...diwan import branch
from ...diwan.store import Diwan, DiwanError

RESERVED = ("gpkg_", "rtree_", "sqlite_", "diwan_")


def sync(main_path, branch_path, who=""):
    """-> report: the keys of diwan.branch.sync, plus "columns" (see ``one_sided``). Limit: diwan.branch.sync's."""
    return branch.sync(main_path, branch_path, who=who)


def _filled(d, table, column=None):
    """How many rows of ``table`` hold something in ``column`` (None: how many rows there are)."""
    return sum(1 for _fid, _g, a in d.rows(table) if column is None or not values.empty(a.get(column)))


def one_sided(m, b):
    """What one of two open Diwan files has and the other lacks: [{"table", "name", "in": "main" | "branch",
    "values": rows that hold something}]; "name" is "" for a whole table. Read only, one pass for each entry."""
    out = []
    tables_m, tables_b = set(m.tables()), set(b.tables())
    for d, side, tables in ((m, "main", tables_m - tables_b), (b, "branch", tables_b - tables_m)):
        out += [{"table": t, "name": "", "in": side, "values": _filled(d, t)} for t in sorted(tables)]
    for table in sorted(tables_m & tables_b):
        cm, cb = m._columns(table)[2], b._columns(table)[2]
        low_m, low_b = {c.lower() for c in cm}, {c.lower() for c in cb}
        for d, side, names, other in ((m, "main", cm, low_b), (b, "branch", cb, low_m)):
            out += [{"table": table, "name": c, "in": side, "values": _filled(d, table, c)}
                    for c in names if c.lower() not in other]
    return out


def name_refused(name, table_columns, taken):
    """Why a column called ``name`` may not be added ("" when it may). ``table_columns``: the key and geometry
    columns; ``taken``: the columns already there."""
    if not name or any(unicodedata.category(c).startswith("C") for c in name):
        return "control characters"
    low = name.lower()
    if low.startswith(RESERVED) or low in {c.lower() for c in table_columns if c}:
        return "reserved name"
    if low in {c.lower() for c in taken}:
        return "already there"
    return ""


def bring_column(main_path, branch_path, table, name, into="main", who=""):
    """Add the column ``name`` of the other file to ``table`` of the main file (``into`` "main") or of the branch
    ("branch") and copy its values to the features both have. Each written feature is a version in that file's log.
    All or nothing: when the values cannot be written the column is removed again. -> features written."""
    from osgeo import ogr

    if into not in ("main", "branch"):
        raise ValueError(f"into: {into}")
    with Diwan(main_path) as m, Diwan(branch_path) as b:
        if b.meta("role") != "branch" or b.meta("main_file_id") != m.meta("file_id"):
            raise DiwanError("This file is not a branch of that file.")
        target, source = (m, b) if into == "main" else (b, m)
        pk, geom, taken = target._columns(table)
        if name not in source._columns(table)[2] or name_refused(name, (pk, geom), taken):
            raise DiwanError("This column cannot be added: {name}", name=name)
        for d in (m, b):
            d.reconcile(table, who="", how="external")

        src = source._ogr()
        layer = src.GetLayerByName(table)
        found = layer.GetLayerDefn().GetFieldDefn(layer.GetLayerDefn().GetFieldIndex(name))
        defn = ogr.FieldDefn(name, found.GetType())
        defn.SetSubType(found.GetSubType())
        defn.SetWidth(found.GetWidth())
        defn.SetPrecision(found.GetPrecision())
        layer = src = None
        by_fid = {uid: fid for fid, uid in source.ids(table).items()}
        have = {fid: a.get(name) for fid, _g, a in source.rows(table)}

        ds = target._ogr()
        ds.GetLayerByName(table).CreateField(defn)
        ds = None
        try:
            target.reconcile(table, who=who, how="column")    # the rows as they are with the empty column
            plan = {}
            for uid in target.ids(table).values():
                v = have.get(by_fid.get(uid))
                st = None if values.empty(v) else branch._state(target, table, uid)
                if st is None:
                    continue
                st["a"][name] = {"base64": base64.b64encode(v).decode("ascii")} if isinstance(v, bytes) else v
                plan[uid] = st
            written = branch._apply(target, table, plan, who, "column")
        except Exception:
            ds = target._ogr()
            lyr = ds.GetLayerByName(table)
            lyr.DeleteField(lyr.GetLayerDefn().GetFieldIndex(name))
            ds = lyr = None
            raise
        return written
