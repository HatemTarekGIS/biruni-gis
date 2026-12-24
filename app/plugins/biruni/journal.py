"""Store first, then say so (review 12-24, B-F1, L08-3).

* ``Journal``: records that must not be lost between "received" and "written where they belong". ``append`` returns only
  when they are on the disk; whoever sent them is told only then. What was handled is marked with ``done``; what was not
  (a crash, a power cut, a full disk) comes back from ``replay`` at the next start.
* ``append_line``: one record at the end of a .jsonl file. A line a power cut tore never swallows the next one, and a
  record that did not fit leaves nothing behind.

No QGIS here. File of a journal: one JSON object per line,
  {"h": {...}}            what the owner wants kept across starts (``head``), written when the file is made small again
  {"n": 12, "r": {...}}   record 12
  {"d": 12}  {"x": [14, 15]}   everything up to 12 is handled; so are 14 and 15
"""
import json
import os
import threading

MAX_WAITING = 20_000            # records not handled yet: beyond this nothing more is taken (the sender keeps it)
SHRINK_IDLE = 256 * 1024        # the file is made small again when nothing waits and it is over this ...
SHRINK_FULL = 32 * 1024 * 1024  # ... or whenever it is over this
SETTLE_S = 2.0                  # how often what was handled is made sure of and marked


class JournalFull(OSError):
    """Too much waits already: take nothing more until some of it is handled."""


def _dumps(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _write_all(f, data):
    """Every byte, on an unbuffered file: a buffered one would write what failed again when it is closed."""
    view = memoryview(data)
    while view:
        n = f.write(view)
        if not n:
            raise OSError("write failed")
        view = view[n:]


def _ends_open(path):
    """The file's last line has no end: a power cut tore it."""
    try:
        with open(path, "rb") as r:
            r.seek(0, os.SEEK_END)
            if not r.tell():
                return False
            r.seek(-1, os.SEEK_END)
            return r.read(1) != b"\n"
    except FileNotFoundError:
        return False


def append_line(path, obj, sync=True):
    """Add one record to a .jsonl file. It is on the disk when this returns (``sync``), or OSError and the file is as
    it was."""
    line = json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n"
    if _ends_open(path):
        line = b"\n" + line
    with open(path, "ab", buffering=0) as f:
        start = f.seek(0, os.SEEK_END)
        try:
            _write_all(f, line)
            if sync:
                os.fsync(f.fileno())
        except OSError:
            try:
                f.truncate(start)
            except OSError:
                pass            # half a line stays: the next append starts a new one
            raise


def fsync_file(path):
    """Make sure of what other code wrote to this file. A file that is gone needs nothing."""
    try:
        fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    """``append(records)`` -> the numbers they got (on the disk when it returns); ``replay()`` -> [(number, record)]
    that were never marked; ``done(numbers)`` / ``trim(upto)``: handled; ``close()``.

    Many threads may append at once: one fsync serves all that were written before it. ``head``: a callable whose dict
    is kept in the file when it is made small again; ``kept`` is the one read at the start."""

    def __init__(self, path, max_waiting=MAX_WAITING, head=None):
        self.path = path
        self.max_waiting = max_waiting
        self.head = head
        self.kept = {}
        self._lock = threading.RLock()        # the file and the numbers
        self._sync_lock = threading.Lock()    # one fsync at a time (taken before _lock)
        self._f = None
        self._closed = False
        self._last = 0          # the highest number given
        self._upto = 0          # everything up to here is handled
        self._extra = set()     # handled beyond it
        self._synced = 0
        self._todo = []         # handled, not marked yet: (numbers, files to make sure of first)
        self._wake = threading.Event()
        self._thread = None
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._records = self._read()          # [(number, record)] not handled when the file was opened
        self.held = [r for _n, r in self._all]     # every record still in the file, handled or not
        del self._all
        self._open()

    # ---- reading -------------------------------------------------------------------------------------------------
    def _read(self):
        recs = {}
        try:
            with open(self.path, "rb") as f:
                for line in f:
                    try:
                        o = json.loads(line)
                    except (ValueError, RecursionError):
                        continue            # torn by a power cut: it was never acknowledged
                    if not isinstance(o, dict):
                        continue
                    n = o.get("n")
                    if type(n) is int and n > 0 and isinstance(o.get("r"), dict):
                        recs[n] = o["r"]
                        self._last = max(self._last, n)
                    elif type(o.get("d")) is int:
                        self._upto = max(self._upto, o["d"])
                    elif isinstance(o.get("x"), list):
                        self._extra.update(x for x in o["x"] if type(x) is int)
                    elif isinstance(o.get("h"), dict):
                        self.kept = o["h"]
        except FileNotFoundError:
            pass
        self._last = max([self._last, self._upto, *self._extra])
        self._all = sorted(recs.items())
        out = [(n, r) for n, r in self._all if n > self._upto and n not in self._extra]
        have = {n for n, _r in out}
        # a number whose line was torn waits for nobody
        self._extra.update(n for n in range(self._upto + 1, self._last + 1) if n not in have)
        self._roll()
        self._live = dict(out)
        return out

    def replay(self):
        """What was taken in before this start and never marked as handled, oldest first."""
        return list(self._records)

    @property
    def waiting(self):
        """How many records are not handled yet."""
        with self._lock:
            return len(self._live)

    # ---- writing -------------------------------------------------------------------------------------------------
    def _open(self):
        torn = _ends_open(self.path)
        self._f = open(self.path, "ab", buffering=0)      # noqa: SIM115 - open as long as the journal is
        self._size = self._f.seek(0, os.SEEK_END)
        if torn:
            _write_all(self._f, b"\n")
            self._size += 1

    def _put(self, data):
        """Write whole lines, or leave the file as it was."""
        if self._closed:
            raise OSError("the journal is closed")
        if self._f is None:
            self._open()
        try:
            _write_all(self._f, data)
        except OSError:
            try:
                self._f.truncate(self._size)
            except OSError:
                self._f.close()
                self._f = None          # opened again next time, on a new line
            raise
        self._size += len(data)

    def append(self, records):
        """The records' numbers, in order. They are on the disk when this returns; OSError: nothing was taken."""
        records = list(records)
        if not records:
            return []
        with self._lock:
            if len(self._live) + len(records) > self.max_waiting:
                raise JournalFull("too many positions wait to be written")
            first = self._last + 1
            ns = list(range(first, first + len(records)))
            self._put(b"".join(_dumps({"n": n, "r": r}) for n, r in zip(ns, records)))
            self._last = ns[-1]
            self._live.update(zip(ns, records))
        try:
            self._sync(ns[-1])
        except OSError:
            self._mark(ns)       # the sender was told nothing and sends them again
            raise
        return ns

    def _sync(self, upto):
        with self._sync_lock:
            if self._synced >= upto:
                return                      # the one before us wrote ours as well
            with self._lock:
                if self._f is None:
                    raise OSError("the journal is closed")
                f, last = self._f, self._last
            try:
                os.fsync(f.fileno())
            except ValueError as e:         # a write that failed meanwhile closed it
                raise OSError("write failed") from e
            self._synced = last

    # ---- handled --------------------------------------------------------------------------------------------------
    def _roll(self):
        while self._upto + 1 in self._extra:
            self._upto += 1
            self._extra.discard(self._upto)

    def _mark(self, ns):
        with self._lock:
            before = self._upto
            new = [n for n in ns if n > self._upto and n not in self._extra]
            for n in new:
                self._live.pop(n, None)
            self._extra.update(new)
            self._roll()
            data = b""
            if self._upto != before:
                data += _dumps({"d": self._upto})
            over = [n for n in new if n > self._upto]
            if over:
                data += _dumps({"x": over})
            if data:
                try:
                    self._put(data)
                except OSError:
                    pass                    # they come once more at the next start, and are known by then

    def done(self, ns, sync=()):
        """These numbers are written where they belong, in the files ``sync``. They are marked a moment later, by a
        thread of the journal's own, after those files are really on the disk."""
        ns = list(ns)
        if not ns:
            return
        with self._lock:
            self._todo.append((ns, tuple(sync)))
            if self._thread is None and not self._closed:
                self._thread = threading.Thread(target=self._run, name="biruni-journal", daemon=True)
                self._thread.start()

    def trim(self, upto):
        """Everything up to this number is handled (and on the disk)."""
        with self._lock:
            ns = [n for n in self._live if n <= upto]
        self._mark(ns)

    def settle(self):
        """Mark now what ``done`` was told."""
        with self._lock:
            todo, self._todo = self._todo, []
        if todo:
            bad = set()
            for path in {p for _ns, files in todo for p in files}:
                try:
                    fsync_file(path)
                except OSError:
                    bad.add(path)
            again = [t for t in todo if bad.intersection(t[1])]
            self._mark(sorted({n for ns, files in todo if not bad.intersection(files) for n in ns}))
            if again:
                with self._lock:
                    self._todo = again + self._todo
        if (self._size > SHRINK_IDLE and not self.waiting) or self._size > SHRINK_FULL:
            self._shrink()

    def _run(self):
        while not self._wake.wait(SETTLE_S):
            self.settle()

    def _shrink(self):
        """Write the file again with only what is still needed."""
        with self._sync_lock, self._lock:
            if self._closed:
                return
            tmp = self.path + ".part"
            try:
                head = self.head() if callable(self.head) else self.kept
                if head is None:
                    return                  # the owner is not ready to say what must stay
                # what waits is written under its own number; the numbers go on from where they were
                data = (_dumps({"h": head or {}}) + _dumps({"d": self._upto})
                        + (_dumps({"x": sorted(self._extra)}) if self._extra else b"")
                        + b"".join(_dumps({"n": n, "r": r}) for n, r in sorted(self._live.items())))
                with open(tmp, "wb", buffering=0) as f:
                    _write_all(f, data)
                    os.fsync(f.fileno())
                if self._f is not None:
                    self._f.close()         # Windows replaces no open file
                    self._f = None
                os.replace(tmp, self.path)
                self._synced = self._last
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            try:
                if self._f is None:
                    self._open()
            except OSError:
                pass                        # append opens it again

    def close(self):
        """Mark what is handled and let go of the file. What still waits comes back at the next start."""
        self._wake.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=5)
        self.settle()
        self._shrink()
        with self._sync_lock, self._lock:
            self._closed = True
            if self._f is not None:
                self._f.close()
                self._f = None
