"""Columns that changed after a copy was made: added on either side, or renamed here. Pure Python.

The ticket keeps everything under the names the columns had when the copy was made. A ``Shift`` translates between
those and the names of today at the two places where the ticket is read and written, and says which columns are
followed besides the ones that were sent:

* ``after``: the column did not exist here when the copy was made. Where nothing is known of a row, both sides had
  nothing there.
* ``left``: the column existed and was not sent. Where nothing is known of a row, every difference is a question.
"""
from dataclasses import dataclass, field

from . import model, values
from .model import State

AFTER, LEFT, RENAMED, REFUSED = "after", "left", "renamed", "refused"
CERTAIN, UNSURE_RENAME = 0.8, 0.5


@dataclass
class Shift:
    renames: dict = field(default_factory=dict)     # {name now: name in the ticket}
    cmap: dict = field(default_factory=dict)        # {column of the copy: name now}
    sent: list = field(default_factory=list)        # the names now of the columns that were sent
    added: dict = field(default_factory=dict)       # {name now: AFTER | LEFT}
    new: list = field(default_factory=list)         # [copy column name] that is nowhere here
    refused: set = field(default_factory=set)       # of those, refused before
    asked: set = field(default_factory=set)         # names now mapped without certainty: never applied by itself
    records: list = field(default_factory=list)     # [(name in the ticket, copy column, name now, how)]
    notes: list = field(default_factory=list)

    def orig(self, state):
        """``state`` under the ticket's names."""
        return self._renamed(state, self.renames)

    def now(self, state):
        return self._renamed(state, {o: n for n, o in self.renames.items()})

    @staticmethod
    def _renamed(state, names):
        if state is None or not names:
            return state
        return State(state.g, {names.get(k, k): v for k, v in state.a.items()})


def _score(pairs, target):
    """(share of the sent values that the column ``target`` still holds, how many)."""
    total = same = 0
    for value, ours in pairs:
        if values.empty(value) or target.name not in ours:
            continue
        total += 1
        ok, converted = values.convert(value, target)
        same += bool(ok and values.same(converted, ours[target.name], target.kind, 1e-9))
    return (same / total if total else 0.0), same


def resolve(info_names, info_sent, cmap, copy_fields, fields, history, pairs, usable, ignored):
    """-> Shift.

    ``info_names`` / ``info_sent``: all columns and the sent columns when the copy was made. ``cmap``: {copy column:
    ticket name}. ``copy_fields``: [model.Field] of the copy now. ``fields``: {name: model.Field} of the main table
    now. ``history``: [(ticket name, copy column, name now, how)] in order. ``pairs(ticket name)``: [(value sent,
    {column: value here now})] of the sent features. ``usable(name)``: a copy column that may be added. ``ignored``:
    lower-case copy columns that are no one's."""
    out = Shift()
    renamed, added, refused = {}, {}, set()
    for orig, copy, now, how in history:
        if how == RENAMED:
            renamed[orig] = now
        elif how == REFUSED:
            refused.add(copy)
        else:
            added[copy] = (now, how)
            refused.discard(copy)
    present = {f.name: f for f in copy_fields}
    copy_of = {orig: c for c, orig in cmap.items() if c in present}
    taken = {now for now in renamed.values()} | {now for now, _h in added.values()}
    for orig in info_sent:
        now = renamed.get(orig, orig)
        if now not in fields:
            now = _find(orig, now, copy_of.get(orig), present, fields, info_names, taken, pairs, out)
        if now is None:
            if orig in copy_of:
                out.notes.append(("The column {column} of the copy is not here any more (renamed or deleted).",
                                  {"column": orig}))
            continue
        taken.add(now)
        out.sent.append(now)
        if now != orig:
            out.renames[now] = orig
            out.records.append((orig, copy_of.get(orig, orig), now, RENAMED))
        if orig in copy_of:
            out.cmap[copy_of[orig]] = now
    for f in copy_fields:
        low = f.name.lower()
        if f.name in out.cmap or low in ignored:
            continue
        if f.name in added and added[f.name][0] in fields and added[f.name][0] not in out.cmap.values():
            now, how = added[f.name]
            out.cmap[f.name], out.added[now] = now, how
            continue
        if not usable(f.name):
            continue
        same = next((n for n in fields if n.lower() == low and n not in out.cmap.values()
                     and n not in out.renames), None)
        if same is not None:
            how = LEFT if same in info_names else AFTER
            out.cmap[f.name], out.added[same] = same, how
            out.records.append((same, f.name, same, how))
            continue
        if not any(n.lower() == low for n in fields):
            out.new.append(f.name)
            if f.name in refused:
                out.refused.add(f.name)
    return out


def _find(orig, now, copy, present, fields, info_names, taken, pairs, out):
    """The column of today that was ``orig``: the same letters in another case, or the one that still holds what was
    sent. -> its name or None."""
    fresh = [f for n, f in fields.items() if n not in info_names and n not in taken]
    for f in fresh:
        if f.name.lower() in (now.lower(), orig.lower()):
            return f.name
    if copy is None or not fresh:
        return None
    sent = pairs(orig)
    scored = sorted(((_score(sent, f), f.name) for f in fresh), reverse=True)
    (share, same), best = scored[0]
    if not same:
        return None
    second = scored[1][0][0] if len(scored) > 1 else 0.0
    if not (share >= CERTAIN and second < UNSURE_RENAME):
        out.asked.add(best)
        out.notes.append(("It is not certain that the column {old} of the copy is now {new}. Its values are only "
                          "asked about.", {"old": orig, "new": best}))
    else:
        out.notes.append(("The column {old} of the copy is now {new} here.", {"old": orig, "new": best}))
    return best


__all__ = ["Shift", "resolve", "AFTER", "LEFT", "RENAMED", "REFUSED", "model"]
