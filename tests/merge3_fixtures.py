"""For the tests of merge3 and of the lanes that stand on it: a Source held in memory, and small shape makers.

``MemorySource(schema, base, ours, copy)``: ``base`` {key: State} = what was sent, in the main file's terms;
``ours`` {key: State} = the main file now; ``copy`` = [(uid or None, State)] = the copy now, in its own terms;
``image`` {key: State} = the copy as a reader saw it when it was written (default: ``base``). Matching is by id,
then by equal content (plan 3.4 rules 1, 2 and 5 only); a repeated id is a division (3.6)."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))

from biruni.merge3 import core, model, plan, shape, values, wkb  # noqa: E402

State = model.State


def pt(*c):
    return wkb.write(wkb.Geom(1, len(c) > 2, len(c) > 3, pts=[tuple(map(float, c))]))


def line(pts):
    z = len(pts[0]) > 2
    return wkb.write(wkb.Geom(2, z, len(pts[0]) > 3, pts=[tuple(map(float, p)) for p in pts]))


def _closed(r):
    r = [tuple(map(float, p)) for p in r]
    return r + r[:1] if r[0] != r[-1] else r


def polygon(*rings):
    z = len(rings[0][0]) > 2
    return wkb.write(wkb.Geom(3, z, len(rings[0][0]) > 3, rings=[_closed(r) for r in rings]))


def multi(*polys):
    gs = [wkb.read(p) for p in polys]
    return wkb.write(wkb.Geom(6, gs[0].z, gs[0].m, kids=gs))


def square(x, y, side=10.0, z=None):
    c = [(x, y), (x + side, y), (x + side, y + side), (x, y + side)]
    return polygon(c if z is None else [p + (z,) for p in c])


def schema(*fields, geom="polygon", z=False, m=False, multi=True):
    return model.Schema([f if isinstance(f, model.Field) else model.Field(*f) for f in fields], geom, z, m, "", multi)


class MemorySource(plan.Source):
    def __init__(self, schema_, base, ours, copy, image=None, tol=None, partial=None, to_main=None,
                 new_columns=(), mode="ticket", info=None, label="test"):
        self.schema, self.base, self.ours, self.copy = schema_, base, ours, list(copy)
        self.image = image if image is not None else {k: s.copy() for k, s in base.items()}
        self.tol = tol or model.Tol(1e-9)
        self.partial_given, self.to_main = partial, to_main
        self.new_columns, self.mode, self.label = tuple(new_columns), mode, label
        self.extra_info = info or {}
        self.rows, self.ties, self.found = {}, {}, {}

    def _names(self):
        return [f.name for f in self.schema.fields] + [f.name for f in self.new_columns]

    def scan(self, feedback=None):
        names = self._names()
        claims, loose = {}, []
        for uid, state in self.copy:
            if uid is not None and uid in self.image:
                claims.setdefault(uid, []).append(state)
            else:
                loose.append((state, ""))
        self.rows, self.ties, self.found = {}, {}, {}
        for key, rows in claims.items():
            i = core.keeper(rows, self.image[key], names) if len(rows) > 1 else 0
            self.rows[key] = rows[i]
            if len(rows) > 1:
                tie = ""
                if core.adds_up(self.image[key].g, [r.g for r in rows]):
                    tie = self.ties[key] = f"split:{key}"
                loose += [(r, tie) for n, r in enumerate(rows) if n != i]
        unclaimed = {}
        for key, state in sorted(self.image.items(), key=lambda kv: plan._order(kv[0])):
            if key not in self.rows:
                unclaimed.setdefault(values.digest(state, names), []).append(key)
        for state, tie in sorted(loose, key=lambda r: (values.digest(r[0], names), r[1])):
            same_as = unclaimed.get(values.digest(state, names))
            key = same_as.pop(0) if same_as else self._born(state, names)
            self.rows[key] = state
            if tie:
                self.ties[key] = tie

        out = plan.Scan()
        for key, state in self.rows.items():
            if key not in self.image:
                out.added.add(key)
            elif values.digest(state, names) != values.digest(self.image[key], names) or key in self.ties:
                out.theirs.add(key)
        out.missing = {k for k in self.image if k not in self.rows}
        for key in set(self.base) | set(self.ours):
            a, b = self.base.get(key), self.ours.get(key)
            if a is None or b is None or values.digest(a, names) != values.digest(b, names):
                out.ours.add(key)
        out.same = len(set(self.image) - out.theirs - out.ours - out.missing)
        return out

    def _born(self, state, names):
        digest = values.digest(state, names).hex()
        n = 0
        while ("born", digest, n) in self.rows:
            n += 1
        return "born", digest, n

    def states(self, keys):
        out = {}
        sent = list(self.schema.fields) + list(self.new_columns)
        for key in keys:
            base, ours = self.base.get(key), self.ours.get(key)
            row = self.rows.get(key)
            problems, theirs, moved = (), None, 0.0
            if row is not None:
                if self.mode == "two-sided":
                    base = None
                    got = core.lift(ours, row, ours, sent, self.to_main, self.tol) if ours is not None else \
                        core.lift(None, row, None, sent, self.to_main, self.tol)
                else:
                    got = core.lift(self.image.get(key), row, base, sent, self.to_main, self.tol)
                theirs, problems, moved = got.state, tuple(got.problems), got.moved
                for f in self.new_columns:
                    if f.name in row.a:
                        theirs.a[f.name] = row.a[f.name]
            info = dict(label=str(key), fid=key, problems=problems, tie=self.ties.get(key, ""), moved=moved)
            info.update(self.extra_info.get(key, {}))
            out[key] = (None if self.mode == "two-sided" else base, ours, theirs, plan.Info(**info))
        return out

    @property
    def partial(self):
        if self.partial_given is not None:
            return self.partial_given
        missing = sum(1 for k in self.image if k not in self.rows)
        return missing > 0.2 * len(self.image)


def apply(ours, patch):
    """``ours`` with the patch written into it (the memory's writer)."""
    out = {k: s.copy() for k, s in ours.items()}
    for key, _fid, _before, after, columns in patch.sets:
        now = out[key]
        now.g = after.g
        for name in columns:
            now.a[name] = after.a[name]
    for key, after in patch.adds:
        out[key] = after.copy()
    for key, _fid, _before in patch.dels:
        del out[key]
    return out


def seen_after(source):
    """What the ticket keeps after a run (plan 3.11): what the copy holds now, and what that means in main
    terms. -> (base, image) for the next return of the same copy."""
    base = {k: s.copy() for k, s in source.base.items() if k in source.rows}
    image = {k: s.copy() for k, s in source.image.items() if k in source.rows}
    if source.rows:
        for key, (b, _ours, theirs, _info) in source.states(sorted(source.rows, key=plan._order)).items():
            base[key], image[key] = theirs.copy(), source.rows[key].copy()
    return base, image


__all__ = ["State", "MemorySource", "apply", "seen_after", "pt", "line", "polygon", "multi", "square", "schema",
           "shape", "struct"]
