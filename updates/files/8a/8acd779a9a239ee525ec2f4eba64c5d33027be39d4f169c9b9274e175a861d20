"""The office's own record of one copy that is out (plan 3.2): <folder>/.sent/<id>.ticket, a SQLite file.

It holds what was sent and nothing else: the **image** (the copy read back right after writing, by the reader that
will read it on its return), and per feature the number and hash of the main row. A column left out of the copy is
in neither. After the copy comes back, ``close`` adds what it held then (``seen``), per run, so that the next
return of the same copy shows only what is new; ``reopen`` forgets one run.

The plan names the file <id>.gpkg; it is named .ticket because it is not a GeoPackage: the image is kept value by
value (dates, bytes and shapes exactly as read), which a feature table would not promise."""
import json
import os
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field

from . import intake, spool, values
from .model import State

FORMAT, VERSION = "biruni-ticket", "1"
FOLDER = ".sent"
BACK_DAYS, OUT_DAYS, WARN_BYTES = 30, 400, 2 * 1024 ** 3
_ID = re.compile(r"^[0-9a-f]{32}$")

_SCHEMA = """
CREATE TABLE r4_ticket (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE r4_tables (n INTEGER PRIMARY KEY, name TEXT NOT NULL, info TEXT NOT NULL);
CREATE TABLE r4_rows (tbl INTEGER NOT NULL, uid TEXT NOT NULL, main_fid INTEGER, copy_fid INTEGER, digest BLOB,
  main_hash BLOB, born INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (tbl, uid));
CREATE TABLE r4_runs (n INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, at REAL NOT NULL);
"""
_COLUMNS = ("CREATE TABLE IF NOT EXISTS r4_columns (run INTEGER NOT NULL, tbl INTEGER NOT NULL, orig TEXT NOT NULL, "
            "copy TEXT NOT NULL, now TEXT NOT NULL, how TEXT NOT NULL)")
_PER_TABLE = """
CREATE TABLE img_{n} (uid TEXT PRIMARY KEY, copy_fid INTEGER, g BLOB, a TEXT NOT NULL);
CREATE TABLE seen_{n} (run INTEGER NOT NULL, uid TEXT NOT NULL, main_fid INTEGER, copy_fid INTEGER,
  gone INTEGER NOT NULL, born INTEGER NOT NULL, g BLOB, a TEXT, base TEXT, PRIMARY KEY (run, uid));
CREATE INDEX seen_{n}_uid ON seen_{n} (uid, run);
"""


@dataclass
class Entry:
    """One feature of the copy as it was last known. ``uid`` starting with "~": a row the copy holds and the main
    file never took (it is skipped while it stays as it was)."""

    uid: str
    main_fid: object
    copy_fid: object
    digest: bytes                 # of the image over the columns sent
    main_hash: bytes
    born: bool
    base: object = None           # a State in the main file's terms, for what a return left (else None)
    row: object = None            # the main row as the last return stored it (identity without a row number)


@dataclass
class Info:
    id: str
    made: str
    to: str
    by: str
    road: str
    copy: str
    state: str
    count: int
    size: int
    old: bool = False


@dataclass
class Report:
    removed: list = field(default_factory=list)
    old: list = field(default_factory=list)       # [Info] out for longer than OUT_DAYS: listed, never removed
    size: int = 0
    warn: bool = False


def box_for(main_path):
    """The .sent folder of the main file or project."""
    return os.path.join(os.path.dirname(os.path.abspath(main_path)), FOLDER)


def _hide(folder):
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetFileAttributesW(folder, 0x02)


def _connect(path):
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.execute("PRAGMA trusted_schema=OFF")
    return con


class Ticket:
    """One ticket, open. Its tables are those of plan section 3.2. Close it with ``shut``."""

    def __init__(self, path, con):
        self.path, self.con = path, con
        self.meta = dict(con.execute("SELECT key, value FROM r4_ticket"))
        self.id = self.meta["id"]
        self.tables = [(n, name, json.loads(info)) for n, name, info in
                       con.execute("SELECT n, name, info FROM r4_tables ORDER BY n")]

    def shut(self):
        if self.con is not None:
            self.con.close()
            self.con = None

    def table(self, name):
        """(n, info) of the main table or layer id ``name``, or (None, None)."""
        return next(((n, info) for n, key, info in self.tables if key == name), (None, None))

    def _names(self, n):
        return next(info["sent"] for k, _name, info in self.tables if k == n)

    def entries(self, n, names=None):
        """{uid: Entry} of table ``n`` as the copy was last known: what was sent, overlaid with what each return
        left."""
        out = {uid: Entry(uid, mf, cf, d, h, bool(born)) for uid, mf, cf, d, h, born in self.con.execute(
            "SELECT uid, main_fid, copy_fid, digest, main_hash, born FROM r4_rows WHERE tbl=?", (n,))}
        sent = self._names(n)
        first = {uid: e.main_hash for uid, e in out.items()}
        for uid, mf, cf, gone, born, g, a, base in self.con.execute(
                f"SELECT uid, main_fid, copy_fid, gone, born, g, a, base FROM seen_{int(n)} ORDER BY run"):
            if gone:
                out.pop(uid, None)
                continue
            image = State(g, spool.loads(a))
            was = None if base is None else spool.loads(base)
            all_names = (list(names) if names is not None else sorted(was.a)) if was is not None else []
            out[uid] = Entry(uid, mf, cf, values.digest(image, sent),
                             first.get(uid) if was is None else values.digest(was, all_names), bool(born), was)
        if _has_rows(self.con, n):
            for uid, state in self.con.execute(f"SELECT uid, state FROM row_{int(n)} ORDER BY run"):
                if uid in out:
                    out[uid].row = spool.loads(state)
        return out

    def columns(self, n):
        """[(name when the copy was made, column of the copy, name then, how)] that returns added, in their order."""
        if not self.con.execute("SELECT 1 FROM sqlite_master WHERE name='r4_columns'").fetchone():
            return []
        return self.con.execute("SELECT orig, copy, now, how FROM r4_columns WHERE tbl=? ORDER BY run, rowid",
                                (n,)).fetchall()

    def values_of(self, n, names):
        """{uid: {name: the value the copy held}} of the columns ``names`` (they were never in the first image)."""
        out = {}
        for uid, gone, a in self.con.execute(f"SELECT uid, gone, a FROM seen_{int(n)} ORDER BY run"):
            row = {} if gone else spool.loads(a)
            out[uid] = {k: row[k] for k in names if k in row}
        return out

    def current(self, n, uid):
        """(main fid, copy fid, born, image or None, base or None) as last known."""
        row = self.con.execute(f"SELECT gone, main_fid, copy_fid, born, g, a, base FROM seen_{int(n)} WHERE uid=? "
                               "ORDER BY run DESC LIMIT 1", (uid,)).fetchone()
        if row is not None:
            if row[0]:
                return None
            return (row[1], row[2], bool(row[3]), State(row[4], spool.loads(row[5])),
                    None if row[6] is None else spool.loads(row[6]))
        row = self.con.execute("SELECT main_fid, copy_fid, born FROM r4_rows WHERE tbl=? AND uid=?",
                               (n, uid)).fetchone()
        return None if row is None else (row[0], row[1], bool(row[2]), self.image(n, uid), None)

    def image(self, n, uid):
        """The State of the copy's row as last known (copy's system, columns under their main names), or None."""
        row = self.con.execute(f"SELECT gone, g, a FROM seen_{int(n)} WHERE uid=? ORDER BY run DESC LIMIT 1",
                               (uid,)).fetchone()
        if row is not None:
            return None if row[0] else State(row[1], spool.loads(row[2]))
        row = self.con.execute(f"SELECT g, a FROM img_{int(n)} WHERE uid=?", (uid,)).fetchone()
        return None if row is None else State(row[0], spool.loads(row[1]))


def make(main_path, road, tables, copy, to="", pipeline="", by="", limits=intake.LIMITS, file_id=""):
    """Read the copy back and write the ticket. -> Ticket (open).

    ``copy``: the path of the copy just written. ``tables``: [dict] with name (main table or layer id), copy_table,
    driver, id_column, cmap {copy column: main column}, sent [main columns in the copy], names [all main columns],
    fields [[name, kind, length, not_null]], geom, z, m, multi, crs (main WKT), seq, and rows = an iterable of
    (uid, main_fid, State of the main row). Call it off the window thread; its time grows with the copy."""
    box = box_for(main_path)
    if not os.path.isdir(box):
        os.makedirs(box, exist_ok=True)
        _hide(box)
    ticket_id = uuid.uuid4().hex
    path = os.path.join(box, ticket_id + ".ticket")
    part = path + ".part"
    con = _connect(part)
    try:
        con.executescript(_SCHEMA)
        driver = tables[0]["driver"]
        meta = {"format": FORMAT, "version": VERSION, "id": ticket_id, "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "made_at": str(time.time()), "by": by, "to": to, "road": road, "main": os.path.basename(main_path),
                "file_id": file_id, "driver": driver, "copy": os.path.basename(copy.rstrip("\\/")),
                "pipeline": pipeline, "state": "out"}
        con.executemany("INSERT INTO r4_ticket VALUES (?, ?)", meta.items())
        reader = intake.open_copy(copy, driver, [{"name": t["copy_table"], "rows": 10 ** 9} for t in tables],
                                  limits)
        try:
            for n, spec in enumerate(tables, start=1):
                _make_table(con, n, spec, reader)
        finally:
            reader.close()
        con.commit()
        con.close()
        os.replace(part, path)
    except BaseException:
        con.close()
        _remove(part)
        raise
    return Ticket(path, _connect(path))


def _make_table(con, n, spec, reader):
    con.executescript(_PER_TABLE.format(n=n))
    names, sent = spec["names"], spec["sent"]
    spec = dict(spec, idnames=list(names))          # the columns main_hash is made of, for good
    batch = []
    for uid, main_fid, state in spec["rows"]:
        batch.append((n, str(uid), main_fid, values.digest(state, names)))
        if len(batch) >= 2000:
            con.executemany("INSERT INTO r4_rows (tbl, uid, main_fid, main_hash) VALUES (?, ?, ?, ?)", batch)
            batch.clear()
    con.executemany("INSERT INTO r4_rows (tbl, uid, main_fid, main_hash) VALUES (?, ?, ?, ?)", batch)
    cmap = spec["cmap"]
    info = {k: v for k, v in spec.items() if k != "rows"}
    info["sent_crs"] = reader.crs(spec["copy_table"])
    count, images, updates = 0, [], []

    def flush():
        con.executemany(f"INSERT OR IGNORE INTO img_{n} VALUES (?, ?, ?, ?)", images)
        con.executemany("UPDATE r4_rows SET copy_fid=?, digest=? WHERE tbl=? AND uid=?", updates)
        images.clear()
        updates.clear()

    for copy_fid, uid, state in reader.rows(spec["copy_table"], spec["id_column"]):
        if uid is None:
            continue
        image = State(state.g, {cmap[k]: v for k, v in state.a.items() if k in cmap})
        images.append((uid, copy_fid, image.g, spool.dumps(image.a)))
        updates.append((copy_fid, values.digest(image, sent), n, uid))
        count += 1
        if len(images) >= 2000:
            flush()
    flush()
    # a row the reader could not find again (no id in this format) is not part of what was sent
    con.execute("DELETE FROM r4_rows WHERE tbl=? AND digest IS NULL", (n,))
    info["count"] = count
    con.execute("INSERT INTO r4_tables VALUES (?, ?, ?)", (n, spec["name"], json.dumps(info, ensure_ascii=False)))


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _path(main_path, ticket_id):
    if not isinstance(ticket_id, str) or not _ID.match(ticket_id):
        return None
    return os.path.join(box_for(main_path), ticket_id + ".ticket")


def find(main_path, ticket_id):
    """-> Ticket or None. ``ticket_id`` must be 32 hex characters."""
    path = _path(main_path, ticket_id)
    if path is None or not os.path.isfile(path):
        return None
    con = None
    try:
        con = _connect(path)
        ticket = Ticket(path, con)
        if ticket.meta.get("format") != FORMAT or ticket.meta.get("version") != VERSION or ticket.id != ticket_id:
            con.close()
            return None
        return ticket
    except (sqlite3.Error, KeyError, ValueError):
        if con is not None:
            con.close()
        return None


def _infos(main_path):
    box = box_for(main_path)
    if not os.path.isdir(box):
        return []
    out = []
    for name in sorted(os.listdir(box)):
        if not name.endswith(".ticket"):
            continue
        t = find(main_path, name[:-7])
        if t is None:
            continue
        m = t.meta
        if m.get("main", "").lower() == os.path.basename(main_path).lower():
            info = Info(t.id, m.get("made", ""), m.get("to", ""), m.get("by", ""), m.get("road", ""),
                        m.get("copy", ""), m.get("state", "out"), sum(i.get("count", 0) for _n, _k, i in t.tables),
                        os.path.getsize(t.path))
            back = 0 if int(m.get("waiting") or 0) else float(m.get("back_at") or 0)   # waiting: never pruned
            out.append((info, float(m.get("made_at") or 0), back, t.path))
        t.shut()
    return out


def list_out(main_path):
    """-> [Info] of the copies of this main file that are out."""
    now = time.time()
    out = []
    for info, made, _back, _p in _infos(main_path):
        if info.state == "out":
            info.old = now - made > OUT_DAYS * 86400
            out.append(info)
    return out


def forget(main_path, ticket_id):
    """The user's "Forget this copy". -> False when its file is still there (a window holds it open)."""
    path = _path(main_path, ticket_id)
    if path is not None:
        _remove(path)
    return path is None or not os.path.exists(path)


def _has_rows(con, n):
    return con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (f"row_{int(n)}",)).fetchone() is not None


def close(ticket, run_id, seen, stored=None, columns=()):
    """The copy came back: keep what it held (plan 3.11). ``seen``: [(table n, uid, main_fid, copy_fid, gone, born,
    image State or None, base State or None)]; ``stored``: {uid: the main row as it is stored}; ``columns``:
    [(table n, name when the copy was made, column of the copy, name now, how)]. A run that is already there is not
    added again."""
    con = ticket.con
    if con.execute("SELECT 1 FROM r4_runs WHERE run_id=?", (run_id,)).fetchone():
        return
    with con:
        run = con.execute("INSERT INTO r4_runs (run_id, at) VALUES (?, ?)", (run_id, time.time())).lastrowid
        for n, uid, main_fid, copy_fid, gone, born, image, base in seen:
            con.execute(f"INSERT OR REPLACE INTO seen_{int(n)} VALUES (?,?,?,?,?,?,?,?,?)",
                        (run, uid, main_fid, copy_fid, int(gone), int(born), None if image is None else image.g,
                         None if image is None else spool.dumps(image.a),
                         None if base is None else spool.dumps(base)))
            state = (stored or {}).get(uid)
            if state is not None:
                con.execute(f"CREATE TABLE IF NOT EXISTS row_{int(n)} (run INTEGER NOT NULL, uid TEXT NOT NULL, "
                            "state TEXT NOT NULL, PRIMARY KEY (run, uid))")
                con.execute(f"INSERT OR REPLACE INTO row_{int(n)} VALUES (?,?,?)", (run, uid, spool.dumps(state)))
        con.execute(_COLUMNS)
        for n, orig, copy, now, how in columns:
            if not con.execute("SELECT 1 FROM r4_columns WHERE tbl=? AND orig=? AND copy=? AND now=? AND how=?",
                               (n, orig, copy, now, how)).fetchone():
                con.execute("INSERT INTO r4_columns VALUES (?,?,?,?,?,?)", (run, n, orig, copy, now, how))
        con.execute("INSERT OR REPLACE INTO r4_ticket VALUES ('state', 'back')")
        con.execute("INSERT OR REPLACE INTO r4_ticket VALUES ('back_at', ?)", (str(time.time()),))
    ticket.meta["state"] = "back"


def settle(ticket, run_id, ops, columns=(), stored=None):
    """A question that waited was decided: the ticket learns it, under the run that decided. ``ops``:
    ("row", n, uid, main fid, copy fid, born, image, base, names that were decided ("" the shape) or None: all),
    ("cell", n, uid, main fid, column, value, is it a column of the main file), ("gone", n, uid, born)."""
    seen = []
    pending = {}
    backs = {}          # per table: a column's name here now -> its name in the ticket (renamed since the copy)
    for op in ops:
        kind, n, uid = op[0], op[1], op[2]
        if kind == "gone":
            seen.append((n, uid, None, None, True, op[3], None, None))
            continue
        was = pending.get((n, uid)) or ticket.current(n, uid)
        if n not in backs:
            backs[n] = {now: orig for orig, _copy, now, how in ticket.columns(n) if how == "renamed"}
        back = backs[n]
        if kind == "cell":
            if was is None:
                continue
            main_fid, copy_fid, born, image, base = was
            if image is None:
                continue
            name = back.get(op[4], op[4])
            image = State(image.g, dict(image.a, **{name: op[5]}))
            if base is not None and op[6]:     # a refused column is nothing the main file holds
                base = State(base.g, dict(base.a, **{name: op[5]}))
        else:
            main_fid, copy_fid, born, image, base = op[3], op[4], op[5], op[6], op[7]
            names = op[8]
            if names is not None and was is not None and was[3] is not None and was[4] is not None:
                taken_image, taken_base = image, base
                image, base = was[3].copy(), was[4].copy()
                for name in (back.get(x, x) for x in names):
                    if not name:
                        image.g, base.g = taken_image.g, taken_base.g
                        continue
                    for state, new in ((image, taken_image), (base, taken_base)):
                        if name in new.a:
                            state.a[name] = new.a[name]
                        else:
                            state.a.pop(name, None)
            if len(op) > 9 and image is not None:       # a value that did not go in stays as last agreed, or unseen
                image = image.copy()
                for name in (back.get(x, x) for x in op[9]):
                    old = None if was is None or was[3] is None else was[3].a
                    if old is not None and name in old:
                        image.a[name] = old[name]
                    else:
                        image.a.pop(name, None)
        pending[(n, uid)] = (main_fid, copy_fid, born, image, base)
    seen += [(n, uid, mf, cf, False, born, image, base) for (n, uid), (mf, cf, born, image, base) in pending.items()]
    if seen or columns:
        close(ticket, run_id, seen, stored, columns)


def set_waiting(ticket, count):
    with ticket.con:
        ticket.con.execute("INSERT OR REPLACE INTO r4_ticket VALUES ('waiting', ?)", (str(int(count)),))
    ticket.meta["waiting"] = str(int(count))


def reopen(ticket, run_id):
    """A run was undone: forget its ``seen`` rows."""
    con = ticket.con
    with con:
        columns = con.execute("SELECT 1 FROM sqlite_master WHERE name='r4_columns'").fetchone()
        for (run,) in con.execute("SELECT n FROM r4_runs WHERE run_id=?", (run_id,)).fetchall():
            if columns:
                con.execute("DELETE FROM r4_columns WHERE run=?", (run,))
            for n, _name, _info in ticket.tables:
                con.execute(f"DELETE FROM seen_{int(n)} WHERE run=?", (run,))
                if _has_rows(con, n):
                    con.execute(f"DELETE FROM row_{int(n)} WHERE run=?", (run,))
            con.execute("DELETE FROM r4_runs WHERE n=?", (run,))
        if con.execute("SELECT COUNT(*) FROM r4_runs").fetchone()[0] == 0:
            con.execute("INSERT OR REPLACE INTO r4_ticket VALUES ('state', 'out')")
            ticket.meta["state"] = "out"


def reopen_rows(ticket, run_id, changed, added):
    """Part of a run was undone. ``changed``: uids whose change or deletion went back: what that run saw of them is
    forgotten. ``added``: uids of features the run added that are removed again: forgotten altogether, so that
    the copy offers them again."""
    con = ticket.con
    with con:
        runs = [r for (r,) in con.execute("SELECT n FROM r4_runs WHERE run_id=?", (run_id,))]
        for n, _name, _info in ticket.tables:
            tables = [f"seen_{int(n)}"] + ([f"row_{int(n)}"] if _has_rows(con, n) else [])
            for table in tables:
                for uid in added:
                    con.execute(f"DELETE FROM {table} WHERE uid=?", (uid,))
                for uid in changed:
                    for run in runs:
                        con.execute(f"DELETE FROM {table} WHERE run=? AND uid=?", (run, uid))


def prune(main_path, now=None):
    """-> Report. Back: removed after 30 days; out: never removed silently. Call it when a ticket is made or closed,
    never at start."""
    now = time.time() if now is None else now
    report = Report()
    for info, made, back, path in _infos(main_path):
        if info.state == "back" and back and now - back > BACK_DAYS * 86400:
            _remove(path)
            report.removed.append(info.id)
            continue
        report.size += info.size
        if info.state == "out" and now - made > OUT_DAYS * 86400:
            info.old = True
            report.old.append(info)
    report.warn = report.size > WARN_BYTES
    return report
