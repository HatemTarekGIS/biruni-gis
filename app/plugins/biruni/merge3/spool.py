"""The plan on disk: a temporary SQLite file, so that a large comparison does not live in Python lists. Pure
Python. Values are kept as tagged JSON (never pickle)."""
import json
import os
import sqlite3
import uuid

from . import model
from .model import Merged, Question, Stamp, State

_SCHEMA = """
CREATE TABLE item (ord INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, cls TEXT NOT NULL, tie TEXT NOT NULL,
  data TEXT);
CREATE TABLE ask (n INTEGER PRIMARY KEY, qid TEXT NOT NULL UNIQUE, ord INTEGER NOT NULL, kind TEXT NOT NULL,
  field TEXT NOT NULL, grp TEXT NOT NULL, tie TEXT NOT NULL, choices TEXT NOT NULL, choice TEXT, moved REAL NOT NULL);
CREATE INDEX ask_grp ON ask (grp, n);
CREATE INDEX ask_ord ON ask (ord);
CREATE INDEX ask_tie ON ask (tie);
CREATE INDEX item_cls ON item (cls, ord);
"""


def enc(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"b": bytes(v).hex()}
    if isinstance(v, Stamp):
        return {"s": [v.kind, v.text]}
    if isinstance(v, State):
        return {"S": [enc(v.g), {k: enc(x) for k, x in v.a.items()}]}
    if isinstance(v, tuple):
        return {"t": [enc(x) for x in v]}
    if isinstance(v, list):
        return [enc(x) for x in v]
    if isinstance(v, dict):
        return {"d": {k: enc(x) for k, x in v.items()}}
    raise TypeError(f"cannot keep a {type(v).__name__} in a plan")


def dec(v):
    if isinstance(v, list):
        return [dec(x) for x in v]
    if not isinstance(v, dict):
        return v
    (tag, x), = v.items()
    if tag == "b":
        return bytes.fromhex(x)
    if tag == "s":
        return Stamp(*x)
    if tag == "S":
        return State(dec(x[0]), {k: dec(y) for k, y in x[1].items()})
    if tag == "t":
        return tuple(dec(y) for y in x)
    return {k: dec(y) for k, y in x.items()}


def dumps(v):
    return json.dumps(enc(v), separators=(",", ":"))


def loads(text):
    return dec(json.loads(text))


def merged_out(m):
    """A Merged as what ``enc`` takes (the changes taken are not needed after the plan)."""
    return [m.status, m.state, m.held, [(q.id, q.kind, q.field, q.base, q.ours, q.theirs, q.choices, q.like, q.tie,
                                         q.note, q.corners) for q in m.questions]]


def merged_in(v):
    status, state, held, questions = v
    return Merged(status, state, [], [Question(*q) for q in questions], held)


class Spool:
    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, f"plan-{uuid.uuid4().hex}.sqlite")
        self.db = sqlite3.connect(self.path, check_same_thread=False)    # built in a job, read by the window
        self.db.execute("PRAGMA journal_mode=OFF")
        self.db.execute("PRAGMA synchronous=OFF")
        self.db.executescript(_SCHEMA)

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
            try:
                os.remove(self.path)
            except OSError:
                pass


__all__ = ["Spool", "dumps", "loads", "merged_in", "merged_out", "enc", "dec", "model"]
