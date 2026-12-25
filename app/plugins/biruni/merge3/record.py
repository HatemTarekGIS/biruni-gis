"""Who changed what, per run (plan 3.11). A Diwan file keeps it in itself (diwan_merge_runs, diwan_merge_items);
other targets in <folder>/.sent/record.sqlite.

Each row of the items is one feature written (with its state before and after, which is what an undo needs), one
decision or one question still open."""
import hashlib
import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass

from . import core, model, plan as planning, spool, ticket, values, waiting

_SCHEMA = """
CREATE TABLE IF NOT EXISTS diwan_merge_runs (
  id TEXT PRIMARY KEY, at TEXT NOT NULL, by TEXT, source TEXT, sha256 TEXT, ticket TEXT, road TEXT, target TEXT,
  counts TEXT, undone TEXT);
CREATE TABLE IF NOT EXISTS diwan_merge_items (
  n INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, fid INTEGER,
  qid TEXT, data TEXT NOT NULL, decided TEXT);
CREATE INDEX IF NOT EXISTS diwan_merge_items_run ON diwan_merge_items (run_id, kind, n);
"""


@dataclass
class Run:
    by: str
    source: str
    ticket: str
    road: str
    target: str
    fmt: str = ""
    title: str = "bring back"       # the name of the edit command
    saved: object = None            # apply_layer calls saved(written keys, born) when the user saves
    undo_of: str = ""


@dataclass
class RunInfo:
    id: str
    at: str
    by: str
    source: str
    road: str
    target: str
    counts: dict
    open: int = 0
    undone: str = ""
    is_undo: bool = False       # this run took another one back

    @property
    def run_id(self):
        return self.id

    @property
    def when(self):
        return self.at


def _db_path(target):
    if target.lower().endswith(".gpkg"):
        try:
            con = sqlite3.connect(target, timeout=5)
            try:
                if con.execute("SELECT value FROM diwan_meta WHERE key='format'").fetchone() == ("diwan",):
                    return target
            finally:
                con.close()
        except sqlite3.Error:
            pass
    box = ticket.box_for(target)
    if not os.path.isdir(box):
        os.makedirs(box, exist_ok=True)
        ticket._hide(box)
    return os.path.join(box, "record.sqlite")


def _connect(target):
    con = sqlite3.connect(_db_path(target), timeout=30)
    con.executescript(_SCHEMA)
    waiting.schema(con)
    return con


def _reading(target):
    """A connection to the record of ``target``, or None when nothing was ever recorded: looking creates no folder,
    no file and no table."""
    path = os.path.join(ticket.box_for(target), "record.sqlite")
    if target.lower().endswith(".gpkg") and os.path.isfile(target):
        con = sqlite3.connect(target, timeout=5)
        try:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='diwan_merge_runs'").fetchone():
                path = target
        except sqlite3.Error:
            pass
        finally:
            con.close()
    if not os.path.isfile(path):
        return None
    return sqlite3.connect(path, timeout=30)


def _file_hash(path):
    if not os.path.isfile(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decisions(plan):
    """[(qid, key, choice or None, plan.Row)] of every question of the plan."""
    out = []
    for group in plan.groups():
        for row in plan.rows(group.like, 0, group.count):
            out.append((row.qid, row.key, row.choice or None, row))
    return out


def _row_out(row):
    return [row.qid, row.key, row.label, row.kind, row.field, row.base, row.ours, row.theirs, row.choice, row.tie,
            row.note, row.who, row.when, list(row.choices)]


class Kept:
    """What ``write`` needs of a plan, taken before the plan is closed (a layer is saved later)."""

    def __init__(self, plan):
        self.counts = dict(plan.counts)
        self.asked = decisions(plan)
        self.waiting = waiting.capture(plan)


def write(target, run, plan, applied, patch=None, written=None):
    """-> run_id. ``patch``: what was written (default: plan.patch()); ``written``: the keys that really are in the
    saved data (None: all of the patch)."""
    patch = plan.patch() if patch is None else patch
    payload = plan.waiting if isinstance(plan, Kept) else waiting.capture(plan)
    if payload is not None and "deciding" in payload and not any(
            i["answered"] or i["cells"] or i["column"] or i["moot"] for i in payload["deciding"].values()):
        applied.waiting = None
        return ""                             # nothing was answered: there is nothing to record
    run_id = uuid.uuid4().hex
    keep = (lambda k: True) if written is None else written.__contains__
    items = []
    for key, fid, before, after, _columns in patch.sets:
        if keep(key):
            items.append((run_id, "set", spool.dumps(key), fid, None, spool.dumps([before, after]), None))
    for key, after in patch.adds:
        if keep(key):
            stored = applied.uids.get(key) or key
            items.append((run_id, "add", spool.dumps(stored), applied.born.get(key), None,
                          spool.dumps([None, after]), None))
    for key, fid, before in patch.dels:
        if keep(key):
            items.append((run_id, "del", spool.dumps(key), fid, None, spool.dumps([before, None]), None))
    for qid, key, choice, row in (plan.asked if isinstance(plan, Kept) else decisions(plan)):
        if choice is None and payload is not None and "deciding" in payload:
            continue                      # it is still waiting under the return that asked it
        items.append((run_id, "question", spool.dumps(key), None, qid, spool.dumps(_row_out(row)), choice))
    counts = {"add": sum(1 for i in items if i[1] == "add"), "change": sum(1 for i in items if i[1] == "set"),
              "delete": sum(1 for i in items if i[1] == "del")}
    counts.update({k: v for k, v in plan.counts.items() if k in ("same", "ours", "joined", "both_same")})
    con = _connect(target)
    try:
        with con:
            con.execute("INSERT INTO diwan_merge_runs VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                        (run_id, time.strftime("%Y-%m-%dT%H:%M:%S"), run.by, os.path.basename(run.source),
                         _file_hash(run.source), run.ticket, run.road, run.target, json.dumps(counts)))
            con.executemany("INSERT INTO diwan_merge_items (run_id, kind, key, fid, qid, data, decided) "
                            "VALUES (?,?,?,?,?,?,?)", items)
            if run.undo_of:
                con.execute("UPDATE diwan_merge_runs SET undone=? WHERE id=?", (run_id, run.undo_of))
            keys = set(applied.born) if written is None else set(written)
            part = waiting.note(con, run_id, run, payload, patch, None if written is None else keys, applied)
            if part is not None:
                part.update(run_id=run_id, waiting=waiting.of_ticket(con, part["ticket"]))
    finally:
        con.close()
    applied.waiting = part
    return run_id


def runs(target):
    """-> [RunInfo], newest first."""
    con = _reading(target)
    if con is None:
        return []
    try:
        opened = dict(con.execute("SELECT run_id, COUNT(*) FROM diwan_merge_items WHERE kind='question' AND "
                                  "decided IS NULL GROUP BY run_id"))
        rows = con.execute("SELECT id, at, by, source, road, target, counts, undone FROM diwan_merge_runs "
                           "ORDER BY rowid DESC").fetchall()
        undos = {r[7] for r in rows if r[7]}              # "undone" of a run names the run that took it back
        return [RunInfo(i, at, by, source, road, tgt, json.loads(counts or "{}"), opened.get(i, 0), undone or "",
                        i in undos)
                for i, at, by, source, road, tgt, counts, undone in rows]
    finally:
        con.close()


def questions(target, run_id=None):
    """-> [plan.Row] still open."""
    con = _reading(target)
    if con is None:
        return []
    try:
        sql = "SELECT data FROM diwan_merge_items WHERE kind='question' AND decided IS NULL"
        args = ()
        if run_id is not None:
            sql, args = sql + " AND run_id=?", (run_id,)
        out = []
        for (data,) in con.execute(sql + " ORDER BY n", args):
            v = spool.loads(data)
            key = tuple(v[1]) if isinstance(v[1], list) else v[1]
            out.append(planning.Row(v[0], key, v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9], v[10], v[11], v[12],
                                    tuple(v[13])))
        return out
    finally:
        con.close()


def waiting_count(target):
    """The questions that wait for an answer."""
    con = _reading(target)
    if con is None:
        return 0
    try:
        return waiting.count(con) if _has_waiting(con) else 0
    finally:
        con.close()


def _has_waiting(con):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='diwan_merge_wait'").fetchone())


def waiting_tables(target):
    """[(table or layer id, road, number of questions)]."""
    con = _reading(target)
    if con is None:
        return []
    try:
        return waiting.tables(con) if _has_waiting(con) else []
    finally:
        con.close()


def waiting_plan(target, table, road, spool_dir):
    """-> plan.Plan of the questions that wait for ``table``, against the file as it is now; answered and applied
    like any return. One question row per feature at a time (the oldest first)."""
    from . import apply
    from . import Refused

    if road == "qfield" and any(p.layer.id() == table for p in apply._Pending.held):
        raise Refused("Save or discard the edits of the layer first, then answer the questions that wait.")
    con = _connect(target)
    try:
        rows = con.execute("SELECT id, run_id, data, grp, ident, ticket FROM diwan_merge_wait WHERE state IS NULL "
                           "AND tbl=? AND road=? ORDER BY id", (table, road)).fetchall()
    finally:
        con.close()
    main, fid_of, diwan = _main_of(target, road, table)
    items, seen, ticket_id = [], set(), ""
    for wid, run_id, data, _grp, ident, tid in rows:
        data = spool.loads(data)
        data["key"] = tuple(data["key"]) if isinstance(data["key"], list) else data["key"]
        if data["kind"] == "column":
            for cell in data["cells"]:
                cell[0] = tuple(cell[0]) if isinstance(cell[0], list) else cell[0]
        same = ident if not ident.startswith("new:") else f"{wid}"
        if same in seen:
            continue
        seen.add(same)
        ticket_id = ticket_id or tid
        items.append((wid, run_id, data))
    try:
        where = _finder(main, road, table, diwan)
        renamed = _renamed(target, road, table, ticket_id, main, diwan)
        out, moot = waiting.build(main, items, "", where, spool_dir, renamed)
    finally:
        if diwan is not None:
            diwan.close()
    out.road, out.target, out.table, out.undo_of = road, target if road == "diwan" else "", table, ""
    out.ticket, out.table_n, out.ticket_id, out.copy_path, out.driver = None, None, ticket_id, "", ""
    if moot and out.open() == 0 and not out.patch().sets and not out.patch().adds:
        _finish_moot(target, road, table, out)
    return out


def _renamed(target, road, table, ticket_id, main, diwan):
    """{a name a kept question may use: the column's name now}: renames the ticket has learned and, for a Diwan
    file, those it can tell from the values (merge3/columns.py), as a return would."""
    from . import columns, ticket
    from .roads import diwan_road

    made = ticket.find(target, ticket_id) if ticket_id else None
    if made is None:
        return {}
    try:
        n, info = made.table(table)
        if info is None:
            return {}
        history = made.columns(n)
        final = {orig: now for orig, _copy, now, how in history if how == columns.RENAMED}
        if road == "diwan":
            shift = diwan_road.shift_of(made, n, info, {c: c for c in info["sent"]},
                                        [model.Field(c, "str") for c in info["sent"]], main, diwan.ids(table), [],
                                        lambda _name: False)
            final.update({orig: now for now, orig in shift.renames.items()})
        out = dict(final)
        for orig, _copy, now, how in history:           # an earlier name of the same column
            if how == columns.RENAMED and orig in final:
                out[now] = final[orig]
        return {old: now for old, now in out.items() if old not in main.names and now in main.names}
    finally:
        made.shut()


def _finish_moot(target, road, table, plan):
    """Nothing is left to ask: what the file already holds is recorded as decided."""
    from . import apply

    run = Run("", "", plan.ticket_id, road, table, fmt="waiting")
    applied = apply.Applied({})
    write(target, run, plan, applied)
    waiting.finish(target, applied.waiting)


def _finder(main, road, table, diwan):
    """``data`` -> the row number of its feature now; -1: it is gone; None: it cannot be told."""
    stable = True
    if road == "qfield":
        from ..share import qfield

        stable = qfield._stable_ids(main.layer)
    by_digest = {}
    if not stable:
        for fid, state in main.rows():
            by_digest.setdefault(values.digest(state, main.names), []).append(fid)

    def find(data):
        uid = data.get("key") if isinstance(data.get("key"), str) else data.get("ident")
        if road == "diwan":
            fid = diwan.fid_of(table, uid) if isinstance(uid, str) else data.get("fid")
            return -1 if fid is None else fid
        fid = data.get("fid")
        if fid is None:
            return -1
        if stable:
            return fid
        was = data.get("ours")
        found = by_digest.get(values.digest(was, main.names), []) if was is not None else []
        return found[0] if len(found) == 1 else None

    return find


def _main_of(target, road, table):
    """-> (main table object, fid_of(key)) for the undo."""
    from . import apply

    if road == "diwan":
        from ..diwan.store import Diwan

        main = apply.OgrTable(target, table)
        d = Diwan(target)
        return main, d.fid_of, d
    from qgis.core import QgsProject

    layer = QgsProject.instance().mapLayer(table)
    if layer is None:
        raise apply.Stale("The layer is not in the project any more.")
    return apply.LayerTable(layer), None, None


class UndoSource(planning.Source):
    """core.undo through the planner: base = the state after the run, theirs = before it, ours = now."""

    mode = "ticket"

    def __init__(self, main, items, label):
        self.main, self.items, self.label = main, items, label          # {key: (fid, before, after)}
        schema = main.schema
        # what was there before is put back even if a list of values has changed since
        self.schema = model.Schema([model.Field(f.name, f.kind) for f in schema.fields], schema.geom, schema.z,
                                   schema.m, schema.crs, schema.multi)
        self.tol = model.Tol(1e-9)
        self.now = {}

    def scan(self, feedback=None):
        self.now = self.main.get([fid for fid, _b, _a in self.items.values() if fid is not None])
        out = planning.Scan()
        for key, (fid, before, _after) in self.items.items():
            if before is None:
                out.missing.add(key)                 # it was added: the undo takes it away
            elif fid not in self.now:
                out.added.add(key)
            else:
                out.theirs.add(key)
        return out

    def states(self, keys):
        out = {}
        for key in keys:
            fid, before, after = self.items[key]
            ours = self.now.get(fid) if fid is not None else None
            base = after
            if base is not None:
                base = model.State(base.g, {n: v for n, v in base.a.items() if n in self.main.names})
            theirs = None
            if before is not None:
                theirs = model.State(before.g, {n: v for n, v in before.a.items() if n in self.main.names})
            out[key] = (base, ours, theirs, planning.Info(label=str(key)[:8], fid=fid))
        return out


def undo_plan(target, run_id, spool_dir):
    """-> Plan (core.undo). Features nobody touched since go straight back; the others are questions."""
    con = _connect(target)
    try:
        head = con.execute("SELECT road, target, ticket, source FROM diwan_merge_runs WHERE id=?",
                           (run_id,)).fetchone()
        if head is None:
            raise ValueError("no such run")
        road, table, ticket_id, source_name = head
        rows = con.execute("SELECT kind, key, fid, data FROM diwan_merge_items WHERE run_id=? AND kind<>'question' "
                           "ORDER BY n", (run_id,)).fetchall()
    finally:
        con.close()
    main, fid_of, diwan = _main_of(target, road, table)
    items = {}
    try:
        for kind, key, fid, data in rows:
            key = spool.loads(key)
            key = tuple(key) if isinstance(key, list) else key
            before, after = spool.loads(data)
            if fid_of is not None and isinstance(key, str):
                fid = fid_of(table, key)
                if fid is None:
                    fid = -1
            elif kind == "del":
                fid = -1
            items[key] = (fid, before, after)
    finally:
        if diwan is not None:
            diwan.close()
    source = UndoSource(main, items, source_name)
    out = planning.build(source, spool_dir)
    out.road, out.target, out.table, out.ticket_id, out.undo_of = road, target, table, ticket_id, run_id
    return out


__all__ = ["Run", "RunInfo", "write", "runs", "questions", "undo_plan", "decisions", "core", "values"]
