"""Short-lived sealed uploads. A restarted phone need only ask for the holes."""
import hashlib
import os
import re
import shutil
import tempfile
import threading
import time
from collections import deque

from .ladder import MAX_ENV_AGE_MS, MAX_ENV_AHEAD_MS
from .server import MAX_PHOTO

PART = 262144
MAX_UPLOADS = 200
MAX_PER_IP = 60   # a whole team may share one address (an office Wi-Fi, a mobile operator)
MAX_BYTES = 1 << 30
MIN_ROOM = 2 << 30    # on the photo folder's drive
MIN_TEMP = 1 << 30    # on the drive of these parts, usually Windows' own
IDLE = 6 * 3600
GIVE_WAY = 600
RATE = 3000
PREFIX = "biruni-tp-"
ID = re.compile(r"[A-Za-z0-9_-]{1,79}")


def _lease(folder):
    # The OS releases this lock even after a power cut.
    f = open(os.path.join(folder, ".lock"), "a+b")
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        raise


def _cleanup():
    root = os.path.realpath(tempfile.gettempdir())
    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith(PREFIX):
            continue
        try:
            if (not entry.is_dir(follow_symlinks=False) or os.path.realpath(entry.path) != entry.path
                    or time.time() - entry.stat().st_mtime <= 86400):
                continue
            _lease(entry.path).close()
            shutil.rmtree(entry.path)
        except OSError:
            pass


class PartStore:
    def __init__(self, store, held=None):
        _cleanup()
        self.folder = tempfile.mkdtemp(prefix=PREFIX)
        self.lease = _lease(self.folder)
        self.store = store
        self.held = held
        self.lock = threading.RLock()
        self.finishing = threading.BoundedSemaphore(2)
        self.uploads = {}
        self.rates = {}

    def close(self):
        with self.lock:
            self.lease.close()
            self.uploads.clear()
            shutil.rmtree(self.folder, ignore_errors=True)

    def drop(self, key):
        with self.lock:
            u = self.uploads.pop(key, None)
            if u:
                try:
                    os.remove(u["path"])
                except OSError:
                    pass

    def sweep(self):
        # called by the thread that accepts connections: it never waits for a slow disk, the next call does the work
        if not self.lock.acquire(blocking=False):
            return
        try:
            now = time.monotonic()
            for key, u in list(self.uploads.items()):
                if now - u["last"] >= IDLE:
                    self.drop(key)
            for ip, q in list(self.rates.items()):
                if not q or now - q[-1] >= 60:
                    del self.rates[ip]
        finally:
            self.lock.release()

    def put(self, hdr, data, ip):
        with self.lock:
            self.sweep()
            now = time.monotonic()
            q = self.rates.setdefault(ip, deque())
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= RATE:
                return "err", "rate", 60
            q.append(now)
            meta = hdr.get("meta")
            sealed = meta.get("sealed") if isinstance(meta, dict) else None
            if sealed is not True and not (type(sealed) is int and sealed == 1):
                return "err", "clear", 60
            ts = hdr.get("ts")
            ms = time.time() * 1000
            if type(ts) not in (int, float) or not ms - MAX_ENV_AGE_MS <= ts <= ms + MAX_ENV_AHEAD_MS:
                return "err", "time", 60
            ident, nonce, h, i, k, size = (hdr.get(x) for x in ("id", "nonce", "h", "i", "k", "size"))
            if (not all(isinstance(x, str) and ID.fullmatch(x) for x in (ident, nonce))
                    or not isinstance(h, str) or not re.fullmatch("[0-9a-f]{64}", h)
                    or hdr.get("kind") != "original" or meta.get("id", ident) != ident or meta.get("preview")
                    or not all(type(x) is int for x in (i, k, size)) or not 0 < size <= MAX_PHOTO
                    or k != (size + PART - 1) // PART or not 0 <= i < k
                    or len(data) != min(PART, size - i * PART)):
                return "err", "hash", 30
            key = ident, h
            u = self.uploads.get(key)
            if u and u["size"] != size:
                return "err", "hash", 30
            if self.lease.closed:
                return "err", "busy", 30
            if self.held and self.held(ident, h):
                self.drop(key)
                return "done", None
            try:
                if not self.store.has_room(MIN_ROOM) or shutil.disk_usage(self.folder).free < MIN_TEMP:
                    return "err", "full", 300
                if not u or i not in u["got"]:
                    while True:
                        # the room that is really taken counts: a promised size alone must not shut others out
                        entries = self.uploads.values()
                        local = not u and sum(v["ip"] == ip for v in entries) >= MAX_PER_IP
                        if (not local and (u or len(entries) < MAX_UPLOADS)
                                and PART * (1 + sum(len(v["got"]) for v in entries)) <= MAX_BYTES):
                            break
                        old = min((v for v in entries if v is not u and (not local or v["ip"] == ip)),
                                  key=lambda v: v["last"], default=None)
                        if not old or now - old["last"] <= GIVE_WAY:
                            return "err", "busy", 60
                        self.drop(old["key"])
                if not u:
                    name = hashlib.sha256(f"{ident}|{h}".encode()).hexdigest()
                    path = os.path.join(self.folder, name)
                    open(path, "xb").close()
                    u = self.uploads[key] = dict(key=key, path=path, ip=ip, size=size, got=set(), last=now)
                if len(u["got"]) == k:
                    return "err", "busy", 5
                u["last"] = now
                if i not in u["got"]:
                    with open(u["path"], "r+b") as f:
                        f.seek(i * PART)
                        f.write(data)
                    u["got"].add(i)
                if len(u["got"]) < k:
                    return "need", [j for j in range(k) if j not in u["got"]][:64]
                digest = hashlib.sha256()
                with open(u["path"], "rb") as f:
                    for chunk in iter(lambda: f.read(PART), b""):
                        digest.update(chunk)
                if digest.hexdigest() == h:
                    return "done", u["path"]
                self.drop(key)
                return "err", "hash", 30
            except OSError:
                self.drop(key)
                return "err", "full", 300
