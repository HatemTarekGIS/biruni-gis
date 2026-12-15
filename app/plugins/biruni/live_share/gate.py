"""Who may watch a shared map: decided here, on the sharing PC, before anything of the map is sent.

Every direct link the hidden host page opens is announced with join() and gets a state:

  ask   waits until the owner lets it in (a short number is on both screens, so the owner knows who asks)
  code  must type the code the owner told it (older viewer pages cannot: they ask instead)
  in    watches
  no    refused, removed, or waited too long
  full  MAX_IN are watching

Plain Python with a lock: the share server's threads and the panel both use it. The device number and the name come
from the viewer, so they only help the owner: what really keeps a person out is a new link.
"""
import secrets
import threading
import time
import unicodedata

APPROVE, CODE, OPEN = "approve", "code", "open"
ENTRIES = (APPROVE, CODE, OPEN)
MAX_IN = 20          # watching at once
MAX_WAITING = 8      # asking or typing a code at once
ASK_S = 300          # a request nobody answers
CODE_S = 180         # a code nobody types
TRIES = 3            # wrong codes of one link
PAUSE_AFTER = 5      # wrong codes of everybody together, then one more every PAUSE_S
PAUSE_S = 30
RETIRE_AFTER = 20    # wrong codes since the code was made: it is dropped and everybody asks
RATES = {"render": (8.0, 8), "identify": (2.0, 4), "info": (1.0, 4)}  # a second, at once


def digits(text):
    """The digits typed, whatever digits the keyboard writes (Arabic, Persian...)."""
    out = []
    for c in str(text)[:40]:
        d = unicodedata.digit(c, None)
        if d is not None:
            out.append(str(d))
    return "".join(out)


def clean(text, n):
    """One line of a viewer's words, without control or direction characters."""
    return " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in str(text or "")).split())[:n]


class _Viewer:
    def __init__(self, vid, did, name, ua, pv, now):
        self.vid, self.did, self.name, self.ua, self.pv = vid, did, name, ua, pv
        self.state, self.why, self.tag, self.left = "ask", "", "", TRIES
        self.pass_ = ""
        self.since = self.joined = now
        self.buckets = {}


class Gate:
    def __init__(self, entry=APPROVE, clock=time.monotonic, changed=lambda: None):
        self.clock = clock
        self.changed = changed   # called after every decision (from any thread, without the lock)
        self.entry = entry if entry in ENTRIES else APPROVE
        self.version = 0
        self.notice = ""         # "code": the code was dropped after too many wrong tries
        self._lock = threading.RLock()
        self._viewers = {}
        self._passes = {}        # pass -> device
        self._blocked = set()
        self.code = ""
        self._make_code()

    # ---- inside the lock ------------------------------------------------------------
    def _make_code(self):
        self.code = f"{secrets.randbelow(10 ** 6):06d}"
        self._wrong = 0
        self._room = float(PAUSE_AFTER)
        self._room_at = self.clock()

    def _set(self, v, state, why=""):
        v.state, v.why, v.since = state, why, self.clock()
        if state == "in" and not v.pass_:
            v.pass_ = secrets.token_urlsafe(16)
            self._passes[v.pass_] = v.did
        self.version += 1

    def _count(self, *states):
        return sum(1 for v in self._viewers.values() if v.state in states)

    def _enter(self, v):
        """The state of a newcomer (or of one whose way in has changed)."""
        if self._count("in") >= MAX_IN:
            return self._set(v, "full")
        if self.entry == OPEN:
            return self._set(v, "in")
        if self._count("ask", "code") >= MAX_WAITING:
            return self._set(v, "full")
        if self.entry == CODE and v.pv >= 2:
            return self._set(v, "code")
        used = {x.tag for x in self._viewers.values()}
        v.tag = next((t for t in (f"{secrets.randbelow(900) + 100}" for _ in range(50)) if t not in used), "100")
        self._set(v, "ask")

    def _reply(self, v):
        r = {"s": v.state}
        if v.why:
            r["why"] = v.why
        if v.state == "ask":
            r["tag"] = v.tag
        elif v.state == "code":
            r["left"] = v.left
        elif v.state == "in":
            r["pass"] = v.pass_
        return r

    def _tick(self):
        now, hit = self.clock(), False
        for v in self._viewers.values():
            if v.state == "ask" and now - v.since > ASK_S or v.state == "code" and now - v.since > CODE_S:
                self._set(v, "no", "late")
                hit = True
        return hit

    def _pause(self):
        """Seconds until another code may be tried, 0 when one may be tried now."""
        now = self.clock()
        self._room = min(float(PAUSE_AFTER), self._room + (now - self._room_at) / PAUSE_S)
        self._room_at = now
        return 0 if self._room >= 1 else max(1, int((1 - self._room) * PAUSE_S + 0.999))

    def _do(self, fn, *a):
        with self._lock:
            before = self.version
            self._tick()
            out = fn(*a)
            hit = self.version != before
        if hit:
            self.changed()
        return out

    # ---- what the host page reports -----------------------------------------------------
    def join(self, vid, did="", ua="", name="", pass_="", pv=0):
        def run():
            v = self._viewers.get(vid)
            if v is not None:
                return self._reply(v)
            v = _Viewer(vid, clean(did, 40), clean(name, 40), clean(ua, 160), pv, self.clock())
            known = isinstance(pass_, str) and pass_ in self._passes
            if len(self._viewers) >= MAX_IN + 2 * MAX_WAITING:
                return {"s": "full"}
            self._viewers[vid] = v
            if known and self._count("in") < MAX_IN:
                v.pass_ = pass_
                self._set(v, "in")
            elif v.did and v.did in self._blocked:
                self._set(v, "no", "removed")
            else:
                self._enter(v)
            return self._reply(v)

        return self._do(run)

    def try_code(self, vid, text):
        def run():
            v = self._viewers.get(vid)
            if v is None:
                return {"s": "no"}
            if v.state != "code":
                return self._reply(v)
            wait = self._pause()
            if wait:
                return {**self._reply(v), "wait": wait}
            if secrets.compare_digest(digits(text), self.code):
                self._set(v, "in" if self._count("in") < MAX_IN else "full")
                return self._reply(v)
            self._wrong += 1
            self._room -= 1
            v.left -= 1
            if self._wrong >= RETIRE_AFTER:   # somebody is guessing: no code any more, the owner decides
                self.entry, self.notice = APPROVE, "code"
                for x in list(self._viewers.values()):
                    if x.state == "code":
                        self._enter(x)
                self.version += 1
                return self._reply(v)
            if v.left <= 0:
                self._set(v, "no", "code")
                return self._reply(v)
            return {**self._reply(v), "bad": True}

        return self._do(run)

    def set_name(self, vid, name):
        def run():
            v = self._viewers.get(vid)
            if v is not None and v.state in ("ask", "code") and clean(name, 40) != v.name:
                v.name = clean(name, 40)
                self.version += 1

        self._do(run)

    def left(self, vid):
        def run():
            if self._viewers.pop(vid, None) is not None:
                self.version += 1

        self._do(run)

    def sync(self, live, since):
        """The links the host page has now: others that joined before ``since`` are gone."""
        def run():
            for vid in [k for k, v in self._viewers.items() if k not in live and v.joined < since]:
                del self._viewers[vid]
                self.version += 1

        self._do(run)

    def reset_links(self):
        """The host page was loaded again: every link is gone, what was decided stays."""
        def run():
            if self._viewers:
                self._viewers.clear()
                self.version += 1

        self._do(run)

    def states(self):
        with self._lock:
            return {vid: self._reply(v) for vid, v in self._viewers.items()}

    def take(self, vid, kind):
        """200 when this viewer may ask the map this now, 403 not let in, 429 too often."""
        with self._lock:
            v = self._viewers.get(vid)
            if v is None or v.state != "in":
                return 403
            rate, most = RATES[kind]
            now = self.clock()
            room, at = v.buckets.get(kind, (float(most), now))
            room = min(float(most), room + (now - at) * rate)
            v.buckets[kind] = (room - 1 if room >= 1 else room, now)
            return 200 if room >= 1 else 429

    # ---- what the owner decides -----------------------------------------------------------
    def snapshot(self):
        self._do(lambda: None)
        with self._lock:
            return [{"vid": v.vid, "state": v.state, "name": v.name, "ua": v.ua, "tag": v.tag}
                    for v in self._viewers.values() if v.state in ("ask", "code", "in")]

    def watching(self):
        with self._lock:
            return self._count("in")

    def approve(self, vid):
        def run():
            v = self._viewers.get(vid)
            if v is None or v.state not in ("ask", "code") or self._count("in") >= MAX_IN:
                return False
            self._set(v, "in")
            return True

        return self._do(run)

    def refuse(self, vid, why="refused"):
        """Turn one away, or remove one that watches: its pass ends and its device is not asked about again. Then
        nobody comes in by the link alone, and the code it knew is replaced."""
        def run():
            v = self._viewers.get(vid)
            if v is None:
                return
            was_in = v.state == "in"
            for p in [p for p, d in self._passes.items() if p == v.pass_ or (v.did and d == v.did)]:
                del self._passes[p]
            if v.did:
                self._blocked.add(v.did)
            for x in self._viewers.values():
                if x is v or (v.did and x.did == v.did):
                    self._set(x, "no", "removed" if was_in else why)
            if was_in and self.entry == OPEN:
                self.entry = APPROVE
            elif was_in and self.entry == CODE:
                self._make_code()

        self._do(run)

    def set_entry(self, entry):
        """For those who come from now on; those who watch stay, those who wait are sorted again."""
        def run():
            if entry not in ENTRIES or entry == self.entry:
                return
            self.entry, self.notice = entry, ""
            if entry == CODE:
                self._make_code()
            waiting = [v for v in self._viewers.values() if v.state in ("ask", "code")]
            for v in waiting:
                v.state = "new"
            for v in waiting:
                self._enter(v)
            self.version += 1

        self._do(run)

    def new_code(self):
        def run():
            self._make_code()
            self.version += 1

        self._do(run)
