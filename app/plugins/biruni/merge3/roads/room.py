"""Team rooms. The room's "mine" (the arriving change) is the engine's theirs, and the room's "theirs" (what the
file holds) is the engine's ours; the renaming happens here and nowhere else. Lane C.

A room state is {"g": WKB hex or None, "a": {field: value as edit_journal.encode wrote it}}.

``merge_feature`` is what a room that the host decides uses (through team/merge.py, which keeps the previous body as
the fallback). ``overwritten`` / ``note_lost`` are for "newest save wins": they only record, on this computer, that a
value of its user was replaced by a change whose author had not seen it. They send nothing and change no state."""
import logging

from qgis.core import QgsGeometry

from ...team import features, lww
from .. import core, enabled, model, shape

_log = logging.getLogger("biruni.merge3")
LOST = ":lost"     # the uid of a record: the uid of the change that replaced the value, plus this
KEEP = 200         # records of replaced values kept in one room: answered ones go first, then the oldest


def _raw(text):
    return None if text is None else bytes.fromhex(text)


def _geos(data):
    """The engine's validity test in a room: GEOS, as before (shape.simple_valid is only the engine-less default)."""
    g = QgsGeometry()
    g.fromWkb(data)
    return g.isGeosValid()


def _state(st):
    return model.State(_raw(st.get("g")), dict(st.get("a") or {}))


def merge_feature(base, mine, theirs, rules=None, mine_rank=99, theirs_rank=99):
    """-> (state, conflicts), exactly as team.merge.merge_feature. Pure; one feature, on the caller's thread."""
    ours, arriving = _state(theirs), _state(mine)
    m = core.merge_feature(_state(base), ours, arriving, None, rules or None, (theirs_rank, mine_rank), _geos)

    g = m.state.g
    if g == ours.g:
        out_g = theirs.get("g")
    elif g == arriving.g:
        out_g = mine.get("g")
    else:
        out_g = g.hex()

    conflicts = []
    for q in m.questions:
        if q.field:
            conflicts.append({"what": "field", "field": q.field, "mine": arriving.a[q.field],
                              "theirs": ours.a[q.field]})
            continue
        # also for a corner clash "theirs" is the whole current shape, not the join with the other corners
        item = {"what": "geometry", "field": "", "mine": mine.get("g"), "theirs": theirs.get("g")}
        if q.corners:
            item["nodes"] = [{"base": c["base"], "mine": c["theirs"], "theirs": c["ours"]} for c in q.corners]
        conflicts.append(item)
    return {"g": out_g, "a": m.state.a}, conflicts


def join_both(item, current):
    """The shape with the lost edit and the winning one both in it (WKB hex), or None when they cannot be joined.
    ``item``: a geometry item of a record ("base" = what the winning change started from, "mine" = the lost shape);
    ``current``: what the file holds now. Only the lost side's difference from "base" is added to ``current``."""
    if item.get("what") != "geometry" or not item.get("base") or not item.get("mine") or not current:
        return None
    try:
        got = shape.merge(_raw(item["base"]), _raw(current), _raw(item["mine"]), _geos)
    except (ValueError, IndexError):
        return None
    return got.wkb.hex() if got.ok else None


def _trim(store):
    """At most ``KEEP`` records of replaced values: the oldest answered ones go first. An unanswered one is removed
    only when more than ``KEEP`` wait, and then it is counted ("lww_dropped") so that the panel says so."""
    like = "%" + LOST
    with store._lock:
        extra = store.con.execute("SELECT COUNT(*) FROM conflicts WHERE uid LIKE ?", (like,)).fetchone()[0] - KEEP
        if extra <= 0:
            return
        rows = store.con.execute("SELECT id, resolved FROM conflicts WHERE uid LIKE ? ORDER BY resolved DESC, id "
                                 "LIMIT ?", (like, extra)).fetchall()
        store.con.executemany("DELETE FROM conflicts WHERE id=?", [(i,) for i, _r in rows])
        unanswered = sum(1 for _i, resolved in rows if not resolved)
        if unanswered:
            store.put("lww_dropped", store.get("lww_dropped", 0) + unanswered)


# ---- newest save wins: what was lost -------------------------------------------------------------------------------
def _value(state, reg):
    return state.get("g") if reg == "g" else (state.get("a") or {}).get(reg[2:])


def _equal(reg, a, b):
    if a == b:
        return True
    return reg == "g" and features.same_geometry(a, b)


def overwritten(regs, live, op, me_id):
    """-> [conflict item]; read-only; [] when nothing of mine was met.

    ``regs`` and ``live``: this computer's registers and feature before ``op`` is applied (live None: deleted).
    ``op``: the arriving change (its "base" is what its author started from; a stream entry has "prev" instead).
    An item is made only when the change wins over a value this computer's user wrote and its author had not seen
    that value. "mine" is the lost value, "theirs" what replaces it."""
    if not me_id or not op.get("author") or op.get("author") == me_id or str(op.get("uid", "")).endswith(":x"):
        return []            # ":x" is the host's correction of a refused change, which is said already
    regs = regs or {}
    hlc, reg_set = lww.delta(op)
    stamp = lww.stamp_of(op, hlc)
    base = op.get("base") if op.get("base") is not None else op.get("prev")
    if base is None:         # a new feature, or one brought back on purpose: nothing to compare with
        return []
    extra = {"winner": op["author"], "mode": "lww"}

    if "del" in reg_set or op.get("kind") == "del":
        others = [v for k, v in regs.items() if k != "del"]
        if live is None or not stamp > regs.get("del", lww.ZERO) or (others and max(others) > stamp):
            return []        # already gone, or the delete loses
        for reg in ["g"] + ["a:" + n for n in (live.get("a") or {})]:
            if lww.eff(regs, reg)[2] == me_id and not _equal(reg, _value(live, reg), _value(base, reg)):
                return [{"what": "deleted", "field": "", "mine": live.get("g"), "theirs": None, **extra}]
        return []

    state = op.get("state") or {}
    if live is None:         # I deleted it, and an edit made without knowing that brings it back
        tomb = regs.get("del")
        if tomb and tomb[2] == me_id and stamp > tomb:
            return [{"what": "delete", "field": "", "mine": None, "theirs": state.get("g"), **extra}]
        return []

    items = []
    for reg in reg_set:
        if reg != "g" and not reg.startswith("a:"):
            continue
        mine = lww.eff(regs, reg)
        if mine[2] != me_id or not stamp > mine:
            continue
        if reg != "g" and (reg[2:] not in (live.get("a") or {}) or reg[2:] not in (state.get("a") or {})):
            continue
        had, seen, new = _value(live, reg), _value(base, reg), _value(state, reg)
        if _equal(reg, had, seen) or _equal(reg, had, new):
            continue
        if reg == "g":
            items.append({"what": "geometry", "field": "", "mine": had, "theirs": new, "base": seen, **extra})
        else:
            items.append({"what": "field", "field": reg[2:], "mine": had, "theirs": new, "base": seen, **extra})
    return items


def note_lost(store, me_id, regs, live, op):
    """Keep what ``overwritten`` finds as an open conflict in this computer's room record, once for each arriving
    change. -> the winner's name when a record was made, else None. Never raises: a record must not stop a change."""
    try:
        if not enabled("room_record"):
            return None
        items = overwritten(regs, live, op, me_id)
        if not items:
            return None
        uid = str(op.get("uid", "")) + LOST
        with store._lock:
            if store.con.execute("SELECT 1 FROM conflicts WHERE uid=?", (uid,)).fetchone():
                return None
        name = op.get("name", "")
        store.add_conflict({"uid": uid, "layer": op["layer"], "fid": int(op["fid"]), "other": name, "items": items,
                            "mine": live, "theirs": None if op.get("kind") == "del" else op.get("state"),
                            "applied": True, "mode": "lww", "winner": op["author"]})
        _trim(store)
        return name or "?"
    except Exception:  # noqa: BLE001
        _log.exception("merge3: the record of a replaced value failed")
        return None
