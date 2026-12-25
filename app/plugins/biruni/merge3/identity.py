"""Which feature is which, where a row number proves nothing (Shapefile after a pack, CSV, GeoJSON). No Qt.

A layer without a stable id gives a feature no identity but its content. So the record and the ticket keep the
state a row **was stored with**, read back after the save, and a feature is found again only when exactly as many
rows carry that state as did then (``digest``). Anything else is "not found": nothing is written and the user is
told. ``like`` is the looser key for one job only: seeing what a save that was interrupted put into the layer,
where the stored values may have been rounded or cut by the format."""
from . import model, values
from .model import Stamp
from .roads import copies


def digest(state, names):
    """Over the columns of ``names`` the state carries; a column it does not carry is not part of the identity."""
    return values.digest(state, [n for n in names if n in state.a])


def index(rows, names):
    """{digest over ``names``: [fid]} of ``rows`` = an iterable of (fid, State)."""
    out = {}
    for fid, state in rows:
        out.setdefault(values.digest(state, names), []).append(fid)
    return out


def _cut(text, length):
    text = text.rstrip()
    if length:
        text = text.encode("utf-8")[:length].decode("utf-8", "ignore").rstrip()
    return text


def like(state, columns):
    """A text that is the same for a row as it was given to a format and as the format kept it. ``columns``:
    [(name, length, precision)] of the columns to compare (those a default rewrites on every save are left out)."""
    out = [repr(copies._signature(state.g, 1e-7))]
    for name, length, precision in columns:
        v = state.a.get(name)
        if values.empty(v):
            v = None
        elif isinstance(v, str):
            v = _cut(values.nfc(v), length) or None
        elif isinstance(v, Stamp):
            v = v.text[:10] if v.kind != "time" else v.text[:8]
        elif isinstance(v, bytes):
            v = v.hex()
        elif isinstance(v, (bool, int)):
            v = float(v)
        elif isinstance(v, float):
            v = round(v, precision) if precision else float(f"{v:.12g}")
        out.append(f"{name}={v!r}")
    return "|".join(out)


def differs(before, after):
    """(columns, shape) that a write from ``before`` to ``after`` changed."""
    cols = [n for n, v in after.a.items()
            if (n in before.a and not values.same(v, before.a[n], model.TEXT, 0))
            or (n not in before.a and not values.empty(v))]
    return cols, before.g != after.g


def is_back(kind, before, after, now):
    """True when an item of a run ("set", "add", "del") is as it was before the run; ``now``: the row's State, None
    when there is no such row."""
    if kind == "add":
        return now is None
    if now is None:
        return False
    if kind == "del":
        return True
    cols, moved = differs(before, after)
    return (not moved or now.g == before.g) and all(values.same(now.a.get(n), before.a.get(n), model.TEXT, 1e-9)
                                                    for n in cols)
