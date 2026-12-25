"""The rule of one feature (plan section 3.1) and the lift of a copy into the main file's terms (3.5). Pure
Python.

Comparison here is exact (empty and NULL are one value when a schema says what the column is): tolerances belong
to ``lift``, which puts the base value itself wherever the copy did not really change it."""
import math
from dataclasses import dataclass, field

from . import model, shape, values
from .model import ASK, BOTH_SAME, JOINED, LATER, OURS, SAME, THEIRS, Change, Merged, Question, State

SHAPE_ID, FEATURE_ID = "shape", "feature"
BOTH = (OURS, THEIRS)


def field_id(name):
    return "f:" + name


def _equal(schema, name, a, b):
    if schema is None:
        return a == b or (a != a and b != b)
    f = schema.field(name)
    return values.same(a, b, f.kind if f else model.TEXT, 0)


def _pattern(ours, theirs):
    return "ours-empty" if values.empty(ours) else "theirs-empty" if values.empty(theirs) else "both"


def question(kind, name="", base=None, ours=None, theirs=None, choices=BOTH, note="", corners=(), qid=None,
             pattern=None):
    """A Question with the id and the "like this" key every road uses."""
    if qid is None:
        qid = field_id(name) if name else SHAPE_ID
    if pattern is None:
        pattern = _pattern(ours, theirs) if name else ""
    return Question(qid, kind, name, base, ours, theirs, tuple(choices), f"{kind}|{name}|{pattern}", "", note,
                    tuple(corners))


# ---- numbers in the room's rules (team/rules.py:decide_field, ported) -----------------------------------------------
def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(v) if "." in str(v) else int(v)
    except (TypeError, ValueError):
        return None


def decide_field(rule, base, mine, theirs, mine_rank=99, theirs_rank=99):
    """(value, conflict?) for a field both sides changed, in the room's words: ``mine`` arrives, ``theirs`` is
    what is there."""
    if rule == "last":
        return mine, False
    if rule == "authority":
        return (mine, False) if mine_rank <= theirs_rank else (theirs, False)
    if rule in ("max", "min", "sum"):
        m, t = _num(mine), _num(theirs)
        if m is not None and t is not None:
            if rule == "max":
                return (mine if m >= t else theirs), False
            if rule == "min":
                return (mine if m <= t else theirs), False
            b = _num(base)
            if b is not None:
                s = b + (m - b) + (t - b)
                return (int(s) if isinstance(s, float) and s.is_integer() and isinstance(m, int) else s), False
    return theirs, True


# ---- one feature ---------------------------------------------------------------------------------------------------
def _same_state(schema, x, y):
    """Nothing differs: the shape bytes, every column both carry, and any other column is empty."""
    if x.g != y.g:
        return False
    for name, v in x.a.items():
        if name in y.a:
            if not _equal(schema, name, v, y.a[name]):
                return False
        elif not values.empty(v):
            return False
    return all(name in x.a or values.empty(v) for name, v in y.a.items())


def _refused(schema, name, value):
    """The choices left when the column will not take ``value``, or None when it does."""
    f = schema.field(name) if schema else None
    if f is None or values.allowed(value, f):
        return None
    return (OURS,) if value is None else BOTH


def _too_many_parts(schema, g):
    return schema is not None and not schema.multi and shape.part_count(g) > 1


def _add(theirs, schema):
    questions = []
    if schema is not None:
        g, said = theirs.g, False
        if schema.geom != model.NONE and theirs.g is not None:
            try:
                g, said = shape.fit_dims(theirs.g, schema.z, schema.m)
            except ValueError:
                questions.append(question(model.UNREADABLE, "", None, None, theirs.g, (OURS,)))
        if said:
            questions.append(question(model.HEIGHTS, "", None, None, g, note="new feature", pattern="new"))
        if g != theirs.g:
            theirs = State(g, theirs.a)
        for name, v in theirs.a.items():
            choices = _refused(schema, name, v)
            if choices:
                questions.append(question(model.NOT_ALLOWED, name, None, None, v, choices))
        if _too_many_parts(schema, theirs.g):
            questions.append(question(model.PARTS, "", None, None, theirs.g, (OURS,)))
    if questions:       # held: the feature is added only when every question is answered "take the copy's"
        return Merged(ASK, None, [], questions, theirs.copy())
    return Merged(THEIRS, theirs.copy(), [Change(model.ADD, "", None, theirs)])


def merge_feature(base, ours, theirs, schema=None, rules=None, ranks=(99, 99), valid=None):
    """Merge one feature; a State is None where the feature is not there. ``schema``: a model.Schema (None: the
    rooms' plain equality, and a column that ``ours`` lacks is skipped). ``rules``: {column: rule} of a room's
    signed rules; ``ranks``: (ours, theirs). ``valid(wkb)``: the engine's validity test for joined polygons."""
    if theirs is None:
        if ours is None:
            return Merged(BOTH_SAME if base is not None else SAME, None)
        if base is None:
            return Merged(OURS, ours.copy())
        if _same_state(schema, ours, base):
            return Merged(THEIRS, None, [Change(model.DELETE, "", ours, None)])
        q = question(model.GONE_THERE, "", base, ours, None, qid=FEATURE_ID)
        return Merged(ASK, ours.copy(), [], [q])
    if ours is None:
        if base is None:
            return _add(theirs, schema)
        if _same_state(schema, theirs, base):
            return Merged(OURS, None)
        q = question(model.GONE_HERE, "", base, None, theirs, qid=FEATURE_ID)
        return Merged(ASK, None, [], [q])

    state, taken, questions = ours.copy(), [], []
    two_sided = base is None
    ba = {} if two_sided else base.a
    ours_changed = theirs_changed = differ = False

    for name, t in theirs.a.items():
        known = name in ba
        b = ba.get(name)
        if name not in ours.a:
            if schema is not None and schema.field(name) is None and not values.empty(t) \
                    and not (known and _equal(schema, name, t, b)):
                questions.append(question(model.UNREADABLE, name, b, None, t, (OURS,), "column gone"))
            continue
        o = ours.a[name]
        if two_sided or (schema is not None and not known):
            if not _equal(schema, name, o, t):
                questions.append(question(model.NO_BASE, name, None, o, t,
                                          BOTH if not _refused(schema, name, t) else (OURS,)))
            continue
        oc, tc = not _equal(schema, name, o, b), not _equal(schema, name, t, b)
        ours_changed |= oc
        theirs_changed |= tc
        if not tc or _equal(schema, name, t, o):
            continue
        differ = True
        rule = rules.get(name, "keep") if rules else "keep"
        if not oc:
            if rule == "ask":
                questions.append(question(model.FIELD, name, b, o, t, note="ask"))
                continue
            v = t
        else:
            v, conflict = decide_field(rule, b, t, o, ranks[1], ranks[0])
            if conflict:
                questions.append(question(model.FIELD, name, b, o, t,
                                          BOTH if not _refused(schema, name, t) else (OURS,)))
                continue
        choices = _refused(schema, name, v)
        if choices:
            questions.append(question(model.NOT_ALLOWED, name, b, o, v, choices))
            continue
        if not _equal(schema, name, v, o):
            state.a[name] = v
            taken.append(Change(model.FIELD_CHANGE, name, o, v))
    for name, o in ours.a.items():
        if name not in theirs.a and name in ba and not _equal(schema, name, o, ba[name]):
            ours_changed = True

    o, t = ours.g, theirs.g
    if two_sided:
        if o != t:
            choices = (OURS,) if _too_many_parts(schema, t) else BOTH
            questions.append(question(model.NO_BASE, "", None, o, t, choices))
    else:
        b = base.g
        ours_changed |= o != b
        theirs_changed |= t != b
        if t != b and t != o:
            differ = True
            joined = shape.merge(b, o, t, valid)
            if _too_many_parts(schema, joined.wkb if joined.ok else t):
                questions.append(question(model.PARTS, "", b, o, t, (OURS,)))
            else:
                state.g = joined.wkb
                if joined.wkb != o:
                    taken.append(Change(model.SHAPE_CHANGE, "", o, joined.wkb))
                if not joined.ok:
                    questions.append(_shape_question(b, o, t, joined, valid))

    if questions:
        status = ASK
    elif two_sided or not (ours_changed or theirs_changed):
        status = SAME
    elif not ours_changed:
        status = THEIRS
    elif not theirs_changed:
        status = OURS
    else:
        status = JOINED if differ else BOTH_SAME
    return Merged(status, state, taken, questions)


def _shape_question(b, o, t, joined, valid):
    if joined.corners and shape.family(o) != "point":
        other = shape.merge(b, t, o, valid)
        if other.why == "corners":       # both choices keep the other points of both sides
            return question(model.CORNERS, "", b, joined.wkb, other.wkb, corners=joined.corners,
                            pattern="corners")
    kind = model.ARCS if joined.why == "curves" else model.SHAPE
    return question(kind, "", b, o, t, note=joined.why, corners=joined.corners, pattern="whole")


def resolve(merged, answers):
    """The state after the user's choices ({question id: choice}); LATER or missing: the main file's stays."""
    if merged.held is not None:
        yes = all(answers.get(q.id) == THEIRS and THEIRS in q.choices for q in merged.questions)
        return merged.held.copy() if yes else None
    state = None if merged.state is None else merged.state.copy()
    for q in merged.questions:
        choice = answers.get(q.id)
        if choice == LATER or choice not in q.choices or q.choices == (OURS,):
            continue                      # "keep" is what the state already holds
        value = q.ours if choice == OURS else q.theirs
        if q.id == FEATURE_ID:
            state = None if value is None else value.copy()
        elif state is None:
            continue
        elif not q.field:
            state.g = value
        else:
            state.a[q.field] = value
    return state


def undo(before, after, now, schema=None):
    """Take a run back: the same rule with base = the state after it, theirs = the state before it."""
    if schema is not None:          # what was there before is put back even if a list has changed since
        schema = model.Schema([model.Field(f.name, f.kind) for f in schema.fields], schema.geom, schema.z,
                              schema.m, schema.crs)
    return merge_feature(after, now, before, schema)


# ---- the copy in the main file's terms ------------------------------------------------------------------------------
@dataclass
class Problem:
    kind: str                     # a question kind
    field: str = ""               # "" for the shape
    value: object = None          # what "take the copy's" would put there (converted)
    raw: object = None            # what the copy holds, to show
    choices: tuple = BOTH
    note: str = ""


@dataclass
class Lifted:
    state: object                 # theirs in main terms, without anything that is a problem (None: not there)
    fields: list = field(default_factory=list)      # columns the copy changed
    shape: bool = False
    problems: list = field(default_factory=list)    # [Problem]
    lost: list = field(default_factory=list)        # columns that were sent and are not in the copy
    moved: float = 0.0


def lift(image, theirs, base, fields, to_main, tol, convert=values.convert):
    """``theirs`` in the main file's terms. ``image`` = the copy as a reader saw it when it was written, ``theirs``
    = the copy now (both in the copy's system, columns under their main names), ``base`` = the main file then.
    Where the copy equals the image the base value itself is used; only what changed is converted. ``fields``: the
    model.Field list of the columns that were sent. ``image`` or ``base`` None: a row born in the copy."""
    if theirs is None:
        return Lifted(None)
    born = image is None or base is None
    out = Lifted(State(None, {}) if born else base.copy())
    for f in fields:
        if not born and f.name not in image.a:
            continue                                  # not sent: never changed
        if f.name not in theirs.a:
            if not born:
                out.lost.append(f.name)
            continue
        raw = theirs.a[f.name]
        if not born and values.same(raw, image.a[f.name], f.kind, tol.rel):
            continue
        ok, v = convert(raw, f)
        if not ok:
            out.problems.append(Problem(model.UNREADABLE, f.name, None, raw, (OURS,)))
        elif born:
            out.state.a[f.name] = v
            out.fields.append(f.name)
        elif not (f.name in base.a and values.same(v, base.a[f.name], f.kind, 0)):
            out.state.a[f.name] = v
            out.fields.append(f.name)
    _lift_shape(out, None if born else image, theirs, None if born else base, to_main, tol)
    return out


def _lift_shape(out, image, theirs, base, to_main, tol):
    born = base is None
    sent = None if born else image.g
    if theirs.g is None:
        if not born and sent is not None:
            out.problems.append(Problem(model.NO_SHAPE, "", None, None, BOTH))
        return
    try:
        got = shape.graft(sent, theirs.g, None if born else base.g, to_main, tol)
        wrong = not born and base.g is not None and shape.family(theirs.g) != shape.family(base.g)
    except shape.ConvertError:
        out.problems.append(Problem(model.OTHER_SYSTEM, "", None, theirs.g, (OURS,)))
        return
    except ValueError:
        out.problems.append(Problem(model.UNREADABLE, "", None, None, (OURS,)))
        return
    if got.extra:
        out.problems.append(Problem(model.HEIGHTS, "", None, theirs.g, (OURS,), "cannot keep"))
    if not got.changed:
        return
    out.moved = got.moved_max
    if wrong:
        out.problems.append(Problem(model.UNREADABLE, "", None, theirs.g, (OURS,), "another kind of shape"))
    elif got.arcs_lost:
        out.problems.append(Problem(model.ARCS, "", got.wkb, theirs.g, BOTH))
    elif got.heights_lost:
        out.problems.append(Problem(model.HEIGHTS, "", got.wkb, theirs.g, BOTH))
    elif not born and sent is None and base.g is not None:
        out.problems.append(Problem(model.UNSURE, "", got.wkb, theirs.g, BOTH, "the shape was not sent"))
    else:
        out.state.g = got.wkb
        out.shape = born or got.wkb != base.g


# ---- a divided or joined feature (plan section 3.6) ------------------------------------------------------------------
def keeper(rows, image, names):
    """Which of the copy's rows that carry one id stays that feature: the one equal to the image, else the largest.
    ``rows``: [State] as read from the copy. The answer does not depend on their order."""
    want = None if image is None else values.digest(image, names)
    keys = [values.digest(r, names) for r in rows]
    for i, k in enumerate(keys):
        if k == want:
            return i
    sizes = [shape.measure(r.g) for r in rows]
    return max(range(len(rows)), key=lambda i: (sizes[i], keys[i]))


def adds_up(whole, parts, rel=0.001):
    """True when the parts' areas (or lengths) make up the whole's."""
    total = shape.measure(whole)
    return total > 0 and math.isclose(sum(shape.measure(p) for p in parts), total, rel_tol=rel)
