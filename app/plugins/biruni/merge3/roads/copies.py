"""What the roads that bring a copy back share (Diwan, QField): the Source of the planner over one table of a
returned copy, the matching of its rows (plan 3.3, 3.4, 3.6), the lift into the main file's terms (3.5) and what
the ticket keeps afterwards (3.11). No Qt; GDAL only inside functions.

The copy is read once. Rows that changed, and rows without an identity, are put in a scratch SQLite file in the
spool folder; the rest is never kept. Main rows are read through a ``main`` object with ``get(fids)``."""
import bisect
import os
import sqlite3
import uuid

from .. import columns, core, model, plan, shape, spool, values
from ..model import State

OURS, THEIRS = model.OURS, model.THEIRS
NOT_SENT_BY_US = {"objectid", "shape_leng", "shape_length", "shape_area", "fid_1", "objectid_1", "fid"}


def label_of(state, names):
    if state is None:
        return ""
    parts = []
    for n in names:
        v = state.a.get(n)
        if not values.empty(v) and not isinstance(v, bytes):
            parts.append(str(getattr(v, "text", v))[:60])
            if len(parts) == 2:
                break
    return " · ".join(parts)


def column_refused(name, taken, extra=()):
    """True when a column of a returned copy may not be added to the main table under this name (plan 3.7)."""
    low = name.lower()
    return (not name or len(name) > 200 or any(ord(c) < 32 or ord(c) == 127 or "‪" <= c <= "‮"
                                               or "⁦" <= c <= "⁩" for c in name)
            or low.startswith(("gpkg_", "rtree_", "sqlite_", "diwan_", "biruni_")) or low in {t.lower() for t in taken}
            or low in {e.lower() for e in extra})


def _signature(g, step):
    """The shape as a set of its points, rounded: rings in any start and direction, parts in any order."""
    if g is None:
        return None
    try:
        geom = shape._read(g)
    except ValueError:
        return None
    pts = sorted((round(p[0] / step), round(p[1] / step)) for p in geom.vertices())
    kept = []
    for p in pts:                       # a ring's closing point falls away
        if not kept or kept[-1] != p:
            kept.append(p)
    return shape.family(g), len(kept), hash(tuple(kept))


class CopySource(plan.Source):
    """``spec``: dict with ``schema`` (model.Schema of the main table), ``sent`` ([model.Field] in the copy, main
    names), ``names`` (all main columns), ``tol``, ``to_main``, ``label``, ``mode``, ``main`` (get(fids) ->
    {fid: State}), ``found`` ({uid: fid} of the sent features still in the main file), ``hashes`` ({fid: digest of
    the main row}), ``entries`` ({uid: ticket.Entry}), ``image`` (uid -> State in the copy's terms), ``rows``
    (iterator of (copy_fid, uid, State with main names and new columns)), ``bad`` ({copy_fid: [(column, why)]}),
    ``folder`` (the spool folder)."""

    def __init__(self, **spec):
        self.schema, self.tol, self.to_main = spec["schema"], spec["tol"], spec.get("to_main")
        self.label, self.mode = spec.get("label", ""), spec.get("mode", "ticket")
        self.sent, self.names = list(spec["sent"]), list(spec["names"])
        self.main, self.found, self.hashes = spec["main"], spec["found"], spec["hashes"]
        self.entries, self._image_of = spec["entries"], spec["image"]
        self._rows, self.bad = spec["rows"], spec.get("bad", {})
        self.new_columns = tuple(spec.get("new_columns", ()))
        self.stable_copy = spec.get("stable_copy", False)     # the copy's row numbers are never reused
        self.shapes = spec.get("shapes", True)                # False: the copy carries values only
        self.other_datum = spec.get("other_datum", False)
        self.notes = list(spec.get("notes", ()))
        self.partial = spec.get("partial", False)
        self.valid = spec.get("valid")
        self._base_of = spec.get("base_of")
        self._who = spec.get("who")
        self._check = spec.get("check")                       # (key, theirs, row) -> [core.Problem]
        # columns that changed since the copy was made (merge3/columns.py); the ticket speaks the old names
        self.shift = spec.get("shift") or columns.Shift()
        self._added = [f.name for f in self.sent if f.name in self.shift.added]
        self._columns = [f.name for f in self.sent if f.name not in self.shift.added]
        self._orig = spec.get("orig_sent") or [self.shift.renames.get(n, n) for n in self._columns]
        self.hash_names = list(spec.get("hash_names") or self.names)
        self.refused = spec.get("refused", {})               # {new column: {uid: the value refused}}
        self.born_fid, self.twins, self.renumbered = {}, set(), False
        self.claims = {}                   # uid -> copy row in the scratch file (None: unchanged)
        self.born = {}                     # key -> scratch row
        self.ties, self.found_by, self.unsure = {}, {}, set()
        os.makedirs(spec["folder"], exist_ok=True)
        self._path = os.path.join(spec["folder"], f"scan-{uuid.uuid4().hex}.sqlite")
        self._db = sqlite3.connect(self._path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=OFF")
        self._db.execute("PRAGMA synchronous=OFF")
        self._db.execute("CREATE TABLE row (n INTEGER PRIMARY KEY, copy_fid INTEGER, g BLOB, a TEXT)")

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None
            try:
                os.remove(self._path)
            except OSError:
                pass

    # -- the scratch rows ----------------------------------------------------------------------------------------
    def _keep(self, copy_fid, state):
        return self._db.execute("INSERT INTO row (copy_fid, g, a) VALUES (?, ?, ?)",
                                (copy_fid, state.g, spool.dumps(state.a))).lastrowid

    def row(self, n):
        """(copy_fid, State) of a kept row."""
        copy_fid, g, a = self._db.execute("SELECT copy_fid, g, a FROM row WHERE n=?", (n,)).fetchone()
        return copy_fid, State(g, spool.loads(a))

    def image(self, uid, row=None, ours=None):
        found = self._image_of(uid)
        if found is None:
            return None
        found = self.shift.now(found)
        if self._added:
            found = State(found.g, dict(found.a))
            for name in self._added:
                found.a.setdefault(name, None)
        return found

    def digest(self, state):
        """Of a row of the copy, over the columns that were sent, as the ticket keeps it."""
        return values.digest(self.shift.orig(state), self._orig)

    def ours_hash(self, state):
        """Of a row of the main file, over the columns it had when the copy was made."""
        return values.digest(self.shift.orig(state), self.hash_names)

    # -- which rows are which -------------------------------------------------------------------------------------
    def _unchanged(self, uid, copy_fid, state):
        e = self.entries[uid]
        if not (self.digest(state) == e.digest and copy_fid not in self.bad
                and all(values.empty(state.a.get(f.name)) for f in self.new_columns)):
            return False
        if not self._added:
            return True
        was = self.image(uid)
        return all(values.canon(state.a.get(n)) == values.canon(was.a.get(n) if was else None) for n in self._added)

    def _moved_number(self, uid, copy_fid):
        """The row that carries this id is not the row that was sent with it."""
        was = self.entries[uid].copy_fid
        return self.stable_copy and not self.renumbered and was is not None and was != copy_fid

    def _step(self):
        return max(self.tol.xy * 4, 1e-9)

    def scan(self, feedback=None):
        loose, extra = [], {}                  # loose: (scratch n, copy_fid); extra: uid -> more rows with that id
        first_fid = {}
        if self.stable_copy:        # a feature born in the copy keeps its row, whatever id it was pasted with
            self.born_fid = {e.copy_fid: u for u, e in self.entries.items() if e.born and e.copy_fid is not None}
        seen_rows = moved_rows = 0
        for count, (copy_fid, uid, state) in enumerate(self._rows):
            if not count % 2000 and feedback is not None and feedback.isCanceled():
                from .. import Cancelled

                raise Cancelled("cancelled")
            if self.born_fid.get(copy_fid, uid) != uid:
                uid = None
            if uid in self.entries and not uid.startswith("~") and self.entries[uid].copy_fid is not None:
                seen_rows += 1
                moved_rows += self.entries[uid].copy_fid != copy_fid
            if uid is None or uid not in self.entries or uid.startswith("~"):
                loose.append((self._keep(copy_fid, state), copy_fid))
                continue
            n = None if self._unchanged(uid, copy_fid, state) else self._keep(copy_fid, state)
            if uid in self.claims:
                extra.setdefault(uid, []).append((self._keep(copy_fid, state) if n is None else n, copy_fid))
            else:
                self.claims[uid] = n
                first_fid[uid] = copy_fid
        # a program that writes the whole table again numbers every row anew: the numbers then say nothing
        self.renumbered = moved_rows >= 3 and moved_rows * 2 > seen_rows
        self._divide(extra, loose, first_fid)
        born = self._match(loose) if loose else []
        self._joined()
        self._twins(first_fid)
        out = plan.Scan()
        for uid, n in self.claims.items():
            if (n is not None or uid in self.ties or uid in self.found_by) and not uid.startswith("~"):
                out.theirs.add(uid)
        for i, (n, tie, unsure) in enumerate(born):
            key = ("born", i)
            self.born[key] = n
            out.added.add(key)
            if tie:
                self.ties[key] = tie
            if unsure:
                self.unsure.add(key)
        for uid, e in self.entries.items():
            if uid.startswith("~"):
                continue
            if uid not in self.claims:
                out.missing.add(uid)
            fid = self.found.get(uid)
            if fid is None or self.hashes.get(fid) != e.main_hash:
                out.ours.add(uid)
        out.same = sum(1 for u in self.claims if u not in out.theirs and u not in out.ours and not u.startswith("~"))
        sent = sum(1 for u in self.entries if not u.startswith("~"))
        if out.missing and len(out.missing) > 0.2 * sent:
            self.partial = True
        self._db.commit()
        return out

    def _twins(self, first_fid):
        """One row carries the id, under another row number, and it is not as it was sent: cut and pasted, or a
        pasted copy whose original is gone. Which of the two cannot be known."""
        for uid, copy_fid in first_fid.items():
            n = self.claims.get(uid)
            if n is not None and uid not in self.ties and not uid.startswith("~") \
                    and self._moved_number(uid, self.row(n)[0]):
                self.twins.add(uid)

    def _divide(self, extra, loose, first_fid):
        """Several rows carry one id: the row equal to the image stays that feature, else the largest (3.6)."""
        for uid, more in extra.items():
            first = self.claims[uid]
            image = self.image(uid)
            rows, kept = [], []
            if first is None:
                rows.append(State(image.g, dict(image.a)))
                kept.append(self._keep(first_fid[uid], rows[0]))
            else:
                rows.append(self.row(first)[1])
                kept.append(first)
            for n, _fid in more:
                rows.append(self.row(n)[1])
                kept.append(n)
            fids = [self.row(n)[0] for n in kept]
            divided = (image is not None and image.g is not None and self.shapes and all(r.g is not None for r in rows)
                       and core.adds_up(image.g, [r.g for r in rows]))
            own = next((k for k, f in enumerate(fids) if not self._moved_number(uid, f)), None) \
                if self.stable_copy and not self.renumbered and self.entries[uid].copy_fid is not None else None
            equal = [k for k, r in enumerate(rows) if self.digest(r) == self.entries[uid].digest]
            unsure = False
            if own is not None:
                i = own                                   # the id stays with the row it was sent on
            elif divided:
                i = core.keeper(rows, image, self._columns)
            elif equal and (self.stable_copy or 0 in equal):
                i = equal[0]                              # in a file without numbers the first row is the old one
            else:
                i = 0 if not self.stable_copy else core.keeper(rows, image, self._columns)
                unsure = True
            self.claims[uid] = None if not unsure and self._unchanged(uid, fids[i], rows[i]) else kept[i]
            tie = ""
            if divided:
                tie = self.ties[uid] = f"split:{uid}"
                self.claims[uid] = kept[i]
            elif unsure:
                self.twins.add(uid)
            for k, n in enumerate(kept):
                if k != i:
                    loose.append((n, fids[k], tie))

    def _match(self, loose):
        """Rows without a usable id (3.4). -> [(scratch n, tie, not certain)] of the new ones."""
        free = [u for u in self.entries if u not in self.claims]
        by_fid = {self.entries[u].copy_fid: u for u in free if self.entries[u].born} if self.stable_copy else {}
        by_digest = {}
        for u in free:
            by_digest.setdefault(self.entries[u].digest, []).append(u)
        born, left = [], []
        for item in loose:
            n, copy_fid = item[0], item[1]
            tie = item[2] if len(item) > 2 else ""
            if tie:                                       # a part of a division: new, never matched
                born.append((n, tie, False))
                continue
            state = self.row(n)[1]
            uid = by_fid.get(copy_fid) if copy_fid is not None else None
            if uid is None or uid in self.claims:
                found = by_digest.get(values.digest(state, self._columns), [])
                while found and found[0] in self.claims:
                    found.pop(0)
                uid = found.pop(0) if found else None
            if uid is None:
                left.append((n, copy_fid, state))
                continue
            changed = not self._unchanged(uid, copy_fid, state)
            if uid.startswith("~"):
                self.claims[uid] = None
                if changed:
                    born.append((n, "", False))
            else:
                self.claims[uid] = n if changed else None
        for how in ("shape", "values"):
            if not left:
                break
            left = self._by(how, left)
        free_values = None
        for n, _fid, state in left:
            unsure = False
            if free_values is None:
                free_values = self._free_index()
            shapes, vals = free_values
            sig = _signature(state.g, self._step()) if self.shapes else None
            if (sig is not None and len(shapes.get(sig, ())) > 0) or len(vals.get(self._values_key(state), ())) > 0:
                unsure = True                             # looks like several: a question, never a guess
                self.partial = True
            born.append((n, "", unsure))
        return born

    def _values_key(self, state):
        kept = [(n, values.canon(state.a.get(n))) for n in self._columns]
        if all(v is None for _n, v in kept):
            return None
        return values.digest(State(None, {n: state.a.get(n) for n in self._columns}), self._columns)

    def _free_index(self):
        shapes, vals = {}, {}
        for u, e in self.entries.items():
            if u in self.claims or u.startswith("~"):
                continue
            image = self.image(u)
            if image is None:
                continue
            if self.shapes and image.g is not None:
                shapes.setdefault(_signature(image.g, self._step()), []).append(u)
            key = self._values_key(image)
            if key is not None:
                vals.setdefault(key, []).append(u)
        return shapes, vals

    def _by(self, how, left):
        """Rule 3 (same shape) or 4 (same values): one candidate on each side, else nothing."""
        shapes, vals = self._free_index()
        index = shapes if how == "shape" else vals
        keys, mine = [], {}
        for n, fid, state in left:
            key = (_signature(state.g, self._step()) if self.shapes else None) if how == "shape" \
                else self._values_key(state)
            keys.append(key)
            if key is not None:
                mine[key] = mine.get(key, 0) + 1
        rest = []
        for (n, fid, state), key in zip(left, keys):
            found = index.get(key, ()) if key is not None else ()
            if len(found) == 1 and mine.get(key) == 1 and found[0] not in self.claims:
                uid = found[0]
                self.claims[uid] = n
                self.found_by[uid] = how
                self.partial = True
            else:
                rest.append((n, fid, state))
        return rest

    def _joined(self):
        """One sent feature grew by what another, now gone, had: taken together or not at all (3.6)."""
        if not self.shapes:
            return
        gone = []
        for u in self.entries:
            if u not in self.claims and not u.startswith("~"):
                image = self.image(u)
                if image is not None and image.g is not None:
                    size = _area(image.g)
                    if size > 0:
                        gone.append((size, u, _box(image.g)))
        if not gone:
            return
        gone.sort(key=lambda t: t[0])
        sizes = [t[0] for t in gone]
        for uid, n in self.claims.items():
            if n is None or uid.startswith("~") or uid in self.ties:
                continue
            image, row = self.image(uid), self.row(n)[1]
            if image is None or image.g is None or row.g is None:
                continue
            new = _area(row.g)
            grew = new - _area(image.g)
            if grew <= 0:
                continue
            slack = 0.001 * new
            lo, hi = bisect.bisect_left(sizes, grew - slack), bisect.bisect_right(sizes, grew + slack)
            box = _box(row.g)
            near = [gone[i] for i in range(lo, hi) if _touches(box, gone[i][2])]
            if len(near) == 1 and near[0][1] not in self.ties:
                self.ties[uid] = self.ties[near[0][1]] = f"join:{uid}"

    # -- the three states -----------------------------------------------------------------------------------------
    def _base(self, uid, entry, ours):
        base = None
        if ours is not None and self.ours_hash(ours) == entry.main_hash:
            base = ours.copy()
        elif entry.base is not None:
            base = self.shift.now(entry.base).copy()
        elif self._base_of is not None:
            base = self.shift.now(self._base_of(uid, entry))
        if base is None:
            image = self.image(uid)
            if image is None:
                return None
            base = core.lift(None, image, None, self.sent, self.to_main, self.tol).state
        if self._added or self.shift.asked:
            raw = self.shift.now(self._image_of(uid))
            known = {} if raw is None else raw.a
            for f in self.sent:
                name = f.name
                if name in self._added:       # what was last agreed there, not what the file holds now
                    if name in known:
                        ok, v = values.convert(known[name], f)
                        base.a[name] = v if ok else None
                    elif self.shift.added[name] == columns.AFTER:
                        base.a[name] = None
                    else:
                        base.a.pop(name, None)
                elif name in self.shift.asked:
                    base.a.pop(name, None)
        return base

    def _clean(self, copy_fid, row, image):
        """A value that could not be read is left as it was and asked about."""
        problems = []
        for name, why in self.bad.get(copy_fid, ()):
            if not name:
                row.g = None if image is None else image.g
                problems.append(core.Problem(model.UNREADABLE, "", None, why, (OURS,), why))
            else:
                if image is not None and name in image.a:
                    row.a[name] = image.a[name]
                else:
                    row.a.pop(name, None)
                if any(f.name == name for f in self.sent):
                    problems.append(core.Problem(model.UNREADABLE, name, None, why, (OURS,), why))
        return problems

    def _lift(self, key, image, row, base, copy_fid):
        problems = self._clean(copy_fid, row, image)
        if not self.shapes:
            row.g = None if image is None else image.g
        elif self.other_datum:
            if image is None and row.g is not None:
                problems.append(core.Problem(model.OTHER_SYSTEM, "", None, None, (OURS,)))
                row.g = None
            elif image is not None:
                row.g = image.g
        got = core.lift(image, row, base, self.sent, self.to_main, self.tol)
        theirs = got.state
        if not self.shapes and base is not None:
            theirs.g = base.g
        for f in self.new_columns:
            if f.name in row.a:
                theirs.a[f.name] = row.a[f.name]
        problems = list(got.problems) + problems
        if self._check is not None:
            problems += self._check(key, theirs, row)
        return theirs, problems, got.moved, got.lost

    def states(self, keys):
        fids = [self.found[k] for k in keys if isinstance(k, str) and self.found.get(k) is not None]
        now = self.main.get(fids) if fids else {}
        out = {}
        for key in keys:
            if not isinstance(key, str):
                out[key] = self._states_born(key)
                continue
            entry = self.entries[key]
            fid = self.found.get(key)
            ours = now.get(fid) if fid is not None else None
            base = self._base(key, entry, ours)
            theirs, problems, moved = None, [], 0.0
            if key in self.claims:
                n = self.claims[key]
                image = self.image(key)
                if n is None:
                    copy_fid, row = entry.copy_fid, State(image.g, dict(image.a))
                else:
                    copy_fid, row = self.row(n)
                if base is None:
                    base = State(None, {})
                theirs, problems, moved, _lost = self._lift(key, image, row, base, copy_fid)
                if key in self.ties and key.startswith("") and self.ties[key].startswith("split:") \
                        and ours is not None and self.ours_hash(ours) != entry.main_hash \
                        and ours.g != base.g and theirs.g != ours.g:
                    problems.append(core.Problem(model.UNSURE, "", theirs.g, theirs.g, (OURS, THEIRS),
                                                 "divided in the copy and changed here"))
            who, when, hint = self._who(key) if self._who is not None else ("", "", "")
            out[key] = (base, ours, theirs, plan.Info(
                label=label_of(ours or theirs or base, self.names), fid=fid, who=who, when=when, hint=hint,
                found_by="twin" if key in self.twins else self.found_by.get(key, ""), problems=tuple(problems),
                tie=self.ties.get(key, ""), moved=moved))
        return out

    def _states_born(self, key):
        copy_fid, row = self.row(self.born[key])
        theirs, problems, moved, _lost = self._lift(key, None, row, None, copy_fid)
        if key in self.unsure:
            first = next((f.name for f in self.sent if not values.empty(theirs.a.get(f.name))), "")
            field, value = ("", theirs.g) if theirs.g is not None else (first, theirs.a.get(first))
            problems.append(core.Problem(model.UNSURE, field, value, value, (OURS, THEIRS),
                                         "it looks like more than one feature"))
        return None, None, theirs, plan.Info(label=label_of(theirs, self.names), problems=tuple(problems),
                                             tie=self.ties.get(key, ""), moved=moved)

    # -- after a run ---------------------------------------------------------------------------------------------
    def came_back_changed(self):
        """The sent rows that are gone or differ from what was last known. Only they are kept in the ticket: a row
        that came back as it was still compares equal to what is there, so a large copy adds little per return."""
        return [u for u in self.entries if not u.startswith("~")
                and (u not in self.claims or self.claims[u] is not None)]

    def _copied(self, holds):
        """The columns of the copy whose values are remembered: what was sent and followed, and the new columns that
        were taken or refused. A column still waiting is not remembered, so it is offered again."""
        kept = holds.columns | (self.shift.refused - holds.open_columns)     # a refusal is not forgotten
        return {f.name for f in self.sent} | {f.name for f in self.new_columns if f.name in kept}

    def _row_of(self, n, copied):
        copy_fid, row = self.row(n)
        return copy_fid, State(row.g, {k: v for k, v in row.a.items() if k in copied})

    def _agreed(self, theirs, after, copied):
        """What a row is in the main file's terms: the copy's values, and the file's for what was not sent."""
        a = {k: v for k, v in (after.a if after else {}).items() if k not in copied}
        a.update({k: v for k, v in theirs.a.items() if k in set(self.names)})
        return State(theirs.g, a)

    def ticket_row(self, key, copied=None):
        """(copy row number, the row in the copy's terms, the row in the main file's terms) of one feature, under
        today's names; None when the copy does not have it."""
        copied = copied or ({f.name for f in self.sent} | {f.name for f in self.new_columns})
        if isinstance(key, str):
            if key not in self.claims:
                return None
            n = self.claims[key]
            theirs = self.states([key])[key][2]
            if n is None:
                image = self.image(key)
                return self.entries[key].copy_fid, image, theirs
        else:
            n = self.born[key]
            theirs = self._states_born(key)[2]
        copy_fid, image = self._row_of(n, copied)
        return copy_fid, image, self._agreed(theirs, None, copied)

    def seen(self, table_n, born_ids, after_rows, holds=None):
        """What the ticket keeps, under the ticket's names. ``born_ids``: {key: (uid, main fid)} of the rows that
        were added; ``after_rows``: {uid: State of the main row after writing} for the unsent columns. ``holds``
        (merge3.waiting.Holds): what still waits for an answer is **not** remembered, so that the next return of the
        copy asks again."""
        from .. import waiting

        holds = holds or waiting.Holds()
        out = []
        copied = self._copied(holds)
        back = self.shift.orig
        keys = self.came_back_changed()
        states = {}
        for at in range(0, len(keys), plan.PAGE):
            states.update(self.states(keys[at:at + plan.PAGE]))
        for uid in keys:
            waits = holds.keys.get(uid)
            if waits == waiting.ALL:
                continue
            if uid not in self.claims or uid in holds.renewed:
                out.append((table_n, uid, None, None, True, self.entries[uid].born, None, None))
                continue
            copy_fid, image = self._row_of(self.claims[uid], copied)
            base, _ours, theirs, _info = states[uid]
            agreed = self._agreed(theirs, after_rows.get(uid), copied)
            if waits:                        # the fields that wait stay as they were last agreed
                was = self.image(uid)
                for name in waits:
                    if not name:
                        image.g = None if was is None else was.g
                        agreed.g = None if base is None else base.g
                        continue
                    for state, old in ((image, was), (agreed, base)):
                        if old is not None and name in old.a:
                            state.a[name] = old.a[name]
                        else:
                            state.a.pop(name, None)
            if uid in holds.declined:        # the whole feature was turned down, its values in new columns with it
                image = self._row_of(self.claims[uid], copied | {f.name for f in self.new_columns})[1]
            elif self.found.get(uid) is None:  # deleted here: there was no cell for a column taken or refused
                was = self.image(uid)
                # what was agreed before stays agreed
                for name in holds.columns | self.shift.refused | {f.name for f in self.new_columns}:
                    if uid in born_ids and name in holds.taken_columns:
                        continue                      # restored together with the column: the cell is written
                    for state, old in ((image, was), (agreed, base)):
                        if old is not None and name in old.a:
                            state.a[name] = old.a[name]
                        else:
                            state.a.pop(name, None)
            if uid in holds.turned_down:     # "not this one": asked again if it changes
                copy_fid = self.entries[uid].copy_fid
            out.append((table_n, uid, self.found.get(uid), copy_fid, False, self.entries[uid].born, back(image),
                        back(agreed)))
        born = [(key, n) for key, n in self.born.items()]
        born += [(("new", uid), self.claims[uid]) for uid in holds.renewed]
        for key, n in born:
            if holds.keys.get(key):
                continue
            copy_fid, image = self._row_of(n, copied)
            if key in born_ids:                   # uid None: the caller fills it in once the row is saved
                uid, fid = born_ids[key]
                theirs = states[key[1]][2] if key[0] == "new" else self._states_born(key)[2]
                out.append((table_n, ("pending", key) if uid is None else uid, fid, copy_fid, False, True,
                            back(image), back(self._agreed(theirs, after_rows.get(uid), copied))))
            elif key[0] != "new":
                out.append((table_n, f"~{uuid.uuid4().hex}", None, copy_fid, False, True, back(image), None))
        return out


def _area(g):
    try:
        return shape.measure(g) if shape.family(g) == "polygon" else 0.0
    except ValueError:
        return 0.0


def _box(g):
    pts = list(shape._read(g).vertices())
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), max(xs), min(ys), max(ys)


def _touches(a, b):
    slack = 1e-6 * max(a[1] - a[0], a[3] - a[2], 1e-9)
    return a[0] <= b[1] + slack and b[0] <= a[1] + slack and a[2] <= b[3] + slack and b[2] <= a[3] + slack
