"""The one new store of R5: what left this computer as a file, and who it was for.

A global setting (never the project file), a JSON list of lines. It never holds a key, a link, a room code or a token:
a line that looks like it has one is refused. Pure Python: the settings object has value() and setValue(), and may
have sync() and fileName() (QgsSettings has both), which make two windows of Biruni safe to write together."""
import datetime as dt
import json
import logging
import os
import re
import time
import uuid

SETTING = "biruni/sharing/ledger"
BROKEN = SETTING + "-broken"        # an unreadable value is put aside once, not written over
CAP = 300
FILE_DAYS, BACK_DAYS = 400, 90
FIELDS = ("id", "kind", "title", "who", "since", "project", "path", "ref", "who_can", "state")
_TEXT_MAX = 500
_LOCK_WAIT, _LOCK_STALE = 2.0, 15.0

_log = logging.getLogger("biruni.sharing")

_LINK = re.compile(r"[a-z][a-z0-9+.-]*://\S*#|[#?&](k|sk|key|token|secret|p)=|://[^/\s]*:[^/\s]*@", re.I)
_URL = re.compile(r"\b(https?|wss?|mqtts?)://", re.I)
_ROOM_CODE = re.compile(r"(?<![0-9A-Za-z])(?:[0-9A-TV-Za-tv-z]{4}[- ]){3}[0-9A-TV-Za-tv-z]{4}(?![0-9A-Za-z])")
_JWT = re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.")
_RUN = re.compile(r"[A-Za-z0-9_\-+=]{22,}")


def _random_run(run):
    """A long run that looks drawn by chance (a key or token in base64), not a name somebody typed: the case and
    digits change far more often than in words."""
    letters = run.replace("-", "").replace("_", "").replace("+", "").replace("=", "")
    if len(letters) >= 40 and all(c in "0123456789abcdefABCDEF" for c in letters):
        return True
    long = len(run) >= 40             # a key of 32 bytes is 43 characters
    if not (any(c.islower() for c in letters) and any(c.isupper() for c in letters)
            and (long or any(c.isdigit() for c in letters))):
        return False
    kind = [0 if c.islower() else 1 if c.isupper() else 2 for c in letters]
    changes = sum(1 for a, b in zip(kind, kind[1:]) if a != b)
    return changes / (len(kind) - 1) >= (0.38 if long else 0.45)


def looks_secret(value, is_path=False):
    """True when the text holds something that must never be kept."""
    text = str(value or "")
    if _LINK.search(text) or _JWT.search(text):
        return True
    if _URL.search(text) or (not is_path and _ROOM_CODE.search(text)):
        return True
    parts = re.split(r"[\\/.]", text) if is_path else [text]
    return any(_random_run(m.group(0)) for p in parts for m in _RUN.finditer(p))


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _age_days(since):
    try:
        then = dt.datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return 0
    return (dt.datetime.now(dt.timezone.utc) - then).total_seconds() / 86400


def _same_path(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b)) if a and b else a == b


class _Lock:
    """One writer at a time among the windows of this user. After a short wait it writes without the lock: a list of
    what was shared is never worth a frozen window."""

    def __init__(self, settings):
        name = settings.fileName() if hasattr(settings, "fileName") else ""
        self.path = name + ".sharing-lock" if name else ""
        self.held = False

    def __enter__(self):
        if self.path:       # a profile written for the first time has no folder yet
            try:
                os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            except OSError:
                pass
        end = time.monotonic() + _LOCK_WAIT
        while self.path and time.monotonic() < end:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                self.held = True
                break
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > _LOCK_STALE:
                        os.remove(self.path)
                except OSError:
                    pass
                time.sleep(0.01)
            except PermissionError:      # Windows: the other writer is just removing it
                time.sleep(0.01)
            except OSError:
                break
        return self

    def __exit__(self, *_):
        if self.held:
            for _try in range(20):
                try:
                    os.remove(self.path)
                    break
                except OSError:
                    time.sleep(0.01)


class Ledger:
    def __init__(self, settings=None, cap=CAP):
        if settings is None:
            from qgis.core import QgsSettings

            settings = QgsSettings()
        self.settings = settings
        self.cap = cap
        self.warning = ""              # "corrupt" after an unreadable value was met

    # ---- reading ------------------------------------------------------------------------------------------------
    def _sync(self):
        if hasattr(self.settings, "sync"):
            self.settings.sync()

    def _read(self):
        self._sync()
        raw = self.settings.value(SETTING, "")
        if raw in (None, ""):
            return []
        try:
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError("not a list")
        except (TypeError, ValueError, RecursionError):
            self.warning = "corrupt"
            _log.warning("sharing: the list of what was shared could not be read")
            if not self.settings.value(BROKEN, ""):
                self.settings.setValue(BROKEN, raw)
            return []
        return [d for d in data if isinstance(d, dict) and all(isinstance(d.get(k), str) for k in FIELDS)]

    def lines(self, project=None):
        """Newest last. ``project``: only the lines of this project file."""
        rows = self._read()
        return rows if project is None else [r for r in rows if _same_path(r["project"], project)]

    # ---- writing ------------------------------------------------------------------------------------------------
    def _write(self, rows):
        rows = [r for r in rows if not self._stale(r)]
        self.settings.setValue(SETTING, json.dumps(rows[-self.cap:], ensure_ascii=False))
        self._sync()

    @staticmethod
    def _stale(row):
        if row["state"] == "back":
            return _age_days(row.get("changed") or row["since"]) > BACK_DAYS
        return row["who_can"] == "file" and not row["ref"] and _age_days(row["since"]) > FILE_DAYS

    @staticmethod
    def _clean(line):
        out = {}
        for k in FIELDS:
            v = str(line.get(k) or "")[:_TEXT_MAX]
            if k not in ("id", "since") and looks_secret(v, is_path=k in ("path", "project")):
                raise ValueError(f"the field {k} looks like a secret")     # never the value in the message
            out[k] = v
        return out

    def add(self, line):
        """Keep a line. -> its id. The same kind, file and project again refreshes the line instead of a second one.
        Raises ValueError when anything in it looks like a secret."""
        row = self._clean(line)
        row["who_can"] = row["who_can"] or "file"
        row["state"] = row["state"] or "out"
        with _Lock(self.settings):
            rows = self._read()
            old = next((r for r in rows if row["path"] and r["kind"] == row["kind"]
                        and _same_path(r["path"], row["path"]) and _same_path(r["project"], row["project"])), None)
            if old is not None:
                rows.remove(old)
                for k in ("title", "who", "ref"):
                    row[k] = row[k] or old[k]
                row["id"] = old["id"]
            row["id"] = row["id"] or uuid.uuid4().hex
            row["since"] = row["since"] or _now()
            rows.append(row)
            self._write(rows)
        return row["id"]

    def mark(self, id, state):   # noqa: A002
        if looks_secret(state):
            raise ValueError("the state looks like a secret")
        with _Lock(self.settings):
            rows = self._read()
            for r in rows:
                if r["id"] == id:
                    r["state"], r["changed"] = str(state), _now()
                    self._write(rows)
                    return

    def amend(self, id, **fields):   # noqa: A002
        """Change the title or "for whom" of a line."""
        if set(fields) - {"title", "who"}:
            raise ValueError("only the title and the person can be changed")
        if any(looks_secret(v) for v in fields.values()):
            raise ValueError("a field looks like a secret")
        with _Lock(self.settings):
            rows = self._read()
            for r in rows:
                if r["id"] == id:
                    r.update({k: str(v)[:_TEXT_MAX] for k, v in fields.items()})
                    self._write(rows)
                    return

    def forget(self, id):   # noqa: A002
        with _Lock(self.settings):
            rows = self._read()
            left = [r for r in rows if r["id"] != id]
            if len(left) != len(rows):
                self._write(left)
