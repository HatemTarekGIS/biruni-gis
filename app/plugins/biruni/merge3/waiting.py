"""Questions that were left open (finding 3). A return records, beside its questions, **what is waiting**: the value,
the shape, or the whole new feature. It stays waiting until it is taken or refused, can be answered from "What came
back" at any time, and is asked again when the copy is brought back again. Nothing here is ever pruned.

The ticket never remembers what still waits (``Holds``, read by ``copies.CopySource.seen``); once it is decided, the
ticket learns it (``ticket.settle``), so that the same copy does not ask again.

A waiting plan is an ordinary ``plan.Plan`` whose questions are built from the record against the main file **as it
is now**: a value that changed again is asked with its new value."""
import json
import os
from dataclasses import dataclass, field

from . import core, model, plan as planning, spool, ticket, values
from .model import ASK, OURS, SAME, THEIRS, Merged, State

ALL = "*"                    # the whole feature waits
NEW = model.NEW
_SCHEMA = """
CREATE TABLE IF NOT EXISTS diwan_merge_wait (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, grp TEXT NOT NULL, tbl TEXT NOT NULL,
  road TEXT NOT NULL, ticket TEXT, ident TEXT NOT NULL, n INTEGER NOT NULL, data TEXT NOT NULL,
  state TEXT, by_run TEXT);
CREATE INDEX IF NOT EXISTS diwan_merge_wait_open ON diwan_merge_wait (state, grp, tbl, ident);
"""


@dataclass
class Holds:
    keys: dict = field(default_factory=dict)        # {key: ALL | {field names that wait, "" for the shape}}
    columns: set = field(default_factory=set)       # new columns that were taken or refused
    open_columns: set = field(default_factory=set)  # offered now and left open
    taken_columns: set = field(default_factory=set)
    renewed: set = field(default_factory=set)       # uids whose row is a feature of its own (a TWIN)
    declined: set = field(default_factory=set)      # deleted here and kept so: the copy's feature was turned down
    turned_down: set = field(default_factory=set)   # uids whose TWIN row was not taken


def _asks(plan):
    """{ord: [(qid, suffix, kind, field, tie, choices, choice)]}"""
    out = {}
    for qid, ord_, kind, name, tie, choices, choice in plan._db.execute(
            "SELECT qid, ord, kind, field, tie, choices, choice FROM ask ORDER BY n"):
        out.setdefault(ord_, []).append((qid, qid.split("|", 1)[1], kind, name, tie, choices.split(","), choice))
    return out


def _items(plan):
    """[(ord, key, tie, data or None)]"""
    for ord_, key, tie, data in plan._db.execute("SELECT ord, key, tie, data FROM item ORDER BY ord"):
        yield ord_, spool.loads(key), tie, None if data is None else spool.loads(data)


def _blocked(asks):
    """(ties that still wait, ties that were answered and are not taken)."""
    by = {}
    for rows in asks.values():
        for row in rows:
            if row[4]:
                by.setdefault(row[4], []).append(row[6])
    open_ = {t for t, c in by.items() if None in c}
    return open_, {t for t, c in by.items() if t not in open_ and any(x != THEIRS for x in c)}


def _waits(rows, held):
    """What of one feature still waits: ALL, a set of fields, or None."""
    open_ = [r for r in rows if r[6] is None]
    if not open_:
        return None
    if held is not None:          # a new feature: one "keep" refuses it
        return None if any(r[6] == OURS for r in rows) else ALL
    if any(r[1].split("#")[0] == core.FEATURE_ID for r in open_):
        return ALL
    return {r[3] for r in open_}


def names(payload):
    """{key of an answered waiting plan's patch: the name of its feature}."""
    out = {}
    for wid, item in payload["deciding"].items():
        data = item["data"]
        for key in item["writes"]:
            if key[0] == "c":
                ident = data["cells"][key[2]][1]
            else:
                ident = data["key"] if isinstance(data["key"], str) else None
            if isinstance(ident, str) and not ident.startswith("new:"):
                out[key] = ident
    return out


def holds_of(plan):
    """-> Holds of a plan as it is answered now."""
    out = Holds()
    if not hasattr(plan, "_db"):
        return out
    asks = _asks(plan)
    open_ties, _refused = _blocked(asks)
    for ord_, key, tie, data in _items(plan):
        rows = asks.get(ord_, [])
        if data is None:
            for r in rows:
                if r[2] == model.NEW_COLUMN:
                    (out.columns if r[6] is not None else out.open_columns).add(r[3])
                    if r[6] == THEIRS:
                        out.taken_columns.add(r[3])
            continue
        waits = ALL if tie in open_ties else _waits(rows, spool.merged_in(data[0]).held)
        if waits:
            out.keys[key] = waits
        for r in rows:
            if r[2] == model.GONE_HERE and r[6] == OURS:
                out.declined.add(key)
            if r[2] == model.TWIN and r[6] == NEW:
                out.renewed.add(key)
            elif r[2] == model.TWIN and r[6] == OURS:
                out.turned_down.add(key)
    return out


def values_waiting(plan):
    """The values of the copy that wait for an answer."""
    holds = holds_of(plan)
    out = []
    for _ord, key, _tie, data in _items(plan):
        if data is not None and key in holds.keys and data[3] is not None:
            out += list(data[3].a.values()) + list(data[4].values())
    return out


def _ident(source, key, data):
    if isinstance(key, str):
        return key
    n = getattr(source, "born", {}).get(key)
    if n is not None and source.stable_copy:
        return f"new:{source.row(n)[0]}"
    theirs = data[3]
    return "new:" + values.digest(theirs, sorted(theirs.a)).hex()


def _row(source, key):
    """The ticket's row of ``key`` under the ticket's names, or None."""
    if not hasattr(source, "ticket_row"):
        return None
    if not isinstance(key, str) and key not in source.born:
        return None
    got = source.ticket_row(key)
    if got is None:
        return None
    copy_fid, image, agreed = got
    born = True if not isinstance(key, str) else source.entries[key].born
    return [copy_fid, born, source.shift.orig(image), source.shift.orig(agreed)]


def capture(plan):
    """-> the payload of a plan that is about to be applied, taken while it is open. None for a plan that cannot wait
    (an undo)."""
    source = getattr(plan, "source", None)
    if source is None or getattr(plan, "undo_of", ""):
        return None
    if getattr(source, "ready", None) is not None:
        return {"deciding": _decided(plan)}
    if not hasattr(source, "stable_copy"):
        return None
    holds = holds_of(plan)
    asks = _asks(plan)
    ticket_id = getattr(plan, "ticket_id", "") or ""
    group = ticket_id or "file:" + os.path.basename(getattr(plan, "copy_path", "") or plan.label)
    out = {"group": group, "ticket": ticket_id, "n": getattr(plan, "table_n", None), "touched": [], "waiting": []}
    columns, extras = {}, {}
    # a column that is now here too is asked about feature by feature: the question about adding it is over
    out["touched"] += ["column:" + name for name in getattr(getattr(source, "shift", None), "added", ())]
    for ord_, key, tie, data in _items(plan):
        rows = asks.get(ord_, [])
        if data is None:
            for r in rows:
                if r[2] == model.NEW_COLUMN:
                    columns[r[3]] = r
                    out["touched"].append("column:" + r[3])
            continue
        merged_v, base, ours, theirs, extra, info = data
        ident = _ident(source, key, data)
        out["touched"].append(ident)
        merged = spool.merged_in(merged_v)
        for name, v in extra.items():
            extras.setdefault(name, []).append((key, ident, info[1], v, merged.held is not None))
        if key not in holds.keys:
            continue
        keep = [r for r in rows if holds.keys[key] == ALL or r[6] is None]
        by_qid = {f"{ord_}|{q.id}": q for q in merged.questions}
        questions = [(r[1], r[2], r[3], r[5], by_qid[r[0]].note, by_qid[r[0]].theirs, by_qid[r[0]].base)
                     for r in keep]
        out["waiting"].append({
            "kind": "row", "key": key, "ident": ident, "label": info[0], "fid": info[1], "tie": tie,
            "base": base, "ours": ours, "theirs": theirs, "state": merged.state, "held": merged.held,
            "questions": questions, "extra": extra, "qids": [r[0] for r in keep],
            "born": bool(getattr(source, "entries", {}).get(key) and source.entries[key].born),
            "row": _row(source, key)})
    for name, r in columns.items():
        if r[6] is not None:
            continue
        column = plan._columns[name]
        cells = [[key, ident, fid, v] for key, ident, fid, v, held in extras.get(name, ()) if not held]
        out["waiting"].append({"kind": "column", "key": ("#column", name), "ident": "column:" + name, "name": name,
                               "type": column.kind, "cells": cells, "count": plan.column_counts[name], "tie": "",
                               "qids": [r[0]]})
    return out


# ---- the record ------------------------------------------------------------------------------------------------------
def schema(con):
    con.executescript(_SCHEMA)


def _mark(con, run_id, key, value, qids=None):
    sql = "UPDATE diwan_merge_items SET decided=? WHERE run_id=? AND kind='question' AND key=?"
    args = [value, run_id, spool.dumps(key)]
    if qids is not None:
        sql += f" AND qid IN ({','.join('?' * len(qids))})"
        args += list(qids)
    con.execute(sql, args)


def note(con, run_id, run, payload, patch, written, applied):
    """Called by ``record.write`` inside its transaction. -> the ticket's part, to run after it (or None)."""
    if run.undo_of:
        _undone(con, run_id, run.undo_of)
        return None
    if payload is None:
        return None
    if "deciding" in payload:
        return _settle(con, run_id, payload["deciding"], written, applied)
    group, tbl = payload["group"], run.target
    for ident in payload["touched"]:
        for wid, old, data in con.execute("SELECT id, run_id, data FROM diwan_merge_wait WHERE state IS NULL AND "
                                          "grp=? AND tbl=? AND ident=?", (group, tbl, ident)).fetchall():
            con.execute("UPDATE diwan_merge_wait SET state='superseded', by_run=? WHERE id=?", (run_id, wid))
            _mark(con, old, spool.loads(data)["key"], "superseded")
    for item in payload["waiting"]:
        item = dict(item, n_table=payload["n"])
        if item["kind"] == "column":
            cells = []
            for key, ident, fid, v in item["cells"]:
                if ident.startswith("new:") and key in applied.born:       # added now: it has an identity
                    fid = applied.born[key]
                    ident = applied.uids.get(key) or str(fid)
                cells.append([key, ident, fid, v])
            item["cells"] = cells
        con.execute("INSERT INTO diwan_merge_wait (run_id, grp, tbl, road, ticket, ident, n, data) "
                    "VALUES (?,?,?,?,?,?,?,?)", (run_id, group, tbl, run.road, payload["ticket"], item["ident"],
                                                 max(1, len(item["qids"])), spool.dumps(item)))
    return {"ticket": payload["ticket"], "ops": [], "cols": []} if payload["ticket"] else None


def _undone(con, run_id, undo_of):
    con.execute("UPDATE diwan_merge_wait SET state='undone', by_run=? WHERE run_id=? AND state IS NULL",
                (run_id, undo_of))
    for wid, old, data in con.execute("SELECT id, run_id, data FROM diwan_merge_wait WHERE by_run=? AND run_id<>?",
                                      (undo_of, undo_of)).fetchall():
        con.execute("UPDATE diwan_merge_wait SET state=NULL, by_run=NULL WHERE id=?", (wid,))
        _mark(con, old, spool.loads(data)["key"], None)


def count(con):
    return con.execute("SELECT COALESCE(SUM(n), 0) FROM diwan_merge_wait WHERE state IS NULL").fetchone()[0]


def tables(con):
    """[(table or layer id, road, number of questions)] that wait."""
    return con.execute("SELECT tbl, road, SUM(n) FROM diwan_merge_wait WHERE state IS NULL GROUP BY tbl, road "
                       "ORDER BY MIN(id)").fetchall()


def of_ticket(con, ticket_id):
    return con.execute("SELECT COUNT(*) FROM diwan_merge_wait WHERE state IS NULL AND ticket=?",
                       (ticket_id,)).fetchone()[0]


# ---- answering later -------------------------------------------------------------------------------------------------
class WaitingSource(planning.Source):
    mode = "ticket"

    def __init__(self, main, items, label, fid_of):
        self.main, self.label = main, label
        self.schema, self.tol = main.schema, model.Tol(1e-9)
        self.items = items                  # [(wait id, run id, data)]
        self.fid_of = fid_of                # (data or cell) -> fid now, -1 gone, None not certain
        self.ready, self.meta, self._states, self.moot = {}, {}, {}, []
        self.gone_cells = set()             # (wait id, i) of a waiting column whose feature is not here any more
        self.rename = {}                    # {a column's name when a question was kept: its name here now}
        self.returning = {}                 # {key: lasting id} of the deleted features that may be put back
        self.new_columns = []
        self.sent = list(main.schema.fields)

    def scan(self, feedback=None):
        self._build()
        out = planning.Scan()
        for key, (base, ours, theirs, _info) in self._states.items():
            (out.added if ours is None and base is None else out.theirs).add(key)
        return out

    def states(self, keys):
        return {k: self._states[k] for k in keys}

    def _put(self, key, merged, base, ours, theirs, label, fid, tie, wid, suffixes):
        self.ready[key] = merged
        self.meta[key] = (wid, suffixes)
        self._states[key] = (base, ours, theirs, planning.Info(label=label, fid=fid, tie=tie))

    def _build(self):
        rows = [d for _w, _r, d in self.items if d["kind"] == "row"]
        wanted = [self.fid_of(d) for d in rows]
        cells = [(d, c, self.fid_of({"ident": c[1], "fid": c[2], "key": c[0]}))
                 for _w, _r, d in self.items if d["kind"] == "column" for c in d["cells"]]
        now = self.main.get([f for f in wanted + [c[2] for c in cells] if f is not None and f >= 0])
        at = 0
        for wid, _run, stored in self.items:
            data = self._now(stored)          # ``stored`` keeps the names the ticket knows
            if data["kind"] == "column":
                self._column(wid, data, [(c, f, now.get(f)) for d, c, f in cells if d is stored])
                continue
            fid = wanted[at]
            at += 1
            self._row(wid, data, fid, None if fid is None else now.get(fid))

    def _now(self, data):
        """``data`` under the names of today."""
        back = self.rename
        if not back:
            return data
        def state(s):
            return None if s is None else State(s.g, {back.get(k, k): v for k, v in s.a.items()})
        out = dict(data)
        for key in ("base", "ours", "theirs", "state", "held"):
            if key in out:
                out[key] = state(out[key])
        if "extra" in out:
            out["extra"] = {back.get(k, k): v for k, v in out["extra"].items()}
        if "questions" in out:
            out["questions"] = [(q[0], q[1], back.get(q[2], q[2]), *q[3:]) for q in out["questions"]]
        if "name" in out:
            out["name"] = back.get(out["name"], out["name"])
        return out

    def _lost(self, state, ours=None):
        """A column of a kept value that is not here any more, under this name or a known new one."""
        return state is not None and any(k not in self.main.names and k not in {c.name for c in self.new_columns}
                                         and not values.empty(v) for k, v in state.a.items())

    def _choices(self, name, value, offered):
        f = self.schema.field(name)
        if tuple(offered) == (OURS,) or (f is not None and not values.allowed(value, f)):
            return (OURS,)
        return core.BOTH

    def _row(self, wid, data, fid, ours):
        key, label, tie = ("w", wid), data["label"], data["tie"]
        tie = f"{wid_run(self.items, wid)}:{tie}" if tie else ""
        if data["held"] is not None:
            held = data["held"].copy()
            questions = []
            for suffix, kind, name, choices, note_, theirs, base in data["questions"]:
                if name:
                    choices = self._choices(name, theirs, choices) if kind == model.NOT_ALLOWED else choices
                questions.append(core.question(kind, name, None, None, theirs, tuple(choices), note=note_,
                                               qid=suffix))
            state = held.copy()
            state.a.update(data["extra"])
            self._put(key, Merged(ASK, None, [], questions, held), None, None, state, label, None, tie, wid,
                      [q.id for q in questions])
            return
        was, theirs = data["ours"], data["theirs"]
        if ours is None and theirs is not None:
            theirs = self._with_new_cells(theirs, data.get("extra") or {})
        if fid is None:                      # a file that numbers anew: the feature cannot be found for certain
            q = core.question(model.UNSURE, "", None, was, None, (OURS,), note="it cannot be found here with certainty",
                              qid=core.FEATURE_ID)
            self._put(key, Merged(ASK, None if was is None else was.copy(), [], [q]), data["base"], was, was, label,
                      None, tie, wid, [core.FEATURE_ID])
            return
        questions, state = [], None if ours is None else ours.copy()
        suffixes = [q[0] for q in data["questions"]]
        for suffix, kind, name, choices, note_, value, base in data["questions"]:
            whole = suffix.split("#")[0] == core.FEATURE_ID
            if ours is None:
                if theirs is None or (whole and value is None and was is not None):
                    continue                  # gone here as the copy asked: nothing is left to answer
                if self._lost(theirs):        # it cannot be put back whole: kept until the copy is brought again
                    questions = [core.question(model.UNREADABLE, "", None, None, theirs, (OURS,), note="column gone",
                                               qid=core.FEATURE_ID)]
                else:
                    questions = [core.question(model.GONE_HERE, "", data["base"], None, theirs, qid=core.FEATURE_ID)]
                    if isinstance(data["key"], str):
                        self.returning[key] = data["key"]
                break
            if whole:
                if value is None:
                    q = core.question(kind, "", data["base"], ours.copy(), None, tuple(choices), note=note_,
                                      qid=suffix)
                else:                        # only what the copy changed, over what is there now
                    old = was if was is not None else data["base"]
                    after = ours.copy()
                    for n, v in value.a.items():
                        if n in self.main.names and (old is None or not values.canon(old.a.get(n)) == values.canon(v)):
                            after.a[n] = v
                    if old is None or value.g != old.g:
                        after.g = value.g
                    if values.digest(after, self.main.names) == values.digest(ours, self.main.names):
                        continue
                    offered = tuple(c for c in choices if c != NEW)
                    q = core.question(kind, "", data["base"], ours.copy(), after, offered, note=note_, qid=suffix)
            elif name:
                if name not in self.main.names:
                    q = core.question(model.UNREADABLE, name, base, None, value, (OURS,), note="column gone",
                                      qid=suffix)
                elif values.canon(ours.a.get(name)) == values.canon(value):
                    continue
                else:
                    offered = self._choices(name, value, choices if kind != model.NOT_ALLOWED else core.BOTH)
                    if kind == model.NOT_ALLOWED and THEIRS in offered:
                        kind = model.FIELD
                    q = core.question(kind, name, base, ours.a.get(name), value, offered, note=note_, qid=suffix)
            else:
                if value is not None and ours.g == value and THEIRS in choices:
                    continue
                q = core.question(kind, "", base, ours.g, value, tuple(choices), note=note_, qid=suffix)
            questions.append(q)
        if not questions and not (tie and state is not None):
            self.moot.append(wid)
            return
        if not questions:                    # a part of a division or a join without a question of its own
            after = ours.copy()
            after.a.update({n: v for n, v in data["state"].a.items() if n in self.main.names
                            and (was is None or values.canon(was.a.get(n)) != values.canon(v))})
            if was is None or data["state"].g != was.g:
                after.g = data["state"].g
            state = after
        merged = Merged(ASK if questions else THEIRS, state, [], questions)
        self._put(key, merged, data["base"], ours, theirs or ours, label, fid if ours is not None else None, tie, wid,
                  suffixes)

    def _with_new_cells(self, theirs, extra):
        """A feature to be put back, with the values of the columns that have come to exist here since it was kept."""
        out = theirs.copy()
        for name, value in extra.items():
            if name in self.main.names and name not in out.a:
                ok, v = values.convert(value, self.schema.field(name))
                if ok:
                    out.a[name] = v
        return out

    def _column(self, wid, data, cells):
        name = data["name"]
        here = name in self.main.names
        # gone, or not to be told apart (merge3.identity): nothing is agreed about such a cell
        self.gone_cells.update((wid, i) for i, (_c, _f, row) in enumerate(cells) if row is None)
        if not here and name not in [c.name for c in self.new_columns]:
            self.new_columns.append(model.Field(name, data["type"]))
        used = 0
        for i, (cell, fid, ours) in enumerate(cells):
            if ours is None:
                continue
            key, value = ("c", wid, i), cell[3]
            questions = []
            if here:
                ok, v = values.convert(value, self.schema.field(name))
                if ok and values.canon(ours.a.get(name)) == values.canon(v):
                    continue
                value = v if ok else value
                questions = [core.question(model.FIELD, name, None, ours.a.get(name), value,
                                           self._choices(name, value, core.BOTH) if ok else (OURS,))]
                theirs = ours.copy()
                theirs.a[name] = value
            else:
                theirs = State(ours.g, {name: value})
            used += 1
            self._put(key, Merged(ASK if questions else SAME, ours.copy(), [], questions), ours, ours, theirs,
                      str(values.canon(value))[:60], fid, "", wid, [q.id for q in questions])
        if not used and not any(f is None for _c, f, _row in cells):     # else it waits for the copy
            self.moot.append(wid)


def wid_run(items, wid):
    return next(r for w, r, _d in items if w == wid)


def build(main, items, label, fid_of, spool_dir, rename=None):
    """-> (Plan, [wait ids that need no answer any more])."""
    source = WaitingSource(main, items, label, fid_of)
    source.rename = rename or {}
    out = planning.build(source, spool_dir)
    return out, source.moot


def _decided(plan):
    """What the answers of a waiting plan amount to, per waiting row."""
    source = plan.source
    asks = _asks(plan)
    open_ties, _refused = _blocked(asks)
    by_key = {key: (ord_, tie, data) for ord_, key, tie, data in _items(plan)}
    column_choice = {r[3]: r[6] for rows in asks.values() for r in rows if r[2] == model.NEW_COLUMN}
    patch = plan.patch()
    written = {k for k, *_ in patch.sets} | {k for k, *_ in patch.dels} | {k for k, _s in patch.adds}
    out = {}
    for wid, run_id, data in source.items:
        item = {"wid": wid, "run": run_id, "data": data, "answered": [], "left": [], "writes": [], "choices": {},
                # the columns of the copy that are not here: a feature put back has no cell for them
                "absent": sorted(n for n in data.get("extra") or ()
                                 if source.rename.get(n, n) not in source.main.names
                                 and column_choice.get(source.rename.get(n, n)) != THEIRS),
                "column": None, "moot": wid in source.moot, "cells": [],
                "gone": sorted(i for w, i in source.gone_cells if w == wid),
                "here": data["kind"] == "column" and source.rename.get(data["name"], data["name"]) in source.main.names}
        out[wid] = item
        if data["kind"] == "column":
            name = source.rename.get(data["name"], data["name"])
            if name in column_choice:
                item["column"] = column_choice[name]
                if item["column"] is None:
                    item["left"] = [name]
                elif item["column"] == THEIRS:
                    item["writes"] = [k for k in by_key if k[0] == "c" and k[1] == wid and k in written]
        for key, (ord_, tie, stored) in by_key.items():
            if key[1] != wid:
                continue
            rows = asks.get(ord_, [])
            held = spool.merged_in(stored[0]).held if stored else None
            if key[0] == "c":                # the column is here now: one question per feature
                if not rows:
                    continue
                choice = rows[0][6]
                if choice is None:
                    item["left"].append(data["cells"][key[2]][1])
                else:
                    item["cells"].append((key[2], choice))
                    if key in written:
                        item["writes"].append(key)
                continue
            if tie in open_ties:
                item["left"] = [r[1] for r in rows] or ["tie"]
                continue
            refused = held is not None and any(r[6] == OURS for r in rows)
            for r in rows:
                if r[6] is None and not refused:
                    item["left"].append(r[1])
                else:
                    item["answered"].append(r[1])
                    item["choices"][r[1]] = r[6] or OURS
            if key in written:
                item["writes"].append(key)
    return out


def _settle(con, run_id, decided, written, applied):
    ops, cols, ticket_id = [], [], ""
    for wid, item in decided.items():
        data, old_run = item["data"], item["run"]
        row = con.execute("SELECT ticket FROM diwan_merge_wait WHERE id=?", (wid,)).fetchone()
        ticket_id = ticket_id or (row[0] if row else "")
        if written is not None and any(k not in written for k in item["writes"]):
            continue                          # taken back before the save: it still waits
        n = data.get("n_table")
        if data["kind"] == "column":
            done = _settle_column(con, wid, item, applied, ops, cols, n)
        else:
            done = _settle_row(item, applied, ops, n)
        if done:
            con.execute("UPDATE diwan_merge_wait SET state='decided', by_run=? WHERE id=?", (run_id, wid))
            _mark(con, old_run, data["key"], "decided")
            for suffix, choice in item["choices"].items():
                _mark(con, old_run, data["key"], choice, [q for q in data["qids"] if q.split("|", 1)[1] == suffix])
    return {"ticket": ticket_id, "ops": ops, "cols": cols} if ticket_id else None


def _added(applied, item):
    """(uid, fid) of the feature this decision added, or None."""
    for key in item["writes"]:
        if key in applied.born:
            fid = applied.born[key]
            return applied.uids.get(key) or str(fid), fid
    return None


def _settle_row(item, applied, ops, n):
    data = item["data"]
    row, key, ident = data["row"], data["key"], data["ident"]
    if item["moot"]:
        done, choices = True, {q[0]: THEIRS for q in data["questions"]}
    else:
        done, choices = not item["left"], item["choices"]
    if row is None:                          # deleted in the copy: once answered it is gone from the copy
        if done and isinstance(key, str) and data["theirs"] is None:
            ops.append(("gone", n, key, data["born"]))
        return done
    copy_fid, born, image, base = row
    added = _added(applied, item)
    if data["held"] is not None:
        if done:
            if added is not None:
                ops.append(("row", n, added[0], added[1], copy_fid, True, image, base, None))
            else:
                ops.append(("row", n, f"~{ident[4:]}-{item['wid']}", None, copy_fid, True, image, None, None))
        return done
    uid = key if isinstance(key, str) else None
    if uid is None:
        return done
    whole = [c for s, c in choices.items() if s.split("#")[0] == core.FEATURE_ID]
    if whole:
        if not done:
            return False
        if added is not None:                # a deleted feature came back: under the id it had
            ops.append(("row", n, uid, added[1], copy_fid, born, image, base, None, item["absent"]))
        elif data["theirs"] is None:
            ops.append(("gone", n, uid, born))
        else:
            ops.append(("row", n, uid, data["fid"], copy_fid, born, image, base, None))
        return True
    names = [q[2] for q in data["questions"] if q[0] in choices or item["moot"]]
    if names:
        ops.append(("row", n, uid, data["fid"], copy_fid, born, image, base, names))
    return done


def _settle_column(con, wid, item, applied, ops, cols, n):
    data = item["data"]
    name, choice = data["name"], item["column"]
    per_cell = dict(item["cells"])
    if item["moot"] and not item["here"]:    # no feature is left to put a value in: nothing is agreed
        return True
    if choice is None and not per_cell and not item["moot"]:
        return False
    for i, (_key, ident, fid, value) in enumerate(data["cells"]):
        took = per_cell.get(i, choice)
        if took is None and not item["moot"]:
            continue
        if not ident.startswith("new:") and i not in item["gone"]:     # nothing was agreed for a gone feature
            ops.append(("cell", n, ident, fid, name, value, took != OURS or item["here"]))
    cols.append((n, name, name, "", "refused") if choice == OURS else (n, name, name, name, "after"))
    return not item["left"]


def finish(target, part, stored=None):
    """The ticket's part of ``note``: what was decided is remembered, and a ticket with waiting questions is kept."""
    if not part or not part.get("ticket"):
        return
    made = ticket.find(target, part["ticket"])
    if made is None:
        return
    try:
        ticket.settle(made, part.get("run_id", ""), part["ops"], part["cols"], stored)
        ticket.set_waiting(made, part.get("waiting", 0))
    finally:
        made.shut()


__all__ = ["ALL", "Holds", "holds_of", "capture", "note", "count", "tables", "of_ticket", "build", "finish", "schema",
           "WaitingSource", "json"]
