"""Who changed what, per run (plan 3.11). A Diwan file keeps it in itself (diwan_merge_runs, diwan_merge_items);
other targets in <folder>/.sent/record.sqlite.

Each row of the items is one feature written (with its state before and after, which is what an undo needs), one
decision or one question still open. "after" is the row as it was stored. For a feature written, ``decided`` says
"undone" once it is back as it was; a run is undone when all of them are.

Which row an item is: a Diwan feature has its uid; a database layer keeps its row numbers; anywhere else (Shapefile,
CSV, GeoJSON) only the stored state tells (merge3.identity), and an item that cannot be found that way is left
alone and named."""
import hashlib
import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass

from . import core, identity, model, plan as planning, spool, ticket, values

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
    partly: int = 0             # features of it that are already back, when not all are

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


def row_in(v):
    """A plan.Row from what ``_row_out`` made (after a round through spool)."""
    key = tuple(v[1]) if isinstance(v[1], list) else v[1]
    return planning.Row(v[0], key, v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9], v[10], v[11], v[12], tuple(v[13]))


def write(target, run, plan, applied, patch=None, written=None, run_id=None, meta=None):
    """-> run_id. ``patch``: what was written (default: plan.patch()); ``written``: the keys that really are in the
    saved data (None: all of the patch). A ``run_id`` that is already recorded is left as it is. ``meta``: {key:
    dict} kept with the items. A run with ``undo_of`` marks the items of that run that are back (``meta`` of its
    own items does not matter: ``undo_of``'s are matched by the keys under "back")."""
    patch = plan.patch() if patch is None else patch
    run_id = run_id or uuid.uuid4().hex
    keep = (lambda k: True) if written is None else written.__contains__
    meta = meta or {}

    def data(key, before, after):
        extra = meta.get(key)
        return spool.dumps([before, after] + ([extra] if extra else []))

    items = []
    for key, fid, before, after, _columns in patch.sets:
        if keep(key):
            items.append((run_id, "set", spool.dumps(key), fid, None, data(key, before, after), None))
    for key, after in patch.adds:
        if keep(key):
            stored = applied.uids.get(key) or key
            items.append((run_id, "add", spool.dumps(stored), applied.born.get(key), None, data(stored, None, after),
                          None))
    for key, fid, before in patch.dels:
        if keep(key):
            items.append((run_id, "del", spool.dumps(key), fid, None, data(key, before, None), None))
    for qid, key, choice, row in (plan.asked if isinstance(plan, Kept) else decisions(plan)):
        items.append((run_id, "question", spool.dumps(key), None, qid, spool.dumps(_row_out(row)), choice))
    counts = {"add": sum(1 for i in items if i[1] == "add"), "change": sum(1 for i in items if i[1] == "set"),
              "delete": sum(1 for i in items if i[1] == "del")}
    counts.update({k: v for k, v in plan.counts.items() if k in ("same", "ours", "joined", "both_same")})
    if run.undo_of:
        counts["undo"] = 1
    con = _connect(target)
    try:
        with con:
            if con.execute("SELECT 1 FROM diwan_merge_runs WHERE id=?", (run_id,)).fetchone():
                return run_id
            con.execute("INSERT INTO diwan_merge_runs VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                        (run_id, time.strftime("%Y-%m-%dT%H:%M:%S"), run.by, os.path.basename(run.source),
                         _file_hash(run.source), run.ticket, run.road, run.target, json.dumps(counts)))
            con.executemany("INSERT INTO diwan_merge_items (run_id, kind, key, fid, qid, data, decided) "
                            "VALUES (?,?,?,?,?,?,?)", items)
            if run.undo_of:
                for key in meta.get("#back", {}).get("keys", ()):
                    con.execute("UPDATE diwan_merge_items SET decided='undone' WHERE run_id=? AND kind<>'question' "
                                "AND key=?", (run.undo_of, spool.dumps(key)))
                left = con.execute("SELECT COUNT(*) FROM diwan_merge_items WHERE run_id=? AND kind<>'question' AND "
                                   "decided IS NULL", (run.undo_of,)).fetchone()[0]
                if not left:
                    con.execute("UPDATE diwan_merge_runs SET undone=? WHERE id=?", (run_id, run.undo_of))
    finally:
        con.close()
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
        partly = dict(con.execute("SELECT run_id, COUNT(*) FROM diwan_merge_items WHERE kind<>'question' AND "
                                  "decided='undone' GROUP BY run_id"))
        out = []
        for i, at, by, source, road, tgt, counts, undone in rows:
            counts = json.loads(counts or "{}")
            out.append(RunInfo(i, at, by, source, road, tgt, counts, opened.get(i, 0), undone or "",
                               i in undos or bool(counts.get("undo")), 0 if undone else partly.get(i, 0)))
        return out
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


def taken(target, ticket_key):
    """{digest of a copy's row (hex): how many} of the new features already taken in from a copy without a ticket
    (and not undone)."""
    con = _reading(target)
    if con is None or not ticket_key:
        return {}
    out = {}
    try:
        for (data,) in con.execute("SELECT i.data FROM diwan_merge_items i JOIN diwan_merge_runs r ON r.id=i.run_id "
                                   "WHERE r.ticket=? AND i.kind='add' AND i.decided IS NULL", (ticket_key,)):
            values_ = spool.loads(data)
            if len(values_) > 2 and values_[2].get("cd"):
                out[values_[2]["cd"]] = out.get(values_[2]["cd"], 0) + 1
    finally:
        con.close()
    return out


def undone_items(target, run_id):
    """-> ([(kind, key)] of the run that are back, True when all of it is)."""
    con = _reading(target)
    if con is None:
        return [], False
    try:
        rows = con.execute("SELECT kind, key, decided FROM diwan_merge_items WHERE run_id=? AND kind<>'question'",
                           (run_id,)).fetchall()
    finally:
        con.close()
    back = [(kind, _key(spool.loads(key))) for kind, key, decided in rows if decided == "undone"]
    return back, len(back) == len(rows)


def _key(key):
    return tuple(key) if isinstance(key, list) else key


def _main_of(target, road, table):
    """-> (main table object, fid_of(table, key) or None, Diwan or None, True when row numbers stay) for the undo."""
    from . import apply

    if road == "diwan":
        from ..diwan.store import Diwan

        main = apply.OgrTable(target, table)
        d = Diwan(target)
        return main, d.fid_of, d, True
    from qgis.core import QgsProject

    from ..share import qfield

    layer = QgsProject.instance().mapLayer(table)
    if layer is None:
        raise apply.Stale("The layer is not in the project any more.")
    return apply.LayerTable(layer), None, None, qfield._stable_ids(layer)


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
        self.now = self.main.get([fid for fid, _b, _a in self.items.values() if fid is not None and fid >= 0])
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


class _Finder:
    """The rows of a layer by their stored state, for a layer whose row numbers prove nothing."""

    def __init__(self, main):
        self.main, self.rows, self.made, self.used = main, None, {}, set()

    def find(self, state):
        """[fid] of the rows that hold ``state`` (over the recorded columns that are still there)."""
        if self.rows is None:
            self.rows = list(self.main.rows())
        names = tuple(n for n in self.main.names if n in state.a)
        if names not in self.made:
            self.made[names] = identity.index(self.rows, names)
        return self.made[names].get(values.digest(state, names), [])

    def take(self, found, wanted):
        free = [f for f in found if f not in self.used]
        if not free:
            return None
        fid = wanted if wanted in free else free[0]
        self.used.add(fid)
        return fid


WHY_COLUMN = "Not undone ({name}): the column {column} is not in the layer any more."
WHY_LOST = ("Not undone ({name}): it was changed or deleted since, or other features look exactly like it, so it "
            "cannot be told apart.")


def _gone_column(main, kind, before, after):
    if kind == "set":
        cols = identity.differs(before, after)[0]
    elif kind == "del":
        cols = [n for n, v in before.a.items() if not values.empty(v)]
    else:
        return ""
    return next((n for n in cols if n not in main.names), "")


def _alike(main, rows):
    """{digest of a state the run left: (how many of its items left it, how many of them are still to be undone,
    True when they all were alike before it too)}. ``rows``: (kind, before, after, still to be undone)."""
    out = {}
    for kind, before, after, waiting in rows:
        if after is None:
            continue
        d = identity.digest(after, main.names)
        was = None if before is None else identity.digest(before, main.names)
        total, left, befores = out.get(d, (0, 0, set()))
        out[d] = (total + 1, left + waiting, befores | {(kind, was)})
    return {d: (total, left, len(befores) == 1) for d, (total, left, befores) in out.items()}


def _locate(main, fid_of, stable, table, finder, kind, key, fid, before, after, meta, alike):
    """-> (fid, "" | "back" | why it cannot be undone). fid -1: the row is not there."""
    column = _gone_column(main, kind, before, after)
    if column:
        return -1, (WHY_COLUMN, {"column": column})
    if fid_of is not None:                              # a Diwan file: the feature keeps its uid
        found = fid_of(table, key) if isinstance(key, str) else fid
        if found is not None and kind == "del":
            now = main.get([found]).get(found)
            if now is not None and identity.is_back(kind, before, after, now) \
                    and identity.digest(before, main.names) == identity.digest(now, list(before.a)):
                return found, "back"
        return -1 if found is None else found, ""
    if stable:
        if kind != "del":
            return -1 if fid is None else fid, ""
        now = main.get([fid]).get(fid) if fid is not None and fid >= 0 else None
        if now is not None and identity.digest(before, main.names) == identity.digest(now, list(before.a)):
            return fid, "back"
        return -1, ""
    if kind == "del":
        found = finder.find(before)
        if len(found) > meta.get("left", 0):
            return found[0], "back"
        return -1, ""
    found = finder.find(after)
    total, left, same = alike.get(identity.digest(after, main.names), (1, 1, True))
    # every row that looks like this one was made by this run, and every one of them is still here
    if same and len(found) == left and meta.get("m", 1) <= total:
        taken_fid = finder.take(found, fid)
        if taken_fid is not None:
            return taken_fid, ""
    if not found and kind == "set":
        old = finder.find(before)
        if len(old) == 1:
            return old[0], "back"
    return -1, (WHY_LOST, {})


def undo_plan(target, run_id, spool_dir):
    """-> Plan (core.undo) of what is not yet back. Features nobody touched since go straight back; in a database or
    a Diwan file the others are questions; where a feature cannot be told apart with certainty nothing is written
    for it and ``notes`` says which and why. The plan carries ``undo_items`` {key: (kind, before, after)},
    ``undo_now`` {key: the row's State now or None} and ``restore_fids`` {key: the row number it had}."""
    from .roads import copies

    con = _connect(target)
    try:
        head = con.execute("SELECT road, target, ticket, source FROM diwan_merge_runs WHERE id=?",
                           (run_id,)).fetchone()
        if head is None:
            raise ValueError("no such run")
        road, table, ticket_id, source_name = head
        every = con.execute("SELECT kind, key, fid, data, decided FROM diwan_merge_items WHERE run_id=? AND "
                            "kind<>'question' ORDER BY n", (run_id,)).fetchall()
        rows = [r[:4] for r in every if r[4] is None]
    finally:
        con.close()
    main, fid_of, diwan, stable = _main_of(target, road, table)
    items, kinds, restore, blocked, back, columns = {}, {}, {}, [], {}, []
    finder = _Finder(main)
    try:
        alike = {} if stable else _alike(main, [(kind, spool.loads(data)[0], spool.loads(data)[1], decided is None)
                                                for kind, _k, _f, data, decided in every])
        for kind, key, fid, data in rows:
            key = _key(spool.loads(key))
            stored = spool.loads(data)
            before, after = stored[0], stored[1]
            meta = stored[2] if len(stored) > 2 else {}
            if kind == "set":
                new = [n for n in after.a if n not in before.a and n in main.names
                       and not values.empty(after.a[n])]
                if new:                                 # a column the run added: its values go, it stays
                    before = model.State(before.g, dict(before.a, **{n: None for n in new}))
                    columns += [n for n in new if n not in columns]
            found, why = _locate(main, fid_of, stable, table, finder, kind, key, fid, before, after, meta,
                                alike)
            label = copies.label_of(before or after, main.names) or str(key)[:8]
            if why == "back":
                back[key] = (kind, before, after)
            elif why:
                blocked.append((label, why))
            else:
                items[key] = (found, before, after)
                kinds[key] = kind
                if kind == "del" and stable and fid is not None and fid >= 0:
                    restore[key] = fid
        source = UndoSource(main, items, source_name)
        out = planning.build(source, spool_dir)
    finally:
        if diwan is not None:
            diwan.close()
    out.road, out.target, out.table, out.ticket_id, out.undo_of = road, target, table, ticket_id, run_id
    out.undo_items = {k: (kinds[k], b, a) for k, (_f, b, a) in items.items()}
    out.undo_items.update(back)
    out.undo_now = {k: source.now.get(f) if f is not None else None for k, (f, _b, _a) in items.items()}
    for key, (kind, before, after) in back.items():
        out.undo_now[key] = None if kind == "add" else before
    out.settles = bool(undo_back(out, {}))
    out.restore_fids = restore
    out.notes = [(why, dict(vals, name=name)) for name, (why, vals) in blocked[:5]]
    if len(blocked) > 5:
        out.notes.append(("More features that cannot be undone: {n}.", {"n": len(blocked) - 5}))
    out.blocked = len(blocked)
    out.notes += [("The column {column} was added by that return: its values are emptied, the column stays.",
                   {"column": c}) for c in columns]
    return out


def undo_back(plan, now):
    """The keys of an undo plan that are back, given ``now`` = {key: State or None} for what was written."""
    out = []
    for key, (kind, before, after) in getattr(plan, "undo_items", {}).items():
        state = now[key] if key in now else plan.undo_now.get(key)
        if identity.is_back(kind, before, after, state):
            out.append(key)
    return out


__all__ = ["Run", "RunInfo", "write", "runs", "questions", "undo_plan", "undo_back", "undone_items", "taken",
           "decisions", "core", "values"]
