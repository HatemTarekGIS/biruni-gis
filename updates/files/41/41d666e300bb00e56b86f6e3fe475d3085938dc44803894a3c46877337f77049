"""Bridge fallback ladder (PC side): sealed position envelope, dedupe/ack, and background quick tunnel."""
import base64
import binascii
import bisect
import hashlib
import http.client
import json
import math
import queue
import random
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

from ..vendor import ensure_vendor

ensure_vendor()     # before the next lines: the library is beside the program, not in the engine

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
B64U_RE = re.compile(r"^[A-Za-z0-9_-]+$")
TUN_RE = re.compile(r"[a-z0-9-]{3,80}|")   # use fullmatch
ROUTES = frozenset(("lan", "direct", "relay", "peer", "mqtt", "org", "own", "tunnel", "drive"))
MAX_INFLATE = 1 << 20
MAX_RUNS = 5_000         # separate runs of numbers remembered of one phone
MAX_STATES = 20_000      # phones (and their epochs) remembered
MAX_SEQ = 2 ** 53 - 1    # the largest whole number a phone's JavaScript can count to
MAX_JUMP = 5_000_000     # a phone that skips more numbers than it can make in months is not that phone
HAND_ON_MS = 10 * 60_000     # a phone not heard for this long may go on under another member's code
MAX_ENV_AGE_MS = 10 * 24 * 3600 * 1000   # 10 days: a long weekend or holiday with the office shut
MAX_ENV_AHEAD_MS = 15 * 60 * 1000
MAX_CLOCK_DRIFT_MS = 30 * 24 * 3600 * 1000
FRESH_ENV_MS = 120_000   # an envelope this close to the office clock was sealed just now: its `sk` can be trusted
MIN_DRIFT_MS = 60_000    # a negative drift smaller than this is delay and jitter, not a clock error


def b64u(data):
    """URL-safe base64 without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(s):
    """Decode URL-safe base64 without padding."""
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Ladder:
    """Opens sealed position envelopes, deduplicates (device, epoch, seq), and signs acks."""

    def __init__(self, key):
        raw = unb64u(key)
        if len(raw) not in (16, 24, 32):
            raise ValueError("invalid bridge key length")
        self._aes = AESGCM(raw)
        self.topic = "biruni" + hashlib.sha256(b"biruni-bridge-1:" + raw).hexdigest()[:40]
        from . import bridge

        sk_b64, _pin = bridge.identity(key)
        self._sk = serialization.load_der_private_key(unb64u(sk_b64), None)
        pub_raw = self._sk.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self._pub = b64u(pub_raw)
        self._lock = threading.Lock()
        self._states = {}
        self._newest_t = {}
        self._said = threading.local()     # envelopes come on many threads: each reads what its own said
        self.mirror_check = None
        # lpos v2: the positions inside are sealed for the office computer(s) (handover.HandoverKey.open), so a
        # teammate holding the team link cannot read them; None: v2 envelopes are not opened here
        self.inner_open = None
        # vehicle tracking (vt:1): callables read when an ack is made; None: the ack stays exactly as before.
        # watching() -> truthy while the office looks at the vehicle map live; tunnel_name() -> the current tunnel label
        self.watching = None
        self.tunnel_name = None

    @property
    def last_info(self):
        """What the envelope this thread took last said: {"d", "backlog", "dups", "sealed", "hs"?}, or None."""
        return getattr(self._said, "info", None)

    @last_info.setter
    def last_info(self, info):
        self._said.info = info

    def open(self, s):
        """Decrypt and optionally inflate a sealed bridge message; None on any failure."""
        if not isinstance(s, str) or not B64U_RE.match(s):
            return None
        try:
            raw = unb64u(s)
        except (ValueError, binascii.Error):
            return None
        if len(raw) < 29:
            return None
        try:
            pt = self._aes.decrypt(raw[:12], raw[12:], None)
        except Exception:  # noqa: BLE001 - InvalidTag or malformed ciphertext
            return None
        if not pt:
            return None
        flag, body = pt[0], pt[1:]
        if flag == 0:
            data = body
        elif flag == 1:
            try:
                dec = zlib.decompressobj(-15)
                data = dec.decompress(body, MAX_INFLATE + 1)
                if len(data) > MAX_INFLATE or dec.unconsumed_tail:
                    return None
                tail = dec.flush()
                if len(data) + len(tail) > MAX_INFLATE:
                    return None
                data += tail
            except zlib.error:
                return None
        else:
            return None
        try:
            obj = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None
        return obj if isinstance(obj, dict) else None

    def open_part(self, raw):
        try:
            pt = self._aes.decrypt(raw[:12], raw[12:], None)
        except Exception:
            return None
        if not pt.startswith(b"BTP1"):
            return None
        # A bad header inside a genuine envelope must never block the shared route.
        n = int.from_bytes(pt[4:8], "big")
        try:
            if 0 < n <= 16384 and len(pt) >= 8 + n:
                hdr = json.loads(pt[8:8+n].decode("utf-8"))
                if isinstance(hdr, dict):
                    return hdr, pt[8+n:]
        except (ValueError, RecursionError):
            pass
        return {}, b""

    def ack(self, id, kind, nonce, status, c, h, rt, reason):
        base = f"{id}|{kind}|{nonce}"
        pub, sig = self.sign("BRAK1|" + base)
        rh = hashlib.sha256(reason.encode("utf-8")).hexdigest()
        return {"t": "rack", "id": id, "kind": kind, "nonce": nonce, "status": status,
                "c": c, "h": h, "rt": rt, "reason": reason, "ip": pub, "is": sig,
                "is2": self.sign(f"BRAK2|{base}|{h}|{c}|{rt}")[1],
                "is3": self.sign(f"BRAK3|{base}|{status}|{c}|{h}|{rt}|{rh}")[1]}

    def seal(self, obj):
        """Encrypt a JSON-serializable dict under the bridge key with flag byte 0."""
        pt = b"\x00" + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        iv = secrets.token_bytes(12)
        return b64u(iv + self._aes.encrypt(iv, pt, None))

    def sign(self, text):
        """Sign `text` with this PC's P-256 identity key; returns (pub_b64u, raw_rs_b64u)."""
        der_sig = self._sk.sign(text.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der_sig)
        return self._pub, b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))

    def take(self, s, via, clean, resolve, mirror_ok=None, persist=None):
        """Process a sealed `lpos` envelope; returns (accepted_positions, ack_sealed_or_None).

        persist(d, e, accepted, cred): writes them to the disk and returns; the acknowledgement is signed only after it.
        False or OSError: nothing is acknowledged and nothing counts as received, so the phone sends them again."""
        env = self.open(s)
        if isinstance(env, dict) and env.get("t") == "lpos" and env.get("v") == 2:
            env = self._inner(env)   # None (no ack) when this computer's key cannot open it: kept on the phone
        max_batch = 300 if via == "drive" else 60
        now_ms = int(time.time() * 1000)
        if not self._valid_env(env, max_batch, now_ms=now_ms):
            self.last_info = None
            if self._off_time_env(env, max_batch, now_ms=now_ms):
                ip, is_sig = self.sign(f"BRLT1|{now_ms}")
                ltime = {
                    "t": "ltime", "now": now_ms,
                    "n": b64u(secrets.token_bytes(9)), "ts": now_ms,
                    "ip": ip, "is": is_sig,
                }
                # v2: bound to the envelope that was off time (its nonce), so it cannot be replayed later; an old
                # phone ignores the two new fields
                rn = env.get("n") if isinstance(env, dict) else None
                if isinstance(rn, str) and 0 < len(rn) <= 64:
                    ltime["rn"] = rn
                    ltime["is2"] = self.sign(f"BRLT2|{now_ms}|{rn}")[1]
                return [], self.seal(ltime)
            return [], None
        d, e, bl = env["d"], env["e"], env.get("bl", 0)
        env_ts = float(env["ts"])
        corr_ms = self._correction(env, env_ts, now_ms)
        bl = max(0, bl) if type(bl) is int else 0
        lo = env.get("lo", 1)
        lo = lo if type(lo) is int and 1 <= lo <= MAX_SEQ else 1
        pairs = []
        for item in env["b"]:
            if isinstance(item, (list, tuple)) and len(item) == 2 and type(item[0]) is int and 1 <= item[0] <= MAX_SEQ:
                if isinstance(item[1], dict):
                    pairs.append((item[0], item[1]))
        pairs.sort(key=lambda x: x[0])

        # who sent it: `d`, `e` and `lo` are written outside the seal by anyone who has the team key. They count only
        # when an item (or the status) inside names a member this office accepts
        read, senders = [], []
        for seq, pos in pairs:
            pos_in, raw_pt, ck = pos, _real(pos.get("t")), 0
            if corr_ms and raw_pt is not None and abs(env_ts - raw_pt) <= MAX_ENV_AGE_MS:
                ck = int(round(corr_ms))
                pos_in = dict(pos, t=int(round(raw_pt + corr_ms)))
            cleaned = clean(pos_in)
            res = resolve(cleaned
                          if cleaned is not None else {"id": str(pos.get("id") or "")[:64], "sk": pos.get("sk")})
            if res is not None:
                senders.append((str(res.get("id") or ""), bool(pos.get("sk"))))
                if cleaned is None:     # from a member, but nothing this version can keep: not asked for again
                    res = None
                elif ck:
                    res["ck"] = ck     # what was added to the phone's own time, kept on the stored line
            read.append((seq, res))
        info = {"d": d, "backlog": bl, "dups": 0, "sealed": bool(env.get("sealed"))}
        raw_hs = env.get("hs")
        if isinstance(raw_hs, dict):
            from .server import clean_hs

            hs_in = dict(raw_hs)
            hs_in.setdefault("d", d)
            hs_c = clean_hs(hs_in)
            if hs_c is not None:
                info["hs"] = hs_c
                who = resolve(hs_c) if not senders else None
                if who is not None:
                    senders.append((str(who.get("id") or ""), bool(hs_c.get("sk"))))

        with self._lock:
            st = self._state(d, e)
            if not self._its_phone(d, st, senders, lo, now_ms):
                self.last_info = None
                return [], None         # kept on the phone and sent again
            if st["who"] and all(who != st["who"] for who, _cred in senders):
                st["r"] = []            # another member from here on: what the first one sent says nothing about these
            accepted, gone = [], []
            for seq, res in read:
                if seq < lo:
                    continue            # the phone says it has nothing below `lo` any more
                if _in(st["r"], seq):
                    info["dups"] += 1
                elif seq in st["fly"]:
                    continue            # the same envelope by another way, being stored right now: not said yet
                elif res is None:
                    gone.append(seq)
                else:
                    res["seq"] = seq
                    res["via"] = via
                    if not res.get("route") and via in ROUTES:
                        res["route"] = via
                    accepted.append(res)
            fly = {res["seq"] for res in accepted}
            st["fly"] |= fly
            newest = self._newest_t.get(d)
            for res in accepted:
                pt = res.get("t") or 0
                if pt > 0 and (newest is None or pt > newest):
                    newest = pt
            for res in accepted:
                pt = res.get("t") or 0
                if pt > 0 and newest is not None and pt < newest:
                    res["late"] = True
        stored = True
        if accepted and persist is not None:
            try:
                stored = persist(d, e, accepted, senders[-1][1]) is not False
            except OSError:
                stored = False
        with self._lock:
            st["fly"] -= fly
            if not stored:              # nothing is said: the phone keeps them and sends them again
                self.last_info = info
                return [], None
            for seq in gone + sorted(fly):
                _add(st["r"], seq)
            del st["r"][:-MAX_RUNS]
            st["who"], st["cred"], st["at"] = senders[-1][0], senders[-1][1], now_ms
            if newest is not None:
                self._newest_t[d] = max(newest, self._newest_t.get(d) or 0)
            upto = _run_end(st["r"], lo)
        self.last_info = info

        if callable(mirror_ok):
            mirror_ok = bool(mirror_ok())
        if mirror_ok is None and callable(self.mirror_check):
            try:
                mirror_ok = bool(self.mirror_check(d, e, upto, accepted))
            except Exception:  # noqa: BLE001
                mirror_ok = False
        u2 = upto if mirror_ok else 0
        ip, is_sig = self.sign(f"BRLA1|{d}|{e}|{upto}")
        _, is2_sig = self.sign(f"BRLA2|{d}|{e}|{upto}|{u2}")
        ack = {
            "t": "lack", "d": d, "e": e, "upto": upto, "u2": u2,
            "n": b64u(secrets.token_bytes(9)), "ts": now_ms,
            "ip": ip, "is": is_sig, "is2": is2_sig,
        }
        ack.update(self._ack_extra(d, e, env.get("n")))
        team = self._team_size(now_ms)          # every phone counts, also an old one
        if env.get("lk") == 1:                  # a new page only: an old phone's answer is exactly as before
            ack["tn"] = team                    # it sends less often on our own relay when the team is big
            ack["lk"] = 1                       # and reads bundled answers (bridge.py holds them on our relay)
        return accepted, self.seal(ack)

    @staticmethod
    def _correction(env, env_ts, now_ms):
        """Milliseconds to add to the items' own times (0 = keep them as the phone wrote them).

        With `sk` (a page or app that says how much skew it added to `ts`): items are on the phone's raw clock and
        `ts` is raw + sk, so raw + sk is the corrected time - but only while the envelope is fresh (its `ts` within
        FRESH_ENV_MS of this clock), because a stale one cannot be told from a late delivery.
        Without `sk` (older phones): the gap between this clock and `ts` cannot be told from a stale skew or a late
        delivery, so a positive drift is never added; only a `ts` ahead of this clock (inside what _valid_env lets
        through) is taken back, as before."""
        sk = _real(env.get("sk"))
        if sk is not None and abs(sk) <= MAX_CLOCK_DRIFT_MS:
            if abs(now_ms - env_ts) <= FRESH_ENV_MS and abs(sk) > 0:
                return float(sk)
            return 0.0
        drift = now_ms - env_ts
        if drift < -MIN_DRIFT_MS and abs(drift) <= MAX_CLOCK_DRIFT_MS:
            return float(drift)
        return 0.0

    def _team_size(self, now_ms):
        """How many phones were heard in the last quarter of an hour."""
        with self._lock:
            return max(1, len({d for (d, _e), st in self._states.items() if now_ms - st["at"] < 900_000}))

    def _ack_extra(self, d, e, rn):
        """The vehicle fields of an ack (contract section 4): rn = the nonce of the envelope answered, th = tunnel
        label ("" when none), w = 1|0, ws = signature over BRLA4|d|e|rn|th|w. Nothing when no provider is set or the
        envelope has no usable nonce; an old phone ignores them."""
        if not (callable(self.watching) or callable(self.tunnel_name)):
            return {}
        if not isinstance(rn, str) or not (0 < len(rn) <= 64) or not B64U_RE.fullmatch(rn):
            return {}
        try:
            th = str(self.tunnel_name() or "") if callable(self.tunnel_name) else ""
            w = 1 if callable(self.watching) and self.watching() else 0
        except Exception:  # noqa: BLE001 - a provider fault must never stop the ack
            return {}
        if not TUN_RE.fullmatch(th):
            th = ""
        return {"rn": rn, "th": th, "w": w, "ws": self.sign(f"BRLA4|{d}|{e}|{rn}|{th}|{w}")[1]}

    def _inner(self, env):
        """A v2 envelope with its sealed part opened: the outer routing fields (d, e, lo, bl, ts, n) are kept,
        the batch and status come only from the sealed part; None when it cannot be opened."""
        x = env.get("x")
        if not callable(self.inner_open) or not isinstance(x, str) or not B64U_RE.match(x) or len(x) > 2 * MAX_INFLATE:
            return None
        try:
            meta, _payload = self.inner_open(unb64u(x))
        except Exception:  # noqa: BLE001 - sealed for another computer, damaged, or not a sealed item
            return None
        if not isinstance(meta, dict) or not isinstance(meta.get("b"), list):
            return None
        out = {k: v for k, v in env.items() if k not in ("x", "b", "hs")}
        out["v"] = 1
        out["b"] = meta["b"]
        if isinstance(meta.get("hs"), dict):
            out["hs"] = meta["hs"]
        out["sealed"] = True
        return out

    @staticmethod
    def _shape_ok(env, max_batch=60):
        if not env or env.get("t") != "lpos":
            return False
        if type(env.get("v")) is not int or env["v"] != 1:
            return False
        d = env.get("d")
        if not isinstance(d, str) or not DEV_RE.match(d):
            return False
        e = env.get("e")
        if not isinstance(e, str) or not (1 <= len(e) <= 64):
            return False
        b = env.get("b")
        if not isinstance(b, list) or len(b) > max_batch:
            return False
        ts = env.get("ts")
        return _real(ts) is not None

    @classmethod
    def _valid_env(cls, env, max_batch=60, now_ms=None):
        if not cls._shape_ok(env, max_batch):
            return False
        ts = env["ts"]
        if now_ms is None:
            now_ms = time.time() * 1000
        return (now_ms - MAX_ENV_AGE_MS) <= ts <= (now_ms + MAX_ENV_AHEAD_MS)

    @classmethod
    def _off_time_env(cls, env, max_batch=60, now_ms=None):
        if not cls._shape_ok(env, max_batch):
            return False
        ts = env["ts"]
        if now_ms is None:
            now_ms = time.time() * 1000
        return not ((now_ms - MAX_ENV_AGE_MS) <= ts <= (now_ms + MAX_ENV_AHEAD_MS))

    def _state(self, d, e):
        """What came from one phone in one epoch: r = the numbers really received, as runs; fly = being stored now;
        who / cred / at = the member it belongs to, whether a personal code proved it, and when it was heard."""
        st = self._states.pop((d, e), None)
        if st is None:
            st = {"r": [], "fly": set(), "who": "", "cred": False, "at": 0}
            if len(self._states) >= MAX_STATES:
                self._states.pop(next(iter(self._states)))      # the one not heard for longest
        self._states[(d, e)] = st
        return st

    @staticmethod
    def _its_phone(d, st, senders, lo, now_ms):
        """This envelope comes from the phone its outside names. The first member heard keeps the phone. Another one
        takes it over when something of the first is in the same envelope (the phone was handed on), when a personal
        code speaks where none did, when it is the phone `d` itself (the shared code), or when the first was not heard
        for a while."""
        if not senders:
            return False
        last = st["r"][-1][1] if st["r"] else 0
        if last and lo - 1 > last + MAX_JUMP:
            return False
        if not st["who"] or any(who == st["who"] for who, _cred in senders):
            return True
        if not st["cred"] and any(cred or who == d for who, cred in senders):
            return True
        return now_ms - st["at"] >= HAND_ON_MS

    def snapshot(self):
        """What must survive a restart so that nothing is taken twice and no phone changes hands (JSON-able)."""
        with self._lock:
            return {"v": 1, "s": [[d, e, st["who"], int(st["cred"]), st["at"], [list(x) for x in st["r"][-64:]]]
                                  for (d, e), st in self._states.items() if st["who"]]}

    def restore(self, snap, records=()):
        """snapshot() of the last run, and the records journaled since: [{"d", "e", "p": position}]."""
        with self._lock:
            for row in (snap.get("s") if isinstance(snap, dict) else None) or ():
                try:
                    d, e, who, cred, at, runs = row
                    st = self._state(str(d), str(e))
                    st.update(who=str(who), cred=bool(cred), at=int(at),
                              r=sorted([int(a), int(b)] for a, b in runs if 1 <= int(a) <= int(b)))
                except (TypeError, ValueError):
                    continue
            for rec in records:
                p = rec.get("p")
                if isinstance(p, dict) and type(p.get("seq")) is int and rec.get("d") and rec.get("e"):
                    st = self._state(rec["d"], rec["e"])
                    _add(st["r"], p["seq"])
                    if p.get("id"):
                        st.update(who=str(p["id"]), cred=bool(rec.get("c")), at=int(rec.get("at") or st["at"]))


def _real(v):
    """A finite number that came as one, or None (a huge integer has no float and is nobody's time)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except OverflowError:
        return None
    return v if math.isfinite(v) else None


def _in(runs, q):
    i = bisect.bisect_right(runs, [q, math.inf]) - 1
    return i >= 0 and runs[i][1] >= q


def _add(runs, q):
    """Put the number q into the sorted runs [[first, last], ...], joining its neighbours."""
    i = bisect.bisect_right(runs, [q, math.inf])
    if i and runs[i - 1][1] >= q:
        return
    left, right = i and runs[i - 1][1] == q - 1, i < len(runs) and runs[i][0] == q + 1
    if left and right:
        runs[i - 1][1] = runs[i][1]
        del runs[i]
    elif left:
        runs[i - 1][1] = q
    elif right:
        runs[i][0] = q
    else:
        runs.insert(i, [q, q])


def _run_end(runs, lo):
    """The last number received without a hole, counted from `lo` (lo - 1 when `lo` itself is not here)."""
    i = bisect.bisect_right(runs, [lo, math.inf]) - 1
    return runs[i][1] if i >= 0 and runs[i][1] >= lo else lo - 1


class TunnelLink:
    """Cloudflare quick tunnel to the local PhotoServer, downloading cloudflared if missing."""

    WATCH = 120
    BACKOFF = 15

    def __init__(self, port, topic=None):
        from . import bridge

        self.port, self.topic = port, topic
        self._events = queue.Queue()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._tunnel = None
        if bridge.TUNNEL and "{h}" not in bridge.TUNNEL:
            self._events.put(("url", "test"))
        elif bridge.TUNNEL:
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        from . import tunnel

        delay, refused = self.BACKOFF, 0
        while not self._stop.is_set():
            up = None
            try:
                exe = tunnel.find_exe() or tunnel.download(cancelled=self._stop.is_set)
                if self._stop.is_set():
                    return
                t = tunnel.Tunnel(exe, self.port)
                with self._lock:
                    if self._stop.is_set():
                        t.stop()
                        return
                    self._tunnel = t
                started = time.monotonic()
                why = "tunnel startup timed out"
                while not self._stop.is_set():
                    try:
                        kind, val = t.events.get(timeout=1)
                    except queue.Empty:
                        if up is None and time.monotonic() - started > 120:
                            break
                        continue
                    if kind == "url":
                        up = time.monotonic()
                        self._events.put(("url", urllib.parse.urlsplit(val).hostname.split(".")[0]))
                        if self.topic:
                            threading.Thread(target=self._watch, args=(t, val), daemon=True).start()
                    elif kind in ("ended", "error"):
                        why = str(val)
                        break
            except Exception as e:  # noqa: BLE001 - whatever it was, the tunnel is tried again, never given up in silence
                why = str(e)
                if any(word in why.lower() for word in ("pinned", "not signed", "refused exe")):
                    # a cut download, an antivirus at the file, or a wrong program (never started): once more soon, then
                    # every hour, so that 55 MB are not downloaded again and again
                    refused += 1
                    delay = 60 if refused == 1 else 3600
            finally:
                self._close()
            if self._stop.is_set():
                return
            self._events.put(("down" if up is not None else "error", why))
            if up is not None and time.monotonic() - up >= 600:
                delay = self.BACKOFF
            if self._offline_wait():   # no internet was the reason: start at once when it is back, with no long pause
                delay = self.BACKOFF
                continue
            self._stop.wait(delay * random.uniform(1, 1.25))
            delay = min(600, delay * 2)

    NET = "https://www.cloudflare.com/cdn-cgi/trace"
    NET_POLL = 10

    def _offline_wait(self):
        """Wait while this computer has no internet. True when there was none (and now there is, or we stop)."""
        if self._stop.is_set() or self._online():
            return False
        while not self._stop.wait(self.NET_POLL):
            if self._online():
                return True
        return True

    @classmethod
    def _online(cls):
        """This computer has internet. Any answer counts: cloudflare.com refuses programs with a 403, and taking that for
        "no internet" meant that a dead tunnel was never replaced."""
        try:
            with urllib.request.urlopen(cls.NET, timeout=10):
                return True
        except urllib.error.HTTPError:
            return True
        except (OSError, http.client.HTTPException):   # a broken answer (a sign-in page's gateway) is not internet
            return False

    @staticmethod
    def _reachable(url, data=None):
        try:
            with urllib.request.urlopen(url, data=data, timeout=10) as r:
                return r.status == 200
        except (OSError, http.client.HTTPException):
            return False

    def _watch(self, t, url):
        misses, seen, every = 0, False, self.WATCH
        while not self._stop.wait(every) and self._tunnel is t:
            if self._reachable(url.rstrip("/") + "/x/" + self.topic, b""):
                misses, seen, every = 0, True, self.WATCH
                continue
            every = min(self.WATCH, 30)
            if not self._online():   # no internet here: that says nothing about the address; look again soon
                misses = 0
                continue
            misses += 1
            # an office network that never lets this computer reach the address says nothing about the phones
            if seen and misses >= 4 and not self._stop.is_set():
                t.events.put(("error", "unreachable"))
                return

    def poll(self):
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def _close(self):
        with self._lock:
            t, self._tunnel = self._tunnel, None
        if t is not None:
            t.events.put(("ended", "stopped"))   # wake the reader even while the process starts
            t.stop()

    def stop(self):
        self._stop.set()
        self._close()
