"""restic as a child process. The password goes in the child's RESTIC_PASSWORD only: never in argv, never in a log.

``Restic(exe_or_argv, repo, password)``: a str is the program's path (it is re-hashed against its pin before every
run, tools.verified); a list is a ready command prefix (tests run a fake as [sys.executable, fake_restic.py]).
Exit codes: 0 ok, 3 some files unreadable (a snapshot was still made), 10 no repository, 11 locked, 12 wrong password.
"""
import collections
import contextlib
import json
import os
import re
import subprocess
import threading
import time

OK, PARTIAL, NO_REPO, LOCKED, WRONG_PASSWORD = 0, 3, 10, 11, 12
STALLED = "stalled"            # ended by us: nothing moved for STALL_S
STALL_S = 30 * 60              # loading the index of a big repository on a slow disk is silent for minutes, not this long
MAX_UNREADABLE = 1000          # names kept; all are counted
_CLEAN_ENV = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "TEMP", "TMP", "USERPROFILE",
              "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "USERNAME", "COMPUTERNAME")


class ResticError(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"restic exit {code}: {message}".strip())
        self.code = code
        self.message = message


def clean_env(extra=None):
    """A child's environment: a short list of what Windows programs need, no proxy or credentials of ours."""
    env = {k: os.environ[k] for k in _CLEAN_ENV if k in os.environ}
    env.update(extra or {})
    return env


def _flags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _event(line):
    """The JSON object on a line of the program's output, or None."""
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    return ev if isinstance(ev, dict) else None


def _reason(lines):
    """Why it failed: the last line, or the message inside it."""
    for line in reversed([x.strip() for x in lines]):
        if line:
            ev = _event(line)
            if ev is None:
                return line
            return str(ev.get("message") or (ev.get("error") or {}).get("message") or line)
    return ""


class _Watch:
    """Ends a child that has not moved for ``stall_s``. ``beat`` whenever it does."""

    def __init__(self, proc, stall_s):
        self.proc, self.stall_s, self.fired = proc, float(stall_s), False
        self.last = time.monotonic()
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._look, daemon=True)
        self._thread.start()

    def beat(self):
        self.last = time.monotonic()

    def _look(self):
        while not self._over.wait(min(5.0, self.stall_s / 4)):
            if time.monotonic() - self.last >= self.stall_s:
                self.fired = True
                with contextlib.suppress(OSError):
                    self.proc.kill()
                return

    def stop(self):
        self._over.set()
        self._thread.join()


class _Beating:
    """A child's stdout that tells the watch about every piece read."""

    def __init__(self, raw, watch):
        self.raw, self.watch = raw, watch

    def read(self, n=-1):
        data = self.raw.read(n)
        self.watch.beat()
        return data


class Restic:
    def __init__(self, exe_or_argv, repo, password, env=None, tool="restic", pins=None):
        self.argv0 = list(exe_or_argv) if isinstance(exe_or_argv, (list, tuple)) else None
        self.exe = None if self.argv0 is not None else str(exe_or_argv)
        self.tool, self.pins = tool, pins
        self.repo = str(repo)
        self._password = str(password)
        self.extra_env = dict(env or {})
        self.stall_s = STALL_S

    # ---- the process ----------------------------------------------------------------------------------------------
    def _argv(self, args):
        if self.argv0 is not None:
            head = list(self.argv0)
        else:
            from . import tools

            head = [tools.verified(self.exe, self.tool, self.pins)]   # re-hashed before every spawn
        return head + ["-r", self.repo, "--no-cache"] + [str(a) for a in args]

    def _popen(self, args, stdout=subprocess.PIPE):
        env = clean_env(self.extra_env)
        env["RESTIC_PASSWORD"] = self._password
        return subprocess.Popen(self._argv(args), stdout=stdout, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                env=env, creationflags=_flags())

    def run(self, args, ok=(OK,), timeout=None):
        """(code, stdout text, stderr text); ResticError when the code is not one of ``ok``."""
        p = self._popen(args)
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise ResticError(STALLED, "no answer") from None
        code, out, err = p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
        if code not in ok:
            raise ResticError(code, self._scrub(_reason(err.splitlines())))
        return code, out, err

    def _scrub(self, text):
        return text.replace(self._password, "***") if self._password else text

    # ---- commands -------------------------------------------------------------------------------------------------
    def exists(self):
        """True when there is a repository here and the password opens it; False for no repository.
        ResticError for a wrong password (12) or a lock (11)."""
        code, _o, _e = self.run(["cat", "config"], ok=(OK, NO_REPO), timeout=self.stall_s)
        return code == OK

    def init(self):
        self.run(["init"], timeout=self.stall_s)

    def backup(self, paths, tag="biruni", on_event=None):
        """-> {"code", "snapshot", "unreadable": [paths], "skipped": n, "new": files, "bytes": n}. Code 3 is returned,
        not raised. ResticError(STALLED) when nothing moved for ``stall_s``."""
        p = self._popen(["backup", "--json", "--tag", tag] + [str(x) for x in paths])
        res = {"code": 0, "snapshot": "", "unreadable": [], "skipped": 0, "new": 0, "bytes": 0}
        lock, tail = threading.Lock(), collections.deque(maxlen=20)
        watch = _Watch(p, self.stall_s)

        def unreadable(ev):
            item = str(ev.get("item") or "") or str((ev.get("error") or {}).get("message") or "")
            if item:
                with lock:
                    res["skipped"] += 1
                    if len(res["unreadable"]) < MAX_UNREADABLE:
                        res["unreadable"].append(item)
                watch.beat()

        def errors():      # read beside stdout: a full stderr pipe would stop the program for good
            for raw in p.stderr:
                line = raw.decode("utf-8", "replace")
                ev = _event(line)
                if ev is not None and ev.get("message_type") == "error":
                    unreadable(ev)
                else:
                    tail.append(line)

        reader = threading.Thread(target=errors, daemon=True)
        reader.start()
        moved = None
        try:
            for raw in p.stdout:
                ev = _event(raw.decode("utf-8", "replace"))
                if ev is None:
                    continue
                kind = ev.get("message_type")
                if kind == "error":
                    unreadable(ev)
                elif kind == "summary":
                    res["snapshot"] = str(ev.get("snapshot_id") or "")
                    res["new"] = int(ev.get("files_new") or 0)
                    res["bytes"] = int(ev.get("total_bytes_processed") or 0)
                    watch.beat()
                elif kind == "status":
                    # status lines keep coming from a program that is stuck: only changed numbers count
                    now = tuple(ev.get(k) for k in ("files_done", "bytes_done", "total_files", "total_bytes"))
                    if now != moved:
                        moved = now
                        watch.beat()
                if on_event is not None:
                    on_event(ev)
            p.wait()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            watch.stop()
            reader.join()
            p.stdout.close()
            p.stderr.close()
        res["code"] = p.returncode
        if watch.fired:
            with contextlib.suppress(Exception):
                self.run(["unlock"], timeout=120)       # removes only the lock of the process we ended
            raise ResticError(STALLED, "no progress")
        if p.returncode not in (OK, PARTIAL):
            raise ResticError(p.returncode, self._scrub(_reason(tail)))
        return res

    def snapshots(self):
        _c, out, _e = self.run(["snapshots", "--json"], timeout=self.stall_s)
        try:
            rows = json.loads(out or "[]")
        except ValueError:
            rows = []
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def ls(self, snap):
        _c, out, _e = self.run(["ls", "--json", snap])
        rows = []
        for line in out.splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("path"):
                rows.append(r)
        return rows

    def check(self, subset=None):
        """(ok, last line of the report); a failed check is a result, not an exception."""
        args = ["check"] + ([f"--read-data-subset={subset}"] if subset else [])
        p = self._popen(args)
        out, err = p.communicate()
        text = (out + err).decode("utf-8", "replace").strip()
        if p.returncode in (WRONG_PASSWORD, NO_REPO, LOCKED):
            raise ResticError(p.returncode, self._scrub(_reason(text.splitlines())))
        return p.returncode == OK, self._scrub(_reason(text.splitlines()))

    def restore(self, snap, folder, target):
        """Bring one ``folder`` of the snapshot ("/C/a/b") back as ``target``\\C\\a\\b.

        It is named as a part of the snapshot, not with --include: restic reads [ ] there as a pattern (and restores
        nothing), and it also restores the folders above, which fails on Windows for anything below C:\\Users."""
        folder = folder.rstrip("/")
        parts = [x for x in folder.split("/") if x]
        dst = os.path.join(target, *parts)
        try:
            self.run(["restore", f"{snap}:{folder}", "--target", dst, "--verify"])
        except ResticError as e:
            if e.code in (NO_REPO, LOCKED, WRONG_PASSWORD) or len(parts) < 2:
                raise
            parent, name = folder.rsplit("/", 1)      # a single file cannot be named that way: it is picked out
            self.run(["restore", f"{snap}:{parent}", "--target", os.path.dirname(dst), "--include",
                      "/" + re.sub(r"([\[*?])", r"[\1]", name), "--verify"])
            if not os.path.isfile(dst):
                raise e

    @contextlib.contextmanager
    def dump_tar(self, snap, folder):
        """The tar of one folder of a snapshot, streamed: ``with r.dump_tar(snap, "/C/photos/2026-11-24") as f:``,
        then tarfile.open(fileobj=f, mode="r|"). The exit code is checked when the block ends."""
        p = self._popen(["dump", "--archive", "tar", snap, folder])
        tail = collections.deque(maxlen=20)
        reader = threading.Thread(target=lambda: tail.extend(x.decode("utf-8", "replace") for x in p.stderr),
                                  daemon=True)
        reader.start()
        watch = _Watch(p, self.stall_s)
        out = _Beating(p.stdout, watch)
        try:
            yield out
            while out.read(1 << 20):    # the reader may stop at the tar's end marker: drain the rest
                pass
            p.wait()
        except Exception:
            if not watch.fired:
                raise
        finally:
            watch.stop()
            if p.poll() is None:
                p.kill()
                p.wait()
            reader.join()
            p.stdout.close()
            p.stderr.close()
        if watch.fired:
            raise ResticError(STALLED, "no progress")
        if p.returncode != OK:
            raise ResticError(p.returncode, self._scrub(_reason(tail)))

    def forget_prune(self, policy):
        """Only engine.admin_prune calls this (after the administrator typed the organisation's name)."""
        args = ["forget", "--prune"]
        for k, v in (policy or {}).items():
            args += [f"--{k}", str(v)]
        self.run(args)

    def unlock(self):
        self.run(["unlock"])
