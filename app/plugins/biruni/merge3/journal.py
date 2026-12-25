"""What a return is about to leave in the record and the ticket, kept in <folder>/.sent/<run>.journal until both
are written. No Qt.

The data and the two notes about it are three files. A failure (or the end of the program) between them would make
the next return of the same copy add its new features again. So the notes are first written here, whole; ``finish``
moves them into the record and the ticket and removes the journal, and can be run any number of times. A journal
still there is finished before the next comparison (the roads' ``repair``), and while it cannot be, that comparison
is refused.

``stage`` "planned": written before the data; whether the data was written has to be looked up. "saved": the data
is written and the job says exactly what."""
import logging
import os
import time
import uuid

from . import record, spool, ticket
from .model import State

SUFFIX = ".journal"
ABANDONED = 3600                # seconds: a planned journal whose data never arrived is removed after this
_log = logging.getLogger("biruni.merge3")


def new(run, kept, patch, ticket_id="", table_n=None, seen=()):
    """The job of one run, from what is known before writing. ``kept``: record.Kept (or a Plan)."""
    asked = kept.asked if isinstance(kept, record.Kept) else record.decisions(kept)
    return {"run_id": uuid.uuid4().hex, "stage": "planned", "at": time.time(),
            "run": {"by": run.by, "source": run.source, "ticket": run.ticket, "road": run.road, "target": run.target,
                    "undo_of": run.undo_of},
            "counts": dict(kept.counts),
            "asked": [(qid, key, choice, record._row_out(row)) for qid, key, choice, row in asked],
            "sets": list(patch.sets), "adds": list(patch.adds), "dels": list(patch.dels),
            "born": [], "uids": [], "meta": [], "ticket": ticket_id, "n": table_n, "seen": list(seen),
            "rows": [], "ids": [], "kept_values": [], "taken": [], "back": []}


def _path(target, run_id):
    return os.path.join(ticket.box_for(target), run_id + SUFFIX)


def write(target, job):
    box = ticket.box_for(target)
    if not os.path.isdir(box):
        os.makedirs(box, exist_ok=True)
        ticket._hide(box)
    path = _path(target, job["run_id"])
    with open(path + ".part", "w", encoding="utf-8") as fh:
        fh.write(spool.dumps(job))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(path + ".part", path)


def remove(target, run_id):
    try:
        os.remove(_path(target, run_id))
    except OSError:
        pass


def waiting(target, road, table):
    """The journals of this road and table (or layer) still to be finished, oldest first."""
    box = ticket.box_for(target)
    out = []
    if os.path.isdir(box):
        for name in os.listdir(box):
            if not name.endswith(SUFFIX):
                continue
            try:
                with open(os.path.join(box, name), encoding="utf-8") as fh:
                    job = spool.loads(fh.read())
                if job["run"]["road"] == road and job["run"]["target"] == table:
                    out.append(job)
            except (OSError, ValueError, KeyError, TypeError):
                _log.warning("merge3: an unreadable journal %s", name, exc_info=True)
    return sorted(out, key=lambda j: j["at"])


def _seen_rows(job):
    """(rows for ticket.close, {uid: stored row}) of a job whose data is written."""
    born = dict(job["born"])
    uids = dict(job["uids"])
    taken = set(job["taken"])                 # changes that are in the data (or that the user settled there)
    unwritten = {k for k, *_ in job["sets"] + job["dels"] if k not in taken}
    stored = dict(job["rows"])                # {key: State as it is stored now}
    mine = dict(job["kept_values"])           # {key: [columns, "" = the shape] the user corrected before saving}
    rows, states = [], {}
    for row in job["seen"]:
        uid = row[1]
        if isinstance(uid, tuple):            # a row this run added
            key = uid[1]
            if key not in born:               # not saved: it is offered again
                continue
            uid = uids[key]
            row = (row[0], uid, born[key]) + tuple(row[3:])
        elif uid in unwritten:                # undone before the save
            continue
        else:
            key = uid
        now = stored.get(key)
        base = row[7]
        if now is not None and base is not None:
            # what both sides agree on is what was stored, except where the user put something else in its place
            corrected = mine.get(key, ())
            a = dict(base.a)
            a.update({n: v for n, v in now.a.items() if n not in corrected})
            row = tuple(row[:7]) + (State(base.g if "" in corrected else now.g, a),)
            states[uid] = now
        rows.append(tuple(row))
    for uid, state in job.get("ids", ()):     # rows that were not written: how to know them, nothing else
        states.setdefault(uid, state)
    return rows, states


def finish(target, job):
    """Record the run, then tell the ticket. -> run_id. Raises with the journal still there."""
    from . import apply

    r = job["run"]
    run = record.Run(r["by"], r["source"], r["ticket"], r["road"], r["target"], undo_of=r["undo_of"])
    kept = record.Kept.__new__(record.Kept)
    kept.counts = job["counts"]
    kept.asked = [(qid, key, choice, record.row_in(row)) for qid, key, choice, row in job["asked"]]
    applied = apply.Applied()
    applied.born, applied.uids = dict(job["born"]), dict(job["uids"])
    stored = dict(job["rows"])
    patch = record.planning.Patch(
        sets=[(k, f, b, stored.get(k, a), c) for k, f, b, a, c in job["sets"]],
        adds=[(k, stored.get(k, a)) for k, a in job["adds"]], dels=job["dels"])
    written = set(job["taken"]) - {k for k, *_ in job.get("vanished", ())} | set(applied.born)
    record.write(target, run, kept, applied, patch, written, run_id=job["run_id"], meta=dict(job["meta"]))
    if job["ticket"]:
        made = ticket.find(target, job["ticket"])
        if made is not None:
            try:
                if run.undo_of:
                    _reopen(target, made, run.undo_of)
                else:
                    rows, states = _seen_rows(job)
                    ticket.close(made, job["run_id"], rows, states)
            finally:
                made.shut()
            ticket.prune(target)
    remove(target, job["run_id"])
    return job["run_id"]


def _reopen(target, made, undo_of):
    """The ticket forgets what the record says went back, and nothing else."""
    back, everything = record.undone_items(target, undo_of)
    ticket.reopen_rows(made, undo_of, {key for kind, key in back if kind != "add"},
                       {key for kind, key in back if kind == "add"})
    if everything:
        ticket.reopen(made, undo_of)
