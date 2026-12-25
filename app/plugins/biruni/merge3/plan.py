"""The planner: it asks a Source for the three states of every feature that may differ, merges them one by one,
and keeps the result on disk for the window and the writer. Pure Python. It writes nothing but its own spool file.

A road is a ``Source``. The planner trusts it on these points:

* ``scan`` puts every feature that the copy may have changed in ``theirs``, every feature new in the copy in
  ``added``, every sent feature the copy no longer has in ``missing``; ``ours`` holds what changed here (a key may
  be in ``theirs`` too). A key in none of them is never looked at.
* ``states`` answers every key it was asked about, with theirs already in the main file's terms (``core.lift``;
  its problems go into ``Info.problems``). In ``two-sided`` mode base is None: lift the copy's row against ours
  (``core.lift(image=ours as the copy would hold it, ...)``) so that what is equal is bit-identical.
"""
import os
import shutil
import statistics
from dataclasses import dataclass, field

from . import Cancelled, core, model, shape, spool, values
from .model import ASK, LATER, NEW, OURS, THEIRS, Merged, Question, State

PAGE = 500
FREE_SPACE = 100 * 1024 * 1024
PER_FEATURE = 4 * 1024           # of the plan's file, for a feature that changed (2.4 KB measured on parcels)
MIXED = "mixed"
BY_LOOK = {"shape": model.FOUND_BY_LOOK, "values": model.FOUND_BY_LOOK, "unsure": model.UNSURE}


@dataclass
class Scan:
    theirs: set = field(default_factory=set)
    ours: set = field(default_factory=set)
    added: set = field(default_factory=set)
    missing: set = field(default_factory=set)
    same: int = 0


@dataclass
class Info:
    label: str = ""
    fid: object = None
    who: str = ""
    when: str = ""
    found_by: str = ""            # "" (by id) | "shape" | "values" | "unsure": never applied by itself
    problems: tuple = ()          # core.Problem of this feature (Lifted.problems)
    tie: str = ""                 # features that are taken together or not at all (a division, a join)
    note: str = ""
    moved: float = 0.0            # Lifted.moved
    hint: str = ""                # part of the "like this" group (old copies: "changed here since" or not)


class Source:
    schema = None
    tol = None
    label = ""
    mode = "ticket"               # "ticket" | "feature" | "two-sided"
    valid = None                  # the engine's validity test of a polygon WKB, or None
    partial = False               # the copy looks like a part of what was sent: no deletion by default
    new_columns = ()              # [model.Field]: columns only the copy has (their values stay in theirs.a)

    def scan(self, feedback):
        raise NotImplementedError

    def states(self, keys):
        """{key: (base | None, ours | None, theirs | None, Info)}"""
        raise NotImplementedError


@dataclass
class Group:
    like: str
    kind: str
    field: str
    count: int
    choice: str                   # "" none chosen, "mixed", or the one choice of all of them
    moved_max: float = 0.0
    moved_median: float = 0.0


@dataclass
class Row:
    qid: str                      # "" for the read-only rows of a tile
    key: object
    label: str
    kind: str
    field: str
    base: object
    ours: object
    theirs: object
    choice: str
    tie: str = ""
    note: str = ""
    who: str = ""
    when: str = ""
    choices: tuple = ()


@dataclass
class Patch:
    sets: list = field(default_factory=list)        # [(key, fid, before, after, [columns])]
    adds: list = field(default_factory=list)        # [(key, after)]
    dels: list = field(default_factory=list)        # [(key, fid, before)]
    columns: list = field(default_factory=list)     # [model.Field] to make first
    later: list = field(default_factory=list)       # [qid] still open
    uids: dict = field(default_factory=dict)        # {key: the lasting id of a feature that is put back}


def _check(feedback):
    if feedback is not None and feedback.isCanceled():
        raise Cancelled("cancelled")


def _order(key):
    return type(key).__name__, key


def _value_of(state, name):
    if state is None:
        return None
    return state.a.get(name) if name else state.g


def _with_problems(merged, base, ours, theirs, info, schema):
    """What the lift could not do becomes a question (never a silent skip)."""
    adding = merged.held is not None or (ours is None and base is None and theirs is not None)
    held = (merged.held or theirs).copy() if adding else None
    taken = {q.id for q in merged.questions}
    questions = []
    gone = ours is None and not adding          # deleted here: "keep" means as it was when sent
    for p in info.problems:
        qid = core.field_id(p.field) if p.field else core.SHAPE_ID
        choices, note = p.choices, p.note
        if adding:
            if p.field or p.value is not None:
                choices = core.BOTH
                if not p.field:
                    held.g = p.value
                    if schema is not None and schema.geom != model.NONE:
                        held.g = shape.fit_dims(p.value, schema.z, schema.m)[0]
            else:
                choices = (OURS,)
        elif not gone:
            now = _value_of(ours, p.field)
            if model.THEIRS in choices and p.value is not None and (
                    now == p.value if not p.field else values.same(now, p.value, model.TEXT, 0)):
                continue            # it is already what the file holds
            f = schema.field(p.field) if schema and p.field else None
            if f is not None and THEIRS in choices and not values.allowed(p.value, f):
                choices = (OURS,)
        n = 2
        while qid in taken:
            qid = f"{qid.split('#')[0]}#{n}"
            n += 1
        taken.add(qid)
        shown = p.value if THEIRS in choices and p.value is not None else p.raw
        q = core.question(p.kind, p.field, _value_of(base, p.field), _value_of(base if gone else ours, p.field),
                          shown, choices, note=note, qid=qid)
        questions.append(q)
    if not questions:
        return merged
    if adding:
        return Merged(ASK, None, [], merged.questions + questions, held)
    return Merged(ASK, merged.state, merged.taken, merged.questions + questions)


def _by_look(merged, base, ours, theirs, info):
    """A feature recognised without its id is never changed by itself: one question holds the whole change."""
    after = merged.state
    if merged.held is not None or ours is None or after is None or (after.g == ours.g and after.a == ours.a):
        return merged
    q = core.question(BY_LOOK[info.found_by], "", base, ours, after, qid=core.FEATURE_ID, note=info.found_by)
    return Merged(ASK, ours.copy(), [], [q] + merged.questions)


def _as_new(theirs, columns, schema):
    """The copy's row as a feature of its own (only what the copy carries), or None when it cannot be added as is."""
    state = State(theirs.g, {k: v for k, v in theirs.a.items() if k in columns})
    return None if core._add(state, schema).held is not None else core._add(state, schema).state


def _twin(merged, base, ours, theirs, info, columns, schema):
    """A row that carries the id of a feature but may be a pasted copy of it: nothing of it is taken by itself."""
    after = merged.state
    if merged.held is not None or ours is None or after is None:
        return merged
    choices = [OURS, THEIRS]
    if not info.tie and _as_new(theirs, columns, schema) is not None:
        choices.append(NEW)
    if after.g == ours.g and after.a == ours.a and NEW not in choices:
        return merged
    q = core.question(model.TWIN, "", base, ours, after, tuple(choices), qid=core.FEATURE_ID)
    return Merged(ASK, ours.copy(), [], [q] + merged.questions)


def _missing(merged, base, ours, partial):
    """(Merged, the preset choice) of a feature that was sent and is not in the copy."""
    if ours is None:
        return None, None
    if merged.questions:            # changed here: a question of its own
        return merged, None
    q = core.question(model.NOT_IN_COPY, "", base, ours, None, qid=core.FEATURE_ID)
    preset = THEIRS if base is not None and not partial else OURS
    return Merged(ASK, ours.copy(), [], [q]), preset


def build(source, spool_dir, feedback=None):
    """-> Plan. Meant for a background job: it reads through ``source`` in pages of 500, writes only the spool file
    in ``spool_dir``, raises merge3.Cancelled when ``feedback`` is cancelled and leaves nothing behind then.
    Memory grows with the keys the scan returns, not with the features."""
    os.makedirs(spool_dir, exist_ok=True)
    _check(feedback)
    scan = source.scan(feedback)
    needed = max(FREE_SPACE, PER_FEATURE * (len(scan.theirs) + len(scan.added) + len(scan.missing)))
    if shutil.disk_usage(spool_dir).free < needed:
        raise OSError("not enough free disk space for the comparison")
    store = spool.Spool(spool_dir)
    try:
        return _build(source, scan, store, feedback)
    except BaseException:
        store.close()
        raise


def _build(source, scan, store, feedback):
    db, schema = store.db, source.schema
    counts = dict.fromkeys(("theirs", "ours", "both_same", "joined", "ask", "add", "missing", "same"), 0)
    counts["same"] = scan.same
    new = {f.name: f for f in source.new_columns}
    with_value = dict.fromkeys(new, 0)
    asked_before = getattr(source, "refused", {})     # {column: {uid: the value refused then}}
    changed_since = dict.fromkeys(new, 0)
    load = sorted(set(scan.theirs) | set(scan.added) | set(scan.missing), key=_order)
    ord_ = 0

    def add_item(key, cls, tie="", data=None):
        nonlocal ord_
        ord_ += 1
        db.execute("INSERT INTO item VALUES (?,?,?,?,?)",
                   (ord_, spool.dumps(key), cls, tie, None if data is None else spool.dumps(data)))
        return ord_

    def add_question(n, q, preset, moved):
        db.execute("INSERT INTO ask (qid, ord, kind, field, grp, tie, choices, choice, moved) "
                   "VALUES (?,?,?,?,?,?,?,?,?)", (f"{n}|{q.id}", n, q.kind, q.field, q.like, q.tie,
                                                  ",".join(q.choices), preset, moved))

    for key in sorted(set(scan.ours) - set(load), key=_order):
        add_item(key, "ours")
        counts["ours"] += 1

    for at in range(0, len(load), PAGE):
        _check(feedback)
        page = load[at:at + PAGE]
        got = source.states(page)
        for key in page:
            if key not in got:          # dropping it would lose a change without a word
                raise RuntimeError(f"the source has no states for {key!r}")
            base, ours, theirs, info = got[key]
            extra = {}
            if new and theirs is not None:
                theirs = theirs.copy()
                for name in new:
                    v = theirs.a.pop(name, None)
                    if not values.empty(v):
                        extra[name] = v
                        with_value[name] += 1
                        was = asked_before.get(name)
                        deleted_here = ours is None and base is not None     # no cell to offer it for
                        if not deleted_here and (was is None or not isinstance(key, str)
                                                 or values.canon(was.get(key)) != values.canon(v)):
                            changed_since[name] += 1
            ready = getattr(source, "ready", None)        # merge3.waiting: the questions are already known
            merged = ready[key] if ready is not None else core.merge_feature(base, ours, theirs, schema,
                                                                             valid=source.valid)
            preset = None
            if ready is not None:
                pass
            elif theirs is None:
                if ours is not None:        # sent and not in the copy: always listed with its tick
                    merged, preset = _missing(merged, base, ours, source.partial)
                    if merged is None:
                        counts["same"] += 1
                        continue
                    if preset is not None:
                        counts["missing"] += 1
            else:
                if info.problems:
                    merged = _with_problems(merged, base, ours, theirs, info, schema)
                if info.found_by == "twin":
                    merged = _twin(merged, base, ours, theirs, info, {f.name for f in source.sent}, schema)
                elif info.found_by in BY_LOOK:
                    merged = _by_look(merged, base, ours, theirs, info)

            adding = ours is None and base is None and theirs is not None
            status = merged.status
            if merged.questions:
                cls = "missing" if preset is not None else "ask"
            elif adding:
                cls = "add"
            elif merged.state is None and ours is not None:
                cls = "missing"
                counts["missing"] += 1
            else:
                cls = status
            if not merged.questions and cls in counts and cls != "missing":
                counts[cls] += 1
            if cls in (model.SAME, model.OURS) and not extra and not info.tie:
                if cls == model.OURS:
                    add_item(key, "ours")        # for the tile; nothing to write
                continue
            for q in merged.questions:
                q.tie = info.tie
                if info.hint:
                    q.like = f"{q.like}|{info.hint}"
            data = [spool.merged_out(merged), base, ours, theirs, extra,
                    [info.label, info.fid, info.who, info.when, info.note]]
            n = add_item(key, cls, info.tie, data)
            for q in merged.questions:
                moved = 0.0
                if not q.field:
                    moved = info.moved or _moved(base or ours, theirs)
                add_question(n, q, preset if q.kind == model.NOT_IN_COPY else None, moved)
        if feedback is not None:
            feedback.setProgress(100.0 * (at + len(page)) / max(len(load), 1))

    columns = {}
    for name, column in new.items():
        if with_value[name] and changed_since[name]:
            n = add_item(("#column", name), "column")
            q = core.question(model.NEW_COLUMN, name, None, None, with_value[name], qid="col:" + name,
                              pattern="column")
            add_question(n, q, None, 0.0)
            columns[name] = column
    db.commit()
    counts["ask"] = db.execute("SELECT COUNT(*) FROM ask WHERE choice IS NULL").fetchone()[0]
    return Plan(source, store, counts, columns, {n: with_value[n] for n in columns})


def _moved(one, two):
    if one is None or two is None:
        return 0.0
    try:
        return shape.moved(one.g, two.g)
    except ValueError:
        return 0.0


class Plan:
    """The comparison. Made by ``build``; call ``close`` when done with it (it removes its file). Meant to be used by
    one thread at a time."""

    def __init__(self, source, store, counts, columns, column_counts):
        self.source = source
        self.counts = counts
        self.schema, self.label, self.mode = source.schema, source.label, source.mode
        self._store = store
        self._db = store.db
        self._columns = columns
        self.column_counts = column_counts

    def close(self):
        self._store.close()

    def open(self):
        return self._db.execute("SELECT COUNT(*) FROM ask WHERE choice IS NULL").fetchone()[0]

    def groups(self):
        out = []
        for grp, kind, name, count, low, high in self._db.execute(
                "SELECT grp, kind, field, COUNT(*), MIN(COALESCE(choice,'')), MAX(COALESCE(choice,'')) "
                "FROM ask GROUP BY grp ORDER BY MIN(n)").fetchall():
            moves = [m for (m,) in self._db.execute("SELECT moved FROM ask WHERE grp=? AND moved>0", (grp,))]
            out.append(Group(grp, kind, name, count, low if low == high else MIXED, max(moves, default=0.0),
                             statistics.median(moves) if moves else 0.0))
        return out

    def _data(self, ord_):
        key, cls, data = self._db.execute("SELECT key, cls, data FROM item WHERE ord=?", (ord_,)).fetchone()
        return spool.loads(key), cls, None if data is None else spool.loads(data)

    def rows(self, like, offset=0, limit=50):
        """The questions of one group; ``like`` = "#theirs", "#joined", "#both_same", "#add", "#ours" or "#missing"
        lists the features behind a tile instead (read only)."""
        if like.startswith("#"):
            return self._tile(like[1:], offset, limit)
        out = []
        for qid, ord_, choice in self._db.execute(
                "SELECT qid, ord, choice FROM ask WHERE grp=? ORDER BY n LIMIT ? OFFSET ?",
                (like, limit, offset)).fetchall():
            key, cls, data = self._data(ord_)
            if cls == "column":
                name = key[1]
                out.append(Row(qid, key, name, model.NEW_COLUMN, name, None, None, self.column_counts[name],
                               choice or "", choices=core.BOTH))
                continue
            merged, _base, _ours, _theirs, _extra, (label, _fid, who, when, note) = data
            q = next(q for q in spool.merged_in(merged).questions if qid == f"{ord_}|{q.id}")
            out.append(Row(qid, key, label, q.kind, q.field, q.base, q.ours, q.theirs, choice or "", q.tie,
                           q.note or note, who, when, q.choices))
        return out

    def _tile(self, cls, offset, limit):
        out = []
        for (ord_,) in self._db.execute("SELECT ord FROM item WHERE cls=? ORDER BY ord LIMIT ? OFFSET ?",
                                        (cls, limit, offset)).fetchall():
            key, _cls, data = self._data(ord_)
            if data is None:
                base, ours, theirs, info = self.source.states([key])[key]
                label, who, when, note = info.label, info.who, info.when, info.note
            else:
                _merged, base, ours, theirs, _extra, (label, _fid, who, when, note) = data
            out.append(Row("", key, label, cls, "", base, ours, theirs, "", "", note, who, when))
        return out

    def shapes(self, key):
        """(base, ours, theirs) as WKB or None, in the main layer's system."""
        row = self._db.execute("SELECT data FROM item WHERE key=?", (spool.dumps(key),)).fetchone()
        if row is not None and row[0] is not None:
            _merged, base, ours, theirs, _extra, _info = spool.loads(row[0])
        else:
            base, ours, theirs, _info = self.source.states([key])[key]
        return tuple(None if s is None else s.g for s in (base, ours, theirs))

    def answer(self, choice, qids=None, like=None, min_move=None):
        """Set ``choice`` for the questions of ``qids`` or of the group ``like`` (LATER: take the choice back), with
        every question tied to them. ``min_move``: only the shapes that moved more than it get the choice, the
        others of the selection are left open. A question that does not offer the choice is not touched.
        -> how many got it."""
        if qids is None:
            if like is None:
                return 0
            picked = self._db.execute("SELECT qid, tie, choices, moved FROM ask WHERE grp=?", (like,)).fetchall()
        else:
            picked = []
            for qid in qids:
                picked += self._db.execute("SELECT qid, tie, choices, moved FROM ask WHERE qid=?", (qid,)).fetchall()
        rows = {r[0]: r for r in picked}
        for tie in {r[1] for r in picked if r[1]}:
            for r in self._db.execute("SELECT qid, tie, choices, moved FROM ask WHERE tie=?", (tie,)).fetchall():
                rows.setdefault(r[0], r)
        far = None
        if min_move is not None:
            far = {r[0] for r in rows.values() if r[3] > min_move}
            far |= {r[0] for r in rows.values() if r[1] and r[1] in {rows[q][1] for q in far}}
        done = 0
        for qid, _tie, choices, _moved_by in rows.values():
            value = None if choice == LATER or (far is not None and qid not in far) else choice
            if value is not None and value not in choices.split(","):
                continue
            self._db.execute("UPDATE ask SET choice=? WHERE qid=?", (value, qid))
            done += value == choice or choice == LATER
        self._db.commit()
        return done

    def patch(self):
        """What the answers so far amount to. Open questions change nothing."""
        out = Patch()
        out.uids = dict(getattr(self.source, "returning", ()))
        chosen = {}
        for qid, ord_, choice in self._db.execute("SELECT qid, ord, choice FROM ask ORDER BY n"):
            chosen.setdefault(ord_, {})[qid.split("|", 1)[1]] = choice
            if choice is None:
                out.later.append(qid)
        blocked = {t for (t,) in self._db.execute(
            "SELECT DISTINCT tie FROM ask WHERE tie<>'' AND (choice IS NULL OR choice<>?)", (THEIRS,))}
        accepted = {}
        for name, column in self._columns.items():
            row = self._db.execute("SELECT choice FROM ask WHERE kind=? AND field=?",
                                   (model.NEW_COLUMN, name)).fetchone()
            if row[0] == THEIRS:
                accepted[name] = column
        out.columns = list(accepted.values())
        for ord_, key, cls, tie, data in self._db.execute("SELECT ord, key, cls, tie, data FROM item ORDER BY ord"):
            if data is None or tie in blocked:
                continue
            merged, _base, ours, theirs, extra, info = spool.loads(data)
            merged = spool.merged_in(merged)
            answers = chosen.get(ord_, {})
            if answers.get(core.FEATURE_ID) == NEW:       # it is a feature of its own; the old one stays as it is
                key = spool.loads(key)
                state = _as_new(theirs, {f.name for f in self.source.sent}, self.schema)
                state.a.update({n: v for n, v in extra.items() if n in accepted})
                out.adds.append((("new", key), state))
                continue
            after = core.resolve(merged, answers)
            if after is not None:
                for name in accepted:
                    if name in extra:
                        after.a[name] = extra[name]
            fid = info[1]
            key = spool.loads(key)
            if ours is None:
                if after is not None:
                    out.adds.append((key, after))
            elif after is None:
                out.dels.append((key, fid, ours))
            else:
                columns = [n for n, v in after.a.items()
                           if (n not in ours.a and not values.empty(v)) or (n in ours.a and _differs(v, ours.a[n]))]
                if columns or after.g != ours.g:
                    out.sets.append((key, fid, ours, after, columns))
        return out


def _differs(a, b):
    return type(a) is not type(b) or (a != b and a == a)


__all__ = ["Source", "Scan", "Info", "Group", "Row", "Patch", "Plan", "build", "PAGE", "State", "Question"]
