"""The photo server: the phone opens a page served by this PC (QR code, no app), takes a
photo, and the page sends the photo with its position, accuracy, compass direction, kind
and note. Every photo is written to the photo folder before the phone is told it arrived,
so a photo the phone saw confirmed is on this PC's disk.

The page keeps photos it could not send (no signal, PC asleep) in the phone's browser
storage and sends them when the connection is back; each photo carries an id made on the
phone, so a photo sent twice is kept once.

Over the local network the page is HTTPS with this PC's own certificate (see
gps/browser.py); from anywhere it goes through a temporary tunnel (tunnel.py) that only
passes the bytes through. A random token in the address keeps everyone else out.
"""
from collections import deque
import base64
import datetime as dt
import hashlib
import json
import math
import os
import queue
import re
import secrets
import ssl
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from ..gps import walkfit as _wf
from ..i18n import tr
from ..journal import append_line
from ..local_server import ExclusiveServer
from ..safe_write import write_small
from . import (heading, page_access, page_avg, page_copy, page_day, page_export, page_gnss, page_heading, page_nav,
               page_notices, page_quality, page_safe, page_scan, page_shift, photo_quality)
from .plain import PlainError
from .capture import DEV_RE as CAP_DEV_RE, JOB_ID_RE, TEXT_PATTERNS, _barcode, clean_cap, clean_gps

# What the phone page honours of the Tier B template keys (names as capture.schema_features gives them). The editor
# shows a control only for a feature listed here (capture_library.phone_features), so add a name only when the page
# really does what the key says.
CAP_FEATURES = ("hint", "unit", "dec", "default", "cond", "len", "pat", "other", "node_hint", "shot", "pages",
                "new_types")

PHOTO_PORT = 10112
MAX_PHOTO = 40 * 1024 * 1024
LOG_NAME = "photos.jsonl"
CONSENTS_NAME = "consents.jsonl"
BLOCKED_NAME = "blocked_devices.json"
LET_IN_NAME = "let_in.json"      # when a phone was last let in again: {"at": ms}
REJECTED_NAME = "rejected.jsonl"
DEVICES_NAME = "devices.json"   # the public key each member's (or device's) phone first signed with: {key: {...}}
SURVEYOR_KEYS_NAME = "surveyor_keys.json"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/heic": "heic", "image/heif": "heif"}


class BlockedDeviceError(PermissionError):
    """Raised when a photo comes from a device_id that the computer has blocked."""

    def __init__(self, device_id, reason=""):
        super().__init__(reason or "device blocked")
        self.device_id = device_id
        self.reason = reason or "device blocked"


def sniff(data):
    """File extension from the first bytes, or None when it is not a photo."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"heis", b"hevc"):
        return "heic"
    return None


T_MAX = 4_102_444_800_000        # ms: the year 2100. No phone's time is later, and Windows has no such date


def _num(v, lo=None, hi=None):
    if v is None or isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    if v != v or v in (math.inf, -math.inf) or (lo is not None and v < lo) or (hi is not None and v > hi):
        return None      # NaN and infinity are never a number a phone may send
    return v


def _text(v, n):
    # a phone that cuts a text in the middle of an emoji sends half of it: no file and no layer can keep that half
    return str(v).encode("utf-8", "ignore").decode("utf-8").strip()[:n] if v not in (None, "") else ""


def clean_meta(m, form=()):
    """Checked record of what the phone sent; ValueError when it cannot be kept."""
    if not isinstance(m, dict) or not ID_RE.match(str(m.get("id", ""))):
        raise ValueError("bad id")
    lat, lon = _num(m.get("lat"), -90, 90), _num(m.get("lon"), -180, 180)
    if lat is None or lon is None:
        raise ValueError("no position")
    t = _num(m.get("t"), 0, T_MAX)
    t_raw, shifted = t, False
    if t and m.get("tu") == 1:
        dt_corr = _num(m.get("dt"))
        if dt_corr is not None:
            dt_corr = max(-30.0 * 86400 * 1000, min(30.0 * 86400 * 1000, dt_corr))
            t = max(0.0, t + dt_corr)
            shifted = abs(dt_corr) > 3600 * 1000   # a correction over an hour is shown, never silent
    when = dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc) if t else dt.datetime.now(dt.timezone.utc)
    by = _text(m.get("surveyor") or m.get("by"), 40)
    dev_id = _text(m.get("device_id"), 64)
    if dev_id and not DEV_RE.match(dev_id):
        dev_id = ""
    route = str(m.get("route") or "")
    route = route if route in ("lan", "direct", "relay", "peer", "tunnel", "drive", "r2", "bundle") else ("relay" if m.get("preview") else "")
    out = {"id": m["id"], "lat": lat, "lon": lon, "acc": _num(m.get("acc"), 0),
           "alt": _num(m.get("alt")), "heading": _num(m.get("heading"), 0, 360),
           "compass": _num(m.get("compass"), 0, 360), "fix_age": _num(m.get("fix_age")),
           "taken": when.isoformat(timespec="seconds"), "kind": _text(m.get("kind"), 80),
           "note": _text(m.get("note"), 500), "device": _text(m.get("device"), 80), "by": by,
           "surveyor": by or tr("Unknown"), "device_id": dev_id, "route": route,
           "fields": clean_values(form, m.get("f")),
           # a position averaged on the phone: readings kept and their spread in metres
           "avg_n": _num(m.get("avg_n"), 1, 100000), "avg_sd": _num(m.get("avg_sd"), 0, 10000),
           # inside a building: the level and the room whose code was scanned
           "level": _int(m.get("level"), -20, 300), "unit": _text(m.get("unit"), 40),
           # relay fallback sends a small preview first; the original replaces it when a direct link opens
           "preview": bool(m.get("preview"))}
    if m.get("_plain") is True:
        out["plain"] = 1        # it came as a normal picture, not encrypted (handover.open)
    raw = raw_answers(form, m.get("f"))
    if raw:
        out["f_raw"] = raw
    cap = clean_cap(m.get("cap"))
    if cap is not None:
        out["cap"] = cap
    if t_raw and abs(t - t_raw) > 120 * 1000:
        # the time the phone's own clock gave, kept beside the corrected one
        out["taken_raw"] = dt.datetime.fromtimestamp(t_raw / 1000, dt.timezone.utc).isoformat(timespec="seconds")
    if shifted and t_raw:
        out["time_shift"] = True
    avg_best = _num(m.get("avg_best"), 0, 100000)
    if avg_best is not None:
        out["avg_best"] = avg_best
    avg_dur = _num(m.get("avg_dur"), 0, 86400)
    if avg_dur is not None:
        out["avg_dur"] = avg_dur
    avg_raw = _int(m.get("avg_raw"), 0, 100000)
    if avg_raw is not None:
        out["avg_raw"] = avg_raw
    avg_m = m.get("avg_m")
    if isinstance(avg_m, str) and avg_m in ("m", "a", "r"):
        out["avg_m"] = avg_m
    if isinstance(m.get("avg_ok"), bool):
        out["avg_ok"] = m["avg_ok"]
    seq = _int(m.get("seq"), 0, 1_000_000_000)
    if seq is not None:
        out["seq"] = seq
    gq = clean_gq(m.get("gq"))
    if gq is not None:
        out["gq"] = gq
    # a photo the phone placed by steps under a poor sky: the office later moves it when the segment is closed
    ws = clean_ws(m.get("ws"))
    if ws is not None:
        out["ws"] = ws
        out["pos_src"] = "steps"
        out["est_r"] = ws["r"]
        out["est_state"] = "open" if ws["i"] is not None else "unfitted"
        out["lat0"], out["lon0"] = lat, lon
    # the camera direction and the picture-quality record: each cleaner returns None for anything that fails a bound
    # (the whole record is dropped, never half of it); a cleaner that fails on hostile input must not cost the photo
    try:
        hd = heading.clean_hd(m.get("hd"))
    except (ValueError, TypeError, ArithmeticError):
        hd = None
    if hd is not None:
        out["hd"] = hd
        try:
            az = heading.fields(hd, lat, lon, out["alt"], when.timestamp() * 1000)
        except (ValueError, TypeError, ArithmeticError):
            az = None
        if isinstance(az, dict):
            out.update({k: az[k] for k in heading.AZ_KEYS if az.get(k) is not None})
    try:
        pq = photo_quality.clean_pq(m.get("pq"))
    except (ValueError, TypeError, ArithmeticError):
        pq = None
    if pq is not None:
        out["pq"] = pq
        out["pq_r"], out["pq_s"] = pq.get("r"), pq.get("s")
    return out



def clean_ws(w):
    """The step-position record a photo carries when the phone placed it by steps (page_shift.py walkShot): the shift,
    the open segment (i, None when none was open), the steps taken in it, the radius the phone gave (None when its step
    length is not calibrated), the age of the last fix and the page's own poor fix. None when it is not a version 1
    record or its shift is not a plain id. Every figure is bounds-checked; unknown keys are dropped."""
    if not isinstance(w, dict) or w.get("v") != 1 or isinstance(w.get("v"), bool):
        return None
    sh = w.get("sh")
    if not isinstance(sh, str) or not SH_RE.match(sh):
        return None
    n = _small(w.get("n"), 0, WALK_CHUNKS * WALK_N_MAX)     # the steps of one whole segment at most
    if n is None:
        return None
    i = w.get("i")
    if i is not None:
        i = _small(i, 0, WALK_SEG_MAX)
        if i is None:
            return None
    out = {"v": 1, "sh": sh, "i": i, "n": n}
    def real(v, lo, hi):      # a real number, not a string or a flag that happens to convert
        return _num(v, lo, hi) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    r = real(w.get("r"), 0, 100_000)
    out["r"] = None if r is None else round(r, 1)
    age = real(w.get("age"), 0, 86_400)
    if age is not None:
        out["age"] = round(age, 1)
    # the anchors behind the phone's estimate (0 to 6) and its 95% ellipse [major, minor, bearing]: a value that fails its
    # bound is dropped and the record kept; an older phone sends neither, a newer one sends el as null without a radius
    k = _small(w.get("k"), 0, 6)
    if k is not None:
        out["k"] = k
    el = w.get("el")
    if isinstance(el, (list, tuple)) and len(el) == 3:
        mj, mn, bg = real(el[0], 0, 100_000), real(el[1], 0, 100_000), real(el[2], 0, 180)
        if None not in (mj, mn, bg) and mn <= mj and bg < 180:
            out["el"] = [round(mj, 1), round(mn, 1), round(bg, 1) % 180.0]
    raw = w.get("raw")
    if isinstance(raw, (list, tuple)) and len(raw) in (2, 3):
        la, lo = real(raw[0], -90, 90), real(raw[1], -180, 180)
        ac = real(raw[2], 0, 1_000_000) if len(raw) == 3 else None
        if la is not None and lo is not None:
            out["raw"] = [round(la, 6), round(lo, 6)] + ([] if ac is None else [round(ac, 1)])
    return out


GQ_CLASSES = ("A", "B", "C", "N")
GQ_FLAGS = ("flat", "lowsky", "moved", "drift")


def clean_gq(g):
    """The location-quality record the phone sends with a photo (page_gnss.py), every figure bounds-checked; None when
    it is not a version 1 record. Unknown keys are dropped, so an older computer ignores what a newer phone adds."""
    if not isinstance(g, dict) or g.get("v") != 1 or g.get("src") not in ("app", "web"):
        return None
    out = {"v": 1, "src": g["src"]}
    if g.get("cls") in GQ_CLASSES:
        out["cls"] = g["cls"]
    for key, hi in (("su", 200), ("sv", 200), ("l5", 200), ("rej", 100_000), ("tilt", 180)):
        v = _int(g.get(key), 0, hi)
        if v is not None:
            out[key] = v
    for key, hi in (("cn", 80), ("hd", 99), ("r68", 100_000), ("r95", 200_000), ("ne", 1000)):
        v = _num(g.get(key), 0, hi)
        if v is not None:
            out[key] = round(v, 2)
    if isinstance(g.get("ft"), bool):
        out["ft"] = g["ft"]
    fl = g.get("fl")
    if isinstance(fl, list):
        out["fl"] = [f for i, f in enumerate(fl) if isinstance(f, str) and f in GQ_FLAGS and f not in fl[:i]]
    return out


def _int(v, lo, hi):
    v = _num(v, lo, hi)
    return int(v) if v is not None and v == int(v) else None


DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def clean_pos(m):
    """A phone's own position for the team map; None when it cannot be used."""
    if not isinstance(m, dict) or not DEV_RE.match(str(m.get("id", ""))):
        return None
    lat, lon = _num(m.get("lat"), -90, 90), _num(m.get("lon"), -180, 180)
    if lat is None or lon is None:
        return None
    t = _num(m.get("t"), 0, T_MAX)
    if t and m.get("tu") == 1:
        dt_corr = _num(m.get("dt"))
        if dt_corr is not None:
            dt_corr = max(-30.0 * 86400 * 1000, min(30.0 * 86400 * 1000, dt_corr))
            t = max(0.0, t + dt_corr)
    when = dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc) if t else dt.datetime.now(dt.timezone.utc)
    net, eff, route = str(m.get("net") or ""), str(m.get("eff") or ""), str(m.get("route") or "")
    tm = str(m.get("tm") or "")
    out = {"id": m["id"], "name": _text(m.get("name"), 40), "lat": lat, "lon": lon, "acc": _num(m.get("acc"), 0),
            "heading": _num(m.get("heading"), 0, 360), "cog": _num(m.get("cog"), 0, 360),
            "seen": when.isoformat(timespec="seconds"),
            "alt": _num(m.get("alt")), "speed": _num(m.get("speed"), 0, 200), "t": t,
            "sk": _text(m.get("sk"), 64),
            "tm": tm if tm in ("off", "photo", "1", "5", "15", "live") else "",
            # the phone's link, for the team list: Wi-Fi or mobile data, the time to the computer and back
            # (ms; measured by the phone, or by this computer over the bridge), the route, the battery
            "net": net if net in NETS else "", "eff": eff if eff in ("slow-2g", "2g", "3g", "4g") else "",
            "down": _num(m.get("down"), 0, 10000), "ping": _num(m.get("ping"), 0, 120000),
            "crtt": _num(m.get("crtt"), 0, 60000),
            "route": route if route in ("lan", "direct", "relay", "peer", "mqtt", "org", "own", "tunnel", "drive", "r2") else "",
            "bat": _num(m.get("bat"), 0, 1), "chg": m.get("chg") is True,
            # shift mode (page_shift.py): the shift this position belongs to, and whether a browser or the app sent it
            "sh": _shift_id(m.get("sh")), "src": m.get("src") if m.get("src") in ("web", "app") else ""}
    # vehicle tracking (contract 5): added only when the phone sent them, so an older phone's result is unchanged
    st = m.get("st")
    if isinstance(st, str) and st in VEH_STATES:
        out["st"] = st
    for key, hi in (("pe", 1000), ("vm", 200)):
        v = _num(m.get(key), 0, hi)
        if v is not None:
            out[key] = round(v, 2)
    gt = _num(m.get("gt"), 1, GT_MAX)
    if gt is not None:
        out["gt"] = int(gt)
    return out


VEH_STATES = ("m", "s", "p")        # moving, stopped, parked
GT_MAX = T_MAX                      # GNSS time of a fix, ms
BEATS_PER_DAY = 400                 # parked beats per device per day (the store enforces it)


SH_RE = re.compile(r"^[A-Za-z0-9_-]{6,16}$")
GAP_WHY = ("hidden", "nofix", "denied", "gpsoff", "killed", "silent")
SHIFT_EVS = ("start", "end", "pause", "resume")
SHIFT_WHY = ("user", "hours", "cap", "consent", "perm", "killed")
SAVER_EVS = ("saver", "saveroff")           # the worker's phone went to (or left) saving mode
SAVER_WHY = ("battery", "user")
WALK_WHY = ("carry", "ride", "pause", "end", "cap", "lost")     # why a walk segment ended without a closing fix
WALK_N_MAX = 600                    # steps in one chunk
WALK_CHUNKS = 64                    # chunks of one segment (numbered 0..63)
WALK_SEG_MAX = 65535                # segment numbers of a shift
WALK_D_MAX = 7_200_000              # the length of one chunk, ms
STILL_SC_MAX = 200_000              # steps counted in a shift


def _shift_id(v):
    return v if isinstance(v, str) and SH_RE.match(v) else ""


def _marker_base(m):
    if not isinstance(m, dict) or not DEV_RE.match(str(m.get("id", ""))):
        return None
    sh = _shift_id(m.get("sh"))
    t = _num(m.get("t"), 1, T_MAX)
    if not sh or not t:
        return None
    return {"id": m["id"], "name": _text(m.get("name"), 40), "sk": _text(m.get("sk"), 64), "sh": sh, "t": int(t),
            "src": m.get("src") if m.get("src") in ("web", "app") else ""}


def clean_gap(m):
    """A shift gap reported by the phone: from t - dur to t no position could be taken."""
    out = _marker_base(m)
    dur = _num(m.get("dur"), 1, 13 * 3600 * 1000) if out else None
    if out is None or dur is None:
        return None
    out.update(k="gap", dur=int(dur), why=m.get("why") if m.get("why") in GAP_WHY else "silent")
    return out


def clean_event(m):
    """A shift event: started, ended, paused or resumed, and why; or the worker's saving mode on / off (walk shifts)."""
    out = _marker_base(m)
    if out is not None and m.get("ev") in SAVER_EVS:
        out.update(k="shev", ev=m["ev"], why=m.get("why") if m.get("why") in SAVER_WHY else "user")
        return out
    if out is None or m.get("ev") not in SHIFT_EVS:
        return None
    out.update(k="shev", ev=m["ev"], why=m.get("why") if m.get("why") in SHIFT_WHY else "user")
    return out


def clean_beat(m):
    """A parked beat of a vehicle (g=3): the phone is alive and parked; no coordinates. The state is always parked,
    whatever the phone wrote."""
    out = _marker_base(m)
    bat = _num(m.get("bat"), 0, 1) if out else None
    if out is None or bat is None:
        return None
    out.update(k="beat", st="p", bat=round(bat, 3), chg=m.get("chg") is True)
    return out


def _fix3(f):
    """[lat, lon, acc] of a walk segment's end, checked and rounded; None when it is not usable."""
    if not _wf.valid_fix(f):
        return None
    acc = f[2] if len(f) > 2 else 0.0
    return [round(float(f[0]), 7), round(float(f[1]), 7), round(float(acc), 1)]


def _small(v, lo, hi):
    """An integer of the wire (true integers only: a float or a bool is refused)."""
    return v if type(v) is int and lo <= v <= hi else None


def clean_walk(m):
    """One chunk of a walk segment (g=4): the steps (a heading byte and a time byte each) between two fixes.
    Every field is checked against its cap; None when the chunk cannot be kept. Chunk 0 carries the opening fix (a),
    only the last chunk (e=1) may carry the closing fix (b), h and s must be canonical base64url of exactly n bytes."""
    out = _marker_base(m)
    if out is None or not isinstance(m, dict):
        return None
    t = _num(m.get("t"), 1, GT_MAX)
    d, i, c, e = (_small(m.get("d"), 1, WALK_D_MAX), _small(m.get("i"), 0, WALK_SEG_MAX),
                  _small(m.get("c"), 0, WALK_CHUNKS - 1), _small(m.get("e"), 0, 1))
    n = _small(m.get("n"), 1, WALK_N_MAX)
    if t is None or None in (d, i, c, e, n):
        return None
    h, s = m.get("h"), m.get("s")
    if not isinstance(h, str) or not isinstance(s, str) or _wf.decode_steps(h, s, n, WALK_N_MAX) is None:
        return None
    a, b = m.get("a"), m.get("b")
    if (c == 0) != (a is not None):
        return None                     # the opening fix belongs to chunk 0, and chunk 0 must have it
    if a is not None:
        a = _fix3(a)
        if a is None:
            return None
    if b is not None:
        if not e:
            return None                 # only the last chunk can be closed by a fix
        b = _fix3(b)
        if b is None:
            return None
    out.update(k="walk", t=int(t), d=d, i=i, c=c, e=e, n=n, h=h, s=s)
    if a is not None:
        out["a"] = a
    if b is not None:
        out["b"] = b
    z = m.get("z")
    if z is not None:
        zc = _wf.z_from_wire(z)
        if zc is not None and 0.0 <= z[1] < 360.0:
            out["z"] = [round(float(z[0]), 3), round(float(z[1]), 1)]
    f = _small(m.get("f"), 0, 2)
    if f is not None:
        out["f"] = f
    lost = _small(m.get("lost"), 0, WALK_N_MAX)
    if lost is not None:
        out["lost"] = lost
    why = m.get("why")
    if isinstance(why, str) and why in WALK_WHY:
        out["why"] = why
    return out


def clean_still(m):
    """A standing beat of a walk shift (g=5): the phone is alive and standing, with its step count and battery."""
    out = _marker_base(m)
    if out is None or not isinstance(m, dict):
        return None
    sc, bat = _small(m.get("sc"), 0, STILL_SC_MAX), _small(m.get("bat"), 0, 100)
    t = _num(m.get("t"), 1, GT_MAX)
    if sc is None or bat is None or t is None:
        return None
    out.update(k="still", t=int(t), sc=sc, bat=round(bat / 100.0, 3), chg=m.get("chg") is True)
    return out


def clean_track(m):
    """One item of a phone's position stream: a position, a gap marker (g=1), a shift event (g=2), a beat (g=3),
    a walk segment chunk (g=4) or a standing beat (g=5)."""
    if isinstance(m, dict) and m.get("g") == 1:
        return clean_gap(m)
    if isinstance(m, dict) and m.get("g") == 2:
        return clean_event(m)
    if isinstance(m, dict) and m.get("g") == 3:
        return clean_beat(m)
    if isinstance(m, dict) and m.get("g") == 4:
        return clean_walk(m)
    if isinstance(m, dict) and m.get("g") == 5:
        return clean_still(m)
    return clean_pos(m)


def track_event(item):
    """The server event kind for a cleaned item of the position stream."""
    return {"gap": "gap", "shev": "shev", "beat": "beat", "walk": "walk", "still": "still"}.get(item.get("k"), "pos")


HS_MODES = ("off", "photo", "1", "5", "15", "live")


def clean_hs(m):
    """A coordinate-free status heartbeat from the phone (`hs`); None when invalid."""
    if not isinstance(m, dict):
        return None
    d = str(m.get("d") or m.get("id") or "")
    if not DEV_RE.match(d):
        return None
    raw_q = m.get("q")
    if isinstance(raw_q, (list, tuple)) and len(raw_q) == 4:
        q = []
        for x in raw_q:
            v = _int(x, 0, 1_000_000)
            q.append(v if v is not None else 0)
    else:
        q = [0, 0, 0, 0]
    old = _num(m.get("old"), 0, T_MAX)
    old = int(old) if old else None
    lp = _int(m.get("lp"), 0, 1_000_000)
    tm = str(m.get("tm") or "")
    tm = tm if tm in HS_MODES else ""
    cs = _int(m.get("cs"), 0, 1_000_000_000)
    ps = m.get("ps") if isinstance(m.get("ps"), bool) else None
    t = _num(m.get("t"), 0, T_MAX)
    t = int(t) if t else int(time.time() * 1000)
    route = str(m.get("route") or "")
    route = route if route in ("lan", "direct", "relay", "peer", "mqtt", "org", "own", "tunnel", "drive", "r2") else ""
    out = {
        "id": d,
        "d": d,
        "name": _text(m.get("n") or m.get("name"), 40),
        "n": _text(m.get("n") or m.get("name"), 40),
        "sk": _text(m.get("sk"), 64),
        "q": q,
        "old": old,
        "lp": lp if lp is not None else 0,
        "tm": tm,
        "cs": cs if cs is not None else 0,
        "ps": ps,
        "t": t,
        "route": route,
    }
    for k in ("mem", "bd", "orph", "ct", "rv", "ex"):
        v = _int(m.get(k), 0, 1_000_000_000)
        if v is not None:
            out[k] = v
    sf = _int(m.get("sf"), 0, 2)   # shift: 0 none, 1 in the browser (screen on), 2 in the app
    if sf is not None:
        out["sf"] = sf
    gc = _int(m.get("gc"), 0, 3)   # this phone's GNSS class from its own check: 0 N (no raw), 1 C, 2 B, 3 A; absent = unknown
    if gc is not None:
        out["gc"] = gc
    return out


NETS = ("wifi", "cellular", "ethernet", "bluetooth", "wimax", "none", "other", "unknown")


MAX_GUIDE = 200_000  # bytes: goes to the phones in one message


def guide_bytes(v, items):
    """The guide the PC sends to the phones: points to reach, lines and boundaries to walk.
    items: [{"k": "pt"|"line"|"poly", "n": name, "c": coordinates (lon, lat)}]."""
    def r(c):
        return [round(c[0], 7), round(c[1], 7)]

    out, size = [], 0
    for it in items:
        k = it.get("k")
        if k == "pt":
            c = r(it["c"])
        elif k in ("line", "poly"):
            c = [[r(x) for x in part] for part in it["c"] if len(part) >= (3 if k == "poly" else 2)]
            if not c:
                continue
        else:
            continue
        one = {"k": k, "n": _text(it.get("n"), 60), "c": c}
        size += len(json.dumps(one, ensure_ascii=False).encode("utf-8"))
        if size > MAX_GUIDE:
            break
        out.append(one)
    return json.dumps({"v": v, "items": out}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), len(out)


MAX_INDOOR = 400_000  # bytes: the rooms of a building, sent once


def indoor_payload(levels, units):
    """The indoor map for the phones: where each room is, so a scanned room code places the photo.
    levels: [{"id": int, "name": str}]; units: [{"id", "lv", "n", "num", "cat", "c": rings (lon, lat),
    "p": [lon, lat] a point inside, "r": metres from that point to the far side}]."""
    def r(c):
        return [round(c[0], 7), round(c[1], 7)]

    out, size = [], 0
    for u in units:
        uid = _text(u.get("id"), 40)
        rings = [[r(x) for x in ring] for ring in u.get("c") or () if len(ring) >= 3]
        if not uid or not rings or not u.get("p"):
            continue
        one = {"id": uid, "lv": int(u.get("lv") or 0), "n": _text(u.get("n"), 60), "num": _text(u.get("num"), 20),
               "cat": _text(u.get("cat"), 20), "c": rings, "p": r(u["p"]), "r": round(float(u.get("r") or 5), 1)}
        size += len(json.dumps(one, ensure_ascii=False).encode("utf-8"))
        if size > MAX_INDOOR:
            break
        out.append(one)
    lv = [{"id": int(x["id"]), "name": _text(x.get("name"), 40)} for x in levels]
    return {"levels": lv, "units": out}


# ---- the form: questions the user designs on the PC, answered on the phone with each photo ----
FIELD_TYPES = ("text", "number", "integer", "choice", "multi", "yesno", "date", "barcode")
# the barcode reader worker (scan.js): runs wasm, fetches nothing (same as the photos site _headers)
SCAN_WORKER_CSP = "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'none'"
MAX_FIELDS, MAX_CHOICES = 30, 50
# columns the photos layer has already (dock.FIELDS) - a question never takes one of these names
RESERVED = {"fid", "geom", "geometry", "photo_id", "photo", "taken", "kind", "note", "accuracy_m", "altitude",
            "compass", "heading", "fix_age_s", "device", "avg_n", "avg_sd_m", "avg_best_m", "avg_dur_s", "level_id", "unit_id",
            "surveyor", "device_id", "job_id", "job_item",
            # location quality (dock.FIELDS, from the photo's gq record)
            "gnss_class", "gnss_sats", "gnss_l5", "gnss_cn0", "gnss_hdop", "acc68_m", "acc95_m", "gnss_flags",
            "pos_source", "est_radius_m", "est_state", "est_anchors",
            # camera direction (dock.FIELDS, from the photo's hd record) and picture quality (from its pq record)
            "az_mag", "az_decl", "az_true", "az_method", "az_tilt", "az_acc", "az_lag", "pq", "pq_sharp"}
NAME_RE = re.compile(r"^[^\W\d]\w{0,29}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def column_name(label, taken):
    """A column name for a question: its words joined by _, not used yet."""
    label = "".join(c for c in label if unicodedata.category(c) != "Mn")  # tashkeel and accents are not letters
    n = re.sub(r"\W+", "_", label.strip().lower()).strip("_")[:30] or "field"
    if not NAME_RE.match(n):
        n = ("f_" + n)[:30]
    base, i = n, 2
    while n in taken or n in RESERVED:
        n = f"{base[:26]}_{i}"
        i += 1
    return n


def clean_form(form):
    """The form as Biruni keeps it: at most 30 questions, each with a label, a type and a
    column name that never changes (renaming a question keeps its column)."""
    out, taken = [], set()
    for f in form if isinstance(form, list) else ():
        if not isinstance(f, dict) or not _text(f.get("label"), 60):
            continue
        t = f.get("type") if f.get("type") in FIELD_TYPES else "text"
        name = _text(f.get("name"), 30)
        if not NAME_RE.match(name) or name in taken or name in RESERVED:
            name = column_name(_text(f.get("label"), 60), taken)
        taken.add(name)
        d = {"name": name, "label": _text(f.get("label"), 60), "type": t,
             "req": bool(f.get("req")), "keep": bool(f.get("keep"))}
        if t in ("choice", "multi"):
            choices = []
            for c in f.get("choices") or ():
                c = _text(c, 60)
                if c and c not in choices:
                    choices.append(c)
            if not choices:
                continue
            d["choices"] = choices[:MAX_CHOICES]
        elif t in ("number", "integer"):
            lo, hi = _num(f.get("min")), _num(f.get("max"))
            if lo is not None and hi is not None and lo > hi:
                lo, hi = hi, lo
            d["min"], d["max"] = lo, hi
        out.append(d)
        if len(out) == MAX_FIELDS:
            break
    return out


def clean_values(form, values):
    """The answers that fit the form, checked again here (the phone checks them first). A value
    that does not fit is left out - the photo itself is always kept."""
    out = {}
    values = values if isinstance(values, dict) else {}
    for f in form:
        v, t = values.get(f["name"]), f["type"]
        if v is None or v == "" or v == []:
            continue
        if t == "text":
            v = _text(v, 250)
        elif t == "barcode":
            v = _barcode(v)
        elif t in ("number", "integer"):
            v = _num(v, f.get("min"), f.get("max"))
            if v is None or (t == "integer" and v != int(v)):
                continue
            v = int(v) if t == "integer" else v
        elif t == "choice":
            v = _text(v, 60)  # a choice removed since the photo was taken is still kept
        elif t == "multi":
            v = "; ".join(x for x in (_text(x, 60) for x in (v if isinstance(v, list) else [v])) if x)[:500]
        elif t == "yesno":
            if not isinstance(v, bool):
                continue
        elif t == "date":
            v = _text(v, 10)
            try:
                dt.date.fromisoformat(v)
            except ValueError:
                continue
            if not DATE_RE.match(v):
                continue
        if v != "":
            out[f["name"]] = v
    return out


def raw_answers(form, values):
    """Answers to questions that are not in `form`: this computer has no form (a backup PC, an import while nothing is
    received) or the question was removed since. Kept as they came, within bounds, until a form has them."""
    known, out = {f["name"] for f in form}, {}
    for name, v in (values.items() if isinstance(values, dict) else ()):
        if len(out) >= MAX_FIELDS:
            break
        if not isinstance(name, str) or name in known or name in RESERVED or not NAME_RE.match(name):
            continue
        if isinstance(v, str):
            v = _text(v, 250)
        elif isinstance(v, list):
            v = [t for t in (_text(x, 60) for x in v[:MAX_CHOICES] if isinstance(x, str)) if t]
        elif not isinstance(v, bool):
            v = _num(v)
            v = int(v) if v is not None and v == int(v) and abs(v) < 2 ** 53 else v
        if v is not None and v != "" and v != []:
            out[name] = v
    return out


def known_answers(form, rec):
    """Give a record its answers when the form that has their questions is here; True when it got any."""
    raw = rec.get("f_raw")
    if not form or not isinstance(raw, dict):
        return False
    have = rec.get("fields") if isinstance(rec.get("fields"), dict) else {}
    new = {k: v for k, v in clean_values(form, raw).items() if k not in have}
    if new:
        rec["fields"] = dict(have, **new)
    return bool(new)


# what a record says when its phone has no name, in every language Biruni wrote it
NAMELESS = {"Unknown", "غير معروف", "Desconocido", "Desconhecido", "Inconnu", "Bilinmiyor", "نامعلوم", "(no name)",
            "(بدون اسم)", "(sin nombre)", "(sem nome)", "(sans nom)", "(adsız)", "(بی\u200cنام)"}


def nameless(name):
    return not name or name in NAMELESS or name in (tr("Unknown"), tr("(no name)"))


def is_member(device, rec_names, devices, names):
    """A record (its device id and the names on it) belongs to the member who has these device ids and names. "Unknown"
    is no name: it only stands for records without a device id, and only when the member has none either."""
    if device and device in devices:
        return True
    return any(n and n in names and (not nameless(n) or (not devices and not device)) for n in rec_names)


def read_blocked(folder):
    """Blocked device_ids of the folder: {device_id: {"reason": str, "at": str, "name": str}}."""
    try:
        with open(os.path.join(folder, BLOCKED_NAME), encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def read_let_in(folder):
    """When this office last let a phone in again (approved, unblocked, a new code), ms; 0: never."""
    try:
        with open(os.path.join(folder, LET_IN_NAME), encoding="utf-8") as f:
            at = json.load(f).get("at")
        return at if type(at) is int and 0 < at < T_MAX else 0
    except (OSError, ValueError, AttributeError, RecursionError):
        return 0


def write_blocked(folder, blocked):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, BLOCKED_NAME)
    part = path + ".part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(blocked, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)


def read_rejected(folder):
    """Every rejected photo attempt logged in rejected.jsonl."""
    out = []
    try:
        with open(os.path.join(folder, REJECTED_NAME), encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("device_id"):
                    out.append(r)
    except OSError:
        pass
    return out


def read_surveyor_keys(folder):
    """Surveyor QR mode and per-surveyor secret keys:
    {"qr_mode": "shared" | "per_surveyor", "surveyors": {srv_id: {"id", "name", "secret", "revoked", "reason", "at"}}}.
    On disk a secret is kept as "secret_p", encrypted for this Windows user (DPAPI): the entries returned here carry
    it as "secret". A file copied to another computer or user cannot be decrypted: its secrets come back empty
    (nobody can sign in with a personal QR code until new ones are issued) and "lost" counts them."""
    try:
        with open(os.path.join(folder, SURVEYOR_KEYS_NAME), encoding="utf-8") as f:
            d = json.load(f)
            if isinstance(d, dict):
                mode = d.get("qr_mode") if d.get("qr_mode") in ("shared", "per_surveyor") else "shared"
                survs = d.get("surveyors") if isinstance(d.get("surveyors"), dict) else {}
                lost = plain = 0
                for e in survs.values():
                    if not isinstance(e, dict):
                        continue
                    sp = e.get("secret_p")
                    if sp and not e.get("secret"):
                        from .tunnel import unprotect

                        e["secret"] = unprotect(sp)
                        if not e["secret"]:
                            lost += 1
                    elif e.get("secret"):
                        plain += 1   # a file written before secrets were protected: the next write encrypts it
                return {"qr_mode": mode, "surveyors": survs, "lost": lost, "plain": plain}
    except (OSError, ValueError):
        pass
    return {"qr_mode": "shared", "surveyors": {}}


def write_surveyor_keys(folder, data):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, SURVEYOR_KEYS_NAME)
    part = path + ".part"
    from .tunnel import protect

    out = {k: v for k, v in data.items() if k not in ("lost", "plain")}
    survs = {}
    for sid, e in (data.get("surveyors") or {}).items():
        if isinstance(e, dict):
            e = dict(e)
            sec = e.pop("secret", "")
            if sec:
                e["secret_p"] = protect(str(sec))   # never the plain secret on disk
        survs[sid] = e
    out["surveyors"] = survs
    with open(part, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)


def read_devices(folder):
    """The phones this folder has seen sign: {"devices": {key: {"pub", "first", "last", "name", "pending": [...]}}}.
    `key` is the field member's id (personal QR code) or the device id. Public keys only: nothing secret."""
    try:
        with open(os.path.join(folder, DEVICES_NAME), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("devices"), dict):
            return {"v": 1, "devices": {k: v for k, v in d["devices"].items() if isinstance(v, dict)}}
    except (OSError, ValueError):
        pass
    return {"v": 1, "devices": {}}


def write_devices(folder, data):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, DEVICES_NAME)
    part = path + ".part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)


def device_text(meta, data):
    """What a phone's device key signs for one item: BDK1|id|t|SHA-256 of the item's bytes (see sealItem)."""
    t = meta.get("t")
    t = str(t) if isinstance(t, int) and not isinstance(t, bool) else ""
    return "BDK1|%s|%s|%s" % (meta.get("id", ""), t, hashlib.sha256(bytes(data)).hexdigest())


def device_verify(dp, ds, text):
    """True when `ds` (raw r||s, base64url) is an ECDSA P-256 signature of `text` by the public key `dp` (raw point)."""
    try:
        from ..vendor import ensure_vendor

        ensure_vendor()
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        def unb(x):
            x = str(x)
            return base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))

        raw, sig = unb(dp), unb(ds)
        if len(raw) != 65 or raw[0] != 4 or len(sig) != 64:
            return False
        pk = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        pk.verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")),
                  text.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:  # noqa: BLE001 - any failure is "not signed"
        return False


def _places(*routes):
    out = ["office"]
    for r in routes:
        if r == "drive" and "drive_mb" not in out:
            out.append("drive_mb")
        elif r == "r2" and "r2" not in out:
            out.append("r2")
    return out


class PhotoStore:
    """The photo folder: one sub-folder per day, plus photos.jsonl (one line per photo)
    that lets the map layer be rebuilt if Biruni stops between the two writes."""

    def __init__(self, folder, form=(), on_job=None, mirror_folder=""):
        self.folder = folder
        self.form = clean_form(list(form))
        self.on_job = on_job
        self.lock = threading.Lock()
        os.makedirs(folder, exist_ok=True)
        self.on_answers = None      # called with a record that got answers it did not have
        self.records = {r["id"]: r for r in read_log(folder)}
        for r in self.records.values():
            known_answers(self.form, r)
        self.consents = {r["id"]: r for r in read_consents(folder)}
        self.blocked = read_blocked(folder)
        self.let_in = read_let_in(folder)
        self.surveyor_keys = read_surveyor_keys(folder)
        if self.surveyor_keys.get("plain"):
            try:
                write_surveyor_keys(folder, self.surveyor_keys)   # an older file: encrypt its secrets now
            except OSError:
                pass
        # personal QR secrets that this computer could not decrypt (the file came from another computer or user)
        self.secrets_lost = int(self.surveyor_keys.get("lost") or 0)
        self._jobs = None
        from .copies import CopyLedger

        self.ledger = CopyLedger(folder, mirror_folder=mirror_folder)
        for r in self.records.values():
            cur = self.ledger.get(r["id"])
            if cur:
                if not r.get("sha") and cur.get("sha"):
                    r["sha"] = cur["sha"]
                if not r.get("ssha") and cur.get("ssha"):
                    r["ssha"] = cur["ssha"]
            if not r.get("preview") and r.get("photo") and os.path.isfile(r["photo"]):
                places = _places(r.get("route"))
                self.ledger.mark(r["id"], places=places, sha=r.get("sha") or "", ssha=r.get("ssha") or "")
        for c_id, c_rec in self.consents.items():
            self.ledger.mark(c_id, "office", sha=c_rec.get("sha") or "", ssha=c_rec.get("ssha") or "")

    def set_mirror_folder(self, mirror_folder, sync=True):
        """sync False: the caller copies the earlier photos itself, on a thread (copies.MirrorSync)."""
        self.ledger.set_mirror_folder(mirror_folder)
        if sync and self.ledger.mirror_folder:
            self.ledger.sync_all_to_mirror(list(self.records.values()))

    @property
    def jobs(self):
        if self._jobs is None:
            from .capture_jobs import JobStore

            self._jobs = JobStore(self.folder)
        return self._jobs

    def originals(self, ids, for_drive_clean=False):
        """Of these photo ids, those kept here as full originals (not only a preview), plus merged state item ids:
        the phone may then free its copy in the surveyor's Google Drive when 2 non-mailbox copies exist
        (drive_page.py, receipts over the line)."""
        state_ids = self.jobs.state_ids() | set(self.consents)
        out = []
        for i in ids:
            if not isinstance(i, str):
                continue
            r = self.records.get(i)
            has_orig = (r and not r.get("preview") and r.get("photo") and os.path.isfile(r["photo"])) or i in state_ids
            if not has_orig:
                continue
            if for_drive_clean and self.ledger.non_mailbox_count(i) < 2:
                continue
            out.append(i)
        return out

    def copy_status(self, ids):
        """Return [[id, count, h8], ...] for the given item ids from the CopyLedger."""
        state_ids = None
        out = []
        for i in ids:
            if not isinstance(i, str) or not i or len(i) >= 80:
                continue
            c, _h, h8 = self.ledger.receipt_info(i)
            if c == 0:
                r = self.records.get(i)
                if r and not r.get("preview") and r.get("photo") and os.path.isfile(r["photo"]):
                    places = _places(r.get("route"))
                    self.ledger.mark(i, places=places, sha=r.get("sha") or "", ssha=r.get("ssha") or "")
                    c, _h, h8 = self.ledger.receipt_info(i)
                else:
                    if state_ids is None:
                        state_ids = self.jobs.state_ids() | set(self.consents)
                    if i in state_ids:
                        self.ledger.mark(i, "office")
                        c, _h, h8 = self.ledger.receipt_info(i)
            out.append([i, c, h8])
        return out

    def get_qr_mode(self):
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            return self.surveyor_keys.get("qr_mode", "shared")

    def _let_in(self):
        """A phone the office refused may be accepted from now on. The number goes to the phones (`ap` in `ping`, `hello` and
        `cgot`), and each sends again what was refused (page_notices.py). Without the file they ask again by the clock."""
        self.let_in = max(int(time.time() * 1000), self.let_in + 1)
        try:
            write_small(os.path.join(self.folder, LET_IN_NAME), json.dumps({"at": self.let_in}))
        except OSError:
            pass

    def set_qr_mode(self, mode):
        mode = "per_surveyor" if mode == "per_surveyor" else "shared"
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            was = self.surveyor_keys.get("qr_mode")
            self.surveyor_keys["qr_mode"] = mode
            write_surveyor_keys(self.folder, self.surveyor_keys)
            if mode == "shared" and was == "per_surveyor":
                self._let_in()
        return mode

    def issue_surveyor_key(self, name, surveyor_id=None, rotate=False):
        """Create or return a personal QR secret key for a surveyor; rotate=True issues a fresh secret and invalidates the old one."""
        name = _text(name, 40)
        if not name:
            raise ValueError("surveyor name required")
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            survs = self.surveyor_keys.setdefault("surveyors", {})
            existing = None
            if surveyor_id and surveyor_id in survs:
                existing = survs[surveyor_id]
            else:
                for s in survs.values():
                    if s.get("name", "").lower() == name.lower():
                        existing = s
                        break
            if existing is not None and not rotate and not existing.get("revoked"):
                existing["name"] = name
                write_surveyor_keys(self.folder, self.surveyor_keys)
                return dict(existing)
            sid = existing["id"] if existing is not None else ("srv_" + secrets.token_hex(6))
            entry = {
                "id": sid,
                "name": name,
                "secret": secrets.token_urlsafe(16),
                "revoked": False,
                "reason": "",
                "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            survs[sid] = entry
            write_surveyor_keys(self.folder, self.surveyor_keys)
            self.blocked = read_blocked(self.folder)
            if self.blocked.pop(sid, None) is not None:
                write_blocked(self.folder, self.blocked)
            self._let_in()
            return dict(entry)

    def list_surveyor_keys(self):
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            return [dict(v) for v in self.surveyor_keys.get("surveyors", {}).values()]

    def pending_devices(self):
        """{key: pending public keys} of members whose phone signed with a key that is not the one on file."""
        with self.lock:
            return {k: list(e.get("pending") or []) for k, e in read_devices(self.folder)["devices"].items()
                    if e.get("pending")}

    def approve_device(self, key):
        """The newest pending key of `key` (a member id or device id) becomes the one on file: True when there was one."""
        with self.lock:
            devs = read_devices(self.folder)
            e = devs["devices"].get(str(key))
            if not e or not e.get("pending"):
                return False
            e["pub"] = e["pending"][-1]["pub"]
            e["pending"] = []
            e["last"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            write_devices(self.folder, devs)
            self._let_in()
            return True

    def forget_device(self, key):
        """Drop the key on file for `key`: the next phone that signs becomes the first again."""
        with self.lock:
            devs = read_devices(self.folder)
            if devs["devices"].pop(str(key), None) is None:
                return False
            write_devices(self.folder, devs)
            self._let_in()
            return True

    def revoke_surveyor_key(self, target, reason=""):
        """Revoke a surveyor's personal QR key (by id, name or secret) without affecting any other surveyor."""
        t = _text(target, 64)
        if not t:
            return None
        reason_txt = _text(reason, 200) or tr("Field member QR code revoked")
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            survs = self.surveyor_keys.get("surveyors", {})
            hit = None
            for s in survs.values():
                if s.get("id") == t or s.get("secret") == t or s.get("name", "").lower() == t.lower():
                    hit = s
                    break
            if hit is None:
                return None
            hit["revoked"] = True
            hit["reason"] = reason_txt
            hit["revoked_at"] = now_iso
            write_surveyor_keys(self.folder, self.surveyor_keys)
            self.blocked = read_blocked(self.folder)
            self.blocked[hit["id"]] = {"reason": reason_txt, "name": hit.get("name", ""), "at": now_iso}
            write_blocked(self.folder, self.blocked)
            return dict(hit)

    def unrevoke_surveyor_key(self, target):
        t = _text(target, 64)
        if not t:
            return None
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            survs = self.surveyor_keys.get("surveyors", {})
            hit = None
            for s in survs.values():
                if s.get("id") == t or s.get("secret") == t or s.get("name", "").lower() == t.lower():
                    hit = s
                    break
            if hit is None:
                return None
            hit["revoked"] = False
            hit["reason"] = ""
            write_surveyor_keys(self.folder, self.surveyor_keys)
            self.blocked = read_blocked(self.folder)
            if self.blocked.pop(hit["id"], None) is not None:
                write_blocked(self.folder, self.blocked)
            self._let_in()
            return dict(hit)

    def resolve_pos(self, pos):
        """Authenticate/bind a phone position update against surveyor_keys and blocked_devices."""
        if not isinstance(pos, dict):
            return None
        sk = _text(pos.get("sk"), 64)
        pos = dict(pos)
        pos.pop("sk", None)
        with self.lock:
            self.surveyor_keys = read_surveyor_keys(self.folder)
            self.blocked = read_blocked(self.folder)
            mode = self.surveyor_keys.get("qr_mode", "shared")
            survs = self.surveyor_keys.get("surveyors", {})
            matched = None
            if sk:
                for s in survs.values():
                    sec = str(s.get("secret") or "")
                    if sec and secrets.compare_digest(sec, sk):
                        matched = s
                        break
                if matched is None:
                    return None
                if matched.get("revoked") or matched.get("id") in self.blocked:
                    return None
                pos["id"] = matched["id"]
                pos["name"] = matched["name"]
                return pos
            if mode == "per_surveyor":
                return None
            if pos.get("id") in self.blocked:
                return None
            return pos

    def block_device(self, device_id, reason="", name=""):
        """Block a device_id (and revoke any matching personal surveyor key) so future photos from it are refused and logged; existing photos are kept."""
        device_id = _text(device_id, 64)
        if not device_id:
            return
        reason_txt = _text(reason, 200) or tr("Blocked by the computer")
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        with self.lock:
            self.blocked = read_blocked(self.folder)
            self.blocked[device_id] = {
                "reason": reason_txt,
                "name": _text(name, 40),
                "at": now_iso,
            }
            write_blocked(self.folder, self.blocked)
            self.surveyor_keys = read_surveyor_keys(self.folder)
            survs = self.surveyor_keys.get("surveyors", {})
            changed = False
            for s in survs.values():
                if s.get("id") == device_id or (name and s.get("name", "").lower() == _text(name, 40).lower()):
                    s["revoked"] = True
                    s["reason"] = reason_txt
                    s["revoked_at"] = now_iso
                    changed = True
            if changed:
                write_surveyor_keys(self.folder, self.surveyor_keys)

    def unblock_device(self, device_id):
        device_id = _text(device_id, 64)
        with self.lock:
            self.blocked = read_blocked(self.folder)
            self.blocked.pop(device_id, None)
            write_blocked(self.folder, self.blocked)
            self.surveyor_keys = read_surveyor_keys(self.folder)
            survs = self.surveyor_keys.get("surveyors", {})
            if device_id in survs:
                survs[device_id]["revoked"] = False
                survs[device_id]["reason"] = ""
                write_surveyor_keys(self.folder, self.surveyor_keys)
            self._let_in()

    def is_blocked(self, device_id):
        with self.lock:
            self.blocked = read_blocked(self.folder)
            return bool(device_id and device_id in self.blocked)

    def _reread_log(self):
        """Before photos.jsonl is written again from memory: what another store of this folder added or changed since
        (the backup computer's intake, a second computer's dialog) is taken in, not overwritten. Call under lock."""
        for r in read_log(self.folder):
            mine = self.records.get(r["id"])
            if mine is None:
                self.records[r["id"]] = r
            else:
                mine.update(r)          # the file's last line of a photo is the newest word on it

    def unify_name(self, new_name, device_id=None, old_names=(), devices=()):
        """Unify surveyor name across matching records in memory, photos.jsonl, and surveyor_keys.json."""
        new_name = _text(new_name, 40)
        if not new_name:
            return 0
        old_set = {_text(x, 40) for x in (old_names or ()) if _text(x, 40)}
        devices = {d for d in (device_id, *devices) if d}
        changed = 0
        with self.lock:
            self._reread_log()
            for r in self.records.values():
                if is_member(r.get("device_id"), (r.get("surveyor"), r.get("by")), devices, old_set):
                    r["surveyor"] = new_name
                    r["by"] = new_name
                    changed += 1
            if changed:
                path = os.path.join(self.folder, LOG_NAME)
                part = path + ".part"
                with open(part, "w", encoding="utf-8") as f:
                    for r in self.records.values():
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(part, path)
            self.surveyor_keys = read_surveyor_keys(self.folder)
            survs = self.surveyor_keys.get("surveyors", {})
            sk_changed = False
            for s in survs.values():
                if s.get("id") in devices or (s.get("name") in old_set and not nameless(s.get("name"))):
                    s["name"] = new_name
                    sk_changed = True
            if sk_changed:
                write_surveyor_keys(self.folder, self.surveyor_keys)
        return changed

    def adjust_pos(self, photo_id, lat, lon, est_r, est_state, est_k=None, est_m=None, est_fin=None):
        """The office moved a step-placed photo (shift_tracks.reconcile_photos): its point, its error radius and its
        state are rewritten in memory and in photos.jsonl (the same atomic replace as unify_name). Only a record that
        carries a `ws` is ever touched; the first position the phone sent stays in lat0/lon0. The photo file, its hash
        and the copy ledger (CopyLedger: hashes and places, never positions) and the mirror folder are not touched.
        est_k (the anchors of the run, 0 to 99), est_m (how it was placed: s, l or 2) and est_fin (the position cannot
        change any more) are written only when est_m is given and valid; a call without them leaves a record as it was.
        True when something changed."""
        lat, lon = _num(lat, -90, 90), _num(lon, -180, 180)
        est_r = _num(est_r, 0, 100_000)
        if lat is None or lon is None or est_state not in ("open", "closed", "unfitted"):
            return False
        extra = None
        if est_m is not None:
            k = _small(est_k, 0, 99)
            if est_m not in ("s", "l", "2") or k is None:
                return False
            extra = (k, est_m, bool(est_fin))
        with self.lock:
            r = self.records.get(photo_id)
            if r is None or not isinstance(r.get("ws"), dict) or r.get("pos_src") != "steps":
                return False
            est_r = None if est_r is None else round(est_r, 1)
            same = (abs(r.get("lat", 0) - lat) < 1e-9 and abs(r.get("lon", 0) - lon) < 1e-9
                    and r.get("est_r") == est_r and r.get("est_state") == est_state
                    and (extra is None or (r.get("est_k"), r.get("est_m"), r.get("est_fin")) == extra))
            if same:
                return False
            self._reread_log()
            if "lat0" not in r:
                r["lat0"], r["lon0"] = r.get("lat"), r.get("lon")
            r["lat"], r["lon"], r["est_r"], r["est_state"] = lat, lon, est_r, est_state
            if extra is not None:
                r["est_k"], r["est_m"], r["est_fin"] = extra
            if est_r is not None:
                r["acc"] = est_r
            path = os.path.join(self.folder, LOG_NAME)
            part = path + ".part"
            with open(part, "w", encoding="utf-8") as f:
                for rec in self.records.values():
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(part, path)
        return True

    def has_room(self, need):
        """False when the drive of the photo folder has less than `need` bytes free (a full disk must not be filled
        to the last byte by a flood of photos); True when it cannot be told."""
        try:
            import shutil

            return shutil.disk_usage(self.folder).free >= need
        except OSError:
            return True

    def _check_device(self, rec, key, meta, data, per_surveyor):
        """Device key continuity (the phone signs each item with a key of its own, ds/dp): the first key seen for
        `key` is kept in devices.json; a later item with another key, or without a signature once one is on file, is a
        new device. Personal-QR mode refuses it until the owner approves it in the team list; shared mode takes it
        and marks it (no dev_ok, rec["dev_new"] True). rec["dev_ok"] is set (True) only for a verified signature
        by the key on file; nothing is added to a record that is not verified (so old records read as before). Phones that do not sign yet (older pages) stay as they were: accepted, not verified."""
        if not isinstance(meta, dict) or data is None or not key:
            return
        dp, ds = meta.get("dp"), meta.get("ds")
        good = bool(isinstance(dp, str) and isinstance(ds, str) and len(dp) <= 100 and len(ds) <= 100
                    and device_verify(dp, ds, device_text(meta, data)))
        devs = read_devices(self.folder)
        ent = devs["devices"].get(key)
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        if ent is None:
            if good:
                devs["devices"][key] = {"pub": dp, "first": now, "last": now, "name": rec.get("surveyor") or ""}
                write_devices(self.folder, devs)
                rec["dev_ok"] = True
            return
        if good and ent.get("pub") == dp:
            rec["dev_ok"] = True
            if ent.get("last", "")[:13] != now[:13]:   # once an hour is enough
                ent["last"] = now
                write_devices(self.folder, devs)
            return
        # another key, or no signature at all while a key is on file
        if good:
            pend = [x for x in (ent.get("pending") or []) if isinstance(x, dict) and x.get("pub") != dp]
            pend.append({"pub": dp, "at": now})
            ent["pending"] = pend[-4:]
            write_devices(self.folder, devs)
        rec["dev_new"] = True
        if per_surveyor:
            reason = tr("New device for this member: approve it in the team list")
            entry = {"at": now, "id": rec["id"], "device_id": rec.get("device_id") or key,
                     "surveyor": rec.get("surveyor") or "", "reason": reason}
            append_line(os.path.join(self.folder, REJECTED_NAME), entry)
            raise BlockedDeviceError(rec.get("device_id") or key, reason)

    def _check_sender(self, rec, sk="", meta=None, data=None):
        """Verify device/sk/blocked rules for a photo or state item; binds verified surveyor into rec or raises BlockedDeviceError."""
        self.blocked = read_blocked(self.folder)
        self.surveyor_keys = read_surveyor_keys(self.folder)
        mode = self.surveyor_keys.get("qr_mode", "shared")
        survs = self.surveyor_keys.get("surveyors", {})
        matched_srv = None
        if sk:
            for s in survs.values():
                sec = str(s.get("secret") or "")
                if sec and secrets.compare_digest(sec, sk):
                    matched_srv = s
                    break
            if matched_srv is None:
                reason = tr("Invalid or replaced field member QR code")
                dev_id = rec.get("device_id") or "invalid_qr"
                entry = {
                    "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    "id": rec["id"],
                    "device_id": dev_id,
                    "surveyor": rec.get("surveyor") or "",
                    "reason": reason,
                }
                append_line(os.path.join(self.folder, REJECTED_NAME), entry)
                raise BlockedDeviceError(dev_id, reason)
            # Bind surveyor name and device_id to the PC's verified surveyor record (cannot be spoofed on the phone)
            rec["surveyor"] = matched_srv["name"]
            rec["by"] = matched_srv["name"]
            rec["device_id"] = matched_srv["id"]
            if matched_srv.get("revoked"):
                reason = matched_srv.get("reason") or tr("Field member QR code revoked")
                entry = {
                    "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    "id": rec["id"],
                    "device_id": matched_srv["id"],
                    "surveyor": matched_srv["name"],
                    "reason": reason,
                }
                append_line(os.path.join(self.folder, REJECTED_NAME), entry)
                raise BlockedDeviceError(matched_srv["id"], reason)
        elif mode == "per_surveyor":
            reason = tr("Each field member must use their own personal QR code")
            dev_id = rec.get("device_id") or "unregistered_qr"
            entry = {
                "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "id": rec["id"],
                "device_id": dev_id,
                "surveyor": rec.get("surveyor") or "",
                "reason": reason,
            }
            append_line(os.path.join(self.folder, REJECTED_NAME), entry)
            raise BlockedDeviceError(dev_id, reason)
        dev_id = rec.get("device_id") or ""
        if dev_id and dev_id in self.blocked:
            info = self.blocked[dev_id]
            reason = (info.get("reason") if isinstance(info, dict) else str(info)) or tr("Blocked by the computer")
            entry = {
                "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "id": rec["id"],
                "device_id": dev_id,
                "surveyor": rec.get("surveyor") or "",
                "reason": reason,
            }
            append_line(os.path.join(self.folder, REJECTED_NAME), entry)
            raise BlockedDeviceError(dev_id, reason)
        if meta is not None:
            self._check_device(rec, matched_srv["id"] if matched_srv else dev_id, meta, data, mode == "per_surveyor")

    def _save_state_item(self, meta, data, ssha=""):
        if not isinstance(meta, dict) or not ID_RE.match(str(meta.get("id", ""))):
            raise ValueError("bad id")
        raw_blob = bytes(data) if isinstance(data, (bytes, bytearray)) else b""
        sha = hashlib.sha256(raw_blob).hexdigest()
        ssha = str(ssha or meta.get("_ssha") or "")
        raw_state = None
        if raw_blob[:4] == b"BCS1":
            try:
                raw_state = json.loads(raw_blob[4:].decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                raw_state = None
        by = _text(meta.get("surveyor") or meta.get("by") or (raw_state.get("by") if isinstance(raw_state, dict) else ""), 40)
        raw_dev_meta = meta.get("device_id")
        raw_dev_state = raw_state.get("dev") if isinstance(raw_state, dict) else None
        dev_cand = str(raw_dev_meta if raw_dev_meta not in (None, "") else (raw_dev_state or "")).strip()
        rec = {
            "id": meta["id"],
            "by": by,
            "surveyor": by or tr("Unknown"),
            "device_id": dev_cand[:64],
        }
        sk = _text(meta.get("sk"), 64)
        with self.lock:
            self._check_sender(rec, sk, meta, raw_blob)
        cs = meta.get("cs")
        if not isinstance(cs, dict) or raw_blob[:4] != b"BCS1" or not isinstance(raw_state, dict):
            raise ValueError("bad state item")
        raw_j = cs.get("j")
        if not isinstance(raw_j, str) or not JOB_ID_RE.fullmatch(raw_j.strip()):
            raise ValueError("bad job id")
        job_id = raw_j.strip()
        if raw_state.get("job") not in (None, "") and str(raw_state.get("job")).strip() != job_id:
            raise ValueError("job id mismatch")
        if "rev" in cs and "rev" in raw_state and cs["rev"] != raw_state["rev"]:
            raise ValueError("rev mismatch")
        if sk:
            dev = rec["device_id"]
        else:
            if raw_dev_meta not in (None, "") and not (isinstance(raw_dev_meta, str) and CAP_DEV_RE.fullmatch(raw_dev_meta.strip())):
                raise ValueError("bad dev id")
            if raw_dev_state not in (None, "") and not (isinstance(raw_dev_state, str) and CAP_DEV_RE.fullmatch(raw_dev_state.strip())):
                raise ValueError("bad dev id")
            if (raw_dev_meta not in (None, "") and raw_dev_state not in (None, "")
                    and raw_dev_meta.strip() != raw_dev_state.strip()):
                raise ValueError("dev id mismatch")
            dev = dev_cand
        if not isinstance(dev, str) or not CAP_DEV_RE.fullmatch(dev):
            raise ValueError("bad dev id")
        state_in = dict(raw_state, job=job_id, dev=dev)
        if rec.get("by"):
            state_in["by"] = rec["by"]
        self.jobs.take_state(job_id, dev, state_in, item_id=rec["id"])
        places = _places(meta.get("route"))
        self.ledger.mark(rec["id"], places=places, sha=sha, ssha=ssha)
        if self.ledger.mirror_folder:
            try:
                _jid, _did, _jdir, spath = self.jobs._safe_state_path(job_id, dev)
                if os.path.isfile(spath):
                    self.ledger.write_mirror_file(rec["id"], spath, ssha=ssha)
            except (ValueError, OSError):
                pass
        if self.on_job is not None:
            self.on_job(job_id)
        return {"id": rec["id"], "sha": sha, "ssha": ssha}, False

    def _save_consent(self, meta, data, ssha=""):
        from . import policy

        if not isinstance(meta, dict) or not ID_RE.match(str(meta.get("id", ""))):
            raise ValueError("bad id")
        raw_blob = bytes(data) if isinstance(data, (bytes, bytearray)) else b""
        if raw_blob[:4] != b"BCN1" or len(raw_blob) > 16384:
            raise ValueError("bad consent record")
        try:
            body = json.loads(raw_blob[4:].decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as e:
            raise ValueError("bad consent record") from e
        if not isinstance(body, dict) or body.get("v") != 1:
            raise ValueError("bad consent record")
        seq = body.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            raise ValueError("bad consent seq")
        mode = body.get("mode")
        if mode not in policy.MODES:
            raise ValueError("bad consent mode")
        hrs = body.get("hours")
        if not isinstance(hrs, list) or len(hrs) > policy.MAX_HOURS:
            raise ValueError("bad consent hours")
        policy._clean_hours(hrs, strict=True)
        a_val = body.get("a")
        if not isinstance(a_val, bool) and a_val not in (0, 1):
            raise ValueError("bad consent action")
        t_val = _num(body.get("t"), 0, T_MAX)
        if t_val is None:
            raise ValueError("bad consent time")
        raw_dev_meta = meta.get("device_id")
        raw_dev_body = body.get("dev")
        dev_cand = str(raw_dev_meta if raw_dev_meta not in (None, "") else (raw_dev_body or "")).strip()
        by = _text(meta.get("surveyor") or meta.get("by") or body.get("by"), 40)
        rec = {
            "id": meta["id"],
            "by": by,
            "surveyor": by or tr("Unknown"),
            "device_id": dev_cand[:64],
        }
        sk = _text(meta.get("sk"), 64)
        with self.lock:
            self._check_sender(rec, sk, meta, raw_blob)
            if sk:
                dev = rec["device_id"]
            else:
                if raw_dev_meta not in (None, "") and not (isinstance(raw_dev_meta, str) and DEV_RE.fullmatch(raw_dev_meta.strip())):
                    raise ValueError("bad dev id")
                if raw_dev_body not in (None, "") and not (isinstance(raw_dev_body, str) and DEV_RE.fullmatch(raw_dev_body.strip())):
                    raise ValueError("bad dev id")
                if (raw_dev_meta not in (None, "") and raw_dev_body not in (None, "")
                        and raw_dev_meta.strip() != raw_dev_body.strip()):
                    raise ValueError("dev id mismatch")
                dev = dev_cand
            if not isinstance(dev, str) or not DEV_RE.fullmatch(dev):
                raise ValueError("bad dev id")
            sha = hashlib.sha256(raw_blob).hexdigest()
            ssha = str(ssha or meta.get("_ssha") or "")
            places = _places(meta.get("route"))
            existing = self.consents.get(rec["id"])
            if existing is not None:
                self.ledger.mark(rec["id"], places=places, sha=existing.get("sha") or sha, ssha=ssha or existing.get("ssha") or "")
                if self.ledger.mirror_folder:
                    cpath = os.path.join(self.folder, CONSENTS_NAME)
                    if os.path.isfile(cpath):
                        self.ledger.write_mirror_file(rec["id"], cpath, ssha=ssha or existing.get("ssha") or "")
                return dict(existing), False
            entry = {
                "id": rec["id"],
                "v": 1,
                "dev": dev,
                "by": rec.get("by") or "",
                "seq": seq,
                "mode": mode,
                "hours": hrs,
                "a": bool(a_val),
                "t": int(t_val),
                "sha": sha,
                "ssha": ssha,
            }
            cpath = os.path.join(self.folder, CONSENTS_NAME)
            append_line(cpath, entry)
            self.consents[rec["id"]] = entry
            self.ledger.mark(rec["id"], places=places, sha=sha, ssha=ssha)
            if self.ledger.mirror_folder and os.path.isfile(cpath):
                self.ledger.write_mirror_file(rec["id"], cpath, ssha=ssha)
            return dict(entry), False

    def _fill_answers(self, old, rec):
        """The same photo again, with answers the kept record does not have (it was taken in where the form was not
        known): they are added, nothing that is there changes. A disk that refuses costs the photo nothing."""
        add = {}
        for key in ("fields", "f_raw"):
            have = old.get(key) if isinstance(old.get(key), dict) else {}
            more = {k: v for k, v in (rec.get(key) or {}).items() if k not in have
                    and k not in (old.get("fields") or {})}
            if more:
                add[key] = {**have, **more}
        if not add:
            return
        try:
            append_line(os.path.join(self.folder, LOG_NAME), {**old, **add})    # the last line of an id counts
        except OSError:
            return
        old.update(add)
        if self.on_answers is not None and "fields" in add:
            self.on_answers(old)

    def save(self, meta, data, ssha=""):
        """(record, new) - the photo is on disk when this returns.
        When a preview arrived earlier over the relays and the full original arrives later with the same id,
        the original replaces the preview file in the same record."""
        if isinstance(meta, dict) and (meta.get("cn") == 1 or (isinstance(data, (bytes, bytearray)) and bytes(data)[:4] == b"BCN1")):
            return self._save_consent(meta, data, ssha=ssha)
        if isinstance(meta, dict) and ("cs" in meta or (isinstance(data, (bytes, bytearray)) and bytes(data)[:4] == b"BCS1")):
            return self._save_state_item(meta, data, ssha=ssha)
        ext = sniff(data)
        if ext is None:
            raise ValueError("not a photo")
        sha = hashlib.sha256(bytes(data)).hexdigest()
        ssha = str(ssha or (meta.get("_ssha") if isinstance(meta, dict) else "") or "")
        rec = clean_meta(meta, self.form)
        sk = _text(meta.get("sk"), 64) if isinstance(meta, dict) else ""
        with self.lock:
            self._check_sender(rec, sk, meta if isinstance(meta, dict) else None, data)
            old = self.records.get(rec["id"])
            if old is not None:
                # by the tunnel: another photo under this id, or this photo sealed again, leaves the kept record as it is
                if rec["route"] == "tunnel" and not old.get("preview") and (
                        (old.get("sha") and old["sha"] != sha) or (old.get("ssha") and old["ssha"] != ssha)):
                    return old, False
                if not old.get("preview") or rec.get("preview"):
                    if not old.get("preview"):
                        if not old.get("sha"):
                            old["sha"] = sha
                        if ssha and not old.get("ssha"):
                            old["ssha"] = ssha
                        places = _places(rec.get("route"), old.get("route"))
                        if old.get("sha") == sha:
                            self._fill_answers(old, rec)
                        self.ledger.mark(old["id"], places=places, sha=old.get("sha") or sha, ssha=ssha or old.get("ssha") or "")
                        if self.ledger.mirror_folder and old.get("photo") and os.path.isfile(old["photo"]):
                            cur = self.ledger.get(old["id"])
                            if not (cur and cur["places"].get("mirror")):
                                self.ledger.write_mirror_file(
                                    old["id"], old["photo"], expected_sha=old.get("sha") or sha,
                                    ssha=ssha or old.get("ssha") or "",
                                )
                    return old, False
                if not rec.get("by") and old.get("by"):
                    rec["by"] = old["by"]
                    rec["surveyor"] = old.get("surveyor") or old["by"]
                if not rec.get("device_id") and old.get("device_id"):
                    rec["device_id"] = old["device_id"]
                if not rec.get("cap") and old.get("cap"):
                    rec["cap"] = old["cap"]
                for key in ("fields", "f_raw"):
                    if old.get(key):
                        rec[key] = {**old[key], **(rec.get(key) or {})}
                # replacing an earlier preview with the full original in the same record
                old_path = old.get("photo") or ""
                base = os.path.splitext(old_path)[0] if old_path else ""
                path = f"{base}.{ext}" if base else ""
                if not path:
                    local = dt.datetime.fromisoformat(rec["taken"]).astimezone()
                    day = os.path.join(self.folder, local.strftime("%Y-%m-%d"))
                    os.makedirs(day, exist_ok=True)
                    path = os.path.join(day, f"{local:%Y%m%d_%H%M%S}_{rec['id'][:8]}.{ext}")
                part = path + ".part"
                with open(part, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(part, path)
                if old_path and old_path != path and os.path.isfile(old_path):
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass
                rec["photo"] = path
                append_line(os.path.join(self.folder, LOG_NAME), rec)
                rec["sha"] = sha
                rec["ssha"] = ssha
                self.records[rec["id"]] = rec
                places = _places(rec.get("route"))
                self.ledger.mark(rec["id"], places=places, sha=sha, ssha=ssha)
                if self.ledger.mirror_folder:
                    self.ledger.write_mirror_file(rec["id"], path, expected_sha=sha, ssha=ssha)
                return rec, "upgraded"
            local = dt.datetime.fromisoformat(rec["taken"]).astimezone()
            day = os.path.join(self.folder, local.strftime("%Y-%m-%d"))
            os.makedirs(day, exist_ok=True)
            name = f"{local:%Y%m%d_%H%M%S}_{rec['id'][:8]}"
            path = os.path.join(day, f"{name}.{ext}")
            n = 1
            while os.path.exists(path):   # two photos of one second whose ids begin alike: one replaced the other
                n += 1
                path = os.path.join(day, f"{name}_{n}.{ext}")
            part = path + ".part"
            rec["photo"] = path
            try:
                with open(part, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(part, path)
                append_line(os.path.join(self.folder, LOG_NAME), rec)
            except OSError:     # a full disk: the phone keeps this photo and sends it again, no half of it stays here
                for p in (part, path):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
                raise
            rec["sha"] = sha
            rec["ssha"] = ssha
            self.records[rec["id"]] = rec
            if not rec.get("preview"):
                places = _places(rec.get("route"))
                self.ledger.mark(rec["id"], places=places, sha=sha, ssha=ssha)
                if self.ledger.mirror_folder:
                    self.ledger.write_mirror_file(rec["id"], path, expected_sha=sha, ssha=ssha)
            return rec, True


def _json_lines(path):
    """The records of a .jsonl file. A line a power cut tore is skipped, but not the whole record an older version then
    wrote behind it on the same line."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except (ValueError, RecursionError):
                at = line.rfind('{"id":')
                if at > 0:
                    try:
                        yield json.loads(line[at:])
                    except (ValueError, RecursionError):
                        pass


def read_log(folder):
    """Every photo record of the folder (a damaged last line - power cut - is skipped)."""
    by_id = {}
    try:
        for r in _json_lines(os.path.join(folder, LOG_NAME)):
            if isinstance(r, dict) and r.get("id") and r.get("photo"):
                if not r.get("surveyor"):
                    r["surveyor"] = r.get("by") or tr("Unknown")
                if "device_id" not in r:
                    r["device_id"] = ""
                by_id[r["id"]] = r
    except OSError:
        pass
    return list(by_id.values())


def read_consents(folder):
    """Every consent record in `consents.jsonl`."""
    by_id = {}
    try:
        for r in _json_lines(os.path.join(folder, CONSENTS_NAME)):
            if isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"]:
                by_id[r["id"]] = r
    except OSError:
        pass
    return list(by_id.values())


PHOTO_ROOM = 2 * 1024 ** 3     # free on the photo folder's drive, or no photo is taken (the phone keeps it)


class PhotoServer:
    """HTTPS server in a background thread. Events for the GUI go to self.events:
    ("photo", record) for a new photo, ("phone", user agent) when a phone opens the page."""

    def __init__(self, folder, cert_folder, page_texts, lang="en", kinds=(), port=PHOTO_PORT, addresses=(),
                 bind="0.0.0.0", form=(), mirror_folder="", eod_hour=18):
        from ..gps.browser import ensure_certificate

        self.token = secrets.token_urlsafe(12)
        self.port = port
        self.events = queue.Queue()
        self.store = PhotoStore(folder, form, on_job=lambda jid: self.events.put(("job", jid)),
                                mirror_folder=mirror_folder)
        self.store.on_answers = lambda rec: self.events.put(("answers", rec))
        self.cert, self.key = ensure_certificate(cert_folder, list(addresses))
        from .handover import HandoverKey

        self.handover = HandoverKey(cert_folder)   # photos handed phone to phone are sealed for this key
        self.cert_folder = cert_folder
        self.plain_auths = []      # plain items (plain.py): set with the office's bridge key in set_plain_auth
        self.local_page = False    # phones open this server's own page (no bridge): the page carries the choice
        self.handover.plain_auths = lambda: self.plain_auths
        self.handover.plain_codes = self._member_codes
        self.rl = None   # the signed recipients list (recipients.py): set with the bridge key in set_ladder
        self.pl = None   # the signed tracking policy (policy.py): set with the bridge key in set_ladder
        self.mb = None   # the signed cloud mailbox descriptor (mailbox.py)
        self.eod_hour = int(eod_hour) if isinstance(eod_hour, int) and 0 <= eod_hour <= 23 else 18
        self._page_args = (page_texts, lang, tuple(kinds), self.store.form, self.handover.public)
        from . import brand

        self.brand_doc = brand.load(self.cert_folder)
        self.brand_logo = brand.load_logo(self.cert_folder) if self.brand_doc.get("lg") else None
        self.brand_icons = None
        self.br = None
        self._render()
        # the bridge (bridge.py) runs a hidden receiver page on this PC that hands the photos in here
        self.bridge_config = json.dumps({"lang": lang,
                                         "kinds": [k for k in (s.strip() for s in kinds) if k][:24],
                                         "form": self.store.form, "pk": self.handover.public,
                                         "eod": self.eod_hour},
                                        ensure_ascii=False).encode("utf-8")
        self._phones = set()
        self.guide_v = 0
        self.drive_clean = "keep"   # the office's choice for the surveyors' Drive copies: keep / manual / auto
        self.drive_on = None   # Google Drive for the open project: True / False, None until the panel says (dock.py)
        self.guide = guide_bytes(0, [])[0]
        self.parts = None
        self.tunnel_tt = 0
        self.ladder = None
        self.xin = None
        self.xout = None
        self.tunnel_host = ""
        self.org_host = ""
        self.watching = False   # the office looks at the vehicle map live (rides the ack as `w`; fleet panel sets it)
        self._xout_seq = 0
        self._xlock = threading.Lock()
        self._x_fails = {}   # address -> [times of bodies that did not open, blocked until]
        self._x_block_until = 0.0
        self._stopping = False
        self.full_error = ""        # what the photo folder answered when it last took nothing
        self._full_at = self._full_said = -1e9     # when the photo folder last took nothing, and when that was said
        # limits on what a remote client can make this server do (photo posts, wrong addresses)
        self._rates = {}
        self._tok_fails = {}
        self._tok_block = {}
        self._rate_lock = threading.Lock()
        self.session_bytes = 0
        self.session_photos = 0
        server = self

        def _rate_hit(key, limit, window=60.0):
            """True when `key` has made more than `limit` requests in the last `window` seconds (this one counted)."""
            now = time.monotonic()
            with server._rate_lock:
                q = server._rates.get(key)
                if q is None:
                    if len(server._rates) > 4096:   # never grows without bound
                        for k in [k for k, v in server._rates.items() if not v or now - v[-1] > window]:
                            server._rates.pop(k, None)
                    q = server._rates[key] = deque()
                while q and now - q[0] > window:
                    q.popleft()
                q.append(now)
                return len(q) > limit

        server._rate_hit = _rate_hit

        def _tok_fail(ip):
            """A request with a wrong address token: 30 in a minute and this client gets 404 for a minute."""
            now = time.monotonic()
            with server._rate_lock:
                q = server._tok_fails.setdefault(ip, deque())
                while q and now - q[0] > 60.0:
                    q.popleft()
                q.append(now)
                if len(q) >= 30:
                    server._tok_block[ip] = now + 60.0
                if len(server._tok_fails) > 4096:
                    for k in [k for k, v in server._tok_fails.items() if not v or now - v[-1] > 60.0]:
                        server._tok_fails.pop(k, None)
                if len(server._tok_block) > 4096:
                    for k in [k for k, v in server._tok_block.items() if v < now]:
                        server._tok_block.pop(k, None)

        def _tok_blocked(ip):
            with server._rate_lock:
                until = server._tok_block.get(ip, 0.0)
            return time.monotonic() < until

        def _x_fail(ip):
            """A body that did not open: 30 in a minute close /x/ to that address, not to the rest of the team."""
            now = time.monotonic()
            with server._xlock:
                if len(server._x_fails) > 4096:
                    for k in [k for k, v in server._x_fails.items() if v[1] < now and now - v[0][-1] > 60.0]:
                        del server._x_fails[k]
                f = server._x_fails.setdefault(ip, [deque(), 0.0])
                while f[0] and now - f[0][0] > 60.0:
                    f[0].popleft()
                f[0].append(now)
                if len(f[0]) >= 30:
                    f[1] = now + 60.0

        def _x_blocked(ip):
            now = time.monotonic()
            with server._xlock:
                return now < server._x_block_until or now < server._x_fails.get(ip, (None, 0.0))[1]

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 120   # a photo whose sending stalled half way (mobile data, the tunnel) frees its thread

            def log_message(self, *_a):
                pass

            def _peer(self):
                """Who is asking: the address, or behind the tunnel the address Cloudflare saw. '' for this computer."""
                if self._local():
                    return ""
                ip = self.client_address[0]
                if ip == "127.0.0.1":
                    ip = (self.headers.get("Cf-Connecting-Ip") or ip)[:64]
                return ip

            def _route(self):
                parts = urlsplit(self.path)
                bits = parts.path.strip("/").split("/")
                ip = self._peer()
                if ip and _tok_blocked(ip):
                    self.close_connection = True
                    return None, parts
                if not bits or not secrets.compare_digest(bits[0], server.token):
                    if ip:
                        _tok_fail(ip)
                    return None, parts
                return "/".join(bits[1:]), parts

            def _send(self, code, body=b"", ctype="application/json", cors=False, csp=""):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                if csp:
                    self.send_header("Content-Security-Policy", csp)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                if cors:
                    self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_HEAD(self):  # noqa: N802
                route, _parts = self._route()
                if route in ("", "ping", "sw.js"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/javascript" if route == "sw.js" else "text/html")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                else:
                    self._send(404)

            def do_OPTIONS(self):  # noqa: N802
                bits = urlsplit(self.path).path.strip("/").split("/")
                if bits[0] == "x" and (len(bits) == 2 or (len(bits) == 3 and bits[2] == "p")):
                    self.send_response(204)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._send(404)

            def do_GET(self):  # noqa: N802
                route, parts = self._route()
                if route is None:
                    self._send(404)
                elif route == "" and not parts.path.endswith("/"):
                    self.send_response(301)
                    self.send_header("Location", f"/{server.token}/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif route == "":
                    agent = (self.headers.get("User-Agent") or "")[:160]
                    if agent not in server._phones:
                        server._phones.add(agent)
                        server.events.put(("phone", agent))
                    self._send(200, server.page, "text/html; charset=utf-8")
                elif route == "ping":
                    self._send(200, json.dumps({"ok": True, "nl": 1, "hs": 1, "pe": 1, "sm": 1, "vt": 1, "wk": 1, "xm": 1,
                                                "now": int(time.time() * 1000), "eod": server.eod_hour,
                                                "pn": 1 if server._plain_now() else 0,
                                                **({"ap": server.store.let_in} if server.store.let_in else {}),
                                                **({"full": 1} if server.is_full() else {})}).encode("utf-8"))
                elif route == "manifest.webmanifest":
                    name = (server.brand_doc.get("n") if isinstance(server.brand_doc, dict) else "") or "Biruni GIS"
                    self._send(200, json.dumps({"name": name, "short_name": name, "display": "standalone"},
                                               ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                               "application/manifest+json; charset=utf-8")
                elif route in ("icon.png", "icon-512.png"):
                    size = 512 if route == "icon-512.png" else 192
                    if isinstance(server.brand_doc, dict) and any(server.brand_doc.get(k) for k in ("n", "w", "ac", "lg")):
                        try:
                            if server.brand_icons is None:
                                from . import brand
                                server.brand_icons = brand.make_icons((192, 512), folder=server.cert_folder)
                            data = server.brand_icons.get(size)
                            if data:
                                self._send(200, data, "image/png")
                                return
                        except Exception:  # noqa: BLE001 - keep the stock icon if branded rendering is unavailable
                            pass
                    icon_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "resources", "branding",
                                            "logo-1024.png" if route == "icon-512.png" else "logo-256.png")
                    try:
                        with open(icon_src, "rb") as f:
                            self._send(200, f.read(), "image/png")
                    except OSError:
                        self._send(404)
                elif route == "brand.png":
                    if server.brand_logo:
                        self._send(200, server.brand_logo, "image/png")
                    else:
                        self._send(404)
                elif route == "sw.js":
                    self._send(200, b"/* sw */", "application/javascript")
                elif route in ("scan.js", "zxing_reader.wasm"):
                    zpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor", "zxing", route)
                    ctype = "application/javascript; charset=utf-8" if route == "scan.js" else "application/wasm"
                    try:
                        with open(zpath, "rb") as f:
                            # the barcode worker gets the same strict policy as on photos.biruni-gis.com
                            self._send(200, f.read(), ctype, csp=SCAN_WORKER_CSP if route == "scan.js" else "")
                    except OSError:
                        self._send(404)
                elif route == "bridge" and self._local():
                    from .bridge import receiver_page

                    self._send(200, receiver_page(), "text/html; charset=utf-8")
                elif route == "guide":
                    self._send(200, server.guide)
                elif route == "bridge-config" and self._local():
                    self._send(200, server._bridge_config_bytes())
                elif route == "x-pull" and self._local():
                    if server.xin is None:
                        self._send(404)
                        return
                    items = []
                    if not server._stopping:
                        try:
                            first = server.xin.get(timeout=20)
                            if first is not None:
                                items.append(first)
                            while len(items) < 32:
                                nxt = server.xin.get_nowait()
                                if nxt is not None:
                                    items.append(nxt)
                        except queue.Empty:
                            pass
                    if server._stopping:
                        return
                    self._send(200, json.dumps(items).encode("utf-8"))
                else:
                    self._send(404)

            def _local(self):
                if self.client_address[0] != "127.0.0.1":
                    return False
                for h in ("Cf-Connecting-Ip", "Cf-Ray", "X-Forwarded-For"):
                    if self.headers.get(h) is not None:
                        return False
                return True

            def _handle_x(self, topic, parts):
                if server.ladder is None or not secrets.compare_digest(topic.encode(), server.ladder.topic.encode()):
                    self.close_connection = True
                    self._send(404, cors=True)
                    return
                if _x_blocked(self._peer()):
                    self.close_connection = True
                    self._send(429, cors=True)
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n < 0 or n > 90 * 1024:
                    self.close_connection = True
                    _x_fail(self._peer())
                    self._send(403, cors=True)
                    return
                if n > 0:
                    data = _read(self.rfile, n)
                    if data is None:
                        self.close_connection = True
                        return
                    s = data.decode("utf-8", "replace")
                    obj = server.ladder.open(s)
                    if obj is None:
                        _x_fail(self._peer())
                        self._send(403, cors=True)
                        return
                    if obj.get("t") == "lpos":
                        ack = server.take_env(s, "tunnel")
                        if ack and server.xout is not None:
                            with server._xlock:
                                server._xout_seq += 1
                                server.xout.append((server._xout_seq, time.monotonic(), ack))
                    elif server.xin is not None:
                        server.xin.put(s)
                try:
                    a_cur = int(parse_qs(parts.query).get("a", ["0"])[0])
                except ValueError:
                    a_cur = 0
                with server._xlock:
                    now = time.monotonic()
                    msgs = [m for mid, mt, m in server.xout if mid > a_cur and now - mt < 60.0]
                    cur_out = server._xout_seq
                self._send(200, json.dumps({"a": cur_out, "m": msgs}).encode("utf-8"), cors=True)

            def _handle_xp(self, topic):
                from .parts import PART

                ladder = server.ladder
                if not ladder or not secrets.compare_digest(topic.encode(), ladder.topic.encode()):
                    self.close_connection = True
                    return self._send(404, cors=True)
                if _x_blocked(self._peer()):
                    self.close_connection = True
                    return self._send(429, cors=True)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n > PART + 16384:
                    self.close_connection = True
                    return self._send(413, cors=True)
                body = _read(self.rfile, n) if n > 0 else b""
                if body is None:   # cut short by a weak network: no attack, it never counts as one
                    self.close_connection = True
                    return None
                opened = ladder.open_part(body)
                if opened is None:
                    self.close_connection = True
                    _x_fail(self._peer())
                    return self._send(403, cors=True)
                hdr, data = opened
                reply = server._part_reply(hdr, data, self._peer())
                self._send(200, ladder.seal(reply).encode(), "text/plain", cors=True)

            def do_POST(self):  # noqa: N802
                parts = urlsplit(self.path)
                bits = parts.path.strip("/").split("/")
                if len(bits) == 2 and bits[0] == "x":
                    self._handle_x(bits[1], parts)
                    return
                if len(bits) == 3 and bits[0] == "x" and bits[2] == "p":
                    self._handle_xp(bits[1])
                    return
                route, parts = self._route()
                if route == "bridge-event" and self._local():
                    try:
                        n = min(int(self.headers.get("Content-Length") or 0), 4096)
                        ev = json.loads(_read(self.rfile, n) or b"{}")
                    except ValueError:
                        self._send(400)
                        return
                    if isinstance(ev, dict) and isinstance(ev.get("type"), str):
                        server.events.put(("bridge", ev))
                    self._send(200, b'{"ok":true}')
                    return
                if route == "x-push" and self._local():
                    if server.xout is None:
                        self.close_connection = True
                        self._send(404)
                        return
                    try:
                        n = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        n = -1
                    if n <= 0 or n > 90 * 1024:
                        self.close_connection = True
                        self._send(413 if n > 90 * 1024 else 400)
                        return
                    data = _read(self.rfile, n)
                    if data is None:
                        self.close_connection = True
                        return
                    with server._xlock:
                        server._xout_seq += 1
                        server.xout.append((server._xout_seq, time.monotonic(), data.decode("utf-8", "replace")))
                    self._send(200, b'{"ok":true}')
                    return
                if route == "lpos" and self._local():
                    try:
                        n = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        n = -1
                    if n <= 0 or n > 90 * 1024:
                        self.close_connection = True
                        self._send(413 if n > 90 * 1024 else 400)
                        return
                    data = _read(self.rfile, n)
                    if data is None:
                        self.close_connection = True
                        return
                    via = parse_qs(parts.query).get("via", [""])[0]
                    ack = server.take_env(data.decode("utf-8", "replace"), via)
                    if ack:
                        self._send(200, ack.encode("utf-8"), "text/plain; charset=utf-8")
                    else:
                        self._send(204)
                    return
                if route == "drive-got" and self._local():   # the receiver page asks which originals are here
                    try:
                        n = min(int(self.headers.get("Content-Length") or 0), 32768)
                        body_in = json.loads(_read(self.rfile, n) or b"{}")
                        ids = body_in.get("ids")
                        for_clean = bool(body_in.get("for_clean"))
                    except (ValueError, AttributeError):
                        self._send(400)
                        return
                    ids = [i for i in ids if isinstance(i, str) and len(i) < 80][:200] if isinstance(ids, list) else []
                    self._send(200, json.dumps({"clean": server.drive_clean,
                                                "ids": server.store.originals(ids, for_drive_clean=for_clean)}).encode("utf-8"))
                    return
                if route == "copy-status":   # copy poll: LAN phones or the receiver page ask for [id, c, h8]
                    try:
                        n = min(int(self.headers.get("Content-Length") or 0), 32768)
                        ids = json.loads(_read(self.rfile, n) or b"{}").get("ids")
                    except (ValueError, AttributeError):
                        self._send(400)
                        return
                    ids = [i for i in ids if isinstance(i, str) and len(i) < 80][:100] if isinstance(ids, list) else []
                    self._send(200, json.dumps({"rt": int(time.time() * 1000),
                                                "items": server.store.copy_status(ids)}).encode("utf-8"))
                    return
                if route == "pos":
                    try:
                        n = min(int(self.headers.get("Content-Length") or 0), 2048)
                        pos = clean_track(json.loads(_read(self.rfile, n) or b"{}"))
                    except (ValueError, RecursionError):
                        pos = None
                    if pos is not None:
                        pos = server.store.resolve_pos(pos)
                    if pos is None:
                        self._send(400)
                        return
                    try:
                        server._persist("", "", [pos])
                    except OSError:
                        self._send(507, b'{"ok":false,"error":"full"}')     # not kept here: the phone sends it again
                        return
                    server.events.put((track_event(pos), pos))
                    self._send(200, b'{"ok":true}')
                    return
                if route == "hs":
                    try:
                        n = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        n = -1
                    if n <= 0 or n > 512:
                        self.close_connection = True
                        self._send(413 if n > 512 else 400)
                        return
                    raw_hs = _read(self.rfile, n)
                    if raw_hs is None:
                        self.close_connection = True
                        return
                    try:
                        hs = clean_hs(json.loads(raw_hs))
                    except (ValueError, RecursionError):
                        hs = None
                    if hs is not None:
                        hs = server.store.resolve_pos(hs)
                    if hs is None:
                        self._send(400)
                        return
                    hs["d"] = hs["id"]
                    hs["n"] = hs["name"]
                    server.events.put(("hs", hs))
                    self._send(200, b'{"ok":true}')
                    return
                if route != "photo":
                    self._send(404)
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n <= 0 or n > MAX_PHOTO:
                    self.close_connection = True
                    self._send(413 if n > MAX_PHOTO else 400)
                    return
                peer = self._peer()
                if peer and _rate_hit(("ip", peer), 60):
                    self.close_connection = True
                    self._send(429)
                    return
                if not server.store.has_room(PHOTO_ROOM):
                    server.note_full()
                    self.close_connection = True      # the phone keeps the photo and sends it again
                    self._send(507, b'{"ok":false,"error":"full"}')
                    return
                data = _read(self.rfile, n)
                if data is None:
                    self.close_connection = True
                    return
                try:
                    raw_m = json.loads(parse_qs(parts.query).get("m", [""])[0])
                except (ValueError, RecursionError):
                    self._send(400)
                    return
                code, obj = server.take_photo(raw_m, data, peer)
                if code == 429:
                    self.close_connection = True
                self._send(code, json.dumps(obj).encode() if obj else b"")

        self.journal = None        # positions written down before they are acknowledged (keep_journal)
        self._journal_wanted = False
        self._journal_lock = threading.Lock()
        self.httpd = ExclusiveServer((bind, port), Handler)
        self.httpd.daemon_threads = True
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert, self.key)
        self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    # ---- the office's own disk ----------------------------------------------------------------------------------
    def note_full(self, error=""):
        """The photo folder took nothing: say it to the panel (not more than every 10 s) and, in `ping`, to the phones.
        Nothing is lost: the phone was not told that its photo or position is here."""
        self.took_nothing(error)
        now = time.monotonic()
        if now - self._full_said < 10:
            return
        self._full_said = now
        self.events.put(("full", {"error": str(error)[:200], "at": time.time()}))

    def took_nothing(self, error=""):
        self._full_at, self.full_error = time.monotonic(), str(error)[:200]

    def is_full(self):
        """Photos are not taken now: under 2 GB free, or the folder refused a file in the last minute."""
        return time.monotonic() - self._full_at < 60 or not self.store.has_room(PHOTO_ROOM)

    # ---- positions: on the disk first, acknowledged after ---------------------------------------------------------
    def keep_journal(self):
        """From now on a position is acknowledged only when the journal beside the photos holds it. What the last run
        took and did not finish writing comes back as events. Whoever reads the events says which are written
        (`journal.done(numbers, files)`; a position carries its number in `jn`)."""
        self._journal_wanted = True
        try:
            self._journal()
        except OSError as e:
            self.note_full(str(e))

    def _journal(self):
        from ..journal import Journal

        with self._journal_lock:
            if self.journal is None:
                j = Journal(os.path.join(self.store.folder, "positions.journal"), head=self._journal_head)
                if self.ladder is not None:
                    self.ladder.restore(j.kept, j.held)
                for n, rec in j.replay():
                    pos = rec.get("p")
                    if isinstance(pos, dict) and pos.get("id"):
                        pos = dict(pos, jn=n, late=True, rp=True)
                        self.events.put((track_event(pos), pos))
                    else:
                        j.done([n])
                self.journal = j
            return self.journal

    def _journal_head(self):
        return self.ladder.snapshot() if self.ladder is not None else None

    def _persist(self, d, e, positions, cred=False):
        """Write positions down (OSError: nothing was taken, and nobody may be told otherwise)."""
        from ..journal import JournalFull

        if not self._journal_wanted:
            return True
        now = int(time.time() * 1000)
        try:
            ns = self._journal().append([{"d": d, "e": e, "c": int(cred), "at": now, "p": p} for p in positions])
        except JournalFull:
            raise                       # the window is behind, the disk is well: the phone sends them again
        except OSError as x:
            self.note_full(str(x))
            raise
        for p, n in zip(positions, ns):
            p["jn"] = n
        return True

    def take_photo(self, raw_m, data, peer, *, original=None):
        try:
            ssha = hashlib.sha256(data).hexdigest()
            meta = raw_m
            if isinstance(raw_m, dict) and raw_m.get("sealed"):
                # Device and surveyor come only from inside the seal.
                meta, data = self.handover.open(data)
                if isinstance(meta, dict) and meta.get("tu") == 1 and isinstance(raw_m.get("dt"), (int, float)):
                    meta = dict(meta, dt=raw_m["dt"])
            if original is not None:
                if not isinstance(meta, dict) or meta.get("id") != original or meta.get("preview"):
                    return 409, {}
                meta = dict(meta, route="tunnel")
            dev_key = str(meta.get("device_id") or "")[:64] if isinstance(meta, dict) else ""
            if dev_key and self._rate_hit(("dev", dev_key), 60):
                return 429, {}
            rec, new = self.store.save(meta, data, ssha=ssha)
        except BlockedDeviceError as b:
            self.events.put(("rejected", {"device_id": b.device_id, "reason": b.reason}))
            return 403, {"ok": False, "error": "blocked", "reason": b.reason}
        except PlainError as e:
            if str(e) != "not from this office's code":
                return 400, {}
            reason = tr("Invalid or replaced field member QR code")
            self.events.put(("rejected", {"device_id": "invalid_qr", "reason": reason}))
            return 403, {"ok": False, "error": "blocked", "reason": reason}
        except (OSError, MemoryError) as e:
            self.note_full(str(e) or type(e).__name__)
            return 507, {"ok": False, "error": "full"}
        except Exception:  # noqa: BLE001 - an item that breaks a check is refused: with no answer the phone would send
            return 400, {}                 # it for ever, and every photo behind it would wait
        if new:
            self.session_bytes += len(data)
            self.session_photos += 1
            self.events.put(("photo", rec))
        c, h, _ = self.store.ledger.receipt_info(rec["id"])
        if original is not None:   # a receipt names the phone's own file, and only when this very photo is kept here
            if not new and rec.get("ssha") != ssha and rec.get("sha") != hashlib.sha256(data).hexdigest():
                return 409, {}
            h = ssha
        return 200, {"ok": True, "id": rec["id"], "c": c, "h": h or ssha, "rt": int(time.time() * 1000)}

    def _held(self, ident, h):
        r = self.store.records.get(ident)
        if not r:
            return self.store.ledger.receipt_info(ident)[1] == h and bool(self.store.originals([ident]))
        return (not r.get("preview") and r.get("ssha") == h
                and r.get("photo") and os.path.isfile(r["photo"]))

    def _part_reply(self, hdr, data, peer):
        from .parts import ID

        ident = hdr.get("id")
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            ident = ""
        reply = {"t": "tp", "id": ident}
        parts = self.parts
        if parts is None:
            return dict(reply, e="full", ra=300)
        result = parts.put(hdr, data, peer)
        if result[0] == "need":
            return dict(reply, need=result[1])
        if result[0] == "err":
            if result[1] == "full":
                self.note_full()
            return dict(reply, e=result[1], ra=result[2])
        path, h = result[1], hdr["h"]
        if path:
            try:
                with parts.finishing, open(path, "rb") as f:   # two at a time: each holds its photo in memory
                    code, obj = self.take_photo(hdr["meta"], f.read(), peer, original=ident)
            except OSError:
                return dict(reply, e="full", ra=300)
            finally:
                parts.drop((ident, h))
            if code == 429:
                return dict(reply, e="rate", ra=60)
            if code == 409:
                return dict(reply, e="hash", ra=30)
            if code not in (200, 400, 403):
                return dict(reply, e="full", ra=300)
            r = self.store.records.get(ident) or {}
            if code == 200 and (obj["id"] != ident or obj["h"] != h or r.get("preview")
                                or not os.path.isfile(r.get("photo") or "")):
                return dict(reply, e="hash", ra=30)
        else:
            c, _, _ = self.store.ledger.receipt_info(ident)
            code, obj = 200, {"h": h, "c": c}
        return self.ladder.ack(ident, "original", hdr["nonce"], code, obj.get("c", 0), obj.get("h", ""),
                               int(time.time() * 1000), obj.get("reason", ""))

    def set_tunnel(self, host):
        path = os.path.join(self.cert_folder, "tunnel-tt")
        with self._xlock:
            try:
                with open(path, encoding="ascii") as f:
                    last = int(f.read())
            except (OSError, ValueError):
                last = 0
            tt = max(int(time.time() * 1000), last + 1, self.tunnel_tt + 1)
            try:
                with open(path + ".tmp", "w", encoding="ascii") as f:
                    f.write(str(tt))
                os.replace(path + ".tmp", path)
            except OSError:
                host = ""   # never announce a timestamp we could lose on restart
            self.tunnel_host, self.tunnel_tt = host, tt

    def set_ladder(self, key):
        """Enable the fallback ladder envelope handler and tunnel relay queues."""
        from .ladder import Ladder
        from .parts import PartStore

        if self.parts:
            self.parts.close()
        self.parts, self.httpd.service_actions = None, lambda: None
        try:
            self.parts = PartStore(self.store, self._held)
            self.httpd.service_actions = self.parts.sweep
        except OSError:   # no room or no right to the temporary folder: the other ways go on without this one
            pass
        old, ladder = self.ladder, Ladder(key)
        if old is not None:
            ladder.restore(old.snapshot())
        elif self.journal is not None:
            ladder.restore(self.journal.kept, self.journal.held)
        self.ladder = ladder
        self.ladder.inner_open = self.handover.open_sealed   # lpos v2: positions sealed for this computer
        self.ladder.watching = lambda: self.watching   # vehicle tracking: signed into every ack
        self.ladder.tunnel_name = lambda: self.tunnel_host
        self._rl_key = key
        self.refresh_recipients()
        self.refresh_policy()
        self.refresh_brand()
        self.xin = queue.Queue()
        self.xout = deque(maxlen=64)
        self.tunnel_host = ""
        self.org_host = ""
        self._xout_seq = 0
        self._x_fails = {}   # address -> [times of bodies that did not open, blocked until]
        self._x_block_until = 0.0

    def _member_codes(self):
        from . import plain

        return plain.codes(read_surveyor_keys(self.store.folder))

    def _plain_now(self):
        """Phones on this server's own page send normal pictures (the office's choice)."""
        from . import recipients

        return bool(self.local_page and self.plain_auths and recipients.is_plain(self.cert_folder))

    def _render(self):
        pa = base64.urlsafe_b64encode(self.plain_auths[0]).rstrip(b"=").decode("ascii") \
            if self.local_page and self.plain_auths else ""
        self.page = render_page(*self._page_args, brand=dict(self.brand_doc, _logo=self.brand_logo or b""),
                                plain_auth=pa, plain=self._plain_now())

    def set_plain_auth(self, key, local=False):
        """The office's bridge key: what plain photos are checked with. local: phones open this server's own page,
        which has no signed list, so the page itself carries the check key and the office's choice."""
        from . import plain

        self.plain_auths = plain.remember(self.cert_folder, key)
        self.local_page = bool(local)
        self._render()

    def refresh_recipients(self):
        """Sign the recipients list again (after the office changes it) and send it with the hello and the guide."""
        from . import recipients

        key = getattr(self, "_rl_key", None)
        try:
            self.rl = recipients.signed(self.cert_folder, self.handover.public, key) if key else None
        except Exception:  # noqa: BLE001 - no list: phones keep sealing v1 (or for the list they already have)
            self.rl = None
        if self.local_page:
            self._render()
        self._publish_guide()
        return self.rl

    def refresh_policy(self):
        """Sign the tracking policy again (after the office changes it) and send it with the hello and the guide."""
        from . import policy

        key = getattr(self, "_rl_key", None)
        try:
            skeys = read_surveyor_keys(self.store.folder)
            self.pl = policy.signed(self.cert_folder, key, surveyor_keys=skeys) if key else None
        except Exception:  # noqa: BLE001
            self.pl = None
        self._publish_guide()
        return self.pl

    def refresh_brand(self):
        """Cache the signed company identity and phone logo, then republish it."""
        from . import brand

        key = getattr(self, "_rl_key", None)
        self.brand_doc = brand.load(self.cert_folder)
        self.brand_logo = brand.load_logo(self.cert_folder) if self.brand_doc.get("lg") else None
        self.brand_icons = None
        try:
            self.br = brand.signed(key, folder=self.cert_folder) if key else None
        except Exception:  # noqa: BLE001 - a bad identity must never stop field photos
            self.br = None
        self._render()
        self._publish_guide()
        return self.br

    def take_env(self, s, via):
        """Process a sealed ladder envelope; queue positions and ladder info, return sealed ack."""
        if self.ladder is None:
            return None

        def mirror():      # asked only for an envelope of a member whose positions are kept
            if not self.store.ledger.mirror_folder:
                return False
            raw = s.encode("utf-8")
            digest = hashlib.sha256(raw).hexdigest()
            pos_id = "pos-" + digest[:24]
            try:
                self.store.ledger.mark(pos_id, "office", ssha=digest)
                return bool(self.store.ledger.write_mirror_bytes(pos_id, os.path.join("positions", f"{pos_id}.lpos"),
                                                                 raw))
            except (OSError, ValueError):       # the second copy failed, the first one is here
                return False

        positions, ack = self.ladder.take(s, via, clean_track, self.store.resolve_pos, mirror_ok=mirror,
                                          persist=self._persist)
        for pos in positions:
            self.events.put((track_event(pos), pos))
        if self.ladder.last_info is not None:
            info = dict(self.ladder.last_info, via=via, at=time.time())
            hs = info.get("hs")
            if isinstance(hs, dict):
                hs_in = dict(hs)
                if not hs_in.get("route") and via in ("lan", "direct", "relay", "peer", "mqtt", "org", "own", "tunnel", "drive", "r2"):
                    hs_in["route"] = via
                hs_res = self.store.resolve_pos(hs_in)
                if hs_res is not None:
                    hs_res["d"] = hs_res["id"]
                    hs_res["n"] = hs_res["name"]
                    info["hs"] = hs_res
                    self.events.put(("hs", hs_res))
                else:
                    info.pop("hs", None)
            self.events.put(("ladder", info))
        return ack

    def set_mailbox(self, desc):
        """Set or clear the signed cloud mailbox descriptor (`mb`) and publish it in the guide."""
        self.mb = desc
        self._publish_guide()
        return self.mb

    def _bridge_config_bytes(self):
        d = json.loads(self.bridge_config.decode("utf-8"))
        d["eod"] = self.eod_hour
        if self.store.let_in:
            d["ap"] = self.store.let_in
        if self.drive_on is not None:
            d["dr"] = 1 if self.drive_on else 0
        if getattr(self, "rl", None):
            d["rl"] = self.rl
        if getattr(self, "pl", None):
            d["pl"] = self.pl
        if getattr(self, "mb", None):
            d["mb"] = self.mb
        if self.ladder is not None:
            d["lad"] = 1
            with self._xlock:
                d.update(tun=self.tunnel_host or "", tt=self.tunnel_tt, tp=1 if self.parts else 0)
            d["org"] = self.org_host or ""
        return json.dumps(d, ensure_ascii=False).encode("utf-8")

    def set_guide(self, items):
        """Send these to every phone (they read it within seconds); returns how many went."""
        self._guide_items = list(items)
        return self._publish_guide()

    def set_indoor(self, payload):
        """The indoor map goes with the guide; None takes it away. Returns how many rooms went."""
        self._indoor = payload
        self._publish_guide()
        return len(payload["units"]) if payload else 0

    def set_capture(self, payload):
        """The capture schemas and open jobs go with the guide; None takes them away."""
        self._capture = payload
        self._publish_guide()
        return len(payload.get("jobs", ())) if payload else 0

    def set_options(self, options):
        """Put office options into guide.opt (gps defaults for free photos, nav toggle)."""
        if options is None:
            self._options = None
        elif isinstance(options, dict):
            opt = {"nav": options["nav"] if isinstance(options.get("nav"), bool) else True}
            g = clean_gps(options.get("gps"))
            if g:
                opt["gps"] = g
            self._options = opt
        else:
            self._options = {"nav": True}
        self._publish_guide()
        return self._options

    def _publish_guide(self):
        self.guide_v += 1
        self.guide, n = guide_bytes(self.guide_v, getattr(self, "_guide_items", []))
        indoor = getattr(self, "_indoor", None)
        cap = getattr(self, "_capture", None)
        rl = getattr(self, "rl", None)
        pl = getattr(self, "pl", None)
        mb = getattr(self, "mb", None)
        br = getattr(self, "br", None)
        opt = getattr(self, "_options", None)
        if indoor or cap or rl or pl or mb or br or opt:
            g = json.loads(self.guide)
            if indoor:
                g["indoor"] = indoor
            if cap:
                g["cap"] = cap
            if rl:
                g["rl"] = rl   # carries its own signature: the guide is not signed
            if pl:
                g["pl"] = pl
            if mb:
                g["mb"] = mb
            if br:
                g["br"] = br
            if opt:
                g["opt"] = opt
            self.guide = json.dumps(g, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return n

    def url(self, host):
        return f"https://{host}:{self.port}/{self.token}/"

    def path(self):
        return f"/{self.token}/"

    def stop(self):
        self._stopping = True
        if self.xin is not None:
            self.xin.put(None)
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.parts:
            self.parts.close()


def _read(stream, n):
    chunks, left = [], n
    while left > 0:
        b = stream.read(min(left, 1 << 20))
        if not b:
            return None
        chunks.append(b)
        left -= len(b)
    return b"".join(chunks)


def phone_texts(tr):
    """The phone page's texts in one language (tr: the translation of an English text)."""
    return {"title": tr("Biruni GIS - field photos"),
            "brandFrom": tr("From your office:"), "brandBy": tr("Biruni GIS"),
            "brUnver": tr("Name from the link: not verified"), "brVer": tr("Verified by your office"),
            "brChanged": tr("The office's signed name replaced the one in the link: {n}"),
            "intro": tr("Allow the location when asked. Each photo appears on the computer's map at once and "
                        "is saved there. Keep this page open."),
            "start": tr("Start"), "waiting": tr("Waiting for the location…"), "shoot": tr("Take a photo"),
            "note": tr("Note (optional)"), "sent": tr("On the computer:"), "queued": tr("Waiting to send:"),
            "waitingPhotos": tr("{n} photos waiting"),
            "previewSent": tr("{n} arrived as preview, original waiting for Wi-Fi"),
            "tunMode": tr("The network blocks a direct link - photos go in full through a temporary secure address."),
            "relayMode": tr("Direct link blocked by the mobile network - sending encrypted previews over the relays; "
                            "full originals wait for Wi-Fi."),
            "relayUp": tr("Computer reached. Opening the direct link…"),
            "incognito": tr("Private browsing is on: closing this page will erase waiting photos. Open the link in a "
                            "normal browser tab."),
            "connected": tr("Connected to the computer"),
            "via": tr("Connected through a teammate's phone."),
            "lost": tr("Not reaching the computer - photos are kept on the phone and sent later."),
            "denied": tr("Location not allowed."),
            "insecure": tr("This browser blocks the location here. Use Chrome or Safari and accept the "
                           "certificate warning."),
            # the bridge (bridge.py)
            "connecting": tr("Connecting to the computer… photos taken now are kept and sent."),
            "pcoff": tr("The computer is not answering. Is Biruni open, with Field photos started? Photos are "
                        "kept on the phone."),
            "p2pfail": tr("This network does not allow a direct link to the computer. Photos are kept on the "
                          "phone; try another network or Wi-Fi."),
            "nokey": tr("Open this page by scanning the code in Biruni GIS (Field photos)."),
            # the page's own labels
            "hero": tr("Field photos"), "position": tr("Position"), "direction": tr("Direction"),
            "kind": tr("Kind (optional)"), "recent": tr("Recent photos"), "language": tr("Language"),
            "online": tr("Connected"), "offline": tr("Not connected"), "linking": tr("Connecting…"),
            "viaDrive": tr("Through Google Drive"),
            "viaRelay": tr("Connected via relays"),
            "resumed": tr("Picked up where you left off."),
            "offDrive": tr("No direct line to the office computer right now, but Google Drive is linked: keep "
                           "working as usual. Your work reaches the office through it."),
            "kept": tr("Saved on the phone - sending…"), "none": tr("Your photos will appear here."),
            "arrived": tr("✓ Arrived on the computer ({n})"),
            # the form
            "yes": tr("Yes"), "no": tr("No"), "need": tr("Fill in the marked questions first."),
            "bad": tr("This value is not right."), "required": tr("Required"),
            # the team map, the guide and the averaged position
            "me": tr("Your name on the computer's map"), "share": tr("Show me on the computer's map"),
            "needName": tr("Write your name first so your photos carry it."),
            "blocked": tr("This phone has been blocked by the computer."),
            **page_nav.texts(tr),
            **page_day.texts(tr),
            **page_copy.texts(tr),
            **page_export.texts(tr),
            **page_heading.texts(tr),
            **page_quality.texts(tr),
            **page_avg.texts(tr),
            **page_gnss.texts(tr),
            # inside a building: the room code is the position
            "scanRoom": tr("Scan the room code"), "pickRoom": tr("Or choose the room"),
            "findRoom": tr("Room number or name"), "tapRoom": tr("Tap where you are in the room"),
            "level": tr("Level {n}"), "noRoom": tr("This code is not in the indoor map the computer sent."),
            "leaveRoom": tr("Outside the room"), "noCamera": tr("The camera cannot read codes here - choose the room."),
            **page_scan.texts(tr),
            **page_shift.texts(tr),
            # without internet: photos handed to a teammate's phone
            "hand": tr("Hand over photos without internet"), "handGiveBtn": tr("Give my photos to a teammate"),
            "handTakeBtn": tr("Take a teammate's photos"), "handCancel": tr("Cancel"), "handWait": tr("Getting ready…"),
            "handGive1": tr("Let your teammate scan this code, then scan the code that appears on their phone."),
            "handTake1": tr("Scan the code on your teammate's phone."),
            "handTake2": tr("Now let your teammate scan this code."), "handLinking": tr("Linking the two phones…"),
            "handSending": tr("Handing over {n} of {k}…"), "handTaking": tr("{n} photos taken…"),
            "handGave": tr("{n} photos handed over. They stay on this phone too until one of you reaches the computer."),
            "handTook": tr("{n} photos taken. They go to the computer with yours; they are for the office, so this phone "
                           "does not show them."),
            "handNone": tr("No photos are waiting to be handed over."),
            "handNoKey": tr("This phone has not met the computer yet, so it cannot prepare its photos for it."),
            "handNoScan": tr("This browser cannot read codes. Use Chrome on Android."),
            "handFail": tr("The two phones could not link. Put both on the same Wi-Fi or on one phone's hotspot - no "
                           "internet is needed."),
            "handBad": tr("This is not a hand-over code."), "handCarry": tr("Carrying {n} photos for teammates."),
            # sending through the surveyor's own Google Drive (drive_page.py)
            "driveTitle": tr("Google Drive"), "driveLink": tr("Link Google Drive"),
            "driveRelink": tr("Link Google Drive again"), "driveSend": tr("Send photos ({n})"), "driveFree": tr("Free space in Google Drive ({n})"), "driveOpen": tr("Open the Google Drive link"),
            "driveUnlinked": tr("Link Google Drive and every photo goes to the office's Google Drive folder."),
            "drivePlain": tr("This office receives photos as normal pictures; people with access to its Google Drive "
                             "folder can see them."),
            "driveSealed": tr("This office encrypts its photos: only the office's computers can open them."),
            "driveIdle": tr("Linked. Every photo goes to the office's Google Drive folder. When the computer is in "
                            "reach, it shows a small copy at once."),
            "driveGps": tr("Linked. When the computer cannot be reached any other way, positions go through Google "
                           "Drive, up to a minute late."),
            "drivePreview": tr("{n} shown on the computer, original going to Google Drive"),
            "driveAuth": tr("The link to Google Drive has ended. Tap to link again."),
            "driveUp": tr("Sending to Google Drive…"), "driveWait": tr("Google Drive is busy - trying again soon."),
            "driveFull": tr("Your Google Drive is full. Photos wait on this phone until the computer is in reach."),
            "driveErr": tr("Google Drive could not be linked."), "driveDenied": tr("Google Drive was not allowed."),
            "driveInApp": tr("To use Google Drive, open this page in Chrome or Safari."),
            "driveAppLost": tr("Linking Google Drive was interrupted. Tap to try again."),
            "driveAppNoBrowser": tr("No browser was found to sign in to Google. Install Chrome, then try again."),
            "driveAppOld": tr("Update the Biruni app to link Google Drive."),
            "drivePopupBlocked": tr("The browser blocked the Google Drive window. Allow pop-ups for this page."),
            "driveIn": tr("In Google Drive:"),
            "driveMode": tr("The computer cannot be reached - photos are going to the office's Google Drive folder."),
            "drivePick": tr("Choose the office folder"),
            "drivePickHint": tr("The office shared a folder named {name} with your Google account. Choose it once."),
            "drivePickWrong": tr("That is not the office's folder. Choose the one named {name}."),
            "drivePickShared": tr("Shared with me"),
            "drivePickAll": tr("All folders"),
            "drivePickRO": tr("The folder is shared for viewing only. Ask the office to make you an Editor."),
            "driveGone": tr("The office folder can no longer be reached. Ask the office to share it again, then choose it."),
            "driveOwn": tr("in your own Google Drive. If the office uses another account, choose the folder it shared."),
            "driveStep1": tr("Sign in with the Google account the office shared the folder with."),
            "driveStep2": tr("Choose the office folder, once."),
            "driveStep3": tr("Photos then go to the office by themselves."),
            "driveStrip": tr("Google Drive is not linked."), "driveLater": tr("Later"),
            "driveOfficeOff": tr("The office has not turned on Google Drive. Photos go straight to the office computer."),
            "drivePickAgain": tr("Choose another folder"), "driveFolder": tr("Folder:"),
            # fallback ladder (ladder_page.py)
            "ladKeep": tr("{n} positions kept on the phone - they are sent when the computer is in reach."),
            "ladCatch": tr("Sending {n} earlier positions…"),
            "handNeedPc": tr("They reach the office only while its computer is on."),
            "ladDrive": tr("{n} positions are in Google Drive - the computer has not confirmed them yet."),
            "ladLost": tr("{n} old positions were removed from this phone before the computer confirmed them."),
            "posOrphan": tr("{n} positions from another office link are still on this phone. "
                            "Open that office's link to "
                            "send them."),
            "ladVia": tr("Sending through: {name}"),
            "chTunnel": tr("direct address"),
            "chRelay": tr("public relay"),
            "chOrg": tr("your organization's relay"),
            "chOwn": tr("Biruni relay"),
            # capture jobs and checklist (phase C)
            "capJobs": tr("Capture job"), "capNoJob": tr("No job (photo outside any job)"),
            "capDoneOf": tr("{done} of {total}"), "capAdd": tr("+ Add {name}"),
            "capRemove": tr("Remove"), "capMinWarn": tr("At least {n} required"),
            "capMaxWarn": tr("At most {n} allowed"), "capTake": tr("Take a photo"),
            "capTakeN": tr("Take a photo ({have}/{min})"), "capPhotosN": tr("{have}/{min} photos"),
            "capExtra": tr("Extra photo for this job"), "capCannot": tr("Cannot do this item"),
            "capReason": tr("Reason (at least 3 characters)"), "capReasonNeed": tr("Write a reason of at least 3 characters."),
            "capClearSkip": tr("Undo skip"), "capSkipped": tr("Skipped: {r}"),
            "capFinish": tr("Finish job"), "capReopen": tr("Reopen job"),
            "capClosed": tr("Job finished on this phone"), "capMissingTitle": tr("Missing required items:"),
            "capMissingNeed": tr("Complete every required item or give a reason before finishing."),
            "capNeedPhotoOne": tr("needs one more photo"),
            "capNeedPhotoTwo": tr("needs two more photos"),
            "capNeedPhotoFew": tr("needs {n} more photos"),
            "capNeedPhotoMany": tr("needs {n} more photo"),
            "capNeedQ": tr("missing required answers"),
            "capNeedInst": tr("needs {have}/{min}"), "capDone": tr("Done"), "capOpt": tr("Optional"),
            # job list, free-text choice, validation and photo guidance (capture Tier B, phase 4)
            "capMine": tr("My jobs"), "capOthers": tr("Other jobs"),
            "capDue": tr("Due {d}"), "capLate": tr("Late"),
            "capPrev": tr("Previous"), "capNext": tr("Next"), "capPageOf": tr("Section {n} of {total}"),
            "capOther": tr("Other…"), "capOtherHint": tr("Write it here"),
            "capShotDir": tr("Aim the camera towards {dir}° (± {tol}°)"),
            "capShotL": tr("Hold the phone sideways (landscape)"), "capShotP": tr("Hold the phone upright (portrait)"),
            "capOffDir": tr("The camera points to {cur}°; this photo should face {dir}° (± {tol}°)."),
            "capOffL": tr("This photo should be taken in landscape (phone sideways)."),
            "capOffP": tr("This photo should be taken in portrait (phone upright)."),
            "capBadLen": tr("Length must be between {min} and {max} characters."),
            "capBadDec": tr("At most {n} decimal places."), "capBadDec0": tr("Whole number only."),
            "capBadPat": tr("Enter {what}."),
            "patDigits": tr("digits only"), "patPhoneEg": tr("an Egyptian mobile number"),
            "patPhoneSa": tr("a Saudi mobile number"), "patNidEg": tr("a 14-digit Egyptian national ID number"),
            "patNidSa": tr("a 10-digit Saudi national ID or residency number"),
            "patEmail": tr("a valid email address"), "patPlate": tr("a plate number (3 to 12 letters or digits)"),
            # no-loss item states, copy counts & end-of-day reminder (phase P1)
            "stPhone": tr("Saved on the phone"),
            "stCloud": tr("↑ Reached the cloud, waiting for the office"),
            "stOffice": tr("Reached the office (1 copy)"),
            "stSafe": tr("✓✓ Protected (2 copies)"),
            "stRefused": tr("Refused by the office"),
            "stRefusedWhy": tr("Refused: {r}"),
            "countCloud": tr("↑ {n} in the cloud, waiting for the office"),
            "countOffice": tr("{n} at the office, waiting for 2nd copy"),
            "countSafe": tr("✓✓ {n} protected (2 copies)"),
            "countRefused": tr("{n} refused — kept on this phone"),
            "eodTitle": tr("Items not yet protected by 2 copies"),
            "eodBody": tr("Keep this page open or connect to Wi-Fi so every item reaches 2 verified copies."),
            "eodPending": tr("{n} items still waiting for 2 copies"),
            "eodDismiss": tr("Keep open & send now"),
            # iOS install gate, persistent storage, unsent banner & sealed export (phase P2)
            **page_safe.texts(tr),
            # one notice per problem, refused items sent again
            **page_notices.texts(tr),
            # tracking modes & consent (phase P5)
            "consTitle": tr("Location sharing with the office"),
            "consBody": tr("The office requested location sharing in mode: {mode}. If you decline, you can still take photos and each photo keeps its own coordinates."),
            "consLimit": tr("A web page cannot send positions while the screen is locked or this page is closed. The office sees the time you were last seen."),
            "consYes": tr("Allow location sharing"),
            "consNo": tr("No, photos only"),
            "consWithdraw": tr("Withdraw consent"),
            "trkOff": tr("Location sharing: off"),
            "trkPhoto": tr("Only with each photo"),
            "trkEvery": tr("Every {m} min"),
            "trkLive": tr("Live"),
            "trkHours": tr("Work hours: {h}")}


_PHONE_I18N_P5 = {
    "ar": {
        "consTitle": "مشاركة الموقع مع المكتب",
        "consBody": "طلب المكتب مشاركة موقعك بالوضع: {mode}. إذا رفضت، يمكنك الاستمرار في التقاط الصور وتحتفظ كل صورة بإحداثياتها الخاصة.",
        "consLimit": "لا تستطيع صفحة الويب إرسال المواقع عندما تكون الشاشة مقفلة أو الصفحة مغلقة. يرى المكتب وقت آخر ظهور لك.",
        "consYes": "السماح بمشاركة الموقع",
        "consNo": "لا، الصور فقط",
        "consWithdraw": "سحب الموافقة",
        "trkOff": "مشاركة الموقع: متوقفة",
        "trkPhoto": "مع كل صورة فقط",
        "trkEvery": "كل {m} د",
        "trkLive": "مباشر",
        "trkHours": "ساعات العمل: {h}",
    },
    "es": {
        "consTitle": "Compartir ubicación con la oficina",
        "consBody": "La oficina solicitó compartir la ubicación en el modo: {mode}. Si rechaza, aún puede tomar fotos y cada foto conserva sus propias coordenadas.",
        "consLimit": "Una página web no puede enviar posiciones mientras la pantalla está bloqueada o la página está cerrada. La oficina ve la hora en que se le vio por última vez.",
        "consYes": "Permitir compartir ubicación",
        "consNo": "No, solo fotos",
        "consWithdraw": "Retirar consentimiento",
        "trkOff": "Compartir ubicación: desactivado",
        "trkPhoto": "Solo con cada foto",
        "trkEvery": "Cada {m} min",
        "trkLive": "En vivo",
        "trkHours": "Horario laboral: {h}",
    },
    "fa": {
        "consTitle": "اشتراک‌گذاری موقعیت با دفتر",
        "consBody": "دفتر در Biruni درخواست اشتراک‌گذاری موقعیت در حالت «{mode}» را دارد. اگر نپذیرید، همچنان می‌توانید عکس بگیرید و هر عکس مختصات خود را نگه می‌دارد.",
        "consLimit": "یک صفحهٔ وب نمی‌تواند هنگام قفل بودن صفحهٔ نمایش یا بسته بودن این صفحه موقعیت بفرستد. دفتر زمان آخرین مشاهدهٔ شما را می‌بیند.",
        "consYes": "اجازهٔ اشتراک‌گذاری موقعیت",
        "consNo": "نه، فقط عکس‌ها",
        "consWithdraw": "لغو رضایت",
        "trkOff": "اشتراک‌گذاری موقعیت: خاموش",
        "trkPhoto": "فقط همراه هر عکس",
        "trkEvery": "هر {m} دقیقه",
        "trkLive": "زنده",
        "trkHours": "ساعات کاری: {h}",
    },
    "fr": {
        "consTitle": "Partage de position avec le bureau",
        "consBody": "Le bureau a demandé le partage de position en mode : {mode}. Si vous refusez, vous pouvez toujours prendre des photos et chaque photo conserve ses propres coordonnées.",
        "consLimit": "Une page web ne peut pas envoyer de positions lorsque l’écran est verrouillé ou que cette page est fermée. Le bureau voit l’heure de votre dernière présence.",
        "consYes": "Autoriser le partage de position",
        "consNo": "Non, photos uniquement",
        "consWithdraw": "Retirer le consentement",
        "trkOff": "Partage de position : désactivé",
        "trkPhoto": "Seulement avec chaque photo",
        "trkEvery": "Toutes les {m} min",
        "trkLive": "En direct",
        "trkHours": "Heures de travail : {h}",
    },
    "pt_BR": {
        "consTitle": "Compartilhamento de localização com o escritório",
        "consBody": "O escritório solicitou o compartilhamento de localização no modo: {mode}. Se você recusar, ainda poderá tirar fotos e cada foto manterá suas próprias coordenadas.",
        "consLimit": "Uma página da web não pode enviar posições enquanto a tela estiver bloqueada ou esta página estiver fechada. O escritório vê o horário em que você foi visto pela última vez.",
        "consYes": "Permitir compartilhamento de localização",
        "consNo": "Não, apenas fotos",
        "consWithdraw": "Retirar consentimento",
        "trkOff": "Compartilhamento de localização: desligado",
        "trkPhoto": "Só com cada foto",
        "trkEvery": "A cada {m} min",
        "trkLive": "Ao vivo",
        "trkHours": "Horário de trabalho: {h}",
    },
    "tr": {
        "consTitle": "Ofisle konum paylaşımı",
        "consBody": "Ofis şu modda konum paylaşımı istedi: {mode}. Reddederseniz yine fotoğraf çekebilirsiniz ve her fotoğraf kendi koordinatlarını korur.",
        "consLimit": "Bir web sayfası, ekran kilitliyken veya bu sayfa kapalıyken konum gönderemez. Ofis yalnızca son görülme zamanınızı görür.",
        "consYes": "Konum paylaşımına izin ver",
        "consNo": "Hayır, yalnızca fotoğraflar",
        "consWithdraw": "Onayı geri çek",
        "trkOff": "Konum paylaşımı: kapalı",
        "trkPhoto": "Yalnızca her fotoğrafla",
        "trkEvery": "Her {m} dk",
        "trkLive": "Canlı",
        "trkHours": "Çalışma saatleri: {h}",
    },
}


# The texts of the capture Tier B features (job list, free-text choice, validation, photo guidance). They are used when a
# language file has no translation of the English text yet (same rule as _PHONE_I18N_P5).
_PHONE_I18N_P4 = {
    "ar": {
        "capMine": "مهامي", "capOthers": "مهام أخرى", "capDue": "الموعد: {d}", "capLate": "متأخرة",
        "capPrev": "السابق", "capNext": "التالي", "capPageOf": "القسم {n} من {total}",
        "capOther": "غير ذلك…", "capOtherHint": "اكتب هنا",
        "capShotDir": "وجّه الكاميرا نحو {dir}° (± {tol}°)",
        "capShotL": "أمسك الهاتف بالعرض (أفقيًا)", "capShotP": "أمسك الهاتف بالطول (رأسيًا)",
        "capOffDir": "الكاميرا تتجه نحو {cur}°، والمطلوب لهذه الصورة {dir}° (± {tol}°).",
        "capOffL": "المطلوب لهذه الصورة تصويرها بالعرض (أفقيًا).",
        "capOffP": "المطلوب لهذه الصورة تصويرها بالطول (رأسيًا).",
        "capBadLen": "يجب أن يكون الطول بين {min} و{max} حرفًا.",
        "capBadDec": "الحد الأقصى {n} منازل عشرية.", "capBadDec0": "يُقبل عدد صحيح فقط.",
        "capBadPat": "أدخل {what}.",
        "patDigits": "أرقامًا فقط", "patPhoneEg": "رقم جوال مصري", "patPhoneSa": "رقم جوال سعودي",
        "patNidEg": "رقمًا قوميًا مصريًا من 14 رقمًا", "patNidSa": "رقم هوية أو إقامة سعودية من 10 أرقام",
        "patEmail": "بريدًا إلكترونيًا صحيحًا", "patPlate": "رقم لوحة (من 3 إلى 12 حرفًا أو رقمًا)",
    },
    "es": {
        "capMine": "Mis trabajos", "capOthers": "Otros trabajos", "capDue": "Vence: {d}", "capLate": "Atrasada",
        "capPrev": "Anterior", "capNext": "Siguiente", "capPageOf": "Sección {n} de {total}",
        "capOther": "Otro…", "capOtherHint": "Escríbalo aquí",
        "capShotDir": "Apunte la cámara hacia {dir}° (± {tol}°)",
        "capShotL": "Sostenga el teléfono en horizontal", "capShotP": "Sostenga el teléfono en vertical",
        "capOffDir": "La cámara apunta a {cur}°; esta foto debe mirar hacia {dir}° (± {tol}°).",
        "capOffL": "Esta foto debe tomarse en horizontal.", "capOffP": "Esta foto debe tomarse en vertical.",
        "capBadLen": "La longitud debe estar entre {min} y {max} caracteres.",
        "capBadDec": "Máximo {n} decimales.", "capBadDec0": "Solo se admite un número entero.",
        "capBadPat": "Introduzca {what}.",
        "patDigits": "solo dígitos", "patPhoneEg": "un número de móvil egipcio", "patPhoneSa": "un número de móvil saudí",
        "patNidEg": "un documento nacional egipcio de 14 dígitos",
        "patNidSa": "un documento de identidad o residencia saudí de 10 dígitos",
        "patEmail": "un correo electrónico válido", "patPlate": "una matrícula (de 3 a 12 letras o dígitos)",
    },
    "fa": {
        "capMine": "کارهای من", "capOthers": "کارهای دیگر", "capDue": "سررسید: {d}", "capLate": "عقب‌افتاده",
        "capPrev": "قبلی", "capNext": "بعدی", "capPageOf": "بخش {n} از {total}",
        "capOther": "سایر…", "capOtherHint": "اینجا بنویسید",
        "capShotDir": "دوربین را به سمت {dir}° (± {tol}°) بگیرید",
        "capShotL": "گوشی را افقی نگه دارید", "capShotP": "گوشی را عمودی نگه دارید",
        "capOffDir": "دوربین به سمت {cur}° است؛ این عکس باید رو به {dir}° (± {tol}°) باشد.",
        "capOffL": "این عکس باید به‌صورت افقی گرفته شود.", "capOffP": "این عکس باید به‌صورت عمودی گرفته شود.",
        "capBadLen": "طول باید بین {min} و {max} نویسه باشد.",
        "capBadDec": "حداکثر {n} رقم اعشار.", "capBadDec0": "فقط عدد صحیح پذیرفته می‌شود.",
        "capBadPat": "{what} را وارد کنید.",
        "patDigits": "فقط ارقام", "patPhoneEg": "شمارهٔ موبایل مصری", "patPhoneSa": "شمارهٔ موبایل عربستانی",
        "patNidEg": "شناسهٔ ملی ۱۴ رقمی مصری", "patNidSa": "شناسهٔ ملی یا اقامت ۱۰ رقمی عربستان",
        "patEmail": "نشانی ایمیل معتبر", "patPlate": "شمارهٔ پلاک (۳ تا ۱۲ حرف یا رقم)",
    },
    "fr": {
        "capMine": "Mes missions", "capOthers": "Autres missions", "capDue": "Échéance : {d}", "capLate": "En retard",
        "capPrev": "Précédent", "capNext": "Suivant", "capPageOf": "Section {n} sur {total}",
        "capOther": "Autre…", "capOtherHint": "Écrivez-le ici",
        "capShotDir": "Orientez l’appareil vers {dir}° (± {tol}°)",
        "capShotL": "Tenez le téléphone à l’horizontale", "capShotP": "Tenez le téléphone à la verticale",
        "capOffDir": "L’appareil vise {cur}° ; cette photo doit être orientée vers {dir}° (± {tol}°).",
        "capOffL": "Cette photo doit être prise en mode paysage.", "capOffP": "Cette photo doit être prise en mode portrait.",
        "capBadLen": "La longueur doit être comprise entre {min} et {max} caractères.",
        "capBadDec": "{n} décimales au maximum.", "capBadDec0": "Un nombre entier uniquement.",
        "capBadPat": "Saisissez {what}.",
        "patDigits": "des chiffres uniquement", "patPhoneEg": "un numéro de mobile égyptien",
        "patPhoneSa": "un numéro de mobile saoudien", "patNidEg": "un numéro national égyptien à 14 chiffres",
        "patNidSa": "un numéro d’identité ou de résidence saoudien à 10 chiffres",
        "patEmail": "une adresse e-mail valide", "patPlate": "une plaque d’immatriculation (3 à 12 lettres ou chiffres)",
    },
    "pt_BR": {
        "capMine": "Meus trabalhos", "capOthers": "Outros trabalhos", "capDue": "Prazo: {d}", "capLate": "Atrasada",
        "capPrev": "Anterior", "capNext": "Próximo", "capPageOf": "Seção {n} de {total}",
        "capOther": "Outro…", "capOtherHint": "Escreva aqui",
        "capShotDir": "Aponte a câmera para {dir}° (± {tol}°)",
        "capShotL": "Segure o telefone na horizontal", "capShotP": "Segure o telefone na vertical",
        "capOffDir": "A câmera aponta para {cur}°; esta foto deve ficar voltada para {dir}° (± {tol}°).",
        "capOffL": "Esta foto deve ser tirada na horizontal (paisagem).",
        "capOffP": "Esta foto deve ser tirada na vertical (retrato).",
        "capBadLen": "O comprimento deve ficar entre {min} e {max} caracteres.",
        "capBadDec": "No máximo {n} casas decimais.", "capBadDec0": "Somente número inteiro.",
        "capBadPat": "Informe {what}.",
        "patDigits": "somente dígitos", "patPhoneEg": "um número de celular egípcio",
        "patPhoneSa": "um número de celular saudita", "patNidEg": "um documento nacional egípcio de 14 dígitos",
        "patNidSa": "um documento de identidade ou residência saudita de 10 dígitos",
        "patEmail": "um e-mail válido", "patPlate": "uma placa (3 a 12 letras ou dígitos)",
    },
    "tr": {
        "capMine": "İşlerim", "capOthers": "Diğer işler", "capDue": "Son tarih: {d}", "capLate": "Gecikmiş",
        "capPrev": "Önceki", "capNext": "Sonraki", "capPageOf": "Bölüm {n} / {total}",
        "capOther": "Diğer…", "capOtherHint": "Buraya yazın",
        "capShotDir": "Kamerayı {dir}° (± {tol}°) yönüne çevirin",
        "capShotL": "Telefonu yatay tutun", "capShotP": "Telefonu dikey tutun",
        "capOffDir": "Kamera {cur}° yönünü gösteriyor; bu fotoğraf {dir}° (± {tol}°) yönüne bakmalı.",
        "capOffL": "Bu fotoğraf yatay çekilmeli.", "capOffP": "Bu fotoğraf dikey çekilmeli.",
        "capBadLen": "Uzunluk {min} ile {max} karakter arasında olmalı.",
        "capBadDec": "En fazla {n} ondalık basamak.", "capBadDec0": "Yalnızca tam sayı.",
        "capBadPat": "{what} girin.",
        "patDigits": "yalnızca rakam", "patPhoneEg": "bir Mısır cep telefonu numarası",
        "patPhoneSa": "bir Suudi cep telefonu numarası", "patNidEg": "14 haneli bir Mısır ulusal kimlik numarası",
        "patNidSa": "10 haneli bir Suudi kimlik veya ikamet numarası",
        "patEmail": "geçerli bir e-posta adresi", "patPlate": "bir plaka (3 ile 12 harf veya rakam)",
    },
}


def all_phone_texts():
    """The phone page's texts in every language Biruni has, so the page can switch."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "i18n")
    out = {"en": phone_texts(lambda s: s)}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        if name.endswith(".json"):
            code = name[:-5]
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    table = json.load(f)
            except (OSError, ValueError):
                continue
            d = phone_texts(lambda s, t=table: t.get(s) or s)
            for extra in (_PHONE_I18N_P5, _PHONE_I18N_P4):
                if code in extra:
                    for k, v in extra[code].items():
                        if d.get(k) == out["en"].get(k):
                            d[k] = v
            out[code] = d
    return out


def _scan_wasm_sha():
    """sha256 of the vendored barcode reader wasm, baked into the page so it checks the bytes ('' if absent)."""
    try:
        from .bridge import scan_wasm_sha
        return scan_wasm_sha()
    except (OSError, ValueError):
        return ""


def render_page(texts, lang="en", kinds=(), form=(), pckey="", brand=None, plain_auth="", plain=False):
    """texts: {language: phone_texts(...)}; lang: the language the page opens in (the phone can switch)."""
    kinds = [k for k in (s.strip() for s in kinds) if k][:24]
    baked = ""
    if isinstance(brand, dict):
        from . import brand as brand_mod

        if brand_mod.has_brand(brand):
            doc = {k: brand.get(k, "") for k in ("n", "w", "ac")}
            logo = brand.get("_logo") if isinstance(brand.get("_logo"), (bytes, bytearray)) else None
            if logo is None and brand.get("lg"):
                logo = brand_mod.load_logo()
            payload = json.dumps({"d": doc, "l": base64.b64encode(logo).decode("ascii") if logo else ""},
                                 ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            baked = base64.b64encode(payload).decode("ascii")
    return (PAGE.replace("__LANG__", lang.replace("_", "-")).replace("__DEFLANG__", lang)
            .replace("__DIR__", "rtl" if lang in ("ar", "fa") else "ltr")
            .replace("__TEXTS__", json.dumps(texts, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--"))
            .replace("__KINDS__", json.dumps(kinds, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--"))
            .replace("__FORM__", json.dumps(clean_form(list(form)), ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--"))
            .replace("__PCKEY__", pckey or "").replace("__BRAND__", baked)
            .replace("__PLAINPA__", plain_auth or "").replace("__PLAINON__", "1" if plain and plain_auth else "")
            .replace("__SCAN_WASM_SHA__", _scan_wasm_sha())).encode("utf-8")


_PAGE_TEMPLATE = r"""<!doctype html><html lang="__LANG__" dir="__DIR__"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#F4F6F8" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0E1114" media="(prefers-color-scheme: dark)">
<meta name="color-scheme" content="light dark">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" href="icon.png">
<link rel="apple-touch-icon" href="icon.png"><title>Biruni GIS</title>
<style>
:root{--bg:#F4F6F8;--card:#FFFFFF;--text:#14181D;--dim:#5F6B76;--line:#E1E6EB;--accent:#0A756A;--ink:#FFFFFF;
 --soft:#E1F4F1;--good:#0B7A52;--fair:#8A5F05;--poor:#B93535;--shadow:0 1px 2px rgba(16,24,32,.05),0 6px 20px rgba(16,24,32,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#0E1114;--card:#171B20;--text:#E8ECEF;--dim:#97A3AE;--line:#262C33;
 --accent:#2CC5B4;--ink:#05201C;--soft:#11302C;--good:#3DD39A;--fair:#E8B04B;--poor:#F07070;--shadow:none}}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--text)}
body{font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Arabic","Noto Sans",Tahoma,sans-serif;
 min-height:100vh;-webkit-font-smoothing:antialiased}
body.working{padding-bottom:calc(118px + env(safe-area-inset-bottom))}
svg{width:1em;height:1em;flex:none}
button{font:inherit;cursor:pointer}
.top{position:sticky;top:0;z-index:5;display:flex;align-items:center;justify-content:space-between;gap:10px;
 padding:calc(10px + env(safe-area-inset-top)) 16px 10px;background:var(--bg)}
.brand{display:flex;min-width:0;align-items:center;gap:9px;font-weight:700;font-size:17px;letter-spacing:-.01em}
.brandcopy{min-width:0;line-height:1.12}.brandline{display:flex;align-items:center;min-width:0;gap:7px}
#title{display:block;min-width:0;max-width:62vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.brtag{display:block;margin-top:2px;font-size:10px;font-weight:600;color:var(--dim)}.brtag.ok{color:var(--accent)}
.byline{display:block;margin-top:2px;font-size:10px;font-weight:600;letter-spacing:.02em;color:var(--dim);white-space:nowrap}
.logo{width:30px;height:30px;border-radius:10px;background:var(--accent);color:var(--ink);display:grid;place-items:center;font-size:18px}
#brLogo{display:none;width:30px;height:30px;object-fit:contain;border-radius:8px;flex:none}
.top{flex-wrap:wrap;row-gap:8px}
.top::after{content:'';order:2;flex-basis:100%;height:0}   /* the break between the two rows */
.tools{display:contents}
.brand{order:0;flex:1 1 auto}
#langBtn{order:1;flex:none}
#chip{order:3;flex:none}
#trkPill{order:4;flex:none}
#waitPill{order:5;flex:1 1 0;display:block;min-width:0;overflow:hidden;text-overflow:ellipsis}   /* a long count never widens the page */
#waitPill.hide,#trkPill.hide{display:none}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;padding:6px 11px;border-radius:999px;
 background:var(--card);border:1px solid var(--line);color:var(--dim);white-space:nowrap}
.pill.warn{border-color:var(--fair);color:var(--fair);font-weight:700}
.pill svg{font-size:15px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--dim)}
.dot.on{background:var(--good)}.dot.off{background:var(--poor)}.dot.drv,.dot.relay{background:var(--fair)}.dot.wait{background:var(--fair);animation:pulse 1.2s infinite}
@keyframes pulse{50%{opacity:.3}}
.banner{margin:2px 16px 4px;padding:10px 13px;border-radius:14px;font-size:14px;line-height:1.45;
 background:var(--card);border:1px solid var(--line);border-inline-start:4px solid var(--fair)}
.banner.amber{border-color:var(--fair);border-inline-start-color:var(--fair);color:var(--fair);font-weight:700}
.banner.red{border-color:var(--poor);border-inline-start-color:var(--poor);color:var(--poor);font-weight:700}
.banner.row{display:flex;align-items:center;justify-content:space-between;gap:10px}
.igate{text-align:start;margin-top:14px}
.igate h2{font-size:20px;margin:0 0 8px}
.igate p{color:var(--dim);font-size:14px;margin:0 0 12px}
.istep{display:flex;align-items:center;gap:12px;padding:10px 12px;border-radius:14px;background:var(--bg);
 border:1px solid var(--line);margin-bottom:10px;font-weight:600;font-size:15px}
.iico{width:38px;height:38px;border-radius:10px;background:var(--soft);color:var(--accent);display:grid;
 place-items:center;font-size:20px;flex:none}
.dlbox{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.dlbox a{display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:10px;background:var(--soft);
 color:var(--accent);font-weight:600;font-size:13px;text-decoration:none}
main{max-width:520px;margin:0 auto;padding:10px 16px 16px}
.intro{text-align:center;padding:26px 6px 10px}
.hero{position:relative;width:118px;height:118px;margin:10px auto 22px;border-radius:34px;background:var(--soft);
 color:var(--accent);display:grid;place-items:center;font-size:54px}
.hero .pin{position:absolute;inset-inline-end:-8px;top:-8px;width:44px;height:44px;border-radius:50%;background:var(--accent);
 color:var(--ink);display:grid;place-items:center;font-size:24px;border:4px solid var(--bg)}
h1{font-size:27px;line-height:1.2;margin:0 0 10px;letter-spacing:-.02em}
.intro p{color:var(--dim);margin:0 auto 26px;max-width:32ch}
.brandwelcome{margin:-12px auto 20px;max-width:34ch;color:var(--text)}
.brandwelcome .lbl{display:block;margin-bottom:2px}.brandwelcome bdi{display:block;font-weight:700}
.primary{width:100%;padding:16px;border:0;border-radius:16px;background:var(--accent);color:var(--ink);font-size:17px;
 font-weight:700;box-shadow:var(--shadow);transition:transform .12s}
.primary:active{transform:scale(.98)}.primary:disabled{opacity:.45}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:15px;margin-bottom:12px;box-shadow:var(--shadow)}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px}
.lbl{font-size:13px;font-weight:600;color:var(--dim)}
.coords{display:block;font:600 21px/1.3 ui-monospace,"SF Mono",Menlo,Consolas,monospace;margin:6px 0 12px;
 font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.meter{height:6px;border-radius:6px;background:var(--line);overflow:hidden}
.meter i{display:block;height:100%;width:6%;border-radius:6px;background:var(--dim);transition:width .6s,background .6s}
.acc{font-weight:700;font-variant-numeric:tabular-nums;direction:ltr;unicode-bidi:isolate}
.good{color:var(--good)}.fair{color:var(--fair)}.poor{color:var(--poor)}
.meter i.good{background:var(--good)}.meter i.fair{background:var(--fair)}.meter i.poor{background:var(--poor)}
.sub{margin-top:12px;padding-top:12px;border-top:1px solid var(--line)}
.dir{display:inline-flex;align-items:center;gap:7px;font-weight:700;font-variant-numeric:tabular-nums}
.dir svg{font-size:18px;color:var(--accent);transition:transform .35s}
.kinds{display:flex;gap:8px;overflow-x:auto;margin:10px -15px 12px;padding:0 15px;scrollbar-width:none}
.kinds::-webkit-scrollbar{display:none}
.kinds button{flex:none;font-size:15px;font-weight:600;padding:8px 15px;border-radius:999px;border:1px solid var(--line);
 background:var(--bg);color:var(--text);transition:background .15s,color .15s,border-color .15s}
.kinds button.sel{background:var(--accent);border-color:var(--accent);color:var(--ink)}
input.in{width:100%;font:inherit;padding:12px 14px;border-radius:13px;border:1px solid var(--line);
 background:var(--bg);color:var(--text);outline:none;transition:border-color .15s;min-height:48px}
input.in:focus{border-color:var(--accent)}
.fld{margin-bottom:14px}.fld .lbl{display:block;margin-bottom:7px}.fld .kinds{flex-wrap:wrap;overflow:visible;margin:0;padding:0}
.req{color:var(--poor);margin-inline-start:3px}
.fld.bad .lbl,.card.bad .lbl{color:var(--poor)}.fld.bad input.in,.card.bad input.in{border-color:var(--poor)}
.fld.bad .kinds button:not(.sel){border-color:var(--poor)}
@keyframes shake{25%{transform:translateX(-5px)}75%{transform:translateX(5px)}}.fld.bad,.card.bad{animation:shake .3s}
.stats{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:18px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:12px 15px;box-shadow:var(--shadow)}
.stat b{display:block;font-size:27px;line-height:1.15;font-variant-numeric:tabular-nums}
.stat span{font-size:13px;color:var(--dim)}.stat.warn b{color:var(--fair)}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:9px}
.grid div{position:relative;aspect-ratio:1;border-radius:15px;overflow:hidden;background:var(--line);animation:pop .35s ease-out}
@keyframes pop{from{transform:scale(.86);opacity:0}}
.grid img,.last img{width:100%;height:100%;object-fit:cover;display:block}
.badge{position:absolute;bottom:6px;inset-inline-end:6px;min-width:24px;height:24px;padding:0 6px;display:grid;
 place-items:center;border-radius:12px;font-size:13px;font-weight:700;background:rgba(0,0,0,.62);color:#fff}
.badge.ok{background:var(--good)}.badge.bad{background:var(--poor)}.badge.cloud{background:var(--fair)}
.empty{grid-column:1/-1;aspect-ratio:auto!important;animation:none!important;background:transparent!important;
 color:var(--dim);font-size:14px;text-align:center;padding:14px 0}
.shutterbar{position:fixed;inset-inline:0;bottom:0;z-index:6;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;
 gap:12px;padding:12px 22px calc(12px + env(safe-area-inset-bottom));background:var(--card);border-top:1px solid var(--line)}
.last{width:54px;height:54px;border-radius:15px;overflow:hidden;background:var(--line);justify-self:start}
.shutter{width:80px;height:80px;border:0;padding:0;border-radius:50%;background:transparent;position:relative}
.shutter .ring{position:absolute;inset:0;border-radius:50%;border:4px solid var(--accent)}
.shutter .core{position:absolute;inset:9px;border-radius:50%;background:var(--accent);color:var(--ink);display:grid;
 place-items:center;font-size:28px;transition:transform .12s}
.shutter:active .core{transform:scale(.9)}
.shutter:disabled .ring{border-color:var(--line);border-top-color:var(--accent);animation:spin 1s linear infinite}
.shutter:disabled .core{background:var(--line);color:var(--dim)}
@keyframes spin{to{transform:rotate(360deg)}}
.hint{justify-self:end;font-size:13px;line-height:1.35;color:var(--dim);text-align:end;max-width:118px}
.sheet{position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.42);display:flex;align-items:flex-end;animation:fade .2s}
.panel{width:100%;max-width:520px;margin:0 auto;background:var(--card);border-radius:24px 24px 0 0;
 padding:10px 12px calc(14px + env(safe-area-inset-bottom));animation:up .25s ease-out}
.grab{width:40px;height:5px;border-radius:3px;background:var(--line);margin:0 auto 10px}
.panel .lbl{padding:0 12px 6px}
.panel button{display:flex;justify-content:space-between;align-items:center;width:100%;font-size:17px;padding:13px 12px;
 border:0;border-radius:13px;background:transparent;color:var(--text);text-align:start}
.panel button.sel{background:var(--soft);color:var(--text);font-weight:700}.panel button.sel::after{content:"✓";color:var(--accent)}
@keyframes up{from{transform:translateY(48px);opacity:0}}@keyframes fade{from{opacity:0}}
.toast{position:fixed;left:50%;bottom:calc(126px + env(safe-area-inset-bottom));z-index:8;transform:translate(-50%,16px);
 opacity:0;background:var(--text);color:var(--bg);padding:10px 18px;border-radius:18px;font-size:14px;font-weight:600;
 transition:opacity .25s,transform .25s;pointer-events:none;width:max-content;max-width:90vw;text-align:center;line-height:1.4}
.toast.show{opacity:1;transform:translate(-50%,0)}
.ghost{font-size:14px;font-weight:600;padding:8px 13px;border-radius:12px;border:1px solid var(--accent);
 background:transparent;color:var(--accent)}
.ghost.on{background:var(--accent);color:var(--ink)}
.avgInfo{font-size:13px;color:var(--dim);text-align:end;flex:1}
#avgBar{margin-top:10px}
.mrow{display:flex;gap:10px;align-items:center;margin-top:8px}
.sw{position:relative;flex:none;width:50px;height:30px}
.sw input{opacity:0;width:0;height:0;position:absolute}
.sw span{position:absolute;inset:0;border-radius:15px;background:var(--line);transition:background .2s}
.sw span::after{content:"";position:absolute;top:3px;inset-inline-start:3px;width:24px;height:24px;border-radius:50%;
 background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25);transition:transform .2s}
.sw input:checked+span{background:var(--accent)}
.sw input:checked+span::after{transform:translateX(20px)}
[dir=rtl] .sw input:checked+span::after{transform:translateX(-20px)}
.sw input:focus-visible+span{outline:2px solid var(--accent);outline-offset:2px}
#gmap{display:block;width:100%;height:190px;margin:10px 0 8px;border-radius:14px;background:var(--bg)}
.gtext{font-size:17px;font-weight:700}
.gtext.in{color:var(--good)}.gtext.out{color:var(--fair)}
.coords.inroom{font:700 19px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Arabic",Tahoma,sans-serif;letter-spacing:0}
.roomrow{display:flex;gap:8px;align-items:center;margin-top:12px;padding-top:12px;border-top:1px solid var(--line)}
.roomrow .ghost{flex:none}.roomName{flex:1;font-weight:700;font-size:15px}
#rmap{display:block;width:100%;height:220px;margin:10px 0 4px;border-radius:14px;background:var(--bg);touch-action:none}
.scan{position:relative;width:100%;aspect-ratio:1;border-radius:16px;overflow:hidden;background:#000;margin-bottom:10px}
.scan video{width:100%;height:100%;object-fit:cover}
.scan i{position:absolute;inset:18%;border:3px solid rgba(255,255,255,.85);border-radius:18px}
.rooms{max-height:40vh;overflow:auto}
.handInfo{font-size:13px;color:var(--dim);margin-top:8px}.handInfo:empty{display:none}
.handStep{font-size:16px;font-weight:600;line-height:1.45;padding:2px 12px 12px;text-align:center}
#handQr{display:block;width:min(78vw,300px);height:auto;margin:0 auto 12px;border-radius:12px;image-rendering:pixelated}
#handScan{max-width:260px;margin:0 auto 12px}.panel button#handCancel{justify-content:center}
.panel button.primary{justify-content:center;text-align:center;background:var(--accent);color:var(--ink);font-weight:700}
.panel button.ghost{width:auto;justify-content:center;text-align:center;font-size:15px;font-weight:600;border:1px solid var(--accent);color:var(--accent)}
.hide{display:none!important}
.dframe{display:block;width:100%;height:84px;border:0;margin-top:8px;background:transparent;opacity:0}.dframe.on{opacity:1}
.dstate{font-size:14px;color:var(--dim);margin-top:4px}.dcount{font-weight:700;font-variant-numeric:tabular-nums}
.dstrip{order:9;flex:1 1 100%;display:flex;align-items:center;gap:10px;padding:6px 12px;border-radius:13px;
 background:var(--soft);font-size:13px;font-weight:600;line-height:1.35}.dstrip span{flex:1;min-width:0}
.dstrip button{flex:none;min-height:44px;padding:8px 14px;border:0;border-radius:11px;background:var(--accent);color:var(--ink);
 font-size:14px;font-weight:700;max-width:60%}
.dsheetT{font-size:19px;font-weight:700;padding:2px 12px 4px}.dsheetB{font-size:14px;line-height:1.5;color:var(--dim);padding:0 12px 10px}
.dsteps{list-style:none;margin:0 0 12px;padding:0 12px}.dsteps li{display:flex;align-items:center;gap:12px;padding:8px 0;font-size:15px;line-height:1.4}
.dsteps i{flex:none;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;font:700 14px/1 system-ui,sans-serif;
 border:1.5px solid var(--accent);color:var(--accent)}.dsteps .ok i{background:var(--accent);color:var(--ink)}.dsteps .ok span{color:var(--dim)}
.panel button.dlater{justify-content:center;text-align:center;margin-top:6px;min-height:44px;font-size:15px;font-weight:600;color:var(--dim)}
.doff{font-size:13px;line-height:1.45;color:var(--dim);padding:4px 4px 12px}
.dpop,.dpick{margin-top:8px}.dfold{font-size:13px;color:var(--dim);margin-top:4px;overflow-wrap:anywhere}
.csel{width:100%;font:inherit;font-weight:600;padding:10px 12px;border-radius:13px;border:1px solid var(--line);
 background:var(--bg);color:var(--text);margin:8px 0 10px;min-height:44px}
.cprog{font-size:13px;font-weight:700;color:var(--dim);font-variant-numeric:tabular-nums}
.ctree{margin-top:10px;display:flex;flex-direction:column;gap:6px}
.cnode{border:1px solid var(--line);border-radius:13px;padding:9px 11px;background:var(--bg)}
.cnode.sub{margin-inline-start:14px}
.crow{display:flex;align-items:center;justify-content:space-between;gap:8px}
.cbtn{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;border:0;padding:2px 0;
 background:transparent;color:var(--text);text-align:start;font-weight:600;font-size:15px}
.cmeta{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:var(--dim);flex:none}
.cst{font-weight:700;font-size:15px}.cst.ok{color:var(--good)}.cst.no{color:var(--poor)}.cst.sk{color:var(--fair)}
.cadd{margin-top:6px;width:100%;text-align:center}.cdel{padding:4px 9px;font-size:13px;border-color:var(--line);color:var(--dim)}
.cfin{margin-top:12px;width:100%}.cmiss{margin-top:10px;padding:10px 12px;border-radius:12px;border:1px solid var(--poor);
 background:var(--bg);font-size:13px;color:var(--poor)}.cmiss ul{margin:6px 0 0;padding-inline-start:18px}
.cpanel{max-height:86vh;overflow-y:auto}.cpath{font-weight:700;font-size:16px;padding:2px 4px 10px}
.cbox{margin-top:10px;padding-top:10px;border-top:1px solid var(--line)}
.fhint{font-size:12px;color:var(--dim);margin:-3px 0 7px;overflow-wrap:anywhere}
.funit{display:flex;align-items:center;gap:8px}.funit input.in{flex:1;min-width:0}
.funit .unit{flex:none;font-size:14px;font-weight:600;color:var(--dim)}
textarea.in{width:100%;font:inherit;padding:12px 14px;border-radius:13px;border:1px solid var(--line);
 background:var(--bg);color:var(--text);outline:none;transition:border-color .15s;min-height:84px;resize:vertical}
textarea.in:focus{border-color:var(--accent)}.fld.bad textarea.in{border-color:var(--poor)}
.fother{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:8px}.fother input.in{flex:1;min-width:140px}
.fother button{flex:none;font-size:15px;font-weight:600;padding:8px 15px;border-radius:999px;border:1px solid var(--line);
 background:var(--bg);color:var(--text)}
.fother button.sel{background:var(--accent);border-color:var(--accent);color:var(--ink)}
.finfo{padding:10px 12px;border-radius:12px;border:1px dashed var(--line);background:var(--bg);font-size:14px;
 overflow-wrap:anywhere}.finfo .fhint{margin:4px 0 0}
.panel .fhint{padding:0 12px}.panel .finfo .fhint{padding:0}
.cnh{font-size:12px;color:var(--dim);margin-top:3px;overflow-wrap:anywhere}
.cnhint{font-size:13px;padding:0 4px 8px;overflow-wrap:anywhere}
.cshot{font-size:13px;font-weight:600;margin:0 4px 10px;padding:8px 10px;border-radius:10px;border:1px solid var(--line);
 background:var(--bg);overflow-wrap:anywhere}
.cdue{font-size:13px;color:var(--dim);margin:-4px 0 8px}.cdue.late{color:var(--poor);font-weight:700}
.cpager{margin-top:10px}.cnav{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:10px}
.cnav .ghost{flex:none;min-width:88px}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}/*MODCSS*/
</style></head><body>
<header class="top">
 <div class="brand"><img id="brLogo" alt=""><span class="logo" id="biruniLogo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="11" r="3"/><path d="M17.66 16.66L13.41 20.9a2 2 0 0 1-2.83 0l-4.24-4.24a8 8 0 1 1 11.32 0z"/></svg></span><span class="brandcopy"><span class="brandline"><bdi id="title">Biruni GIS</bdi></span><span class="byline" id="byline">Biruni GIS</span><span class="brtag hide" id="brTag"></span></span></div>
 <div class="tools"><button class="pill hide" id="trkPill" type="button"></button><span class="pill warn hide" id="waitPill"></span><span class="pill" id="chip"><i class="dot wait" id="dot"></i><span id="chipText"></span></span>
 <button class="pill" id="langBtn" type="button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8M11.5 3a17 17 0 0 0 0 18M12.5 3a17 17 0 0 1 0 18"/></svg><span id="langCode"></span></button></div>
</header>
<div class="banner hide" id="st"></div>
<div class="banner hide" id="privWarn"></div>
<div class="banner hide" id="persistWarn"></div>
<div class="banner hide" id="quotaWarn"></div>
<div class="banner hide" id="unsentWarn"></div>
<div class="banner row hide" id="androidBar"><span id="androidText"></span><button class="ghost" id="androidBtn" type="button"></button></div>
<main>
<section class="card igate hide" id="iosGate">
 <h2 id="iosGateTitle"></h2>
 <p id="iosGateBody"></p>
 <div class="istep"><span class="iico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/><path d="M5 11v8a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-8"/></svg></span><span id="iosStep1"></span></div>
 <div class="istep"><span class="iico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="4"/><path d="M12 8v8M8 12h8"/></svg></span><span id="iosStep2"></span></div>
 <button class="primary" id="iosCopyBtn" type="button"></button>
</section>
<section class="card igate hide" id="iosPaste">
 <h2 id="iosPasteTitle"></h2>
 <p id="iosPasteBody"></p>
 <div class="mrow"><input type="url" class="in" id="iosPasteIn" dir="ltr" autocomplete="off"><button class="ghost" id="iosPasteBtn" type="button"></button></div>
 <div class="dstate" id="iosPasteErr"></div>
</section>
<section id="intro" class="intro">
 <div class="hero"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 7h1a2 2 0 0 0 2-2a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1a2 2 0 0 0 2 2h1a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2"/><circle cx="12" cy="13" r="3"/></svg>
 <span class="pin"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="11" r="3"/><path d="M17.66 16.66L13.41 20.9a2 2 0 0 1-2.83 0l-4.24-4.24a8 8 0 1 1 11.32 0z"/></svg></span></div>
 <h1 id="hero"></h1><p id="introText"></p><div class="brandwelcome hide" id="brWelcome"><span class="lbl" id="brFrom"></span><bdi id="brWelcomeText"></bdi></div><button class="primary" id="go" type="button"></button>
</section>
<section id="work" class="hide">
 <div class="card hide" id="guideCard">
  <div class="row"><span class="lbl" id="lGuide"></span><span class="dir"><svg id="garrow" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l7.5 19L12 16.8 4.5 21z"/></svg></span></div>
  <canvas id="gmap"></canvas>
  <div class="gtext" id="gtext">—</div>
 </div>
 <div class="card">
  <div class="row"><span class="lbl" id="lPos"></span><span class="acc" id="acc"></span></div>
  <bdi class="coords" id="pos">—</bdi>
  <div class="meter"><i id="accBar"></i></div>
  <div class="row sub"><span class="lbl" id="lDir"></span><span class="dir"><svg id="arrow" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l7.5 19L12 16.8 4.5 21z"/></svg><bdi id="deg">—</bdi></span></div>
  <div class="row sub"><button class="ghost" id="avgBtn" type="button"></button><span class="avgInfo" id="avgInfo"></span></div>
  <div class="meter hide" id="avgBar"><i id="avgFill"></i></div>
  <div class="roomrow hide" id="roomRow"><button class="ghost" id="roomBtn" type="button"></button>
   <span class="roomName" id="roomName"></span><button class="ghost hide" id="roomOff" type="button">×</button></div>
  <div class="hide" id="roomPlan"><canvas id="rmap"></canvas><span class="lbl" id="roomHint"></span></div>
 </div>
 <div class="card hide" id="capCard">
  <div class="row"><span class="lbl" id="lCap"></span><span class="cprog" id="capProg"></span></div>
  <select class="csel" id="capJob"></select>
  <div class="cdue hide" id="capDue"></div>
  <div class="kinds cpager hide" id="capPager"></div>
  <div class="ctree" id="capTree"></div>
  <div class="cnav hide" id="capNav"><button class="ghost" id="capPrev" type="button"></button>
   <span class="cprog" id="capPageNo"></span><button class="ghost" id="capNext" type="button"></button></div>
  <div class="cmiss hide" id="capMiss"></div>
  <button class="ghost cfin" id="capFin" type="button"></button>
 </div>
 <div class="card" id="formCard">
  <span class="lbl" id="lKind"></span><div class="kinds" id="kinds"></div>
  <div id="form"></div>
  <input type="text" class="in" id="note" enterkeyhint="done" autocomplete="off">
 </div>
 <div class="card" id="meCard"><label class="lbl" for="me" id="lMe"></label>
  <div class="mrow"><input type="text" class="in" id="me" maxlength="40" autocomplete="name">
   <label class="sw" id="shareRow"><input type="checkbox" id="share" checked><span></span></label></div></div>
 <div class="stats"><div class="stat"><b id="nSent">0</b><span id="lSent"></span></div>
  <div class="stat" id="waitBox"><b id="nWait">0</b><span id="lWait"></span></div></div>
 <div class="card" id="handCard"><span class="lbl" id="lHand"></span>
  <div class="mrow"><button class="ghost" id="giveBtn" type="button"></button><button class="ghost" id="takeBtn" type="button"></button></div>
  <div class="handInfo" id="handInfo"></div></div>
 <div class="card" id="exportCard"><div class="row"><span class="lbl" id="lExport"></span><span class="lbl" id="spaceInfo"></span></div>
  <div class="mrow"><button class="ghost" id="exportBtn" type="button"></button></div>
  <div class="dstate" id="exportInfo"></div>
  <div class="dlbox" id="exportLinks"></div></div>
 <span class="lbl" id="lRecent"></span><div id="list" class="grid"></div>
</section>
</main>
<footer class="shutterbar hide" id="bar"><div class="last" id="last"></div>
 <button id="shot" class="shutter" type="button" disabled><span class="ring"></span><span class="core"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 7h1a2 2 0 0 0 2-2a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1a2 2 0 0 0 2 2h1a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2"/><circle cx="12" cy="13" r="3"/></svg></span></button>
 <div class="hint" id="shotHint"></div></footer>
<input id="file" type="file" accept="image/*" capture="environment" class="hide">
<div class="sheet hide" id="sheet"><div class="panel"><div class="grab"></div><div class="lbl" id="lLang"></div><div id="langs"></div></div></div>
<div class="sheet hide" id="scanSheet"><div class="panel"><div class="grab"></div>
 <div class="scan" id="scanBox"><video id="scanVideo" playsinline muted></video><i></i></div>
 <div class="lbl" id="lPick"></div><input type="text" class="in" id="roomFind" autocomplete="off">
 <div class="rooms" id="roomList"></div></div></div>
<div class="sheet hide" id="handSheet"><div class="panel"><div class="grab"></div>
 <div class="handStep" id="handStep" aria-live="polite"></div><canvas id="handQr" class="hide"></canvas>
 <div class="scan hide" id="handScan"><video id="handVideo" playsinline muted></video><i></i></div>
 <button type="button" id="handCancel"></button></div></div>
<div class="sheet hide" id="capSheet"><div class="panel cpanel"><div class="grab"></div>
 <div class="cpath" id="capPath"></div>
 <div class="cnhint hide" id="capHint"></div>
 <div class="cshot hide" id="capShotTip"></div>
 <div id="capForm"></div>
 <div class="fld"><span class="lbl" id="lCapNote"></span><input type="text" class="in" id="capNote" enterkeyhint="done" autocomplete="off"></div>
 <button class="primary" id="capShoot" type="button"></button>
 <div class="cbox"><span class="lbl" id="lCapSkip"></span>
  <div class="mrow"><input type="text" class="in" id="capReason" maxlength="300" autocomplete="off">
   <button class="ghost" id="capSkipBtn" type="button"></button></div></div>
 <button type="button" id="capDoneBtn"></button></div></div>
<div class="sheet hide" id="eodSheet"><div class="panel"><div class="grab"></div>
 <div class="cpath" id="eodTitle"></div>
 <div class="dstate" id="eodBody"></div>
 <div class="dstate" id="eodList"></div>
 <button class="primary cfin" id="eodBtn" type="button"></button></div></div>
<div class="sheet hide" id="consSheet"><div class="panel"><div class="grab"></div>
 <div class="cpath" id="consTitle"></div>
 <div class="dstate" id="consBody"></div>
 <div class="dstate hide" id="consHours"></div>
 <div class="dstate" id="consLimit"></div>
 <button class="primary cfin" id="consYes" type="button"></button>
 <button type="button" id="consNo"></button></div></div>
<div class="toast" id="toast"></div><!--MODHTML-->
<script>
const SCAN_WASM_SHA='__SCAN_WASM_SHA__';
let ALL=__TEXTS__,KINDS=__KINDS__,FORM=__FORM__,ROOM='',HASHL=null,GPSMODE=false,T={},LANG='en',PCKEY='__PCKEY__';const DEF='__DEFLANG__',BRAND64='__BRAND__',$=i=>document.getElementById(i);
const NAMES={en:'English',ar:'العربية',es:'Español',pt_BR:'Português',fr:'Français',tr:'Türkçe',fa:'فارسی'};
function pick(l){if(!l)return null;l=String(l).replace('-','_');if(ALL[l])return l;const b=l.split('_')[0].toLowerCase();
 return Object.keys(ALL).find(k=>k.split('_')[0].toLowerCase()===b)||null}
function keep(k,v){try{if(v==null)localStorage.removeItem(k);else localStorage.setItem(k,v)}catch(e){}}
const SENT_IDS=new Set();
function sentDay(){return new Date(NOW()).toISOString().slice(0,10)}
function sentLoad(){try{const o=JSON.parse(kept('biruni-sent-'+ROOM)||'null');
 if(o&&o.d===sentDay()&&Array.isArray(o.ids)){o.ids.forEach(i=>SENT_IDS.add(String(i)));return o.ids.length}}catch(e){}return 0}
function bumpSent(id){id=String(id);if(SENT_IDS.has(id))return;SENT_IDS.add(id);sent++;
 try{keep('biruni-sent-'+ROOM,JSON.stringify({d:sentDay(),ids:[...SENT_IDS].slice(-500)}))}catch(e){}}
function kept(k){try{return localStorage.getItem(k)}catch(e){return null}}
/*BRAND{*/
try{
var BRP='.,:;!?\'"-–—/()&+#@%_،؛؟«»¿¡‘’“”·',BRD={room:null,doc:null,env:null,logo:'',url:'',src:''};
function brErr(s){throw new Error(s)}
function brText(v,n,field){if(v==null)v='';if(typeof v!=='string')brErr('bad_type');let s=v.normalize('NFC'),o='';
 for(const ch of s){if('\r\n\t\u2028\u2029'.includes(ch)){o+=' ';continue}if(/[\p{Cc}\p{Cf}]/u.test(ch))continue;
  if(/\p{Zs}/u.test(ch)){o+=' ';continue}if(/[\p{L}\p{M}\p{Nd}]/u.test(ch)||BRP.includes(ch))o+=ch}
 o=o.replace(/ +/g,' ').trim();const low=o.toLocaleLowerCase('und');if(low.includes('://')||low.includes('www.'))brErr('url_not_allowed');
 const folded=low.normalize('NFD').replace(/\p{Mn}|ـ/gu,'');if(folded.includes('biruni')||folded.includes('بيروني')||folded.includes('بيرونى'))brErr('reserved_name');
 if([...o].length>n)brErr(field==='n'?'name_too_long':'welcome_too_long');return o}
function brClean(d){if(d==null)d={};if(typeof d!=='object'||Array.isArray(d))brErr('bad_type');let ac=d.ac==null?'':d.ac;
 if(typeof ac!=='string')brErr('invalid_accent');ac=ac.trim();if(ac.startsWith('#'))ac=ac.slice(1);if(ac&&!/^[0-9a-f]{6}$/i.test(ac))brErr('invalid_accent');
 return {n:brText(d.n,40,'n'),w:brText(d.w,120,'w'),ac:ac.toUpperCase()}}
function brVars(ac){ac=brClean({ac:ac}).ac||'12A594';const rgb=h=>[0,2,4].map(i=>parseInt(h.slice(i,i+2),16)),hex=a=>'#'+a.map(x=>x.toString(16).padStart(2,'0')).join('').toUpperCase();
 const mix=(a,b,p)=>a.map((x,i)=>Math.floor((x*(100-p)+b[i]*p+50)/100)),lin=c=>{const s=c/255;return s<=.04045?s/12.92:Math.pow((s+.055)/1.055,2.4)},lum=a=>.2126*lin(a[0])+.7152*lin(a[1])+.0722*lin(a[2]),con=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)},step=(a,to,bg,min)=>{for(let i=0;i<14;i++){const p=i===13?100:i*8,c=p?mix(a,to,p):a;if(con(c,bg)>=min)return c}return to};
 const b=rgb(ac),z=[0,0,0],w=[255,255,255],dark=[23,27,32],light=step(b,z,w,3),dk=step(b,w,dark,4.5),pr=step(b,z,w,4.5),ink=con(light,z)>con(light,w)?z:w;
 return {light:hex(light),dark:hex(dk),print:hex(pr),ink:hex(ink),soft:hex(mix(light,w,85)),adjusted:light.some((x,i)=>x!==b[i])||dk.some((x,i)=>x!==b[i])}}
function brResetLogo(){if(BRD.url){try{URL.revokeObjectURL(BRD.url)}catch(e){}BRD.url=''}BRD.logo='';$('brLogo').removeAttribute('src');$('brLogo').style.display='none';$('biruniLogo').style.display='grid'}
function brPaint(doc,keepLogo,src){let d=null;try{d=doc?brClean(doc):null}catch(e){d=null}BRD.doc=d;if(src!==undefined)BRD.src=d?src:'';else if(!d)BRD.src='';
 const tag=$('brTag');if(tag){const k=d&&d.n?BRD.src:'';tag.textContent=k==='link'?(T.brUnver||'Name from the link: not verified'):k==='signed'?'\u2713 '+(T.brVer||'Verified by your office'):'';tag.className='brtag'+(k==='signed'?' ok':'')+(k?'':' hide')}
 const root=document.documentElement.style;if(!d||BRD.src==='link'){for(const k of ['--accent','--ink','--soft'])root.removeProperty(k)}else{const v=brVars(d.ac),dark=matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches;root.setProperty('--accent',dark?v.dark:v.light);root.setProperty('--ink',v.ink);root.setProperty('--soft',v.soft)}
 const name=d&&d.n?d.n:'Biruni GIS',welcome=d&&d.w?d.w:'';$('title').textContent=name;document.title=d&&d.n?d.n+' - '+(T.hero||'Field photos'):(T.title||'Biruni GIS - field photos');
 $('brFrom').textContent=T.brandFrom||'From your office:';$('brWelcomeText').textContent=welcome;$('brWelcome').classList.toggle('hide',!welcome);if(!keepLogo)brResetLogo();return d}
async function brLogoTake(h,d){try{if(typeof h!=='string'||!/^[0-9a-f]{64}$/.test(h)||typeof d!=='string'||!d)return false;
 const raw=Uint8Array.from(atob(d),c=>c.charCodeAt(0)),got=hhex(await crypto.subtle.digest('SHA-256',raw));if(got!==h)return false;
 brResetLogo();const u=URL.createObjectURL(new Blob([raw],{type:'image/png'}));BRD.url=u;BRD.logo=h;$('brLogo').src=u;$('brLogo').style.display='block';$('biruniLogo').style.display='none';keep('biruni-brl-'+ROOM,JSON.stringify({h:h,d:d}));return true}catch(e){return false}}
function brGet(){if(BRD.room!==ROOM){BRD.room=ROOM;BRD.env=null}const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null;
 if(!BRD.env&&pin)try{const c=JSON.parse(kept('biruni-br-'+ROOM)||'null');if(c&&c.lst&&c.lst.room===ROOM)BRD.env=c}catch(e){}return BRD.env}
function brBad(){if(typeof SIG==='object'&&SIG)SIG.refused=(SIG.refused||0)+1;return false}
async function brTake(br){try{if(!br||typeof br.l!=='string'||typeof br.ip!=='string'||typeof br.is!=='string'||new TextEncoder().encode(br.l).length>1500)return false;
 const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null;if(!pin||!ROOM)return false;const cur=brGet(),text='BRBR1|'+hhex(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(br.l)));
 if(typeof IDOK!=='function'||!await IDOK(br.ip,br.is,text))return brBad();const d=JSON.parse(br.l);if(!d||d.v!==1||!Number.isInteger(d.seq)||d.seq<1||d.room!==ROOM||!Number.isInteger(d.made)||d.made<0)return brBad();
 const c=brClean(d);if(c.n!==d.n||c.w!==d.w||c.ac!==d.ac)return brBad();if(d.lg!=null){const x=d.lg;if(!x||typeof x!=='object'||!(/^[0-9a-f]{64}$/.test(x.h))||!Number.isInteger(x.n)||x.n<1||x.n>16384||!Array.isArray(x.px)||x.px.length!==2||x.px.some(v=>!Number.isInteger(v)||v<1||v>192))return brBad()}
 if(d.seq<sqFloor('br'))return brBad();if(cur){if(d.seq===cur.lst.seq&&cur.l===br.l)return true;if(d.seq<=cur.lst.seq)return brBad()}const v={l:br.l,lst:d};keep('biruni-br-'+ROOM,JSON.stringify(v));BRD.env=v;const has=!!(c.n||c.w||c.ac||d.lg),was=BRD.src==='link'&&BRD.doc&&BRD.doc.n&&BRD.doc.n!==c.n;brPaint(has?c:null,!!d.lg,'signed');
 if(was&&c.n&&typeof toast==='function')toast((T.brChanged||'The office\'s signed name replaced the one in the link: {n}').replace('{n}',c.n));
 if(d.lg){let q=null;try{q=JSON.parse(kept('biruni-brl-'+ROOM)||'null')}catch(e){}if(q&&q.h===d.lg.h)await brLogoTake(q.h,q.d);else brResetLogo()}else{keep('biruni-brl-'+ROOM,null);brResetLogo()}return true}catch(e){return brBad()}}
function brApply(doc,logoB64){const d=doc?brClean(doc):null;brPaint(d,false,'baked');if(d&&logoB64){try{const raw=Uint8Array.from(atob(logoB64),c=>c.charCodeAt(0));const u=URL.createObjectURL(new Blob([raw],{type:'image/png'}));BRD.url=u;$('brLogo').src=u;$('brLogo').style.display='block';$('biruniLogo').style.display='none'}catch(e){}}return !!d}
async function brBoot(){let cur=brGet();if(cur&&cur.lst){const x=cur.lst,has=!!(x.n||x.w||x.ac||x.lg);brPaint(has?x:null,!!x.lg,'signed');if(x.lg){let q=null;try{q=JSON.parse(kept('biruni-brl-'+ROOM)||'null')}catch(e){}if(q&&q.h===x.lg.h)await brLogoTake(q.h,q.d)}return}
 if(BRAND64&&BRAND64.charAt(0)!=='_'){try{const p=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(BRAND64),c=>c.charCodeAt(0))));brApply(p.d,p.l||'');return}catch(e){}}
 const hp=typeof HP!=='undefined'?HP:new URLSearchParams(location.hash.slice(1)),bn=typeof BRAND_N!=='undefined'?BRAND_N:(hp.get('bn')||''),bc=typeof BRAND_C!=='undefined'?BRAND_C:(hp.get('bc')||'');let f=null;
 if(bn||bc){try{f=brClean({n:bn,w:'',ac:bc});keep('biruni-br0-'+ROOM,JSON.stringify(f))}catch(e){f=null}}else try{f=JSON.parse(kept('biruni-br0-'+ROOM)||'null');if(f)f=brClean(f)}catch(e){f=null}if(f)brPaint(f,false,'link')}
Object.assign(window,{brClean:brClean,brVars:brVars,brPaint:brPaint,brLogoTake:brLogoTake,brTake:brTake,brApply:brApply,brBoot:brBoot});
}catch(e){}
/*}BRAND*/
var SKEW=0,SKEW_OK=false;
function NOW(){return Date.now()+SKEW}
/* this page talks to its own computer over the LAN (the bridge page has the full clock policy in its core) */
function noteTime(ms,src){if(typeof ms==='number'&&isFinite(ms)&&ms>1700000000000){SKEW=Math.round(ms-Date.now());SKEW_OK=true;return true}return false}
/* the HTTPS Date header of the page's own site is the anchor every weaker time source is measured against */
async function probeSkew(){try{const r=await fetch('sw.js',{method:'HEAD',cache:'no-store'});
 const d=r&&r.headers&&r.headers.get('Date');if(d){const t=Date.parse(d);if(isFinite(t))noteTime(t,'anchor')}}catch(e){}}
setInterval(()=>probeSkew(),1800000);
/*BOOT*/
let NL=kept('biruni-nl-'+ROOM)==='1',HS_CAP=kept('biruni-hs-'+ROOM)==='1',EOD_HOUR=parseInt(kept('biruni-eod-'+ROOM)||'18',10);if(!(EOD_HOUR>=0&&EOD_HOUR<=23))EOD_HOUR=18;
function setNl(on){if(on){NL=true;keep('biruni-nl-'+ROOM,'1')}}
let PE_CAP=kept('biruni-pe-'+ROOM)==='1';
function setPeCap(on){if(on){PE_CAP=true;keep('biruni-pe-'+ROOM,'1')}}   /* sticky: never back to v1 for this link */
function setHsCap(on){if(on){const was=HS_CAP;HS_CAP=true;keep('biruni-hs-'+ROOM,'1');if(!was&&typeof reportHs==='function')setTimeout(reportHs,200)}}
function setEodHour(h){if(typeof h==='number'&&h>=0&&h<=23){EOD_HOUR=Math.trunc(h);keep('biruni-eod-'+ROOM,String(EOD_HOUR))}}
const _HP=typeof HP==='object'&&HP?HP:new URLSearchParams(typeof location!=='undefined'?location.hash.slice(1):'');
const _SK=_HP.get('sk')||'',_SN=_HP.get('sn')||'';
if(_SK){keep('biruni-sk-'+ROOM,_SK);if(_SN){keep('biruni-sn-'+ROOM,_SN);keep('biruni-me',_SN)}}
else if(_HP.get('k')||_HP.get('shared')){keep('biruni-sk-'+ROOM,null);keep('biruni-sn-'+ROOM,null)}
const SURVKEY=_SK||kept('biruni-sk-'+ROOM)||'',SURVNAME=_SN||kept('biruni-sn-'+ROOM)||'';
if(!PCKEY||PCKEY.charAt(0)==='_')PCKEY=kept('biruni-pckey-'+ROOM)||'';else keep('biruni-pckey-'+ROOM,PCKEY);
let fix=null,compass=null,kind='',sent=0,db=null,mem=[],busy=false,pending=null,lastSt=null,started=false,privMode=false;
const dev=((navigator.userAgentData&&navigator.userAgentData.platform)||navigator.platform||'').slice(0,40);
const bare=s=>String(s||'').replace(/\s*[:：]\s*$/,'');
function label(){document.title=T.title;$('hero').textContent=T.hero;$('introText').textContent=T.intro;$('byline').textContent=T.brandBy||'Biruni GIS';
 $('go').textContent=T.start;$('note').placeholder=T.note;$('lPos').textContent=T.position;$('lDir').textContent=T.direction;
 $('lKind').textContent=T.kind;$('lRecent').textContent=T.recent;$('lLang').textContent=T.language;
 $('lGuide').textContent=T.guide;$('lMe').textContent=T.me;
 {const r=document.createElement('span');r.className='req';r.textContent='*';r.title=T.required||'';$('lMe').appendChild(r)}
 $('share').setAttribute('aria-label',T.share);
 $('me').placeholder=T.me;$('roomBtn').textContent=T.scanRoom;$('roomOff').setAttribute('aria-label',T.leaveRoom);if(room)$('roomHint').textContent=T.tapRoom;if(!avg)$('avgBtn').textContent=T.avg;
 $('lHand').textContent=T.hand;$('giveBtn').textContent=T.handGiveBtn;$('takeBtn').textContent=T.handTakeBtn;
 $('handCancel').textContent=T.handCancel;$('lSent').textContent=bare(T.sent);$('lWait').textContent=bare(T.queued);$('shotHint').textContent=shotFix()?T.shoot:typeof ntWaitText==='function'?ntWaitText():T.waiting;
 $('shot').setAttribute('aria-label',T.shoot);$('langBtn').setAttribute('aria-label',T.language);
 $('langCode').textContent=LANG.split('_')[0].toUpperCase();const e=$('list').querySelector('.empty');if(e)e.textContent=T.none;
 if(privMode&&$('privWarn'))$('privWarn').textContent=T.incognito||'';
 if($('eodTitle'))$('eodTitle').textContent=T.eodTitle||'Items not yet protected by 2 copies';
 if($('eodBody'))$('eodBody').textContent=T.eodBody||'Keep this page open or connect to Wi-Fi so every item reaches 2 verified copies.';
 if($('eodBtn'))$('eodBtn').textContent=T.eodDismiss||'Keep open & send now';
 if($('iosGateTitle'))$('iosGateTitle').textContent=T.iosGateTitle||'Install to Home Screen first';
 if($('iosGateBody'))$('iosGateBody').textContent=T.iosGateBody||'Safari on iPhone and iPad erases browser storage after 7 days. Add this page to your Home Screen before taking photos so your work is never lost.';
 if($('iosStep1'))$('iosStep1').textContent=T.iosStep1||'1. Tap the Share button in Safari.';
 if($('iosStep2'))$('iosStep2').textContent=T.iosStep2||'2. Choose “Add to Home Screen”, then tap Add.';
 if($('iosCopyBtn'))$('iosCopyBtn').textContent=T.iosCopyLink||'Copy link';
 if($('iosPasteTitle'))$('iosPasteTitle').textContent=T.iosPasteTitle||'Paste the office link';
 if($('iosPasteBody'))$('iosPasteBody').textContent=T.iosPasteBody||'Paste the link you copied from Safari (or scan the office QR code again) to connect this installed app.';
 if($('iosPasteIn'))$('iosPasteIn').placeholder=T.iosPasteHint||'https://photos.biruni-gis.com/p/#k=…';
 if($('iosPasteBtn'))$('iosPasteBtn').textContent=T.iosPasteUse||'Use link';
 if($('androidText'))$('androidText').textContent=T.androidInstall||'Install app to Home Screen for safer offline storage';
 if($('androidBtn'))$('androidBtn').textContent=T.androidInstallBtn||'Install';
 if($('lExport'))$('lExport').textContent=T.exportTitle||'Backup of waiting photos';
 if($('exportBtn'))$('exportBtn').textContent=T.exportBtn||'Save a backup file (.bfx)';
 if(typeof updatePersistBanner==='function')updatePersistBanner();
 if(typeof updateQuotaBanner==='function')updateQuotaBanner();
 if(typeof ntLabel==='function')ntLabel();
 if(typeof updateSpaceInfo==='function')updateSpaceInfo();
 if(typeof count==='function')count();
 if(typeof plUpdateUi==='function')plUpdateUi(false);
 if(typeof driveLabel==='function')driveLabel();if(typeof capLabel==='function')capLabel();if(typeof brPaint==='function')brPaint(BRD.doc,true);
 if(typeof dayLabel==='function')dayLabel();if(typeof copyDraw==='function')copyDraw()}
function setLang(l){LANG=l;T=Object.assign({},ALL.en||{},ALL[l]||{});const h=document.documentElement;
 h.lang=l.replace('_','-');h.dir=(l==='ar'||l==='fa')?'rtl':'ltr';label();drawKinds();drawForm();if(typeof capDraw==='function')capDraw();if(typeof shiftDraw==='function')shiftDraw();
 if(lastSt)status(lastSt[0],lastSt[1]);else chip('wait')}
function uid(){const r=crypto.randomUUID?crypto.randomUUID():Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
 return r.replace(/[^A-Za-z0-9-]/g,'')}
function drawKinds(){$('kinds').textContent='';KINDS.forEach(k=>{const b=document.createElement('button');b.type='button';
 b.textContent=k;b.classList.toggle('sel',k===kind);b.onclick=()=>{kind=kind===k?'':k;
 [...$('kinds').children].forEach(x=>x.classList.toggle('sel',x.textContent===kind))};$('kinds').appendChild(b)});
 $('kinds').classList.toggle('hide',!KINDS.length);$('lKind').classList.toggle('hide',!KINDS.length)}
/* the form designed on the PC: the answers go with the photo; kept ones stay for the next photo */
let vals={};try{vals=JSON.parse(kept('biruni-vals-'+ROOM)||'{}')||{}}catch(e){}
const saveVals=()=>keep('biruni-vals-'+ROOM,JSON.stringify(vals));
const digits=s=>String(s).replace(/[٠-٩]/g,d=>d.charCodeAt(0)-1632).replace(/[۰-۹]/g,d=>d.charCodeAt(0)-1776)
 .replace(/[٫,]/g,'.').replace(/[−–]/g,'-').trim();
function chips(f,box,vmap,onch){vmap=vmap||vals;onch=onch||saveVals;
 const multi=f.type==='multi',opts=f.type==='yesno'?[[true,T.yes],[false,T.no]]:(f.choices||[]).map(c=>[c,c]);
 const on=v=>multi?(vmap[f.name]||[]).includes(v):vmap[f.name]===v;
 opts.forEach(([v,t])=>{const b=document.createElement('button');b.type='button';b.textContent=t;b.classList.toggle('sel',on(v));
  b.onclick=()=>{if(multi){const a=(vmap[f.name]||[]).filter(x=>x!==v);if(!on(v))a.push(v);vmap[f.name]=a}
   else vmap[f.name]=on(v)?undefined:v;if(vmap[f.name]===undefined||(multi&&!vmap[f.name].length))delete vmap[f.name];
   [...box.children].forEach((x,i)=>x.classList.toggle('sel',on(opts[i][0])));box.parentNode.classList.remove('bad');onch(f.name,vmap[f.name])};
  box.appendChild(b)})}
/* a form from the office is checked before this page uses it: names are plain column names, numbers are finite, the
   sizes are bounded, and a question that does not fit is left out instead of breaking the others */
function cleanForm(a){const out=[];if(!Array.isArray(a))return out;
 for(const f of a){if(out.length>=30)break;
  try{if(!f||typeof f!=='object'||Array.isArray(f))continue;
   const name=typeof f.name==='string'?f.name:'',label=typeof f.label==='string'?f.label.trim().slice(0,60):'';
   if(!/^[\p{L}_][\p{L}\p{N}_]{0,29}$/u.test(name)||!label)continue;
   const type=['text','number','integer','date','choice','multi','yesno','barcode'].includes(f.type)?f.type:'text';
   const o={name:name,label:label,type:type,req:!!f.req,keep:!!f.keep};
   if(type==='choice'||type==='multi'){const ch=[];
    for(const c of (Array.isArray(f.choices)?f.choices:[])){const t=String(c==null?'':c).trim().slice(0,60);if(t&&!ch.includes(t))ch.push(t);if(ch.length>=50)break}
    if(!ch.length)continue;o.choices=ch}
   else if(type==='number'||type==='integer'){
    const nn=v=>(v!=null&&v!==''&&isFinite(Number(v))&&Math.abs(Number(v))<=1e12)?Number(v):null;let lo=nn(f.min),hi=nn(f.max);
    if(lo!=null&&hi!=null&&lo>hi){const t=lo;lo=hi;hi=t}o.min=lo;o.max=hi}
   out.push(o)}catch(e){}}
 while(out.length&&JSON.stringify(out).length>20000)out.pop();
 return out}
function fldBox(root,name){for(const e of root.querySelectorAll('.fld'))if(e.dataset&&e.dataset.name===name)return e;return null}
/* the free-text choice of a one-choice question ("Other, write it"): a chip and a box; the typed text is the answer */
function capOtherRow(f,cbox,vmap,onch){const row=document.createElement('div');row.className='fother';
 const b=document.createElement('button');b.type='button';b.textContent=T.capOther||'Other…';
 const i=document.createElement('input');i.type='text';i.className='in';i.maxLength=60;i.autocomplete='off';i.enterKeyHint='done';
 i.placeholder=T.capOtherHint||'Write it here';
 let open=false;const own=()=>vmap[f.name]!=null&&vmap[f.name]!==''&&!(f.choices||[]).includes(vmap[f.name]);
 const paint=()=>{const o=open||own();b.classList.toggle('sel',o);i.classList.toggle('hide',!o)};
 const unsel=()=>[...cbox.children].forEach(x=>x.classList.remove('sel'));
 i.value=own()?String(vmap[f.name]):'';
 b.onclick=()=>{if(open||own()){open=false;i.value='';if(vmap[f.name]!=null){delete vmap[f.name];onch(f.name,undefined)}}
  else{open=true;if(vmap[f.name]!=null){delete vmap[f.name];unsel();onch(f.name,undefined)}}
  paint();if(open||own())i.focus()};
 i.oninput=()=>{const v=i.value.trim();if(v){vmap[f.name]=v;unsel()}else delete vmap[f.name];
  if(row.parentNode)row.parentNode.classList.remove('bad');onch(f.name,vmap[f.name])};
 row.append(b,i);paint();return {row:row,reset:()=>{open=false;i.value='';paint()}}}
/* opts: ctx = the answers of the ancestor items (for conditions), defaults = prefill a question's default */
function drawFormIn(box,form,vmap,onch,opts){if(!box)return;box.textContent='';opts=opts||{};
 const els=new Map(),qs=form||[],hasCond=qs.some(f=>f&&f.if);
 const applyCond=()=>{if(!hasCond)return;const hid=capHiddenQ(qs,vmap,opts.ctx);for(const [n,e] of els)e.classList.toggle('hide',hid.has(n))};
 const on2=hasCond?(n,v)=>{onch(n,v);applyCond()}:onch;
 qs.forEach(f=>{const d=document.createElement('div');d.className='fld';
  d.dataset.name=f.name;els.set(f.name,d);const hint=typeof f.hint==='string'?f.hint:'';
  if(f.type==='info'){d.classList.add('info');const n=document.createElement('div');n.className='finfo';n.textContent=f.label;
   if(hint){const h=document.createElement('div');h.className='fhint';h.textContent=hint;n.appendChild(h)}
   d.appendChild(n);box.appendChild(d);return}
  if(opts.defaults&&f.def!=null&&vmap[f.name]==null)vmap[f.name]=f.type==='multi'?String(f.def).split(';').map(x=>x.trim()).filter(Boolean):f.def;
  const l=document.createElement('span');l.className='lbl';l.textContent=f.label;
  if(f.req){const r=document.createElement('span');r.className='req';r.textContent='*';r.title=T.required;l.appendChild(r)}d.appendChild(l);
  if(hint){const h=document.createElement('div');h.className='fhint';h.textContent=hint;d.appendChild(h)}
  if(['choice','multi','yesno'].includes(f.type)){const c=document.createElement('div');c.className='kinds';
   const ro=f.type==='choice'&&f.other?capOtherRow(f,c,vmap,on2):null;
   chips(f,c,vmap,ro?(n,v)=>{ro.reset();on2(n,v)}:on2);d.appendChild(c);if(ro)d.appendChild(ro.row)}
  else{const lt=f.type==='longtext',i=document.createElement(lt?'textarea':'input');i.className='in';i.autocomplete='off';i.enterKeyHint=lt?'enter':'next';
   if(!lt)i.type=f.type==='date'?'date':f.type==='time'?'time':'text';
   if(f.type==='number')i.inputMode=f.dec===0?'numeric':'decimal';if(f.type==='integer')i.inputMode='numeric';
   if(f.type!=='text'&&f.type!=='longtext')i.dir='ltr';
   if(lt){i.rows=3;i.maxLength=2000}
   if(f.type==='text'||f.type==='barcode')i.maxLength=250;
   if((f.type==='text'||lt)&&Array.isArray(f.len)&&f.len.length===2&&f.len[1]>0)i.maxLength=Math.min(i.maxLength,f.len[1]);
   if(f.min!=null||f.max!=null)i.placeholder=(f.min!=null?f.min:'')+' – '+(f.max!=null?f.max:'');
   i.value=vmap[f.name]!=null?vmap[f.name]:'';i.oninput=()=>{if(i.value==='')delete vmap[f.name];else vmap[f.name]=i.value;
    d.classList.remove('bad');on2(f.name,vmap[f.name])};
   if(typeof f.unit==='string'&&f.unit&&(f.type==='number'||f.type==='integer')){const w=document.createElement('div');w.className='funit';
    const u=document.createElement('span');u.className='unit';u.textContent=f.unit;w.append(i,u);d.appendChild(w)}else d.appendChild(i);
   if(f.type==='barcode'&&typeof scanField==='function')scanField(d,f)}
  box.appendChild(d)});
 applyCond();if(typeof acFields==='function')acFields(box)}
function drawForm(){drawFormIn($('form'),FORM,vals,saveVals)}
/* checked before the camera opens: null and the field marked when something is missing or wrong */
/* ctx: the answers of the ancestor items, for the conditions of the questions (the items of a job); a question the
   conditions hide is neither required nor checked, and its answer is left out */
function checkForm(form,vmap,box,ctx){const out={};let first=null,why='',msg='';const root=box||document;
 const hid=capHiddenQ(form,vmap,ctx);
 for(const f of form||[]){try{let v=vmap[f.name],ok=true;
  const bad=(w,m)=>{ok=false;if(!why){why=w;msg=m||''}};
  if(f.type==='info'||hid.has(f.name)){const e0=fldBox(root,f.name);if(e0)e0.classList.remove('bad');continue}
  if(v==null||v===''||(Array.isArray(v)&&!v.length)){if(f.req)bad('need')}
  else if(f.type==='number'||f.type==='integer'){const s=digits(v),n=Number(s);
   if(s===''||!isFinite(n)||(f.type==='integer'&&!Number.isInteger(n))||(f.min!=null&&n<f.min)||(f.max!=null&&n>f.max))bad('bad');
   else if(f.type==='number'&&f.dec!=null&&/^[+-]?\d*\.\d*$/.test(s)&&s.length-s.indexOf('.')-1>f.dec)
    bad('bad',f.dec===0?(T.capBadDec0||'Whole number only.'):(T.capBadDec||'At most {n} decimal places.').replace('{n}',f.dec));
   else out[f.name]=n}
  else if(f.type==='text'||f.type==='longtext'){const s=String(v).trim().slice(0,f.type==='text'?250:2000);out[f.name]=s;
   if(s){const cp=[...s].length;
    if(Array.isArray(f.len)&&f.len.length===2&&(cp<f.len[0]||cp>f.len[1]))bad('bad',(T.capBadLen||'Length must be between {min} and {max} characters.').replace('{min}',f.len[0]).replace('{max}',f.len[1]));
    else if(f.type==='text'&&f.pat&&!capPatOk(f.pat,s))bad('bad',(T.capBadPat||'Enter {what}.').replace('{what}',capPatName(f.pat)))}}
  else if(f.type==='time'){const s=String(v).trim();if(/^([01]\d|2[0-3]):[0-5]\d$/.test(s))out[f.name]=s;else bad('bad')}
  else if(f.type==='barcode'){const s=String(v).replace(/[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,' ').trim().slice(0,250);
   if(!s){if(f.req)bad('need')}else out[f.name]=s}
  else out[f.name]=v;
  const e=fldBox(root,f.name);
  if(e){e.classList.remove('bad');if(!ok){void e.offsetWidth;e.classList.add('bad');first=first||e}}}catch(x){}}
 if(first){first.scrollIntoView({behavior:'smooth',block:'center'});toast(msg||T[why]);if(navigator.vibrate)navigator.vibrate([40,60,40]);return null}
 return out}
function answers(){return checkForm(FORM,vals,$('form'))}
function afterShot(){FORM.forEach(f=>{if(!f.keep)delete vals[f.name]});saveVals();drawForm()}
/* distances on the ground: a flat local frame in metres around (lat0, lon0) is exact enough for a few km */
function proj(lat0,lon0){const k=Math.cos(lat0*Math.PI/180);return (lon,lat)=>[(lon-lon0)*k*111320,(lat-lat0)*110540]}
function meters(a,b){const P=proj(a.lat,a.lon),v=P(b.lon,b.lat);return Math.hypot(v[0],v[1])}
/* a distance stays left to right inside Arabic text (LRI ... PDI) */
function fmtD(m){return '\u2066'+(m<1000?(m<10?m.toFixed(1):Math.round(m))+' m':(m/1000).toFixed(2)+' km')+'\u2069'}
/* the team: this phone's position goes to the PC's map, with the name written here (it can be turned off) */
const DEVID=kept('biruni-dev')||(()=>{const d=uid().replace(/-/g,'').slice(0,16);keep('biruni-dev',d);return d})();
let lastPos=null;
/* GPSMODE (opened from the PC's GPS panel): every new position goes at once, at most once a second */
async function tellPos(force,why){const f=room&&indoorFix?indoorFix:fix;if(!f)return;
 const tm=typeof plMode==='function'?plMode():(GPSMODE?'live':($('share').checked?'live':'off'));
 if(tm==='off')return;
 if(tm==='photo'&&why!=='shot')return;
 const now=NOW();
 if(tm==='1'||tm==='5'||tm==='15'){
  const iv=(+tm)*60000;
  if(lastPos&&(now-lastPos.at)<iv)return;
 }else{const sh=typeof shiftActive==='function'&&shiftActive();   /* a shift follows movement more closely */
  if(!force&&lastPos&&(GPSMODE?now-lastPos.at<1000:sh?(now-lastPos.at<10000&&meters(lastPos,f)<5):(now-lastPos.at<15000&&meters(lastPos,f)<10)))return}
 lastPos={lat:f.lat,lon:f.lon,at:now};
 try{await sendPos((typeof shiftTag==='function'?shiftTag:x=>x)(Object.assign({id:DEVID,name:(SURVNAME||$('me').value).trim().slice(0,40),
  sk:SURVKEY||undefined,lat:f.lat,lon:f.lon,acc:f.acc,alt:f.alt,speed:f.speed,
  heading:compass!=null?compass:f.heading,cog:f.heading,t:f.t,level:f.level,unit:f.unit,tm:tm},
  netInfo())),force||tm!=='live')}catch(e){}}
/* for the computer's list of the team: Wi-Fi or mobile data (Android tells it, iPhone does not), the battery, and
   how long the last message took to reach the computer and come back (the browser gives no signal bars) */
let PING=null,BAT=null;
function netInfo(){const c=navigator.connection||{};return {net:c.type||'',eff:c.effectiveType||'',down:c.downlink,
 crtt:c.rtt,ping:PING,bat:BAT?BAT.l:null,chg:BAT?BAT.c:null}}
try{navigator.getBattery().then(b=>{const u=()=>{BAT={l:b.level,c:b.charging}};u();b.onlevelchange=u;
 b.onchargingchange=()=>{u();tellPos(true)}}).catch(()=>{})}catch(e){}
try{navigator.connection.addEventListener('change',()=>tellPos(true))}catch(e){}
/* the guide: points to reach, lines and boundaries to walk, sent by the PC */
let GUIDE={v:0,items:[]};
function setGuide(g){if(!g||typeof g!=='object'||!Array.isArray(g.items))return;
 try{if(JSON.stringify(g).length>250000)return}catch(e){return}   /* a guide is never bigger than this: ignored */
 GUIDE=g;INDOOR=g.indoor&&Array.isArray(g.indoor.units)?g.indoor:null;
 showIndoor();if(room){const u=unitOf(room.id);if(u)room=u;else setRoom(null)}roomFromStore();
 if('cap' in g){try{if(JSON.stringify(g.cap).length<=120000)capSet(g.cap)}catch(e){}}
 if(g.rl&&typeof rlTake==='function')rlTake(g.rl).then(ok=>{if(ok)sealWaiting()});
 if(g.pl&&typeof plTake==='function')plTake(g.pl);
 if(g.mb&&typeof mbTake==='function')mbTake(g.mb);
  if(g.br&&typeof brTake==='function')brTake(g.br);
 try{const j=JSON.stringify(g);if(j.length<250000)keep('biruni-guide-'+ROOM,j)}catch(e){}
 $('guideCard').classList.toggle('hide',!g.items.length&&!(typeof navActive==='function'&&navActive()));drawGuide();if(room)drawRoom()}
/*MOD:nav*/
/* inside a building the GPS cannot help: the code on the room's door says where the phone is,
   and a tap on the room's plan says where in the room */
let INDOOR=null,room=null,indoorFix=null,scanStream=null,scanTimer=null,rplan=null;
const unitOf=id=>INDOOR&&INDOOR.units.find(u=>u.id===id);
function levelName(lv){const l=INDOOR&&INDOOR.levels.find(x=>x.id===lv);return l&&l.name?l.name:T.level.replace('{n}',lv)}
function roomLabel(u){return [u.num,u.n].filter(Boolean).join(' · ')||u.id}
function showIndoor(){const on=!!(INDOOR&&INDOOR.units.length);$('roomRow').classList.toggle('hide',!on);
 if(!on&&room)setRoom(null);$('roomBtn').textContent=T.scanRoom}
function setRoom(u){room=u||null;$('roomOff').classList.toggle('hide',!room);$('roomPlan').classList.toggle('hide',!room);
 if(!room){indoorFix=null;$('roomName').textContent='';if(!fix){const sf=shotFix();$('shot').disabled=!sf;$('shotHint').textContent=sf?T.shoot:ntWaitText();
  $('pos').classList.remove('inroom');$('pos').textContent='—';$('acc').textContent=''}
  else showFix();return}
 indoorFix={lat:u.p[1],lon:u.p[0],acc:u.r,alt:null,heading:null,t:Date.now(),level:u.lv,unit:u.id};
 $('roomName').textContent=roomLabel(u)+' · '+levelName(u.lv);$('roomHint').textContent=T.tapRoom;
 $('pos').textContent=roomLabel(u)+' · '+levelName(u.lv);$('pos').classList.add('inroom');$('acc').textContent='± '+Math.round(u.r)+' m';
 $('shot').disabled=false;$('shotHint').textContent=T.shoot;keep('biruni-room-'+ROOM,u.id);
 if(navigator.vibrate)navigator.vibrate(20);drawRoom()}
function roomFromText(t){t=String(t||'').trim();let id=t;const m=t.match(/[#&]u=([^&]+)/);if(m)id=decodeURIComponent(m[1]);
 const u=unitOf(id);if(!u){toast(T.noRoom);return false}setRoom(u);return true}
/* the room's plan: the room and its neighbours on its level; a tap moves the position inside it */
function drawRoom(){if(!room)return;const cv=$('rmap'),W=cv.clientWidth||300,H=cv.clientHeight||220,dpr=window.devicePixelRatio||1;
 if(cv.width!==Math.round(W*dpr)){cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr)}
 const g=cv.getContext('2d'),css=getComputedStyle(document.documentElement),col=n=>css.getPropertyValue(n).trim();
 g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,H);const P=proj(room.p[1],room.p[0]);
 const rr=room.c.map(r=>r.map(c=>P(c[0],c[1])));let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
 rr.forEach(r=>r.forEach(([x,y])=>{x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y)}));
 const m=Math.max(x1-x0,y1-y0)*.35+2;x0-=m;x1+=m;y0-=m;y1+=m;
 const k=Math.min(W/(x1-x0),H/(y1-y0)),ox=W/2-k*(x0+x1)/2,oy=H/2+k*(y0+y1)/2,S=([x,y])=>[ox+k*x,oy-k*y];
 rplan={P:P,k:k,ox:ox,oy:oy,W:W,H:H};
 const path=rings=>{g.beginPath();rings.forEach(r=>r.forEach((p,i)=>{const[a,b]=S(p);i?g.lineTo(a,b):g.moveTo(a,b)}));g.closePath()};
 INDOOR.units.filter(u=>u.lv===room.lv&&u.id!==room.id).forEach(u=>{const rs=u.c.map(r=>r.map(c=>P(c[0],c[1])));
  let a0=1e9,b0=1e9,a1=-1e9,b1=-1e9;rs[0].forEach(([x,y])=>{a0=Math.min(a0,x);a1=Math.max(a1,x);b0=Math.min(b0,y);b1=Math.max(b1,y)});
  if(a1<x0||a0>x1||b1<y0||b0>y1)return;path(rs);g.strokeStyle=col('--line');g.lineWidth=1.5;g.stroke();
  const[a,b]=S(P(u.p[0],u.p[1]));if(u.num){g.fillStyle=col('--dim');g.font='12px system-ui,sans-serif';g.textAlign='center';
   g.fillText(u.num,a,b+4)}});
 path(rr);g.globalAlpha=.18;g.fillStyle=col('--accent');g.fill('evenodd');g.globalAlpha=1;g.strokeStyle=col('--accent');
 g.lineWidth=2.5;g.stroke();
 const[mx,my]=S(P(indoorFix.lon,indoorFix.lat));g.fillStyle='#2B7FFF';g.strokeStyle='#fff';g.lineWidth=3;g.beginPath();
 g.arc(mx,my,7,0,7);g.fill();g.stroke()}
/* px, py: the tap on the drawn plan, in its own pixels */
function tapRoom(px,py){if(!room||!rplan)return;const x=(px-rplan.ox)/rplan.k,y=(rplan.oy-py)/rplan.k;
 const lat=room.p[1]+y/110540,lon=room.p[0]+x/(Math.cos(room.p[1]*Math.PI/180)*111320);
 indoorFix=Object.assign({},indoorFix,{lat:lat,lon:lon,acc:1.5,t:Date.now()});$('acc').textContent='± 1.5 m';drawRoom()}
$('rmap').addEventListener('click',e=>{if(!rplan)return;const b=$('rmap').getBoundingClientRect();if(!b.width)return;
 tapRoom((e.clientX-b.left)*rplan.W/b.width,(e.clientY-b.top)*rplan.H/b.height)});
/* the scanner: the phone's own code reader where the browser has one, the list everywhere */
function roomList(){const q=$('roomFind').value.trim().toLowerCase(),box=$('roomList');box.textContent='';
 (INDOOR?INDOOR.units:[]).filter(u=>u.cat!=='corridor'&&(!q||(u.num+' '+u.n+' '+u.id).toLowerCase().includes(q)))
  .slice(0,60).forEach(u=>{const b=document.createElement('button');b.type='button';
   b.textContent=roomLabel(u)+' · '+levelName(u.lv);b.onclick=()=>{closeScan();setRoom(u)};box.appendChild(b)})}
/*MOD:scan*/
/* a room code read by the phone's camera app opens the room page (same site): it leaves the room here */
function roomFromStore(){try{const r=JSON.parse(kept('biruni-room')||'null');
 if(r&&r.u&&typeof r.t==='number'&&Date.now()-r.t<120000&&INDOOR){keep('biruni-room',null);roomFromText(r.u);
 if(room)toast((T.roomSet||'Room selected: {n}').replace('{n}',roomLabel(room)))}}catch(e){}}
window.addEventListener('storage',e=>{if(e.key==='biruni-room')roomFromStore()});
/*MOD:gnss*/
/*MOD:avg*/
/* photos not yet on the PC wait in the phone's browser storage, sealed with the PC's key (ECDH P-256 + AES-GCM) */
/* a photo is kept at 5 MB at most (Hatem's choice): one plain upload carries it to Drive and the line sends it in
   one go; a bigger one is saved again as JPEG, first only a little more compressed, then smaller, until it fits.
   PMAX leaves room for the seal around it. The browser canvas holds about 16 million pixels at most (iPhone) */
const PMAX=5*1024*1024-65536,PPIX=16000000;
/* the camera's EXIF block (make, model, exposure, lens...) is carried over to the photo saved again; its
   Orientation is set to 1, the pixels being drawn upright already */
function jpegExif(u){if(!u||u[0]!==0xff||u[1]!==0xd8)return null;let i=2;
 while(i+10<=u.length&&u[i]===0xff){const m=u[i+1],n=(u[i+2]<<8)|u[i+3];if(m===0xda||m===0xd9)break;
  if(m===0xe1&&u[i+4]===0x45&&u[i+5]===0x78&&u[i+6]===0x69&&u[i+7]===0x66&&u[i+8]===0&&u[i+9]===0)
   return i+2+n<=u.length?u.slice(i,i+2+n):null;
  i+=2+n}return null}
function exifUpright(s){try{const t=10,le=s[t]===0x49,g16=o=>le?s[o]|(s[o+1]<<8):(s[o]<<8)|s[o+1],
  g32=o=>(le?(s[o]|(s[o+1]<<8)|(s[o+2]<<16)|(s[o+3]<<24)):((s[o]<<24)|(s[o+1]<<16)|(s[o+2]<<8)|s[o+3]))>>>0,
  ifd=t+g32(t+4);if(ifd+2>s.length)return s;const n=g16(ifd);
 for(let k=0;k<n;k++){const e=ifd+2+k*12;if(e+12>s.length)break;
  if(g16(e)===0x0112){if(le){s[e+8]=1;s[e+9]=0}else{s[e+8]=0;s[e+9]=1}}}}catch(e){}return s}
async function withExif(b,ex){if(!ex)return b;const u=new Uint8Array(await b.arrayBuffer());if(u[0]!==0xff||u[1]!==0xd8)return b;
 let at=2;if(u[2]===0xff&&u[3]===0xe0)at=4+((u[4]<<8)|u[5]);   /* after the JFIF block, which comes first */
 return new Blob([u.subarray(0,at),ex,u.subarray(at)],{type:'image/jpeg'})}
async function fitPhoto(blob){if(!blob||blob.size<=PMAX||typeof createImageBitmap!=='function')return blob;
 let ex=null;try{ex=jpegExif(new Uint8Array(await blob.slice(0,262144).arrayBuffer()));if(ex)ex=exifUpright(ex)}catch(e){}
 const room=PMAX-(ex?ex.length:0);
 let bm;try{bm=await createImageBitmap(blob);const w=bm.width,h=bm.height,s0=Math.min(1,Math.sqrt(PPIX/Math.max(1,w*h)));
  for(const [s,q] of [[1,.92],[1,.85],[.85,.85],[.7,.85],[.55,.82],[.4,.8],[.3,.75]]){
   const c=document.createElement('canvas');c.width=Math.max(1,Math.round(w*s*s0));c.height=Math.max(1,Math.round(h*s*s0));
   c.getContext('2d').drawImage(bm,0,0,c.width,c.height);
   const b=await new Promise(r=>c.toBlob(r,'image/jpeg',q));c.width=c.height=0;
   if(b&&b.size>0&&b.size<=room)return await withExif(b,ex)}}catch(e){}finally{if(bm&&bm.close)bm.close()}
 return blob}
async function makePreview(blob){
 if(typeof createImageBitmap==='function'){
  try{const bm=await createImageBitmap(blob),m=Math.max(bm.width,bm.height,1),s=m>720?720/m:1,
    c=document.createElement('canvas');c.width=Math.max(1,Math.round(bm.width*s));c.height=Math.max(1,Math.round(bm.height*s));
   c.getContext('2d').drawImage(bm,0,0,c.width,c.height);if(bm.close)bm.close();
   const pb=await new Promise(r=>c.toBlob(r,'image/jpeg',0.65));if(pb&&pb.size>0&&pb.size<blob.size)return pb}catch(e){}}
 const raw=new Uint8Array(await blob.arrayBuffer()),n=Math.min(raw.length,Math.max(512,raw.length>>2));
 if(n>=raw.length)return blob;const out=raw.slice(0,n);
 if(raw[0]===0xff&&raw[1]===0xd8){out[n-2]=0xff;out[n-1]=0xd9}
 return new Blob([out],{type:blob.type||'image/jpeg'})}
async function blobSha(b){if(!b||typeof b.arrayBuffer!=='function')return '';
 const u=new Uint8Array(await crypto.subtle.digest('SHA-256',await b.arrayBuffer()));
 let s='';for(let i=0;i<u.length;i++)s+=u[i].toString(16).padStart(2,'0');return s}
function itemSt(x){return (x&&typeof x.st==='number')?x.st:0}
function badgeFor(x){const st=itemSt(x);return st===3?'✓✓':st===2?'✓':st===1?'↑':st===9?'✗':(x&&x.prevSent?'◐':'…')}
async function sealRecord(it){if(!it)return it;
 const st=itemSt(it),c=typeof it.c==='number'?it.c:0,at=it.at||NOW(),tu=it.tu||(it.meta&&it.meta.tu)||(!SKEW_OK?1:0);
 if(it.meta&&it.meta.sealed){
  if(!it.h&&it.blob)it.h=await blobSha(it.blob);
  it.st=st;it.c=c;it.at=at;if(tu){it.tu=1;it.meta.tu=1}return it}
 if(!PCKEY||!it.meta||!it.blob)return it;
 try{if(tu)it.meta.tu=1;
  const orig=await sealItem({meta:it.meta,blob:it.blob}),h=await blobSha(orig);let prev=null;
  if(!it.carried&&!it.prevSent&&st<1){const pb=it.cap?it.blob:await makePreview(it.blob);
   prev=await sealItem({meta:Object.assign({},it.meta,{preview:true}),blob:pb})}
  const r={id:it.id,blob:orig,prev:prev,prevSent:!!it.prevSent,meta:{id:it.id,sealed:1,t:it.meta.t||Date.now()},
   room:it.room||ROOM,carried:!!it.carried,pk:PCKEY,st:st,c:c,h:it.h||h,at:at};
  if(tu){r.tu=1;r.meta.tu=1;r.t0=it.t0||it.meta.t}
  if(typeof it.meta.dt==='number')r.meta.dt=it.meta.dt;
  if(it.why)r.why=it.why;for(const k of REF_KEYS)if(it[k]!=null)r[k]=it[k];
  if(it.cn){r.cn=1;r.meta.cn=1}
  if(it.cap){r.cap=1;if(it.csj)r.csj=it.csj}return r}catch(e){return it}}   /* pk: the key it is sealed for (.bfp kid) */
/* why, and how often, the office refused an item (page_notices.py) goes with it when it is sealed later */
const REF_KEYS=['rk','rs','rn','np'];
function openDb(){return new Promise(r=>{try{const q=indexedDB.open('biruni-photos',1);
 q.onupgradeneeded=()=>q.result.createObjectStore('q',{keyPath:'id'});q.onsuccess=()=>r(q.result);
 q.onerror=()=>r(null)}catch(e){r(null)}})}
function tx(mode,fn){return new Promise((res,rej)=>{let t;
 if(mode==='readwrite'){try{t=db.transaction('q',mode,{durability:'strict'})}catch(e){t=db.transaction('q',mode)}}
 else t=db.transaction('q',mode);
 const q=fn(t.objectStore('q'));
 t.oncomplete=()=>res(q&&q.result);t.onerror=()=>rej(t.error);t.onabort=()=>rej(t.error)})}
/* keeps an item in the phone's storage: {it, ok}. ok only when it really is there; otherwise it is held in this page's
   memory, the camera stops (page_safe.py) and nobody may say "saved" or acknowledge it */
async function putItem(it){
 if(it&&it.meta&&!it.meta.sealed&&!it.carried){
  if(!it.meta.device_id)it.meta.device_id=DEVID;
  const nm=($('me')&&$('me').value||kept('biruni-me')||'').trim().slice(0,40);
  if(!it.meta.by&&nm)it.meta.by=nm;
  if(!it.meta.surveyor)it.meta.surveyor=it.meta.by||nm;
  if(!SKEW_OK){it.tu=1;it.t0=it.meta.t;it.meta.tu=1}
  /* a clock known to be wrong when the photo was taken: the difference of that moment goes with it, sealed too */
  else if(!it.at&&it.meta.lat!=null&&it.meta.t&&Math.abs(SKEW)>120000){
   it.tu=1;it.t0=it.meta.t;it.meta.tu=1;it.meta.dt=Math.max(-2592000000,Math.min(2592000000,SKEW))}}
 if(it&&typeof it.st!=='number')it.st=0;
 if(it&&typeof it.c!=='number')it.c=0;
 if(it&&!it.at)it.at=NOW();
 it=await sealRecord(it);let putErr=null;
 if(!db)db=await openDb();
 if(db){try{await tx('readwrite',s=>s.put(it));mem=mem.filter(x=>x.id!==it.id);return {it:it,ok:true}}catch(e){putErr=e}}
 mem=mem.filter(x=>x.id!==it.id);mem.push(it);
 if(typeof safePutFailed==='function')safePutFailed(it,putErr);
 return {it:it,ok:false}}
async function put(it){return (await putItem(it)).it}
/* true: the item is held in this page's memory only, not saved */
function inMem(id){return mem.some(x=>x.id===id)}
async function all(){if(typeof allRooms==='function')return (await allRooms()).filter(x=>(x.room||'')===ROOM);
 let a=[];if(db){try{a=await tx('readonly',s=>s.getAll())||[]}catch(e){}}
 return a.concat(mem).filter(x=>(x.room||'')===ROOM)}
async function getItem(id){if(db){try{const x=await tx('readonly',s=>s.get(id));if(x)return x}catch(e){}}
 return mem.find(x=>x.id===id)||null}
async function setState(id,st,c,why,more){
 const x=await getItem(id);if(!x)return null;
 const nc=Math.max(x.c||0,typeof c==='number'?c:0),was=itemSt(x);
 if((st===2||st===3||nc>=2)&&was!==2&&was!==3&&typeof refTaken==='function'){refTaken(x);x.rn=0}   /* taken, whichever way it went */
 if(st===3||nc>=2){await del(id);bumpSent(id);mark(id,'✓✓');await count();return {id:id,st:3,c:Math.max(2,nc)}}
 x.st=st;x.c=nc;x.at=NOW();
 if(why!=null)x.why=String(why);if(more)Object.assign(x,more);
 if(st>=1&&st!==9){x.prev=null;x.prevSent=true}   /* a refused one keeps its small preview: it is sent again */
 if(db){try{await tx('readwrite',s=>s.put(x))}catch(e){}}
 const m=mem.find(y=>y.id===id);if(m)Object.assign(m,x);
 mark(id,badgeFor(x),x.why);await count();return x}
async function sealWaiting(){if(!PCKEY)return;const a=await all();
 for(const x of a)if(x.meta&&!x.meta.sealed&&!mem.some(m=>m.id===x.id&&m.meta&&m.meta.sealed))await put(x)}
async function del(id){if(typeof capKept==='function')capKept(id);mem=mem.filter(x=>x.id!==id);if(db){try{await tx('readwrite',s=>s.delete(id))}catch(e){}}}
/* the preview arrived: mark the photo, only if it is still waiting (Google Drive may have taken it meanwhile) */
async function prevDone(id){if(db){try{const x=await tx('readonly',s=>s.get(id));
   if(x){x.prevSent=true;x.prev=null;await tx('readwrite',s=>s.put(x));return true}}catch(e){}}
 const m=mem.find(x=>x.id===id);if(m){m.prevSent=true;m.prev=null;return true}return false}
function setPrivate(on){privMode=!!on;const b=$('privWarn');if(!b)return;
 b.textContent=T.incognito||'Private browsing is on: closing this page will erase waiting photos. Open the link in a normal browser tab.';
 b.classList.toggle('hide',!privMode)}
async function checkPrivate(){if(window.BIRUNI_INCOGNITO!=null){setPrivate(!!window.BIRUNI_INCOGNITO);return privMode}
 if(!db){setPrivate(true);return true}
 try{localStorage.setItem('__bt','1');localStorage.removeItem('__bt')}catch(e){setPrivate(true);return true}
 if(navigator.storage&&navigator.storage.estimate){
  try{const e=await navigator.storage.estimate();if(e&&e.quota&&e.quota<120*1024*1024){setPrivate(true);return true}}
  catch(e){setPrivate(true);return true}}
 setPrivate(false);return false}
function drvLinked(){try{return typeof DRV==='object'&&DRV.go()}catch(e){return false}}
/* what the page says about the link; a page without its link, or refused by the office, never says "Connected" */
function chip(state){if(state==='off'&&drvLinked())state='drv';
 const no=typeof ntLink==='function'&&ntLink()==='nokey',blk=!no&&state!=='wait'&&state!=='off'&&typeof ntBlocked==='function'&&ntBlocked();
 if(no||blk)state='off';$('dot').className='dot '+state;
 $('chipText').textContent=no?(T.noLink||'Not linked'):blk?(T.chipBlocked||'Not accepted'):state==='on'?T.online:state==='wait'?T.linking:state==='drv'?(T.viaDrive||'Through Google Drive')
  :state==='relay'?(T.viaRelay||'Connected via relays'):T.offline}
/* Hatem 12-14: in the street the line often cannot open, but with Google Drive linked the work still reaches
   the office - say so, and keep the chip in step when Drive is linked or ends */
setInterval(()=>{try{if(lastSt&&!lastSt[0])status(lastSt[0],lastSt[1])}catch(e){}},5000);
function status(on,key){lastSt=[on,key];const b=$('st'),fixed=typeof ntLink==='function'?ntLink():'';
 if(fixed){on=false;key=fixed}   /* cleared by a link, never by the sending loop */
 chip(on?'on':key==='connecting'?'wait':(key==='relayMode'||key==='ladVia'||key==='relayUp')?'relay':'off');
 if(on){b.classList.add('hide')}else{
  b.textContent=key==='ladVia'&&typeof LAD==='object'
   ?(T.ladVia||'Sending through: {name}').replace('{name}',LAD.viaName())
   :key==='relayMode'&&T.tunMode&&typeof TP==='object'&&TP.can()&&!drvLinked()?T.tunMode:(T[key]||key);
  if(key!=='connecting'&&key!=='ladVia'&&key!=='relayMode'&&key!=='relayUp'&&drvLinked())b.textContent=T.offDrive||b.textContent;
  b.classList.remove('hide')}}
let tt=null;function toast(s){const t=$('toast');t.textContent=s;t.classList.add('show');clearTimeout(tt);
 tt=setTimeout(()=>t.classList.remove('show'),2200)}
function mark(id,s,why){if(typeof dayNote==='function')dayNote(id,s,why);const e=document.querySelector('[data-id="'+id+'"] .badge');if(!e)return;e.textContent=s;
 e.className='badge'+((s==='✓'||s==='✓✓')?' ok':s==='✗'?' bad':s==='↑'?' cloud':'');
 if(why)e.title=String(why);else e.removeAttribute('title')}
let SENT_LOADED=false;
async function count(){if(!SENT_LOADED){SENT_LOADED=true;sent=Math.max(sent,sentLoad())}const every=await all(),a=every.filter(x=>!x.cap),
  a0=a.filter(x=>itemSt(x)===0),a1=a.filter(x=>itemSt(x)===1),a2=a.filter(x=>itemSt(x)===2),a9=a.filter(x=>itemSt(x)===9),
  n0=a0.length,n1=a1.length,n2=a2.length,n9=a9.length,n=n0+n1+n2,p=a0.filter(x=>x.prevSent).length,c=a.filter(x=>x.carried&&itemSt(x)<3).length;
 $('nSent').textContent=sent;$('nWait').textContent=n;
 const wTxt=(T.waitingPhotos||'{n} photos waiting').replace('{n}',n0-p),
  pTxt=(T.previewSent||'{n} arrived as preview, original waiting for Wi-Fi').replace('{n}',p),
  dTxt=(T.drivePreview||'').replace('{n}',p),
  wt0=p?(p===n0?(typeof DRV==='object'&&DRV.on&&DRV.go()&&dTxt?dTxt:pTxt):wTxt+' · '+pTxt):(T.waitingPhotos||'{n} photos waiting').replace('{n}',n0);
 let wt=wt0;
 if(n1||n2||n9){const parts=[];
  if(n9)parts.push((T.countRefused||'{n} refused — kept on this phone').replace('{n}',n9));   /* first: the header cuts the end */
  if(n0)parts.push(wt0);
  if(n1)parts.push((T.countCloud||'↑ {n} in the cloud, waiting for the office').replace('{n}',n1));
  if(n2)parts.push((T.countOffice||'{n} at the office, waiting for 2nd copy').replace('{n}',n2));
  wt=parts.join(' · ')}
 const hasPending=(n+n9)>0;
 if($('waitPill')){if(hasPending){$('waitPill').textContent=wt;$('waitPill').classList.remove('hide')}
  else if(typeof LAD==='object'&&LAD._items.length)LAD.drawPill();
  else $('waitPill').classList.add('hide')}
 $('lWait').textContent=hasPending?wt:bare(T.queued);
 $('handInfo').textContent=c?T.handCarry.replace('{n}',c)+' '
   +(T.handNeedPc||'They reach the office only while its computer is on.'):'';
 $('waitBox').classList.toggle('warn',hasPending);
 if(typeof updateUnsentBanner==='function')await updateUnsentBanner();
 if(typeof xpStrip==='function'){try{await xpStrip()}catch(e){}}   /* the always-visible unsent strip (page_export.py) */
 if(typeof ntRefused==='function')ntRefused(every);
 if(typeof checkStorageSpace==='function')checkStorageSpace();
 if(typeof appWork==='function')appWork()}
/*SEND{*/
/* the phone talks to the PC's own server: one request per photo */
/* every request has a time limit: a photo whose sending stalled (mobile data, the tunnel) waited for ever, the
   phone never tried again and said "Waiting to send" while the computer got nothing */
function within(ms){const c=new AbortController();setTimeout(()=>c.abort(),ms);return c.signal}
async function sendItem(it){const m=await devSigned(Object.assign({},it.meta),new Uint8Array(await it.blob.arrayBuffer()));
 if((it.tu||(it.meta&&it.meta.tu))&&SKEW_OK&&typeof m.dt!=='number')m.dt=Math.max(-2592000000,Math.min(2592000000,SKEW));
 const r=await fetch('photo?m='+encodeURIComponent(JSON.stringify(m)),{method:'POST',
  body:it.blob,headers:{'Content-Type':it.blob.type||'image/jpeg'},signal:within(60000+it.blob.size/20)});
 let j=null;try{j=await r.json()}catch(e){}
 if(j&&typeof j.rt==='number')noteTime(j.rt);
 if(r.status===200&&j&&typeof j.c==='number'){setNl(true);return {status:200,c:j.c,h:j.h||'',rt:j.rt||0,nl:true}}
 if(r.status!==200&&j&&j.reason)return {status:r.status,reason:j.reason};
 return r.status}
async function alive(){try{const r=await fetch('ping',{cache:'no-store',signal:within(15000)});if(!r.ok)return false;
 try{const j=await r.json();if(j&&j.nl===1)setNl(true);if(j&&j.hs===1)setHsCap(true);if(j&&j.pe===1)setPeCap(true);if(j&&j.sm===1&&typeof setSmCap==='function')setSmCap(true);if(j&&j.vt===1&&typeof setVtCap==='function')setVtCap(true);if(j&&j.wk===1&&typeof setWkCap==='function')setWkCap(true);if(j&&j.xm===1&&typeof setXmCap==='function')setXmCap(true);if(j&&typeof j.now==='number')noteTime(j.now);if(j&&typeof refAp==='function')refAp(j.ap);
  if(j&&typeof j.pn==='number'&&!plBridge()){PLAIN_LOCAL=j.pn===1;if(typeof drivePlainLine==='function')drivePlainLine()}
  if(j&&typeof j.eod==='number')setEodHour(j.eod)}catch(e){}
 return true}catch(e){return false}}
async function sendHs(h){if(!h)return;try{await fetch('hs',{method:'POST',body:JSON.stringify(h),
 headers:{'Content-Type':'application/json'},signal:within(15000)})}catch(e){}}
async function copyPoll(){const a=(await all()).filter(x=>{const s=itemSt(x);return s===1||s===2}).slice(0,100);
 if(!a.length)return;
 try{const r=await fetch('copy-status',{method:'POST',body:JSON.stringify({ids:a.map(x=>x.id)}),
  headers:{'Content-Type':'application/json'},signal:within(15000)});
  if(!r.ok)return;const j=await r.json();if(j&&typeof j.rt==='number')noteTime(j.rt);
  for(const row of (j&&j.items)||[]){if(!Array.isArray(row)||row.length<2)continue;
   const [id,c,h8]=row,it=await getItem(id);if(!it)continue;
   if(it.h&&h8&&!it.h.startsWith(h8))continue;
   if(c>=2)await setState(id,3,c);else if(c===1&&itemSt(it)<2)await setState(id,2,1)}}catch(e){}}
function offline(){status(false,'lost')}
async function sendPos(p){const t0=performance.now();
 const r=await fetch('pos',{method:'POST',body:JSON.stringify(p),headers:{'Content-Type':'application/json'},signal:within(15000)});
 if(!r.ok)throw new Error('pos '+r.status);PING=Math.round(performance.now()-t0)}
async function pollGuide(){try{const g=await (await fetch('guide?v='+GUIDE.v,{cache:'no-store',signal:within(15000)})).json();
 if(g&&g.v!==GUIDE.v)setGuide(g)}catch(e){}}
setInterval(()=>pollGuide(),5000);
/*}SEND*/
/*HAND{*/
/* ---- without internet: hand the waiting photos to a teammate's phone --------------------------------------------
   Two phones on one Wi-Fi or hotspot (no internet needed) link directly after showing each other a QR code each.
   Every photo is sealed for the computer (ECDH P-256 + AES-GCM to its key): the teammate carries it and cannot open
   it; whichever phone reaches the computer first delivers it, and the computer keeps one copy. */
const H64={enc:b=>{let s='';const a=new Uint8Array(b);for(let i=0;i<a.length;i++)s+=String.fromCharCode(a[i]);
  return btoa(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')},
 dec:s=>{s=String(s||'');return Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')+'==='.slice((s.length+3)%4)),c=>c.charCodeAt(0))}};
const hcat=(...a)=>{const o=new Uint8Array(a.reduce((n,x)=>n+x.length,0));let i=0;for(const x of a){o.set(x,i);i+=x.length}return o};
const sleepH=ms=>new Promise(r=>setTimeout(r,ms));
async function sealFor(pub,bytes){const pk=await crypto.subtle.importKey('raw',H64.dec(pub),{name:'ECDH',namedCurve:'P-256'},false,[]);
 const eph=await crypto.subtle.generateKey({name:'ECDH',namedCurve:'P-256'},true,['deriveBits']);
 const bits=await crypto.subtle.deriveBits({name:'ECDH',public:pk},eph.privateKey,256);
 const key=await crypto.subtle.importKey('raw',await crypto.subtle.digest('SHA-256',bits),'AES-GCM',false,['encrypt']);
 const iv=crypto.getRandomValues(new Uint8Array(12)),raw=new Uint8Array(await crypto.subtle.exportKey('raw',eph.publicKey));
 return hcat(new Uint8Array([1]),raw,iv,new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv:iv},key,bytes)))}
/* ---- no-loss P3: the signed recipients list and envelope v2 (field_photos/recipients.py, envelope.py) ----
   The PC signs the list with the identity behind the link's &i= pin (links without a pin: the first signer seen).
   With a list, each item is sealed once for every computer whose scope allows it (the office, a backup PC, the
   emergency key); without one (an older PC) v1 for the office alone, as before. Items already sealed stay as they are. */
const RLS={room:null,v:null},RL_ROLES=['office','backup','emergency','sup'],
 RL_DEF={office:['photo','state','pos'],backup:['photo','state','pos'],emergency:['photo','state','pos'],sup:['pos']};
const hhex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
const kid8=async p=>new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('biruni-drive-kid-1:'+p))).slice(0,8);
function rlGet(){if(RLS.room!==ROOM){RLS.room=ROOM;RLS.v=null;
  try{const c=JSON.parse(kept('biruni-rl-'+ROOM)||'null');if(c&&c.lst&&Array.isArray(c.lst.r))RLS.v=c}catch(e){}}
 return RLS.v}
function rlBad(){if(typeof SIG==='object'&&SIG)SIG.refused=(SIG.refused||0)+1;return false}
async function rlSigOk(pub,sig,text){try{const raw=H64.dec(pub);if(raw.length!==65)return false;
  const k=await crypto.subtle.importKey('raw',raw,{name:'ECDSA',namedCurve:'P-256'},false,['verify']);
  return await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},k,H64.dec(sig),new TextEncoder().encode(text))}catch(e){return false}}
/* pk: the office key the list must name (a hello's new pk); default the key this phone seals for. Links without a
   pin take no list at all (anyone with the bridge key could add themselves): they keep sealing v1. */
async function rlTake(rl,pk){try{
 if(!rl||typeof rl.l!=='string'||typeof rl.ip!=='string'||typeof rl.is!=='string'||rl.l.length>20000)return false;
 const want=pk||PCKEY;if(!ROOM||!want)return false;
 const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null,pn=pin&&!ID.tofu?pin:'';
 const cur=rlGet();if(cur&&cur.l===rl.l&&!pk&&(cur.pn||'')===pn)return true;
 if(!pin)return false;
 const text='BRRL1|'+hhex(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(rl.l)));
 if(typeof IDOK!=='function'||!await IDOK(rl.ip,rl.is,text))return rlBad();
 const lst=JSON.parse(rl.l);
 if(!lst||lst.v!==1||typeof lst.seq!=='number'||!Array.isArray(lst.r)||lst.room!==ROOM)return rlBad();
 if(lst.r.length<1||lst.r.length>12)return rlBad();
 const offs=lst.r.filter(e=>e&&e.role==='office');
 if(offs.length!==1||offs[0].p!==want)return rlBad();                /* the office must be the key this phone seals for */
 const curOff=cur?(cur.lst.r.find(e=>e.role==='office')||{}).p:null;
 if(cur&&curOff===want&&lst.seq<cur.lst.seq)return rlBad();           /* a rollback: an older list for the same office */
 if(lst.seq<sqFloor('rl'))return rlBad();
 const seen=new Set();
 for(const e of lst.r){if(!e||RL_ROLES.indexOf(e.role)<0||typeof e.p!=='string'||!/^[\w-]{87}$/.test(e.p))return rlBad();
  const raw=H64.dec(e.p);if(raw.length!==65||raw[0]!==4)return rlBad();
  const k=hhex(await kid8(e.p));if(seen.has(k))return rlBad();seen.add(k)}
 const v={l:rl.l,lst:lst,pn:pn};keep('biruni-rl-'+ROOM,JSON.stringify(v));RLS.room=ROOM;RLS.v=v;return true}catch(e){return rlBad()}}
/* a hello or guide brings a pk: with a list kept, only a signed list naming that key may change it */
async function rlPk(pk,rl){const cur=rlGet();
 const curOff=cur?(cur.lst.r.find(e=>e.role==='office')||{}).p:null;
 const pinned=typeof ID==='object'&&ID&&!!ID.pin;   /* a list that was supplied and does not verify stops the change */
 if(!curOff||curOff===pk){if(rl){const ok=await rlTake(rl,pk);return !!ok||!pinned}return true}
 return !!(rl&&await rlTake(rl,pk))}
/* the newest seq of a signed list the office announced in a v2-signed hello: nothing older is taken, even with no list kept */
function sqFloor(f){try{const o=JSON.parse(kept('biruni-sq-'+ROOM)||'null'),v=o&&Number(o[f]);return Number.isInteger(v)&&v>0?v:0}catch(e){return 0}}
/* the keys one kind of item ('photo', 'state', 'pos') is sealed for, office first; null: v1 */
function rlFor(kind){const v=rlGet();if(!v||!PCKEY)return null;
 const off=v.lst.r.find(e=>e.role==='office');if(!off||off.p!==PCKEY)return null;   /* a list for another key: v1 */
 const ps=[PCKEY];
 for(const e of v.lst.r){if(e.role==='office')continue;
  const sc=Array.isArray(e.scope)?e.scope:(RL_DEF[e.role]||[]);if(sc.indexOf(kind)>=0&&ps.indexOf(e.p)<0)ps.push(e.p)}
 return ps.length>1?ps:null}
/* ---- no-loss P5: signed tracking policy (BRPL1), consent sheet/pill/record (BCN1), and hs status beat ---- */
const PLS={room:null,v:null},PL_MODES=['off','photo','15','5','1','live'],
 PL_RANK={off:0,photo:1,'15':2,'5':3,'1':4,live:5};
var SK_TAG='';
(async()=>{if(typeof SURVKEY!=='undefined'&&SURVKEY){try{SK_TAG=hhex(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('biruni-pl-sk-1:'+SURVKEY)))).slice(0,16);if(typeof plUpdateUi==='function')plUpdateUi(false)}catch(e){}}})();
async function ensureSkTag(){if(typeof SURVKEY==='undefined'||!SURVKEY)return '';if(SK_TAG)return SK_TAG;
 try{SK_TAG=hhex(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('biruni-pl-sk-1:'+SURVKEY)))).slice(0,16)}catch(e){}
 return SK_TAG}
function plGet(){if(PLS.room!==ROOM){PLS.room=ROOM;PLS.v=null;
  const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null;
  if(!pin)return null;
  try{const c=JSON.parse(kept('biruni-pl-'+ROOM)||'null');if(c&&c.lst&&c.lst.v===1&&c.lst.room===ROOM)PLS.v=c}catch(e){}}
 return PLS.v}
function plHoursKey(hrs){if(!Array.isArray(hrs)||!hrs.length)return '';
 return hrs.map(r=>Array.isArray(r)&&r.length===3?(r[0]+':'+r[1]+'-'+r[2]):'').join(',')}
function plInHours(hrs,tz,nowMs){if(!Array.isArray(hrs)||!hrs.length)return true;
 const t=(typeof nowMs==='number'?nowMs:NOW())+(typeof tz==='number'?tz:0)*60000;
 const d=new Date(t),day=d.getUTCDay(),min=d.getUTCHours()*60+d.getUTCMinutes();
 for(const r of hrs)if(Array.isArray(r)&&r.length===3&&r[0]===day&&min>=r[1]&&min<r[2])return true;
 return false}
function plRawMode(lst){if(!lst)return 'off';
 const per=(lst.per&&typeof lst.per==='object')?lst.per:{},jobs=(lst.jobs&&typeof lst.jobs==='object')?lst.jobs:{};
 if(SK_TAG&&per[SK_TAG]&&PL_MODES.indexOf(per[SK_TAG])>=0)return per[SK_TAG];
 if(typeof CAPJOB==='string'&&CAPJOB&&jobs[CAPJOB]&&PL_MODES.indexOf(jobs[CAPJOB])>=0)return jobs[CAPJOB];
 return PL_MODES.indexOf(lst.mode)>=0?lst.mode:'off'}
function consGet(){if(!ROOM)return null;
 try{const c=JSON.parse(kept('biruni-cons-'+ROOM)||'null');
  if(c&&typeof c.seq==='number'&&typeof c.mode==='string'&&typeof c.a==='boolean')return c}catch(e){}
 return null}
function plNeedsConsent(lst,rawM){if(!lst||rawM==='off')return false;
 const c=consGet();if(!c)return true;
 const hh=plHoursKey(lst.hours);
 if((PL_RANK[rawM]||0)>(PL_RANK[c.mode]||0))return true;
 if((c.hh||'')!==hh)return true;
 if(lst.veh===1&&c.veh!==1)return true;   /* a vehicle records more (speed, stops, battery): its own consent */
 if(lst.walk===1&&c.walk!==1&&typeof appWalkCap==='function'&&appWalkCap())return true;   /* steps and turning, only in the app: its own consent */
 return false}
function plHasConsent(lst,rawM){if(!lst||rawM==='off')return false;
 const c=consGet();if(!c||!c.a)return false;
 if(plNeedsConsent(lst,rawM))return false;
 return true}
function plMode(){if(GPSMODE)return 'live';
 const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null;
 const v=pin?plGet():null;
 if(!v||!v.lst)return ($('share')&&$('share').checked)?'live':'off';
 const lst=v.lst,rawM=plRawMode(lst);
 if(rawM==='off')return 'off';
 if(!plHasConsent(lst,rawM))return 'off';
 if(!plInHours(lst.hours,lst.tz,NOW()))return 'off';
 return rawM}
function plModeText(m){if(m==='photo')return T.trkPhoto||'Only with each photo';
 if(m==='1'||m==='5'||m==='15')return (T.trkEvery||'Every {m} min').replace('{m}',m);
 if(m==='live')return T.trkLive||'Live';
 return T.trkOff||'Location sharing: off'}
function plFmtMin(m){const h=Math.floor(m/60),mm=m%60;return String(h).padStart(2,'0')+':'+String(mm).padStart(2,'0')}
function plHoursText(hrs){if(!Array.isArray(hrs)||!hrs.length)return '';
 let days=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
 try{const f=new Intl.DateTimeFormat(LANG||'en',{weekday:'short',timeZone:'UTC'});days=days.map((_,i)=>f.format(new Date(Date.UTC(2023,0,1+i))))}catch(e){}
 const sep=(LANG==='ar'||LANG==='fa')?'، ':', ';
 const s=hrs.map(r=>(days[r[0]]||r[0])+' '+plFmtMin(r[1])+'–'+plFmtMin(r[2])).join(sep);
 return (T.trkHours||'Work hours: {h}').replace('{h}',s)}
var CONS_REOPEN=false;
function plOpenConsent(reopen){const v=plGet();if(!v||!v.lst||!$('consSheet'))return false;
 CONS_REOPEN=!!reopen;
 const lst=v.lst,rawM=plRawMode(lst),mTxt=plModeText(rawM).replace(/^\s+/,'');
 if($('consTitle'))$('consTitle').textContent=T.consTitle||'Location sharing with the office';
 if($('consBody'))$('consBody').textContent=(T.consBody||'The office requested location sharing in mode: {mode}. If you decline, you can still take photos and each photo keeps its own coordinates.').replace('{mode}',mTxt);
 const hTxt=plHoursText(lst.hours);
 if($('consHours')){$('consHours').textContent=hTxt;$('consHours').classList.toggle('hide',!hTxt)}
 const walkOn=lst.walk===1&&lst.veh!==1&&typeof appWalkCap==='function'&&appWalkCap();
 if($('consLimit'))$('consLimit').textContent=walkOn?(T.consWalk||'While a shift is on, Biruni records your steps and the turning of the phone between GPS fixes, even when the screen is locked, to fill in the gaps of your track. These records are sent to the office, which keeps them for the period it has set. Withdrawing consent ends the recording.')
  :lst.veh===1?(T.consVeh||'This phone is registered as a vehicle. While a shift is on, Biruni records the position, speed and direction of the vehicle, whether it is moving, stopped or parked, and the battery level, even when the screen is locked. These records are sent to the office, which keeps them for the period it has set. Withdrawing consent ends the recording.')
  :(T.consLimit||'A web page cannot send positions while the screen is locked or this page is closed. The office sees the time you were last seen.');
 if($('consYes'))$('consYes').textContent=T.consYes||'Allow location sharing';
 const hasOk=plHasConsent(lst,rawM);
 if($('consNo'))$('consNo').textContent=(reopen&&hasOk)?(T.consWithdraw||'Withdraw consent'):(T.consNo||'No, photos only');
 $('consSheet').classList.remove('hide');return true}
function plUpdateUi(promptIfNeed){
 const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null,v=(!GPSMODE&&pin)?plGet():null;
 if($('shareRow'))$('shareRow').classList.toggle('hide',!!v);
 const pill=$('trkPill');
 if(!v||!v.lst){if(pill)pill.classList.add('hide');return}
 const lst=v.lst,rawM=plRawMode(lst),effM=plMode();
 if(pill){
  if(rawM==='off'&&effM==='off'){pill.textContent=T.trkOff||'Location sharing: off';pill.classList.remove('hide')}
  else{pill.textContent=plModeText(effM);pill.classList.remove('hide')}
 }
 if(promptIfNeed&&rawM!=='off'&&plNeedsConsent(lst,rawM))plOpenConsent(false)}
async function recordConsent(accept){const v=plGet();if(!v||!v.lst)return null;
 const lst=v.lst,rawM=plRawMode(lst),hh=plHoursKey(lst.hours),now=NOW(),a=!!accept;
 const st={seq:lst.seq,mode:rawM,hh:hh,a:a,t:now};
 if(lst.veh===1)st.veh=1;
 if(lst.walk===1&&lst.veh!==1&&typeof appWalkCap==='function'&&appWalkCap())st.walk=1;
 keep('biruni-cons-'+ROOM,JSON.stringify(st));
 if($('consSheet'))$('consSheet').classList.add('hide');
 plUpdateUi(false);
 const who=(SURVNAME||($('me')&&$('me').value)||kept('biruni-me')||'').trim().slice(0,40);
 const recId='cn-'+DEVID+'-'+lst.seq+(a?'':'-0');
 const bodyObj={v:1,dev:DEVID,by:who,seq:lst.seq,mode:rawM,hours:lst.hours||[],a:a,t:now};
 if(lst.veh===1)bodyObj.veh=1;
 if(st.walk===1)bodyObj.walk=1;
 const blob=new Blob(['BCN1'+JSON.stringify(bodyObj)],{type:'application/octet-stream'});
 const meta={id:recId,t:now,cn:1,device_id:DEVID,surveyor:who,by:who,sk:SURVKEY||undefined};
 const it=await put({id:recId,blob:blob,meta:meta,room:ROOM,cn:1,cap:1});   /* the older ones go once this one is kept */
 if(!inMem(recId))for(const x of await all()){if((x.cn||(x.meta&&x.meta.cn))&&x.id.startsWith('cn-'+DEVID+'-')&&x.id!==recId){
  if((typeof DRV==='object'&&DRV.holds&&DRV.holds(x.id))||(typeof acks==='object'&&acks&&acks.has(x.id)))continue;
  await del(x.id)}}
 if(a)tellPos(true);
 flush();if(typeof drivePump==='function')drivePump();
 if(typeof reportHs==='function')reportHs();
 return it}
async function plTake(pl){try{
 if(GPSMODE)return false;
 if(!pl||typeof pl.l!=='string'||typeof pl.ip!=='string'||typeof pl.is!=='string')return false;
 if(new TextEncoder().encode(pl.l).length>8000)return rlBad();
 if(!ROOM)return false;
 const pin=typeof ID==='object'&&ID&&ID.pin?ID.pin:null;if(!pin)return false;
 await ensureSkTag();
 const cur=plGet();
 const text='BRPL1|'+hhex(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(pl.l)));
 if(typeof IDOK!=='function'||!await IDOK(pl.ip,pl.is,text))return rlBad();
 const lst=JSON.parse(pl.l);
 if(!lst||lst.v!==1||typeof lst.seq!=='number'||!Number.isInteger(lst.seq)||lst.seq<1||lst.room!==ROOM)return rlBad();
 if(lst.veh!==undefined&&lst.veh!==1)return rlBad();   /* vehicle flag: signed, 1 or absent */
 if(lst.walk!==undefined&&lst.walk!==1)return rlBad();   /* walk flag: signed, 1 or absent */
 if(cur&&cur.lst&&lst.seq<cur.lst.seq)return rlBad();
 if(lst.seq<sqFloor('pl'))return rlBad();
 if(PL_MODES.indexOf(lst.mode)<0)return rlBad();
 if(!Array.isArray(lst.hours)||lst.hours.length>21)return rlBad();
 for(const h of lst.hours){if(!Array.isArray(h)||h.length!==3||!Number.isInteger(h[0])||!Number.isInteger(h[1])||!Number.isInteger(h[2]))return rlBad();
  if(h[0]<0||h[0]>6||h[1]<0||h[1]>=h[2]||h[2]>1440)return rlBad()}
 if(typeof lst.tz!=='number'||!Number.isInteger(lst.tz)||lst.tz<-840||lst.tz>840)return rlBad();
 if(!lst.per||typeof lst.per!=='object'||Array.isArray(lst.per))return rlBad();
 const pKeys=Object.keys(lst.per);if(pKeys.length>200)return rlBad();
 for(const k of pKeys){if(!/^[0-9a-f]{16}$/.test(k)||PL_MODES.indexOf(lst.per[k])<0)return rlBad()}
 if(lst.jobs!=null){if(typeof lst.jobs!=='object'||Array.isArray(lst.jobs))return rlBad();
  const jKeys=Object.keys(lst.jobs);if(jKeys.length>200)return rlBad();
  for(const k of jKeys){if(!/^[A-Za-z0-9_-]{1,64}$/.test(k)||PL_MODES.indexOf(lst.jobs[k])<0)return rlBad()}}
 const v={l:pl.l,lst:lst};keep('biruni-pl-'+ROOM,JSON.stringify(v));PLS.room=ROOM;PLS.v=v;
 plUpdateUi(true);return true}catch(e){return rlBad()}}
async function buildHs(){if(!ROOM)return null;
 const a=await all(),q=[0,0,0,0];let old=null;
 for(const x of a){if(x.cap)continue;const s=itemSt(x);
  if(s===0)q[0]++;else if(s===1)q[1]++;else if(s===2)q[2]++;else if(s===9)q[3]++;
  if(s<3){const t=+(x.t0||(x.meta&&x.meta.t)||x.at||0);if(t>0&&(old===null||t<old))old=t}}
 const lp=(typeof LAD==='object'&&Array.isArray(LAD._items))?LAD._items.length:0;
 const tm=plMode(),c=consGet(),cs=(c&&c.a)?c.seq:0;
 const who=(SURVNAME||($('me')&&$('me').value)||kept('biruni-me')||'').trim().slice(0,40);
 const h={d:DEVID,n:who,sk:SURVKEY||undefined,q:q,old:old,lp:lp,tm:tm,cs:cs,ps:!persistRefused,t:NOW()};
 if(typeof safeHs==='function'){const ex=await safeHs();if(ex&&typeof ex==='object')Object.assign(h,ex)}
 if(typeof shiftHs==='function')Object.assign(h,shiftHs());
 if(typeof gqHs==='function')Object.assign(h,gqHs());
 return h}
async function reportHs(){if(!HS_CAP||typeof sendHs!=='function')return null;
 try{const h=await buildHs();if(h)await sendHs(h);return h}catch(e){return null}}
/* envelope v2: 0x02 | n | eph(65) | n x [kid(8) | wrap(48)] | iv(12) | ct  (envelope.py; fx: the tests' fixed inputs) */
async function sealFor2(pubs,bytes,fx){
 const eph=fx&&fx.eph||await crypto.subtle.generateKey({name:'ECDH',namedCurve:'P-256'},true,['deriveBits']);
 const er=new Uint8Array(await crypto.subtle.exportKey('raw',eph.publicKey));
 const ck=fx&&fx.ck||crypto.getRandomValues(new Uint8Array(32)),iv=fx&&fx.iv||crypto.getRandomValues(new Uint8Array(12));
 const parts=[new Uint8Array([2,pubs.length]),er],info=new TextEncoder().encode('biruni-seal-2');
 for(const p of pubs){const rr=H64.dec(p);
  const pk=await crypto.subtle.importKey('raw',rr,{name:'ECDH',namedCurve:'P-256'},false,[]);
  const bits=await crypto.subtle.deriveBits({name:'ECDH',public:pk},eph.privateKey,256);
  const hk=await crypto.subtle.importKey('raw',bits,'HKDF',false,['deriveKey']);
  const kek=await crypto.subtle.deriveKey({name:'HKDF',hash:'SHA-256',salt:hcat(er,rr),info:info},hk,
   {name:'AES-GCM',length:256},false,['encrypt']);
  parts.push(await kid8(p),new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv:new Uint8Array(12)},kek,ck)))}
 const head=hcat(...parts),k=await crypto.subtle.importKey('raw',ck,'AES-GCM',false,['encrypt']);
 return hcat(head,iv,new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv:iv,additionalData:head},k,bytes)))}
/* lpos v2: the positions and status inside a ladder envelope are sealed for the office computer(s) only, like photos;
   the outer envelope (team key) keeps routing, order and acks. Only once the computer said it opens them (pe:1). */
async function lposInner(env){if(!PE_CAP||!PCKEY||!env||!Array.isArray(env.b))return env;
 const m=new TextEncoder().encode(JSON.stringify(env.hs?{b:env.b,hs:env.hs}:{b:env.b})),n=new Uint8Array(4);
 new DataView(n.buffer).setUint32(0,m.length);const ps=rlFor('pos');
 const x=ps?await sealFor2(ps,hcat(n,m)):await sealFor(PCKEY,hcat(n,m));
 const o=Object.assign({},env,{v:2,x:H64.enc(x)});delete o.b;delete o.hs;return o}
/* the phone's own device key (the one .bfp files are signed with, drive_page.py) signs what it sends, so the computer can
   tell a member's usual phone from another: dp is the public key, ds the signature of BDK1|id|t|SHA-256 of the bytes */
async function devSigned(meta,img){try{if(typeof dkey!=='function'||!meta||typeof meta.id!=='string'||!crypto.subtle)return meta;
 const k=await dkey();if(!k||!k.kp||!k.pub)return meta;
 const text='BDK1|'+meta.id+'|'+(Number.isInteger(meta.t)?String(meta.t):'')+'|'+hex(await sha(img));
 const sig=await crypto.subtle.sign({name:'ECDSA',hash:'SHA-256'},k.kp.privateKey,enc.encode(text));
 return Object.assign({},meta,{dp:k.pub,ds:b64u.enc(sig)})}catch(e){return meta}}
/* ---- plain items (field_photos/plain.py): the office may choose that photos are sent as normal pictures ----
   DATA | META | TAG(32) | be32(len META) | 'BPL1'. The tag proves the item comes from this office's QR code (and which
   member's); the member's secret code itself is left out. Only a list signed by the office's real pin (from the link,
   not the first signer seen) turns sealing off, and never an older list than the office announced. On the computer's
   own page (no bridge) the page it serves says it, and its ping keeps it up to date. */
const PLAINPA='__PLAINPA__';let PLAIN_LOCAL='__PLAINON__'==='1';
const plBridge=()=>typeof KEYB!=='undefined';
function plainOn(){if(!plBridge())return PLAIN_LOCAL&&/^[A-Za-z0-9_-]{43}$/.test(PLAINPA);
 if(!/^[A-Za-z0-9_-]{43}$/.test(KEYB)||typeof ID!=='object'||!ID||!ID.pin||ID.tofu)return false;
 const v=rlGet();if(!v||v.pn!==ID.pin||v.lst.plain!==1||v.lst.room!==ROOM||v.lst.seq<sqFloor('rl'))return false;
 const off=v.lst.r.find(e=>e.role==='office');return !!(off&&off.p===PCKEY)}
async function hmac32(key,text){const k=await crypto.subtle.importKey('raw',key,{name:'HMAC',hash:'SHA-256'},false,['sign']);
 return new Uint8Array(await crypto.subtle.sign('HMAC',k,new TextEncoder().encode(text)))}
async function plainWrap(meta,data){const d256=async b=>hhex(await crypto.subtle.digest('SHA-256',b));
 const pa=plBridge()?new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('biruni-plain-auth-1:'+KEYB))):H64.dec(PLAINPA);
 const o=Object.assign({},meta),sk=String(o.sk||'');delete o.sk;const m=new TextEncoder().encode(JSON.stringify(o)),n=new Uint8Array(4);
 if(m.length>65536)throw new Error('meta');new DataView(n.buffer).setUint32(0,m.length);
 const tag=await hmac32(await hmac32(pa,'sk|'+sk),'BPL1|'+await d256(data)+'|'+await d256(m));
 return hcat(data,m,tag,n,new Uint8Array([0x42,0x50,0x4c,0x31]))}
/* the last bytes say what a waiting item is: '' sealed (or unknown), 'bin' plain, 'jpg' / 'png' a plain picture */
async function plainKind(b){try{if(!b||b.size<48)return '';
 const h=new Uint8Array(await b.slice(0,8).arrayBuffer()),e=new Uint8Array(await b.slice(b.size-4).arrayBuffer());
 if(h[0]===1||h[0]===2||e[0]!==0x42||e[1]!==0x50||e[2]!==0x4c||e[3]!==0x31)return '';
 if(h[0]===0xff&&h[1]===0xd8&&h[2]===0xff)return 'jpg';
 return [0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a].every((x,i)=>h[i]===x)?'png':'bin'}catch(e){return ''}}
async function sealItem(it){if(it.meta&&it.meta.sealed)return it.blob;   /* already packed for the PC: kept as it is */
 const img=new Uint8Array(await it.blob.arrayBuffer());
 if(plainOn()&&img[0]!==1&&img[0]!==2)return new Blob([await plainWrap(await devSigned(it.meta,img),img)],{type:'application/octet-stream'});
 const m=new TextEncoder().encode(JSON.stringify(await devSigned(it.meta,img))),n=new Uint8Array(4);
 new DataView(n.buffer).setUint32(0,m.length);const ps=rlFor(it.cap?'state':'photo');
 return new Blob([ps?await sealFor2(ps,hcat(n,m,img)):await sealFor(PCKEY,hcat(n,m,img))],{type:'application/octet-stream'})}
/* the link's offer and answer, short enough for a QR code: only what a direct link on one network needs */
function sdpCode(sdp,kind){const g=r=>(sdp.match(r)||[])[1]||'',fp=g(/a=fingerprint:sha-256 ([0-9A-Fa-f:]+)/);
 const c=[...sdp.matchAll(/a=candidate:\S+ 1 udp \d+ (\S+) (\d+) typ host/gi)].map(x=>x[1]+'_'+x[2]).filter(x=>!x.includes(':')).slice(0,4);
 return 'B1'+kind+'|'+g(/a=ice-ufrag:(\S+)/)+'|'+g(/a=ice-pwd:(\S+)/)+'|'+H64.enc(Uint8Array.from(fp.split(':'),h=>parseInt(h,16)))+'|'+c.join(',')}
function codeSdp(code){const p=String(code||'').split('|');if(p.length!==5||!/^B1[oa]$/.test(p[0])||!p[1]||!p[2])return null;
 let fp;try{fp=[...H64.dec(p[3])].map(b=>b.toString(16).padStart(2,'0').toUpperCase()).join(':')}catch(e){return null}
 const offer=p[0]==='B1o';
 let s='v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\na=group:BUNDLE 0\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n'+
  'c=IN IP4 0.0.0.0\r\na=ice-ufrag:'+p[1]+'\r\na=ice-pwd:'+p[2]+'\r\na=fingerprint:sha-256 '+fp+'\r\na=setup:'+(offer?'actpass':'active')+
  '\r\na=mid:0\r\na=sctp-port:5000\r\na=max-message-size:262144\r\n';
 (p[4]?p[4].split(','):[]).forEach((c,i)=>{const j=c.lastIndexOf('_');if(j>0)s+='a=candidate:'+(i+1)+' 1 udp '+(2122260223-i)+' '+
  c.slice(0,j)+' '+c.slice(j+1)+' typ host generation 0\r\n'});
 return {type:offer?'offer':'answer',sdp:s+'a=end-of-candidates\r\n'}}
/*QR{*/
/* QR codes drawn on the phone itself (byte mode, error correction M, versions 1-20): no library, no internet */
const QRM=(()=>{
 const ECC=[0,10,16,26,18,24,16,18,22,22,26,30,22,22,24,24,28,28,26,26,26],BLK=[0,1,1,1,2,2,4,4,4,5,5,5,8,9,9,10,10,11,13,14,16];
 const raw=v=>{let r=(16*v+128)*v+64;if(v>=2){const n=Math.floor(v/7)+2;r-=(25*n-10)*n-55;if(v>=7)r-=36}return r};
 const dataCw=v=>Math.floor(raw(v)/8)-ECC[v]*BLK[v];
 const mul=(x,y)=>{let z=0;for(let i=7;i>=0;i--){z=((z<<1)^((z>>>7)*0x11D))&255;z^=((y>>>i)&1)*x}return z};
 function rsDiv(d){const r=new Array(d).fill(0);r[d-1]=1;let root=1;
  for(let i=0;i<d;i++){for(let j=0;j<d;j++){r[j]=mul(r[j],root);if(j+1<d)r[j]^=r[j+1]}root=mul(root,2)}return r}
 function rsRem(data,div){const r=new Array(div.length).fill(0);
  for(const b of data){const f=b^r.shift();r.push(0);div.forEach((c,i)=>{r[i]^=mul(c,f)})}return r}
 function align(v){if(v===1)return [];const n=Math.floor(v/7)+2,step=Math.ceil((v*4+4)/(n*2-2))*2,out=[6];
  for(let p=v*4+10;out.length<n;p-=step)out.splice(1,0,p);return out}
 const MASK=[(x,y)=>(x+y)%2===0,(x,y)=>y%2===0,(x,y)=>x%3===0,(x,y)=>(x+y)%3===0,(x,y)=>(Math.floor(x/3)+Math.floor(y/2))%2===0,
  (x,y)=>x*y%2+x*y%3===0,(x,y)=>(x*y%2+x*y%3)%2===0,(x,y)=>((x+y)%2+x*y%3)%2===0];
 function penalty(m,n){let p=0;
  for(let a=0;a<2;a++)for(let i=0;i<n;i++){let run=1;for(let j=1;j<=n;j++){
   const same=j<n&&(a?m[j][i]===m[j-1][i]:m[i][j]===m[i][j-1]);if(same)run++;else{if(run>=5)p+=run-2;run=1}}}
  for(let y=0;y<n-1;y++)for(let x=0;x<n-1;x++){const c=m[y][x];if(c===m[y][x+1]&&c===m[y+1][x]&&c===m[y+1][x+1])p+=3}
  let dark=0;m.forEach(r=>r.forEach(c=>{dark+=c?1:0}));return p+Math.max(0,Math.ceil(Math.abs(dark*20-n*n*10)/(n*n))-1)*10}
 return (text,force)=>{const bytes=[...new TextEncoder().encode(text)];let v=1;
  for(;v<=20;v++)if(4+(v<10?8:16)+bytes.length*8<=dataCw(v)*8)break;
  if(v>20)throw new Error('too long for a code');
  const bits=[],put=(val,n)=>{for(let i=n-1;i>=0;i--)bits.push((val>>>i)&1)};
  put(4,4);put(bytes.length,v<10?8:16);bytes.forEach(b=>put(b,8));
  const cap=dataCw(v)*8;put(0,Math.min(4,cap-bits.length));put(0,(8-bits.length%8)%8);
  for(let p=0xEC;bits.length<cap;p^=0xEC^0x11)put(p,8);
  const data=[];for(let i=0;i<bits.length;i+=8){let b=0;for(let j=0;j<8;j++)b=(b<<1)|bits[i+j];data.push(b)}
  const nb=BLK[v],ec=ECC[v],rawCw=Math.floor(raw(v)/8),nShort=nb-rawCw%nb,shortLen=Math.floor(rawCw/nb),div=rsDiv(ec),blocks=[];
  for(let i=0,k=0;i<nb;i++){const dat=data.slice(k,k+shortLen-ec+(i<nShort?0:1));k+=dat.length;const e=rsRem(dat,div);
   if(i<nShort)dat.push(0);blocks.push(dat.concat(e))}
  const cw=[];for(let i=0;i<blocks[0].length;i++)blocks.forEach((b,j)=>{if(i!==shortLen-ec||j>=nShort)cw.push(b[i])});
  const n=v*4+17,m=[...Array(n)].map(()=>new Array(n).fill(false)),fn=[...Array(n)].map(()=>new Array(n).fill(false));
  const set=(x,y,d)=>{m[y][x]=d;fn[y][x]=true};
  for(let i=0;i<n;i++){set(6,i,i%2===0);set(i,6,i%2===0)}
  const finder=(x,y)=>{for(let dy=-4;dy<=4;dy++)for(let dx=-4;dx<=4;dx++){const d=Math.max(Math.abs(dx),Math.abs(dy)),xx=x+dx,yy=y+dy;
   if(xx>=0&&xx<n&&yy>=0&&yy<n)set(xx,yy,d!==2&&d!==4)}};
  finder(3,3);finder(n-4,3);finder(3,n-4);
  const al=align(v),last=al.length-1;
  al.forEach((a,i)=>al.forEach((b,j)=>{if((i===0&&j===0)||(i===0&&j===last)||(i===last&&j===0))return;
   for(let dy=-2;dy<=2;dy++)for(let dx=-2;dx<=2;dx++)set(a+dx,b+dy,Math.max(Math.abs(dx),Math.abs(dy))!==1)}));
  const format=mask=>{const d=mask;let r=d;for(let i=0;i<10;i++)r=(r<<1)^((r>>>9)*0x537);
   const f=((d<<10)|r)^0x5412,g=i=>((f>>>i)&1)===1;
   for(let i=0;i<=5;i++)set(8,i,g(i));set(8,7,g(6));set(8,8,g(7));set(7,8,g(8));for(let i=9;i<15;i++)set(14-i,8,g(i));
   for(let i=0;i<8;i++)set(n-1-i,8,g(i));for(let i=8;i<15;i++)set(8,n-15+i,g(i));set(8,n-8,true)};
  format(0);
  if(v>=7){let r=v;for(let i=0;i<12;i++)r=(r<<1)^((r>>>11)*0x1F25);const f=(v<<12)|r;
   for(let i=0;i<18;i++){const d=((f>>>i)&1)===1,a=n-11+i%3,c=Math.floor(i/3);set(a,c,d);set(c,a,d)}}
  let i=0;for(let right=n-1;right>=1;right-=2){if(right===6)right=5;
   for(let vert=0;vert<n;vert++)for(let j=0;j<2;j++){const x=right-j,y=((right+1)&2)===0?n-1-vert:vert;
    if(!fn[y][x]&&i<cw.length*8){m[y][x]=((cw[i>>>3]>>>(7-(i&7)))&1)===1;i++}}}
  const apply=k=>{for(let y=0;y<n;y++)for(let x=0;x<n;x++)if(!fn[y][x]&&MASK[k](x,y))m[y][x]=!m[y][x]};
  let best=force;
  if(best==null){let low=Infinity;for(let k=0;k<8;k++){apply(k);format(k);const p=penalty(m,n);if(p<low){low=p;best=k}apply(k)}}
  apply(best);format(best);return m}})();
/*}QR*/
function drawQr(c,text){const m=QRM(text),n=m.length,q=4,s=Math.max(2,Math.floor(640/(n+2*q)));
 c.width=c.height=(n+2*q)*s;const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.fillStyle='#000';
 m.forEach((r,y)=>r.forEach((d,x)=>{if(d)g.fillRect((x+q)*s,(y+q)*s,s,s)}))}
let HAND=null;   /* {role,pc,ch,stream,timer,onRead,deadline,done,n,got} */
function handText(s){$('handStep').textContent=s}
function handOpen(){$('handSheet').classList.remove('hide');$('handQr').classList.add('hide');$('handScan').classList.add('hide')}
async function handCamera(){if(window.HAND_TEST)return true;
 const can=typeof scanCan==='function'?await scanCan():(('BarcodeDetector' in window)&&!!navigator.mediaDevices);
 if(!can)return false;
 /* the camera also lets the link use the phone's own address on the hotspot (not a hidden .local name) */
 try{HAND.stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}});return true}catch(e){return false}}
async function handScan(onRead){const h=HAND;h.onRead=onRead;if(window.HAND_TEST||!h.stream)return;
 $('handScan').classList.remove('hide');const v=$('handVideo');v.srcObject=h.stream;try{await v.play()}catch(e){}
 if(typeof scanStart==='function'){try{await scanStart(v,['qr_code'],val=>handRead(val),h.stream)}catch(e){}return}
 const det=new BarcodeDetector({formats:['qr_code']});clearInterval(h.timer);
 h.timer=setInterval(async()=>{try{const c=await det.detect(v);if(c.length)handRead(c[0].rawValue)}catch(e){}},300)}
async function handRead(text){const h=HAND;if(!h||!h.onRead||h.reading)return false;h.reading=true;let ok=false;
 try{ok=await h.onRead(String(text||''))}catch(e){}h.reading=false;
 if(ok){h.onRead=null;clearInterval(h.timer);if(typeof scanStop==='function')scanStop(true);$('handScan').classList.add('hide')}
 else if(!h.warned){h.warned=true;toast(T.handBad)}return ok}
function handShow(code){window._handCode=code;const c=$('handQr');drawQr(c,code);c.classList.remove('hide')}
function handClose(){const h=HAND;HAND=null;if(!h)return;if(typeof scanStop==='function')scanStop();
 clearInterval(h.timer);clearTimeout(h.deadline);
 if(h.stream)h.stream.getTracks().forEach(t=>t.stop());try{if(h.pc)h.pc.close()}catch(e){}$('handSheet').classList.add('hide')}
function handFail(){if(HAND&&!HAND.done){HAND.done=true;handClose();toast(T.handFail)}}
function handGathered(pc){return new Promise(r=>{if(pc.iceGatheringState==='complete')return r();const t=setTimeout(r,2500);
 pc.addEventListener('icegatheringstatechange',()=>{if(pc.iceGatheringState==='complete'){clearTimeout(t);r()}})})}
async function handGive(){if(HAND)return;const items=await all();
 if(!items.length){toast(T.handNone);return}
 if(items.some(it=>!(it.meta&&it.meta.sealed))&&!PCKEY){toast(T.handNoKey);return}
 const h=HAND={role:'give',got:new Set(),n:0};handOpen();handText(T.handWait);
 if(!await handCamera()){handClose();toast(T.handNoScan);return}
 if(HAND!==h)return;h.pc=new RTCPeerConnection({iceServers:[]});
 const ch=h.ch=h.pc.createDataChannel('hand',{ordered:true});ch.binaryType='arraybuffer';
 ch.onopen=()=>{$('handQr').classList.add('hide');handSend(h,ch)};
 ch.onmessage=e=>{if(typeof e.data!=='string')return;let m;try{m=JSON.parse(e.data)}catch(x){return}if(m.t==='got')h.got.add(m.id)};
 ch.onclose=()=>{if(HAND===h&&!h.done)handFail()};
 await h.pc.setLocalDescription(await h.pc.createOffer());await handGathered(h.pc);if(HAND!==h)return;
 handShow(sdpCode(h.pc.localDescription.sdp,'o'));handText(T.handGive1);h.deadline=setTimeout(handFail,180000);
 handScan(async text=>{const d=codeSdp(text);if(!d||d.type!=='answer')return false;
  await h.pc.setRemoteDescription(d);handText(T.handLinking);return true})}
async function handSend(h,ch){const items=(await all()).filter(it=>it.meta&&(it.meta.sealed||PCKEY));
 const say=()=>handText(T.handSending.replace('{n}',h.n).replace('{k}',items.length));say();
 try{for(const it of items){const buf=new Uint8Array(await (await sealItem(it)).arrayBuffer());
   ch.send(JSON.stringify({t:'item',id:it.id,at:it.meta.t||Date.now(),size:buf.length}));
   for(let o=0;o<buf.length;o+=16384){while(ch.bufferedAmount>1048576){if(ch.readyState!=='open')throw new Error('closed');
     await sleepH(25)}ch.send(buf.slice(o,o+16384))}
   ch.send(JSON.stringify({t:'end',id:it.id}));const t0=Date.now();
   while(!h.got.has(it.id)){if(ch.readyState!=='open'||Date.now()-t0>60000)throw new Error('lost');await sleepH(30)}
   h.n++;say()}
  ch.send(JSON.stringify({t:'done'}));h.done=true;await sleepH(400);handClose();toast(T.handGave.replace('{n}',h.n))}
 catch(e){h.done=true;handClose();toast(h.n?T.handGave.replace('{n}',h.n):T.handFail)}}
async function handTake(){if(HAND)return;const h=HAND={role:'take',n:0};handOpen();handText(T.handWait);
 if(!await handCamera()){handClose();toast(T.handNoScan);return}
 if(HAND!==h)return;handText(T.handTake1);
 handScan(async text=>{const d=codeSdp(text);if(!d||d.type!=='offer')return false;
  h.pc=new RTCPeerConnection({iceServers:[]});h.pc.ondatachannel=e=>handReceive(h,e.channel);
  await h.pc.setRemoteDescription(d);await h.pc.setLocalDescription(await h.pc.createAnswer());await handGathered(h.pc);
  if(HAND!==h)return true;handShow(sdpCode(h.pc.localDescription.sdp,'a'));handText(T.handTake2);
  h.deadline=setTimeout(handFail,180000);return true})}
function handReceive(h,ch){ch.binaryType='arraybuffer';let cur=null,q=Promise.resolve();
 const said=()=>handText(T.handTaking.replace('{n}',h.n));
 ch.onopen=()=>{$('handQr').classList.add('hide');said()};
 ch.onmessage=e=>{const d=e.data;q=q.then(async()=>{
  if(typeof d!=='string'){if(cur){cur.parts.push(d);cur.got+=d.byteLength;if(cur.got>cur.size)cur=null}return}
  let m;try{m=JSON.parse(d)}catch(x){return}
  if(m.t==='item'&&m.id&&+m.size>0&&+m.size<=41943040)cur={id:String(m.id).replace(/[^A-Za-z0-9-]/g,'').slice(0,80),
   at:+m.at||Date.now(),size:+m.size,parts:[],got:0};
  else if(m.t==='end'&&cur&&m.id&&cur.id===String(m.id).replace(/[^A-Za-z0-9-]/g,'').slice(0,80)){const c=cur;cur=null;
   if(c.got!==c.size)return;
   if((await all()).some(x=>x.id===c.id)){if(inMem(c.id))return}
   else if(!(await putItem({id:c.id,blob:new Blob(c.parts,{type:'application/octet-stream'}),
    meta:{id:c.id,sealed:1,t:c.at},room:ROOM,carried:true})).ok)return;   /* not in the storage: the teammate is not told "got" */
   h.n++;said();ch.send(JSON.stringify({t:'got',id:m.id}))}
  else if(m.t==='done'){h.done=true;await sleepH(300);handClose();toast(T.handTook.replace('{n}',h.n));count();flush()}}).catch(()=>{})};
 ch.onclose=()=>{if(HAND===h&&!h.done){h.done=true;handClose();toast(h.n?T.handTook.replace('{n}',h.n):T.handFail);count()}}}
/*}HAND*/
/*CAP{*/
var CAP=null,CAPJOB='',CAPSEL=null,CAPSHEET=null,CAPTM=0,CAPLASTFIX=null,CAPST=null,CAPPAGE=0;
function capRand(n){const a='abcdefghijklmnopqrstuvwxyz0123456789',r=crypto.getRandomValues(new Uint8Array(n));
 let s='';for(let i=0;i<n;i++)s+=a[r[i]%36];return s}
function capEl(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e}
function capJobObj(){return CAP&&Array.isArray(CAP.jobs)&&CAP.jobs.find(j=>j&&j.id===CAPJOB&&j.st!=='closed')||null}
function capSchema(){const j=capJobObj();return j&&CAP&&CAP.schemas&&CAP.schemas[j.s]||null}
function capStateKey(jid){return 'biruni-job-'+ROOM+'-'+jid}
function capWho(){return (SURVNAME||$('me').value||kept('biruni-me')||'').trim().slice(0,40)}
function capLoadState(jid,sref){if(!jid)return null;
 try{const st=JSON.parse(kept(capStateKey(jid))||'null');
  if(st&&st.job===jid&&typeof st.inst==='object')return st}catch(e){}
 return {v:1,job:jid,dev:DEVID,by:capWho(),rev:0,t:Date.now(),s:sref||'',inst:{},ans:{},note:{},ph:{},skip:{},closed:null}}
const capSaveLocal=()=>{if(CAPST&&CAPJOB)keep(capStateKey(CAPJOB),JSON.stringify(CAPST))};
function capTouch(){if(!CAPST)return;CAPST.rev=(+CAPST.rev||0)+1;CAPST.t=Date.now();CAPST.by=capWho();
 capSaveLocal();clearTimeout(CAPTM);CAPTM=setTimeout(capSnap,3000)}
/* a photo belongs to its item from the moment it is kept (or the office has it), not from the tap */
const CAPLATE=new Map();
function capPhoto(b,id){if(!CAPST||CAPST.job!==b.j)return;const arr=CAPST.ph[b.k]||(CAPST.ph[b.k]=[]);
 if(!arr.includes(id))arr.push(id);capTouch();capDraw()}
function capKept(id){const b=CAPLATE.get(id);if(b){CAPLATE.delete(id);capPhoto(b,id)}}
async function capSnap(){clearTimeout(CAPTM);CAPTM=0;if(!CAPST||!CAPJOB)return null;
 const jid=CAPJOB,rev=+CAPST.rev||1,now=Date.now(),id='js'+rev.toString(36)+'-'+capRand(9);
 const snap=Object.assign({},CAPST,{dev:DEVID,rev:rev,t:CAPST.t||now});
 const blob=new Blob(['BCS1'+JSON.stringify(snap)],{type:'application/octet-stream'});
 const meta={id:id,t:now,cs:{j:jid,rev:rev},device_id:DEVID,surveyor:snap.by||'',by:snap.by||'',sk:SURVKEY||undefined};
 const it=await put({id:id,blob:blob,meta:meta,room:ROOM,cap:1,csj:jid});   /* the older states go once this one is kept */
 if(!inMem(id))for(const x of await all()){if(x.id!==id&&x.cap&&(x.csj===jid||(x.meta&&x.meta.cs&&x.meta.cs.j===jid))){
  if((typeof DRV==='object'&&DRV.holds&&DRV.holds(x.id))||(typeof acks==='object'&&acks&&acks.has(x.id)))continue;
  await del(x.id)}}
 flush();if(typeof drivePump==='function')drivePump();if(typeof mbPump==='function')mbPump();return it}
function capFallbackFix(){const j=capJobObj();if(!j)return null;
 if(CAPLASTFIX&&CAPLASTFIX.j===j.id)return {lat:CAPLASTFIX.lat,lon:CAPLASTFIX.lon,acc:CAPLASTFIX.acc||999,alt:null,heading:null,t:Date.now()};
 const l=j.loc;return Array.isArray(l)&&l.length===2&&isFinite(l[0])&&isFinite(l[1])?{lat:+l[1],lon:+l[0],acc:999,alt:null,heading:null,t:Date.now()}:null}
function capSyncShutter(){const sf=shotFix(),blk=(typeof iosBlocked!=='undefined'&&iosBlocked)||(typeof quotaStopped!=='undefined'&&quotaStopped);
 $('shot').disabled=!sf||blk;$('shotHint').textContent=quotaStopped?stopHint():sf?T.shoot:ntWaitText()}
/* text presets: the sources come from capture.TEXT_PATTERNS (generated by the server), so the phone and the PC agree */
const CAP_PATS=__CAP_PATS__,CAP_RX={};
function capPatOk(preset,text){const src=CAP_PATS[preset];if(!src)return true;
 let rx=CAP_RX[preset];if(!rx){try{rx=CAP_RX[preset]=new RegExp(src,'u')}catch(e){return true}}
 let t=String(text).trim().replace(/[٠-٩]/g,d=>d.charCodeAt(0)-1632).replace(/[۰-۹]/g,d=>d.charCodeAt(0)-1776);
 if(['digits','phone_eg','phone_sa','nid_eg','nid_sa'].includes(preset))t=t.replace(/[\s\-]/g,'');
 return rx.test(t)}
function capPatName(preset){const m={digits:['patDigits','digits only'],phone_eg:['patPhoneEg','an Egyptian mobile number'],
  phone_sa:['patPhoneSa','a Saudi mobile number'],nid_eg:['patNidEg','a 14-digit Egyptian national ID number'],
  nid_sa:['patNidSa','a 10-digit Saudi national ID or residency number'],email:['patEmail','a valid email address'],
  plate:['patPlate','a plate number (3 to 12 letters or digits)']}[preset];return m?(T[m[0]]||m[1]):''}
/* conditions (capture.cond_ok): same rules, same order of tests, so the phone and the PC show the same items */
function capNum(v){if(v==null||typeof v==='boolean')return null;
 if(typeof v==='number')return isFinite(v)?v:null;
 if(typeof v==='string'&&/^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$/.test(v)){const n=Number(v);return isFinite(n)?n:null}
 return null}
function capItemsOf(a){if(Array.isArray(a))return a.map(x=>String(x).trim());
 if(typeof a==='string'&&a.indexOf(';')>=0)return a.split(';').map(x=>x.trim()).filter(Boolean);return null}
function capSame(a,v){if(Array.isArray(a))return a.some(x=>capSame(x,v));
 if(typeof a==='boolean'||typeof v==='boolean')return typeof a==='boolean'&&typeof v==='boolean'&&a===v;
 if(typeof a==='number'&&typeof v==='number')return a===v;
 if(typeof a==='string'&&typeof v==='string')return a===v||(capItemsOf(a)||[]).includes(v);
 if(typeof a==='number'&&typeof v==='string'){const n=capNum(v);return n!==null&&n===a}
 return false}
function capOrder(a,v){if(typeof a==='boolean'||typeof v==='boolean')return null;
 const cmp=(x,y)=>(x>y)-(x<y);
 if(typeof a==='number'&&typeof v==='number')return cmp(a,v);
 const D=/^\d{4}-\d{2}-\d{2}$/,H=/^(?:[01]\d|2[0-3]):[0-5]\d$/;
 if(typeof a==='string'&&typeof v==='string'&&((D.test(a)&&D.test(v))||(H.test(a)&&H.test(v))))return cmp(a,v);
 if(typeof a==='string'&&typeof v==='number'){const n=capNum(a);return n===null?null:cmp(n,v)}
 return null}
function capClauseOk(c,a){const op=c.op,v=c.v,empty=a==null||a===''||(Array.isArray(a)&&!a.length);
 if(op==='set')return !empty;if(op==='unset')return empty;
 if(empty)return op==='ne';
 if(op==='eq')return capSame(a,v);if(op==='ne')return !capSame(a,v);
 if(op==='in'){const vs=Array.isArray(v)?v:[];return vs.some(x=>capSame(a,x))||(capItemsOf(a)||[]).some(i=>vs.some(x=>capSame(i,x)))}
 const o=capOrder(a,v);if(o===null)return false;
 return op==='gt'?o>0:op==='ge'?o>=0:op==='lt'?o<0:op==='le'?o<=0:false}
function capCondOk(cond,look){if(!cond||typeof cond!=='object'||!Array.isArray(cond.c)||!cond.c.length)return true;
 try{const res=cond.c.map(c=>capClauseOk(c,look(c.q)));return cond.mode==='any'?res.some(Boolean):res.every(Boolean)}catch(e){return true}}
const CAPHC=new WeakMap(),CAPREFS=new WeakMap();
function capHasCond(s){if(!s||typeof s!=='object')return false;if(CAPHC.has(s))return CAPHC.get(s);
 const walk=ns=>(ns||[]).some(n=>n&&(n.if||(n.q||[]).some(q=>q&&q.if)||walk(n.nodes)));
 const r=(s.job||[]).some(q=>q&&q.if)||walk(s.nodes);CAPHC.set(s,r);return r}
/* the question names some condition looks at: an answer to one of them can show or hide items */
function capCondRefs(s){if(!s||typeof s!=='object')return new Set();if(CAPREFS.has(s))return CAPREFS.get(s);
 const r=new Set(),add=c=>{if(c&&Array.isArray(c.c))c.c.forEach(x=>{if(x&&x.q)r.add(x.q)})},
  walk=ns=>(ns||[]).forEach(n=>{if(!n)return;add(n.if);(n.q||[]).forEach(q=>q&&add(q.if));walk(n.nodes)});
 (s.job||[]).forEach(q=>q&&add(q.if));walk(s.nodes);CAPREFS.set(s,r);return r}
/* the questions of one form that the conditions hide, from the raw answers in vmap and the answers of the ancestors */
function capHiddenQ(qs,vmap,ctx){const hid=new Set();if(!qs||!qs.some(q=>q&&q.if))return hid;
 const own=new Set(qs.map(q=>q.name)),typed={},cx=ctx||[],
  look=n=>{if(own.has(n))return typed[n];for(let i=cx.length-1;i>=0;i--)if(n in cx[i])return cx[i][n];return undefined};
 for(const q of qs){if(q.if&&!capCondOk(q.if,look)){hid.add(q.name);continue}
  if(q.type==='info')continue;const raw=vmap[q.name];if(raw==null)continue;
  const cv=capCleanVal(q,raw);if(cv!==undefined)typed[q.name]=cv}
 return hid}
function capCleanVal(q,val){if(val==null||val===''||(Array.isArray(val)&&!val.length))return undefined;
 const t=q.type;
 if(t==='info')return undefined;
 if(t==='longtext'){const s=String(val).trim().slice(0,2000);return s||undefined}
 if(t==='time'){const s=String(val).trim().slice(0,5);return /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(s)?s:undefined}
 if(t==='text'){const s=String(val).trim().slice(0,250);return s||undefined}
 if(t==='barcode'){const s=String(val).replace(/[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,' ').trim().slice(0,250);return s||undefined}
 if(t==='number'||t==='integer'){if(typeof val==='boolean')return undefined;
  const raw=typeof val==='number'?String(val):digits(val),n=Number(raw);
  if(!raw||!isFinite(n)||(t==='integer'&&!Number.isInteger(n))||(q.min!=null&&n<q.min)||(q.max!=null&&n>q.max))return undefined;
  return t==='integer'?Math.trunc(n):n}
 if(t==='choice'){const s=String(val).trim().slice(0,60);return s||undefined}
 if(t==='multi'){const s=(Array.isArray(val)?val:[val]).map(x=>String(x??'').trim().slice(0,60)).filter(Boolean).join('; ').slice(0,500);
  return s||undefined}
 if(t==='yesno')return typeof val==='boolean'?val:undefined;
 if(t==='date'){const s=String(val).trim().slice(0,10);if(!/^\d{4}-\d{2}-\d{2}$/.test(s))return undefined;
  const [y,m,d]=s.split('-').map(Number),dt=new Date(Date.UTC(y,m-1,d));
  return dt.getUTCFullYear()===y&&dt.getUTCMonth()===m-1&&dt.getUTCDate()===d?s:undefined}
 return val}
function capQAnswered(q,qv){if(!qv||!(q.name in qv))return false;const r=qv[q.name];return capCleanVal(q,Array.isArray(r)?r[0]:r)!==undefined}
function capInstTitle(node,k,ansMap,order){const qv=(ansMap&&ansMap[k])||{};
 for(const q of node.q||[])if(q.title){const r=qv[q.name],v=Array.isArray(r)?r[0]:r;if(v!=null&&v!=='')return String(v)}
 return node.label+' '+order}
function capTree(schema,state,records){const s=schema||{nodes:[]},st=state||{},jobId=st.job||'',inst={},rawInst=st.inst||{};
 for(const iid of Object.keys(rawInst))inst[iid]=Object.assign({},rawInst[iid]);
 for(const r of records||[]){const c=r&&r.cap;if(!c||!c.j||(jobId&&c.j!==jobId))continue;
  let p='';for(const e of c.ch||[])if(Array.isArray(e)&&e.length>=3){const [nid,iid,ord]=e;if(!inst[iid])inst[iid]={n:nid,p:p,o:ord,t:0,del:0};p=iid}}
 const ansMap=st.ans||{},noteMap=st.note||{},phMap=st.ph||{},skipMap=st.skip||{},recBySlot={},extraRecs=[];
 for(const r of records||[]){if(!r||!r.id||!r.cap||!r.cap.j||!r.cap.k||(jobId&&r.cap.j!==jobId))continue;
  if(r.cap.k==='*')extraRecs.push(r);else(recBySlot[r.cap.k]||(recBySlot[r.cap.k]=[])).push(r)}
 const skipOf=(k,inh)=>{if(inh)return inh;const p=skipMap[k],txt=String((Array.isArray(p)?p[0]:p)||'').trim();return txt.length>=3?txt:''};
 const useCond=capHasCond(s),hiddenNids=new Set(),shownKeys=new Set(),subIds=n=>{const ids=[n.id];for(const c of n.nodes||[])ids.push(...subIds(c));return ids};
 function evalSlot(node,iid,pathParts,chain,inhSkip,order,ctx){
  const nid=node.id,k=iid+':'+nid,req=node.req!==false,ownSkip=skipOf(k,''),skipReason=inhSkip||ownSkip,skipped=!!skipReason;
  shownKeys.add(k);
  const ph=node.photos||[0,0],pmin=ph[0]||0,pmax=ph[1]||0,sRecs=recBySlot[k]||[];
  const allPids=[];for(const pid of sRecs.map(r=>r.id).concat(Array.isArray(phMap[k])?phMap[k]:[]))if(pid&&!allPids.includes(pid))allPids.push(pid);
  const qAll=node.q||[],qVals=ansMap[k]||{},ansOut={},missingQ=[],hiddenQ=[],hiddenAns={},typed={};let qDefs=qAll;
  if(useCond){const own=new Set(qAll.map(q=>q.name)),
    look=n=>{if(own.has(n))return typed[n];for(let i=ctx.length-1;i>=0;i--)if(n in ctx[i])return ctx[i][n];return undefined};
   qDefs=[];
   for(const q of qAll){const answered=capQAnswered(q,qVals);
    if(q.if&&!capCondOk(q.if,look)){hiddenQ.push(q.name);if(answered){const rv=qVals[q.name];hiddenAns[q.name]=Array.isArray(rv)?rv[0]:rv}continue}
    qDefs.push(q);if(answered){const rv=qVals[q.name];typed[q.name]=capCleanVal(q,Array.isArray(rv)?rv[0]:rv)}}}
  for(const q of qDefs){if(capQAnswered(q,qVals)){const rv=qVals[q.name];ansOut[q.name]=Array.isArray(rv)?rv[0]:rv}else if(q.req)missingQ.push(q.name)}
  const np=noteMap[k],noteTxt=String((Array.isArray(np)?np[0]:np)||'');
  const children=(node.nodes||[]).map(ch=>evalNode(ch,iid,pathParts,chain,skipReason,useCond?ctx.concat([typed]):ctx)).filter(c=>c!==null);
  const ownOk=allPids.length>=pmin&&!missingQ.length,chOk=children.every(c=>c.done||c.skipped||!c.req);
  const item={kind:order!=null?'instance':'node',id:nid,iid:iid,order:order!=null?order:null,k:k,
   label:pathParts[pathParts.length-1],path:pathParts.slice(),path_label:pathParts.join(' › '),
   ch:chain.slice(),req:req,photos:[pmin,pmax],photo_count:allPids.length,photo_ids:allPids,
   q:qDefs,answers:ansOut,missing_q:missingQ,note:noteTxt,own_skip:ownSkip,skip:skipReason,
   skipped:skipped,own_done:ownOk,done:ownOk&&chOk,children:children,node:node,ctx:ctx,qAll:qAll};
  if(hiddenQ.length)item.hidden_q=hiddenQ;if(Object.keys(hiddenAns).length)item.hidden_answers=hiddenAns;return item}
 function evalNode(node,pIid,pPath,pChain,inhSkip,ctx){
  const nid=node.id,rep=node.repeat;ctx=ctx||[];
  if(node.if){const look=n=>{for(let i=ctx.length-1;i>=0;i--)if(n in ctx[i])return ctx[i][n];return undefined};
   if(!capCondOk(node.if,look)){for(const x of subIds(node))hiddenNids.add(x);return null}}
  if(!rep)return evalSlot(node,pIid,pPath.concat([node.label]),pChain,inhSkip,null,ctx);
  const k=pIid+':'+nid,req=node.req!==false,ownSkip=skipOf(k,''),skipReason=inhSkip||ownSkip,skipped=!!skipReason,rmin=rep.min||0,rmax=rep.max||1;
  const live=Object.keys(inst).filter(iid=>{const inf=inst[iid];return inf&&inf.n===nid&&(inf.p||'')===pIid&&!inf.del})
   .map(iid=>[iid,inst[iid]]).sort((a,b)=>((a[1].o||1)-(b[1].o||1))||(a[0]<b[0]?-1:a[0]>b[0]?1:0));
  const instances=live.map(([iid,inf],idx)=>{const ord=inf.o||(idx+1),ttl=capInstTitle(node,iid+':'+nid,ansMap,ord);
   return evalSlot(node,iid,pPath.concat([ttl]),pChain.concat([[nid,iid,ord]]),skipReason,ord,ctx)});
  const countOk=instances.length>=rmin,instOk=instances.every(it=>it.done||it.skipped);
  return {kind:'repeat',id:nid,iid:pIid,k:k,label:node.label,path:pPath.concat([node.label]),
   path_label:pPath.concat([node.label]).join(' › '),ch:pChain.slice(),req:req,
   repeat:{min:rmin,max:rmax},instance_count:instances.length,instances:instances,
   own_skip:ownSkip,skip:skipReason,skipped:skipped,count_ok:countOk,done:countOk&&instOk,node:node}}
 const roots=(s.nodes||[]).map(n=>evalNode(n,'',[],[],'',[])).filter(r=>r!==null),extraIds=[];
 let extraPh=Array.isArray(phMap['*'])?phMap['*'].slice():[];
 if(hiddenNids.size){/* photos taken before an item became hidden stay as extra photos, never lost */
  const hid=hk=>!shownKeys.has(hk)&&hiddenNids.has(hk.slice(hk.indexOf(':')+1));
  for(const hk of Object.keys(recBySlot))if(hid(hk))extraRecs.push(...recBySlot[hk]);
  for(const hk of Object.keys(phMap))if(hk!=='*'&&hid(hk)&&Array.isArray(phMap[hk]))extraPh.push(...phMap[hk])}
 for(const pid of extraRecs.map(r=>r.id).concat(extraPh))if(pid&&!extraIds.includes(pid))extraIds.push(pid);
 const res={schema:s,job:jobId,roots:roots,extra_photo_ids:extraIds};
 if(hiddenNids.size)res.hidden=[...hiddenNids].sort();return res}
function capMissing(schemaOrTree,state,records){
 const t=(schemaOrTree&&Array.isArray(schemaOrTree.roots))?schemaOrTree:capTree(schemaOrTree,state,records),out=[];
 function walkSlot(it){if(!it.req||it.skipped)return;
  const needPh=Math.max(0,it.photos[0]-it.photo_count);
  if(needPh>0||it.missing_q.length)out.push({k:it.k,id:it.id,iid:it.iid,path_label:it.path_label,reason:'slot',need_photos:needPh,missing_q:it.missing_q.slice()});
  for(const ch of it.children||[])walk(ch)}
 function walk(it){if(!it.req||it.skipped)return;
  if(it.kind==='repeat'){const rmin=it.repeat.min;
   if(it.instance_count<rmin)out.push({k:it.k,id:it.id,iid:it.iid,path_label:it.path_label,reason:'repeat_min',have:it.instance_count,min:rmin});
   for(const sub of it.instances)walkSlot(sub)}
  else walkSlot(it)}
 for(const r of t.roots)walk(r);return out}
const capLive=(nid,pIid)=>Object.keys(CAPST.inst).filter(iid=>{const inf=CAPST.inst[iid];return inf&&inf.n===nid&&(inf.p||'')===pIid&&!inf.del});
function capEnsureMin(nodes,pIid){if(!capSchema()||!CAPST)return false;let changed=false;
 for(const n of nodes||[]){if(n.repeat){const live=capLive(n.id,pIid);
   let maxO=live.reduce((m,iid)=>Math.max(m,CAPST.inst[iid].o||0),0);
   while(live.length<(n.repeat.min||0)){const iid=capRand(6);CAPST.inst[iid]={n:n.id,p:pIid,o:++maxO,t:Date.now(),del:0};live.push(iid);changed=true}
   for(const iid of live)if(n.nodes&&capEnsureMin(n.nodes,iid))changed=true}
  else if(n.nodes&&capEnsureMin(n.nodes,pIid))changed=true}
 return changed}
/* the jobs of this phone's surveyor come first (job.to or job.team against the name this phone works under: the name
   of the surveyor key when the link has one), then the earliest due date; jobs with neither keep the order they came in */
function capMine(j){const nm=x=>String(x).normalize('NFKC').trim().toLowerCase(),me=nm(capWho());if(!me)return false;
 const names=[];if(j&&j.to)names.push(j.to);if(j&&Array.isArray(j.team))for(const n of j.team)names.push(n);
 return names.some(n=>nm(n)===me)}
function capOrdered(open){const rows=open.map((j,i)=>({j:j,i:i,m:capMine(j)?0:1,d:/^\d{4}-\d{2}-\d{2}$/.test(j.due||'')?j.due:'9999-99-99'}));
 rows.sort((a,b)=>(a.m-b.m)||(a.d<b.d?-1:a.d>b.d?1:0)||(a.i-b.i));
 return {list:rows.map(r=>r.j),mine:rows.filter(r=>r.m===0).length}}
function capToday(){const d=new Date(NOW()),p=n=>String(n).padStart(2,'0');return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())}
const capLate=j=>!!(j&&/^\d{4}-\d{2}-\d{2}$/.test(j.due||'')&&j.due<capToday());
function capDueText(j){if(!j||!/^\d{4}-\d{2}-\d{2}$/.test(j.due||''))return '';
 const d='\u2066'+j.due+'\u2069',t=(T.capDue||'Due {d}').replace('{d}',d);return capLate(j)?(T.capLate||'Late')+' · '+t:t}
function capSelectJob(jid){CAPJOB=jid||'';CAPSEL=null;CAPSHEET=null;CAPPAGE=0;keep('biruni-cap-job-'+ROOM,CAPJOB||null);
 const j=capJobObj(),s=capSchema();
 if(j&&s){CAPST=capLoadState(j.id,j.s);if(capEnsureMin(s.nodes,''))capSaveLocal()}else CAPST=null;
 if($('capMiss'))$('capMiss').classList.add('hide');capSyncShutter();capDraw();
 if(typeof plUpdateUi==='function')plUpdateUi(true)}
function capSet(c){CAP=(c&&typeof c==='object'&&Array.isArray(c.jobs)&&c.jobs.some(j=>j&&j.st!=='closed'))?c:null;
 keep('biruni-cap-'+ROOM,CAP?JSON.stringify(CAP):null);
 if(!CAP){CAPJOB='';CAPST=null;CAPSEL=null;CAPSHEET=null;$('capCard').classList.add('hide');$('formCard').classList.remove('hide');capSyncShutter();return}
 const open=CAP.jobs.filter(j=>j&&j.st!=='closed'),saved=kept('biruni-cap-job-'+ROOM);
 capSelectJob((CAPJOB&&open.some(j=>j.id===CAPJOB))?CAPJOB:(saved&&open.some(j=>j.id===saved))?saved:capOrdered(open).list[0].id)}
function capAdd(node,pIid){if(!CAPST||!node||!node.repeat)return null;
 const live=capLive(node.id,pIid),rmax=node.repeat.max||200;
 if(live.length>=rmax){toast((T.capMaxWarn||'At most {n} allowed').replace('{n}',rmax));return null}
 const maxO=live.reduce((m,iid)=>Math.max(m,CAPST.inst[iid].o||0),0),iid=capRand(6);
 CAPST.inst[iid]={n:node.id,p:pIid,o:maxO+1,t:Date.now(),del:0};
 if(node.nodes)capEnsureMin(node.nodes,iid);capTouch();capDraw();return iid}
function capRemove(node,iid){if(!CAPST||!node||!node.repeat||!CAPST.inst[iid])return false;
 const pIid=CAPST.inst[iid].p||'',rmin=node.repeat.min||0;
 if(capLive(node.id,pIid).length<=rmin){toast((T.capMinWarn||'At least {n} required').replace('{n}',rmin));return false}
 const now=Date.now(),markDel=id=>{if(CAPST.inst[id]&&!CAPST.inst[id].del)CAPST.inst[id].del=now;
  for(const c of Object.keys(CAPST.inst))if((CAPST.inst[c].p||'')===id)markDel(c)};
 markDel(iid);if(CAPSHEET&&CAPSHEET.iid===iid)capCloseSheet();capTouch();capDraw();return true}
/* how many photos an added item, and everything under it, holds */
function capPhotosOf(iid){if(!CAPST)return 0;const ids=new Set([iid]);let more=true,n=0;
 while(more){more=false;for(const c of Object.keys(CAPST.inst))if(!ids.has(c)&&ids.has(CAPST.inst[c].p||'')){ids.add(c);more=true}}
 const mine=k=>ids.has(String(k).split(':')[0]);
 for(const k of Object.keys(CAPST.ph||{}))if(mine(k)&&Array.isArray(CAPST.ph[k]))n+=CAPST.ph[k].length;
 for(const b of CAPLATE.values())if(b&&b.j===CAPST.job&&mine(b.k))n++;
 return n}
/* the Remove button: an item with photos is removed only after a question (removing cannot be undone on the phone) */
function capAskRemove(node,iid,label){const n=capPhotosOf(iid),sh=$('capRmSheet'),inf=CAPST&&CAPST.inst[iid];
 if(!n||!sh||!inf||capLive(node.id,inf.p||'').length<=(node.repeat.min||0))return capRemove(node,iid);
 $('capRmTitle').textContent=(T.capRmTitle||'Remove {name}?').replace('{name}',ntIso(label||node.label||''));
 $('capRmBody').textContent=(T.capRmBody||'This item has photos: {n}. They are still sent to the office, but the item is no longer part of the job. This cannot be undone.').replace('{n}',n);
 $('capRmKeep').textContent=T.capRmKeep||'Keep the item';$('capRmGo').textContent=T.capRmGo||'Remove the item';
 const close=()=>sh.classList.add('hide');
 $('capRmKeep').onclick=close;sh.onclick=e=>{if(e.target===sh)close()};
 $('capRmGo').onclick=()=>{close();capRemove(node,iid)};
 sh.classList.remove('hide');try{$('capRmKeep').focus()}catch(e){}
 return null}
function capProgress(t){let done=0,total=0;
 function walkSlot(it){if(!(it.children&&it.children.length)||it.photos[0]>0||it.q.length>0){
   if(it.req||it.own_done||it.skipped){total++;if(it.own_done||it.skipped)done++}}
  for(const ch of it.children||[])walk(ch)}
 function walk(it){if(it.kind==='repeat'){if(it.req&&it.instance_count<it.repeat.min)total+=it.repeat.min-it.instance_count;
   for(const sub of it.instances)walkSlot(sub)}else walkSlot(it)}
 for(const r of t.roots)walk(r);return {done:done,total:total}}
function capDraw(){const card=$('capCard');if(!card)return;
 const open=CAP&&Array.isArray(CAP.jobs)?CAP.jobs.filter(j=>j&&j.st!=='closed'):[];
 if(!open.length){card.classList.add('hide');$('formCard').classList.remove('hide');if(typeof navJob==='function')navJob(null);return}
 card.classList.remove('hide');$('lCap').textContent=T.capJobs||'Capture job';
 const sel=$('capJob');sel.textContent='';
 const opt0=capEl('option','',T.capNoJob||'No job (photo outside any job)');opt0.value='';sel.appendChild(opt0);
 const ord=capOrdered(open);let grp=null;
 ord.list.forEach((j,ix)=>{if(ord.mine&&ord.mine<ord.list.length&&(ix===0||ix===ord.mine)){
   grp=document.createElement('optgroup');grp.label=ix===0?(T.capMine||'My jobs'):(T.capOthers||'Other jobs');sel.appendChild(grp)}
  const dt=capDueText(j),o=capEl('option','',(j.title||j.id)+(dt?' · '+dt:''));o.value=j.id;(grp||sel).appendChild(o)});
 const curJob=capJobObj();sel.value=curJob?CAPJOB:'';
 {const due=$('capDue'),dt=capDueText(curJob);due.textContent=dt;due.classList.toggle('hide',!dt);due.classList.toggle('late',!!dt&&capLate(curJob))}
 if(typeof navJob==='function')navJob(curJob);
 const s=capSchema(),treeBox=$('capTree'),finBtn=$('capFin'),prog=$('capProg');
 $('formCard').classList.toggle('hide',!!(capJobObj()&&s));
 if(!capJobObj()||!s||!CAPST){treeBox.textContent='';prog.textContent='';finBtn.classList.add('hide');$('capMiss').classList.add('hide');
  $('capPager').classList.add('hide');$('capNav').classList.add('hide');return}
 finBtn.classList.remove('hide');const t=capTree(s,CAPST,[]),pr=capProgress(t);
 prog.textContent=(T.capDoneOf||'{done} of {total}').replace('{done}',pr.done).replace('{total}',pr.total);
 finBtn.textContent=CAPST.closed?(T.capReopen||'Reopen job'):(T.capFinish||'Finish job');
 treeBox.textContent='';
 function renderSlot(it,depth,repNode){
  const wrap=capEl('div','cnode'+(depth>0?' sub':''));wrap.dataset.k=it.k;
  const row=capEl('div','crow'),btn=capEl('button','cbtn');btn.type='button';
  const m=capEl('span','cmeta');
  if(it.photos[1]>0||it.photo_count>0)m.appendChild(capEl('span','','\u2066'+(it.photos[0]>0?it.photo_count+'/'+it.photos[0]:it.photo_count)+'\u2069'));
  if(!it.req)m.appendChild(capEl('span','',T.capOpt||'Optional'));
  m.appendChild(capEl('span','cst '+(it.skipped?'sk':it.done?'ok':'no'),it.skipped?'⏭':it.done?'✓':'✗'));
  btn.append(capEl('span','',it.label),m);btn.onclick=()=>capOpen(it.k);row.appendChild(btn);
  if(repNode&&it.iid){const delB=capEl('button','ghost cdel',T.capRemove||'Remove');delB.type='button';
   delB.disabled=repNode.instance_count<=(repNode.repeat.min||0);
   delB.onclick=e=>{e.stopPropagation();capAskRemove(repNode.node,it.iid,it.label)};row.appendChild(delB)}
  wrap.appendChild(row);if(it.node&&typeof it.node.hint==='string'&&it.node.hint)wrap.appendChild(capEl('div','cnh',it.node.hint));
  for(const ch of it.children||[])wrap.appendChild(renderItem(ch,depth+1));return wrap}
 function renderItem(it,depth){if(it.kind!=='repeat')return renderSlot(it,depth,null);
  const box=capEl('div','cnode'+(depth>0?' sub':''));box.dataset.k=it.k;
  const hdr=capEl('div','crow'),btn=capEl('button','cbtn');btn.type='button';const m=capEl('span','cmeta');
  m.append(capEl('span','','\u2066'+it.instance_count+'/'+it.repeat.min+'\u2069'),
   capEl('span','cst '+(it.skipped?'sk':it.done?'ok':'no'),it.skipped?'⏭':it.done?'✓':'✗'));
  btn.append(capEl('span','',it.label),m);btn.onclick=()=>capOpen(it.k);hdr.appendChild(btn);box.appendChild(hdr);
  if(it.node&&typeof it.node.hint==='string'&&it.node.hint)box.appendChild(capEl('div','cnh',it.node.hint));
  for(const sub of it.instances)box.appendChild(renderSlot(sub,depth+1,it));
  const addB=capEl('button','ghost cadd',(T.capAdd||'+ Add {name}').replace('{name}',it.label));
  addB.type='button';addB.disabled=it.instance_count>=(it.repeat.max||200);
  addB.onclick=()=>capAdd(it.node,it.iid);box.appendChild(addB);return box}
 /* page-by-page mode (schema ui.pages): one top-level section at a time, with a strip to jump and previous / next */
 const paged=!!(s.ui&&s.ui.pages)&&t.roots.length>1,pager=$('capPager'),nav=$('capNav');
 if(paged){if(CAPPAGE>=t.roots.length)CAPPAGE=t.roots.length-1;if(CAPPAGE<0)CAPPAGE=0;
  pager.textContent='';t.roots.forEach((r,ix)=>{const b=capEl('button','',r.label+' '+(r.skipped?'⏭':r.done?'✓':'✗'));
   b.type='button';b.classList.toggle('sel',ix===CAPPAGE);b.onclick=()=>{CAPPAGE=ix;capDraw()};pager.appendChild(b)});
  $('capPrev').textContent=T.capPrev||'Previous';$('capNext').textContent=T.capNext||'Next';
  $('capPrev').disabled=CAPPAGE<=0;$('capNext').disabled=CAPPAGE>=t.roots.length-1;
  $('capPageNo').textContent=(T.capPageOf||'Section {n} of {total}').replace('{n}','⁦'+(CAPPAGE+1)+'⁩').replace('{total}','⁦'+t.roots.length+'⁩');
  treeBox.appendChild(renderItem(t.roots[CAPPAGE],0))}
 else for(const r of t.roots)treeBox.appendChild(renderItem(r,0));
 pager.classList.toggle('hide',!paged);nav.classList.toggle('hide',!paged);
 if(CAPSHEET)capRefreshSheet(t)}
function capFindItem(t,k){let hit=null;
 const walk=it=>{if(hit)return;if(it.k===k){hit=it;return}for(const s of it.instances||[])walk(s);for(const c of it.children||[])walk(c)};
 for(const r of t.roots)walk(r);return hit}
function capRefreshSheet(t){if(!CAPSHEET||!CAPST)return;const s=capSchema();if(!s)return;
 t=t||capTree(s,CAPST,[]);const it=capFindItem(t,CAPSHEET.k);if(!it){capCloseSheet();return}
 {const vm=CAPSHEET.vmap;CAPSHEET=it;if(vm&&!it.vmap)it.vmap=vm}$('capPath').textContent=it.path_label;const shBtn=$('capShoot');
 {const nd=it.node||{},hint=typeof nd.hint==='string'?nd.hint:'',tip=it.kind==='repeat'?'':capShotText(nd.shot),
   hb=$('capHint'),tb=$('capShotTip');hb.textContent=hint;hb.classList.toggle('hide',!hint);tb.textContent=tip;tb.classList.toggle('hide',!tip)}
 if(it.kind==='repeat')shBtn.classList.add('hide');
 else{shBtn.classList.remove('hide');const pmin=it.photos[0]||0,have=it.photo_count||0;
  shBtn.textContent=pmin>0?(T.capTakeN||'Take a photo ({have}/{min})').replace('{have}',have).replace('{min}',pmin):(T.capTake||T.shoot||'Take a photo')}
 $('capSkipBtn').textContent=it.own_skip?(T.capClearSkip||'Undo skip'):(T.capCannot||'Cannot do this item')}
function capOpen(k){const s=capSchema();if(!s||!CAPST)return;
 const t=capTree(s,CAPST,[]),it=capFindItem(t,k);if(!it)return;CAPSHEET=it;
 const vmap={},qDefs=it.qAll||[],curAns=(CAPST.ans&&CAPST.ans[k])||{},refs=capCondRefs(s);
 for(const q of qDefs)if(q.name in curAns)vmap[q.name]=Array.isArray(curAns[q.name])?curAns[q.name][0]:curAns[q.name];
 CAPSHEET.vmap=vmap;
 drawFormIn($('capForm'),qDefs,vmap,(qname,val)=>{
  if(!CAPST)return;const now=Date.now();
  if(val===undefined||(Array.isArray(val)&&!val.length)){if(CAPST.ans[k]){delete CAPST.ans[k][qname];if(!Object.keys(CAPST.ans[k]).length)delete CAPST.ans[k]}}
  else{const q=qDefs.find(x=>x.name===qname),cv=q?capCleanVal(q,val):val;(CAPST.ans[k]||(CAPST.ans[k]={}))[qname]=[cv!==undefined?cv:val,now]}
  capTouch();if(refs.has(qname)){capDraw();return}
  const it2=capFindItem(capTree(s,CAPST,[]),k);if(it2)$('capPath').textContent=it2.path_label},{ctx:it.ctx,defaults:true});
 $('lCapNote').textContent=T.note||'Note (optional)';$('capNote').placeholder=T.note||'';
 const np=CAPST.note&&CAPST.note[k];$('capNote').value=np?(Array.isArray(np)?np[0]:np):'';
 $('capNote').oninput=()=>{if(!CAPST)return;const v=$('capNote').value.trim();if(v)CAPST.note[k]=[v,Date.now()];else delete CAPST.note[k];capTouch()};
 $('lCapSkip').textContent=T.capCannot||'Cannot do this item';$('capReason').placeholder=T.capReason||'Reason (at least 3 characters)';
 $('capReason').value=it.own_skip||'';$('capDoneBtn').textContent=T.capDone||'Done';
 capRefreshSheet(t);$('capSheet').classList.remove('hide')}
function capCloseSheet(){CAPSHEET=null;$('capSheet').classList.add('hide');capDraw()}
/* a default the surveyor saw and accepted (the box still holds it) becomes the answer */
function capCommitDefaults(){if(!CAPSHEET||!CAPST||CAPSHEET.kind==='repeat')return;
 const k=CAPSHEET.k,vm=CAPSHEET.vmap||{},qs=CAPSHEET.qAll||[],hid=capHiddenQ(qs,vm,CAPSHEET.ctx);let n=0;
 for(const q of qs){if(q.def==null||hid.has(q.name)||!(q.name in vm)||(CAPST.ans[k]&&q.name in CAPST.ans[k]))continue;
  const cv=capCleanVal(q,vm[q.name]);if(cv===undefined)continue;(CAPST.ans[k]||(CAPST.ans[k]={}))[q.name]=[cv,Date.now()];n++}
 if(n)capTouch()}
function capDone(){capCommitDefaults();capCloseSheet()}
/* the photo guidance of an item as one line: where to point the camera and how to hold the phone */
function capShotText(shot){if(!shot||typeof shot!=='object')return '';const out=[];
 if(Array.isArray(shot.dir)&&shot.dir.length===2&&isFinite(shot.dir[0])&&isFinite(shot.dir[1]))
  out.push((T.capShotDir||'Aim the camera towards {dir}° (± {tol}°)').replace('{dir}','\u2066'+shot.dir[0]+'\u2069').replace('{tol}','\u2066'+shot.dir[1]+'\u2069'));
 if(shot.orient==='l')out.push(T.capShotL||'Hold the phone sideways (landscape)');
 else if(shot.orient==='p')out.push(T.capShotP||'Hold the phone upright (portrait)');
 return out.join(' · ')}
/* warn (never block) when a photo does not follow the item's guidance: the compass at the tap, the picture's shape after it */
function capAngDiff(a,b){const d=Math.abs(((a-b)%360+360)%360);return d>180?360-d:d}
async function capShotCheck(shot,heading,blob){if(!shot||typeof shot!=='object')return '';const out=[];
 try{if(Array.isArray(shot.dir)&&shot.dir.length===2&&heading!=null&&isFinite(heading)&&capAngDiff(heading,shot.dir[0])>shot.dir[1])
   out.push((T.capOffDir||'The camera points to {cur}°; this photo should face {dir}° (± {tol}°).').replace('{cur}','\u2066'+Math.round(heading)+'\u2069')
    .replace('{dir}','\u2066'+shot.dir[0]+'\u2069').replace('{tol}','\u2066'+shot.dir[1]+'\u2069'))}catch(e){}
 try{if((shot.orient==='l'||shot.orient==='p')&&blob&&typeof createImageBitmap==='function'){const bm=await createImageBitmap(blob),land=bm.width>bm.height;if(bm.close)bm.close();
   if(shot.orient==='l'&&!land)out.push(T.capOffL||'This photo should be taken in landscape (phone sideways).');
   if(shot.orient==='p'&&land)out.push(T.capOffP||'This photo should be taken in portrait (phone upright).')}}catch(e){}
 return out.join(' ')}
function capSkip(){if(!CAPSHEET||!CAPST)return;const k=CAPSHEET.k,r=$('capReason').value.trim();
 if(CAPST.skip[k]&&(!r||r===CAPST.skip[k][0])){delete CAPST.skip[k];$('capReason').value='';capTouch();capDraw();return}
 if(r.length<3){toast(T.capReasonNeed||'Write a reason of at least 3 characters.');$('capReason').focus();return}
 CAPST.skip[k]=[r,Date.now()];capTouch();capCloseSheet()}
function capShot(){if(!CAPSHEET||!CAPST||CAPSHEET.kind==='repeat')return;
 if((typeof iosBlocked!=='undefined'&&iosBlocked)||(typeof quotaStopped!=='undefined'&&quotaStopped)){
  if(quotaStopped)toast(stopText());return}
 const sf=shotFix();if(!sf){toast(ntWaitText());return}if(!requireName())return;
 const qDefs=CAPSHEET.qAll||[],checked=checkForm(qDefs,CAPSHEET.vmap||{},$('capForm'),CAPSHEET.ctx);if(!checked)return;
 const shotG=(CAPSHEET.node&&CAPSHEET.node.shot)||null;
 const k=CAPSHEET.k,noteTxt=($('capNote').value||'').trim();
 const go=()=>{const now=Date.now(),s2=shotFix()||sf;
  for(const q of qDefs)if(q.name in checked)(CAPST.ans[k]||(CAPST.ans[k]={}))[q.name]=[checked[q.name],now];
  const it=capFindItem(capTree(capSchema(),CAPST,[]),k)||CAPSHEET;
  CAPSEL={j:CAPJOB,k:k,pl:it.path_label,ch:it.ch||[]};if(navigator.vibrate)navigator.vibrate(25);
  pending={fix:s2,compass:compass,at:now,f:{},cap:CAPSEL,note:noteTxt,shot:shotG};$('file').click()};
 if(typeof avgGate==='function')avgGate(go);else go()}
function capNeedPhotos(n){n=Number(n)||0;
 if(LANG==='ar'){
  if(n===1)return T.capNeedPhotoOne||'needs one more photo';
  if(n===2)return T.capNeedPhotoTwo||'needs two more photos';
  if(n>=3&&n<=10)return (T.capNeedPhotoFew||'needs {n} more photos').replace('{n}',n);
  return (T.capNeedPhotoMany||'needs {n} more photo').replace('{n}',n)}
 return n===1?(T.capNeedPhotoOne||'needs one more photo'):(T.capNeedPhotoFew||'needs {n} more photos').replace('{n}',n)}
function capFinish(){const s=capSchema();if(!s||!CAPST)return false;const box=$('capMiss');
 if(CAPST.closed){CAPST.closed=null;box.classList.add('hide');capTouch();capDraw();return true}
 const miss=capMissing(s,CAPST,[]);
 if(miss.length){box.textContent='';
  box.appendChild(capEl('div','',T.capMissingNeed||'Complete every required item or give a reason before finishing.'));
  const ul=capEl('ul','');
  miss.forEach(m=>{const why=m.reason==='repeat_min'
   ?(T.capNeedInst||'needs {have}/{min}').replace('{have}',m.have).replace('{min}',m.min)
   :[m.need_photos?capNeedPhotos(m.need_photos):'',
     m.missing_q&&m.missing_q.length?(T.capNeedQ||'missing required answers'):''].filter(Boolean).join(', ');
   ul.appendChild(capEl('li','',m.path_label+(why?' — '+why:'')))});
  box.appendChild(ul);box.classList.remove('hide');toast(T.capMissingNeed||'Complete every required item or give a reason before finishing.');return false}
 box.classList.add('hide');CAPST.closed=Date.now();capTouch();capDraw();toast(T.capClosed||'Job finished on this phone');return true}
function capLabel(){if($('lCap'))$('lCap').textContent=T.capJobs||'Capture job';
 if($('lCapNote'))$('lCapNote').textContent=T.note||'Note (optional)';
 if($('lCapSkip'))$('lCapSkip').textContent=T.capCannot||'Cannot do this item';
 if($('capReason'))$('capReason').placeholder=T.capReason||'Reason (at least 3 characters)';
 if($('capDoneBtn'))$('capDoneBtn').textContent=T.capDone||'Done';
 capDraw()}
$('capJob').onchange=()=>capSelectJob($('capJob').value);$('capFin').onclick=capFinish;$('capShoot').onclick=capShot;
$('capSkipBtn').onclick=capSkip;$('capDoneBtn').onclick=capDone;
$('capPrev').onclick=()=>{if(CAPPAGE>0){CAPPAGE--;capDraw()}};$('capNext').onclick=()=>{CAPPAGE++;capDraw()};$('capSheet').onclick=e=>{if(e.target===$('capSheet'))capCloseSheet()};
/*}CAP*/
async function refused(it,st,why,au){if(typeof refNoted!=='function'){await setState(it.id,9,0,why);return}
 refNoted(it,st,au);await setState(it.id,9,0,why,{rk:refKind(st,au),rs:st,rn:(+it.rn||0)+1})}
async function flush(){if(busy)return;busy=true;
 let arrived=0;try{const allItems=(await all()).filter(x=>itemSt(x)<1).sort((a,b)=>a.meta.t-b.meta.t),
   rOnly=typeof relayOnly==='function'&&relayOnly(),tun=typeof TP==='object'&&TP.ok(),
   items=rOnly?allItems.filter(x=>(!x.prevSent&&!x.carried&&!x.np)||(tun&&TP.fits(x)&&!driveFirst(x))):allItems;
  let tried=0;for(const it of items){
   if(!it.cap&&typeof ntFullWait==='function'&&ntFullWait())continue;   /* the office has no room: photos wait, small records still try */
   const res=await sendItem(it),st=typeof res==='object'&&res?res.status:res,au=!(typeof res==='object'&&res&&res.auth===false);
   if(!st)continue;   /* 0: another way (Google Drive) is sending this one */
   tried++;
   if((st===200||st===202)&&typeof refTaken==='function'){refTaken(it);if(!it.cap)ntOfficeRoom()}
   if(st===200){
    const rc=(typeof res==='object'&&res&&typeof res.c==='number')?res.c:(NL?1:2);
    const rh=(typeof res==='object'&&res&&res.h)||'';
    if(NL&&rh&&it.h&&rh!==it.h){continue}
    if(it.cap){if(!NL||rc>=2)await del(it.id);else await setState(it.id,2,rc)}
    else if(!NL||rc>=2){await del(it.id);bumpSent(it.id);arrived++;mark(it.id,NL?'✓✓':'✓')}
    else{await setState(it.id,2,rc);bumpSent(it.id);arrived++;if(typeof copyPoll==='function')setTimeout(copyPoll,1500)}}
   else if(st===202){if(it.cap){if(au)await del(it.id);else await setState(it.id,2,1)}else if(await prevDone(it.id))mark(it.id,'◐')}
   else if(st===403){
    /* never deleted, whatever it is: the office may let this phone in later (page_notices.py sends it again) */
    const why=String((typeof res==='object'&&res&&res.reason)||T.blocked||'403').slice(0,200);
    await refused(it,st,why,au)}
   else if(st===429)break;   /* too many at once: the office is there, the rest goes with the next round */
   else if(st>=400&&st<500){
    const why=String((typeof res==='object'&&res&&res.reason)||('HTTP '+st)).slice(0,200);
    await refused(it,st,why,au||!!(res&&res.sg))}
   else if(st===507){if(typeof ntOfficeFull==='function'&&!(it.cap&&NT.full))ntOfficeFull()}   /* no room at the office: said so, the item stays */
   else throw new Error(st);count()}
  const ok=tried?true:await alive();
  if(ok&&!rOnly)status(true,'connected');else if(!ok)offline()}catch(e){offline()}
 if(arrived){toast(T.arrived.replace('{n}',arrived));if(navigator.vibrate)navigator.vibrate([20,40,20])}
 busy=false;count()}
setInterval(flush,5000);window.addEventListener('online',flush);
setInterval(()=>{if(typeof copyPoll==='function')copyPoll()},30000);
async function checkEod(force){
 const a=(await all()).filter(x=>itemSt(x)!==3),posN=(typeof LAD==='object'&&LAD._items)?LAD._items.length:0;
 const pend=a.length+posN;
 if(!pend){if($('eodSheet'))$('eodSheet').classList.add('hide');return false}
 if(!force){const d=new Date(NOW());if(d.getHours()<EOD_HOUR)return false;
  const dk='biruni-eod-shown-'+ROOM+'-'+d.getFullYear()+'-'+(d.getMonth()+1)+'-'+d.getDate();
  if(kept(dk)==='1')return false;keep(dk,'1')}
 const s0=a.filter(x=>itemSt(x)===0).length,s1=a.filter(x=>itemSt(x)===1).length,
  s2=a.filter(x=>itemSt(x)===2).length,s9=a.filter(x=>itemSt(x)===9).length,parts=[];
 if(s0)parts.push((T.waitingPhotos||'{n} photos waiting').replace('{n}',s0));
 if(s1)parts.push((T.countCloud||'↑ {n} in the cloud, waiting for the office').replace('{n}',s1));
 if(s2)parts.push((T.countOffice||'{n} at the office, waiting for 2nd copy').replace('{n}',s2));
 if(s9)parts.push((T.countRefused||'{n} refused — kept on this phone').replace('{n}',s9));
 if(posN)parts.push((T.ladKeep||'{n} positions kept on the phone').replace('{n}',posN));
 if($('eodList'))$('eodList').textContent=parts.join(' · ')||(T.eodPending||'{n} items still waiting for 2 copies').replace('{n}',pend);
 if($('eodSheet'))$('eodSheet').classList.remove('hide');return true}
setInterval(()=>checkEod(false),60000);
function thumb(it,s){const e=$('list').querySelector('.empty');if(e)e.remove();
 const d=document.createElement('div'),sp=document.createElement('span'),u=it.blob&&!(it.meta&&it.meta.sealed)?URL.createObjectURL(it.blob):'';
 d.dataset.id=it.id;sp.className='badge';d.append(sp);picTile(d,u,it);
 $('list').prepend(d);mark(it.id,s);while($('list').children.length>9)$('list').lastChild.remove();
 $('last').replaceChildren();picTile($('last'),u,{meta:it.meta})}
function onFix(p){if(typeof ntLocOk==='function')ntLocOk();const c=p.coords,first=!fix;fix={lat:c.latitude,lon:c.longitude,acc:c.accuracy,alt:c.altitude,
 heading:c.heading,speed:c.speed,t:p.timestamp};if(!room)showFix();const a=Math.round(c.accuracy),q=a<=8?'good':a<=20?'fair':'poor';
 if(typeof avgOnFix==='function')avgOnFix(p);else if(avg)avg.pts.push({lat:c.latitude,lon:c.longitude,acc:c.accuracy});if(typeof shiftOnFix==='function')shiftOnFix();tellPos();drawGuide();
 $('accBar').className=q;$('accBar').style.width=Math.max(6,Math.min(100,100-(a-3)*2.2))+'%';
 if(compass==null&&c.heading!=null&&!isNaN(c.heading))showDir(c.heading);
 const blk=(typeof iosBlocked!=='undefined'&&iosBlocked)||(typeof quotaStopped!=='undefined'&&quotaStopped);
 $('shot').disabled=blk;$('shotHint').textContent=quotaStopped?stopHint():T.shoot;if(first&&navigator.vibrate)navigator.vibrate(15)}
let gdraw=0;function showFix(){if(!fix)return;const a=Math.round(fix.acc),q=a<=8?'good':a<=20?'fair':'poor';
 $('pos').classList.remove('inroom');$('pos').textContent=fix.lat.toFixed(6)+', '+fix.lon.toFixed(6);$('acc').className='acc '+q;$('acc').textContent='± '+a+' m';if(typeof gqHead==='function')gqHead()}
function showDir(h){if(typeof hdgShow==='function'){try{const r=hdgShow(h);if(typeof r==='number'&&isFinite(r))h=r}catch(e){}}   /* the camera direction may replace the top-edge one (page_heading.py) */
 $('arrow').style.transform='rotate('+Math.round(h)+'deg)';$('deg').textContent=Math.round(h)%360+'°';
 if(Date.now()-gdraw>250){gdraw=Date.now();drawGuide()}}
function onCompass(e){let h=null;if(typeof e.webkitCompassHeading==='number')h=e.webkitCompassHeading;
 else if(e.absolute&&e.alpha!=null)h=(360-e.alpha)%360;if(h!=null){compass=Math.round(h)%360;showDir(compass)}}
async function wake(){if(typeof shiftWake==='function'&&SHIFT.on)return shiftWake();try{await navigator.wakeLock.request('screen')}catch(e){}}
const RUNK='biruni-run-'+ROOM,RUN_MS=12*3600e3;
function runMark(){try{keep(RUNK,String(Date.now()))}catch(e){}}
async function start(ev){if(typeof iosBlocked!=='undefined'&&iosBlocked)return;runMark();
 if(!window.isSecureContext||!navigator.geolocation){NT.loc='insecure';ntLoc();return}
 try{if(window.DeviceOrientationEvent&&DeviceOrientationEvent.requestPermission)await DeviceOrientationEvent.requestPermission()}catch(e){}
 window.addEventListener('deviceorientationabsolute',onCompass);window.addEventListener('deviceorientation',onCompass);
 ntWatch();wake();started=true;document.body.classList.add('working');
 if(typeof appWork==='function')appWork(true,!!ev);   /* a click passes its event: only a real tap may ask for notifications */
 $('intro').classList.add('hide');$('work').classList.remove('hide');$('bar').classList.remove('hide');flush();pollGuide();drawGuide()}
setInterval(()=>{tellPos(true);if(started)runMark()},30000);
setInterval(()=>{if(typeof reportHs==='function')reportHs()},60000);
document.addEventListener('visibilitychange',()=>{if(typeof shiftOnVis==='function')shiftOnVis();if(document.visibilityState==='visible'){if(started)wake();flush();tellPos(true);if(typeof reportHs==='function')reportHs()}else{if(typeof reportHs==='function')reportHs();checkEod(true)}});
if($('consYes'))$('consYes').onclick=()=>recordConsent(true);
if($('consNo'))$('consNo').onclick=()=>recordConsent(false);
if($('trkPill'))$('trkPill').onclick=()=>plOpenConsent(true);
if($('eodBtn'))$('eodBtn').onclick=()=>{if($('eodSheet'))$('eodSheet').classList.add('hide');flush();if(typeof copyPoll==='function')copyPoll();if(typeof drivePump==='function')drivePump()};
if($('eodSheet'))$('eodSheet').onclick=e=>{if(e.target===$('eodSheet'))$('eodSheet').classList.add('hide')};
$('go').onclick=start;
setTimeout(()=>{try{const t=+kept(RUNK)||0;if(!started&&t&&Date.now()-t<RUN_MS){start();
 setTimeout(()=>toast(T.resumed||'Picked up where you left off.'),600)}}catch(e){}},400);$('giveBtn').onclick=handGive;$('takeBtn').onclick=handTake;
$('handCancel').onclick=()=>{if(HAND)HAND.done=true;handClose()};if(!window.RTCPeerConnection)$('handCard').classList.add('hide');$('roomBtn').onclick=openScan;$('roomOff').onclick=()=>setRoom(null);
$('roomFind').oninput=roomList;$('scanSheet').onclick=e=>{if(e.target===$('scanSheet'))closeScan()};
window.addEventListener('resize',()=>drawRoom());$('avgBtn').onclick=toggleAvg;
function requireName(){
 if(SURVNAME){$('me').value=SURVNAME;$('me').readOnly=true;keep('biruni-me',SURVNAME);if($('meCard'))$('meCard').classList.remove('bad');return SURVNAME}
 let v=($('me').value||'').trim();
 if(!v){v=(kept('biruni-me')||'').trim();if(v)$('me').value=v}
 if(v){keep('biruni-me',v);if($('meCard'))$('meCard').classList.remove('bad');return v}
 const c=$('meCard');if(c){c.classList.remove('bad');void c.offsetWidth;c.classList.add('bad');
  c.scrollIntoView({behavior:'smooth',block:'center'})}
 $('me').focus();toast(T.needName||T.need||T.me);if(navigator.vibrate)navigator.vibrate([40,60,40]);return ''}
$('me').value=SURVNAME||kept('biruni-me')||'';if(SURVNAME)$('me').readOnly=true;
$('me').oninput=()=>{if($('me').value.trim()&&$('meCard'))$('meCard').classList.remove('bad');keep('biruni-me',$('me').value.trim())};
$('me').onchange=()=>{keep('biruni-me',$('me').value.trim());if($('meCard'))$('meCard').classList.remove('bad');tellPos(true)};
$('share').checked=kept('biruni-share')!=='0';$('share').onchange=()=>{keep('biruni-share',$('share').checked?'1':'0');tellPos(true)};
/* another picture for the shot in hand (a retake): a fresh position, time and direction, then the camera. Call it inside
   a tap, the camera opens only from one. `base` is the old shot when it was stored already. False without a position. */
function shotAgain(base){const b=pending||base;if(!b)return false;
 if(typeof quotaStopped!=='undefined'&&quotaStopped){toast(stopText());return false}const sf=shotFix();if(!sf)return false;
 if(!pending)pending=Object.assign({},b);pending.fix=sf;pending.at=Date.now();pending.compass=compass;$('file').click();return true}
$('shot').onclick=()=>{if((typeof iosBlocked!=='undefined'&&iosBlocked)||(typeof quotaStopped!=='undefined'&&quotaStopped)){
  if(quotaStopped)toast(stopText());return}
 const sf=shotFix();if(!sf)return;if(!requireName())return;
 const inJob=!!(capJobObj()&&capSchema());
 const f=inJob?{}:answers();if(!f)return;
 const go=()=>{const s2=shotFix()||sf;if(navigator.vibrate)navigator.vibrate(25);
  CAPSEL=inJob?{j:CAPJOB,k:'*',pl:'*',ch:[]}:null;
  pending={fix:s2,compass:compass,at:Date.now(),f:f,cap:CAPSEL};$('file').click()};
 if(typeof avgGate==='function')avgGate(go);else go()};
$('file').onchange=async()=>{const f=$('file').files[0];$('file').value='';if(!f||!pending)return;
 if(typeof iosBlocked!=='undefined'&&iosBlocked){pending=null;return}
 const who=requireName();if(!who)return;
 const p=pending.fix,capBind=pending.cap||CAPSEL,pnote=pending.note!=null?pending.note:$('note').value.trim(),pshot=pending.shot||null,
  pbase=Object.assign({},pending,{note:pnote});   /* what shotAgain(base) needs for a retake after the item is stored */
 let pcomp=pending.compass;
 if(typeof hdgShot==='function'){try{const h=hdgShot(pcomp);if(typeof h==='number'&&isFinite(h))pcomp=h}catch(e){}}   /* the camera direction (page_heading.py) */
 const blob=await fitPhoto(new Blob([await f.arrayBuffer()],{type:f.type||'image/jpeg'}));
 let pg=null;   /* the picture-quality verdict (page_quality.py); a retake leaves the pending shot for the next picture */
 if(typeof pqGate==='function'){try{pg=await pqGate(blob)}catch(e){pg=null}if(pg&&pg.retake)return}
 const wmsg=pshot?await capShotCheck(pshot,pcomp,blob):'';
 if(typeof checkStorageSpace==='function')await checkStorageSpace(blob.size*2);
 const meta={id:uid(),lat:p.lat,lon:p.lon,acc:p.acc,alt:p.alt,heading:p.heading,compass:pending.compass,
  t:pending.at,fix_age:Math.max(0,Math.round((pending.at-p.t)/1000)),kind:kind,note:pnote,device:dev,device_id:DEVID,surveyor:who.slice(0,40),by:who.slice(0,40),sk:SURVKEY||undefined,f:pending.f,avg_n:p.n,avg_sd:p.sd,level:p.level,unit:p.unit};
 if(typeof avgMeta==='function'){const am=avgMeta(p);if(am&&typeof am==='object')Object.assign(meta,am)}
 if(typeof gqMeta==='function'){const gq=gqMeta(p);if(gq&&typeof gq==='object')meta.gq=gq}
 if(typeof hdgMeta==='function'){try{hdgMeta(meta,f)}catch(e){}}   /* meta.hd and the better meta.compass */
 if(pg&&pg.pq&&typeof pg.pq==='object')meta.pq=pg.pq;
 if(typeof walkShot==='function')await walkShot(meta,p);   /* poor sky and an app that counts steps: the step-placed position */
 if(typeof safeSeq==='function'){const sq=safeSeq();if(typeof sq==='number'&&isFinite(sq)&&sq>=0)meta.seq=Math.trunc(sq)}
 if(capBind){meta.cap=capBind;CAPLASTFIX={j:capBind.j,lat:p.lat,lon:p.lon,acc:p.acc}}
 const it={id:meta.id,blob:blob,meta:meta,room:ROOM};pending=null;CAPSEL=null;
 const saved=await put(it);
 if(typeof dayAdd==='function')dayAdd(it.meta,ROOM);
 const ok=!inMem(it.id);   /* false: only in this page's memory */
 if(capBind){if(ok)capPhoto(capBind,meta.id);else CAPLATE.set(meta.id,capBind)}   /* the job counts it once it is really kept */
 if(typeof copyKeep==='function')copyKeep(blob,it.meta);   /* the worker's own plain copy on the phone */
 if(!ok&&typeof safeRescue==='function')safeRescue(saved);
 thumb(it,'…');$('note').value='';if(!capBind)afterShot();
 tellPos(true,'shot');
 const hint=pg&&typeof pg.hint==='string'?pg.hint:'',tmsg=[wmsg,hint].filter(Boolean).join(' · ');
 const kmsg=!ok?(T.keptNot||'NOT saved: this phone could not store the photo. It is only in memory. Do not close this page.')
  :typeof ntBlocked==='function'&&ntBlocked()?(T.keptBlocked||'Saved on the phone. The office does not accept this phone now.'):T.kept;
 toast(tmsg?kmsg+' · '+tmsg:kmsg);
 if(typeof pqAfter==='function'){try{pqAfter(saved||it,pg,pbase)}catch(e){}}
 count();flush();if(typeof drivePump==='function')drivePump();if(typeof mbPump==='function')mbPump()};
$('langBtn').onclick=()=>{const box=$('langs');box.textContent='';Object.keys(ALL).forEach(k=>{const b=document.createElement('button');
 b.type='button';b.textContent=NAMES[k]||k;b.lang=k.replace('_','-');b.classList.toggle('sel',k===LANG);
 b.onclick=()=>{keep('biruni-lang',k);setLang(k);$('sheet').classList.add('hide')};box.appendChild(b)});
 $('sheet').classList.remove('hide')};
$('sheet').onclick=e=>{if(e.target===$('sheet'))$('sheet').classList.add('hide')};
/*MOD:notices*/
/*MOD:shift*/
/*MOD:safe*/
/*MOD:day*/
/*MOD:copy*/
/*MOD:export*/
/*MOD:heading*/
/*MOD:quality*/
/*MOD:access*/
setLang(pick(kept('biruni-lang'))||pick(HASHL)||pick(DEF)||pick(navigator.language)||'en');
if(typeof brBoot==='function')brBoot();
checkIosGate();
try{const c=JSON.parse(kept('biruni-cap-'+ROOM)||'null');if(c)capSet(c)}catch(e){}
try{const g=JSON.parse(kept('biruni-guide-'+ROOM)||'null');if(g)setGuide(g)}catch(e){}
{const e=document.createElement('div');e.className='empty';e.textContent=T.none;$('list').appendChild(e)}
(async()=>{probeSkew();db=await openDb();if(typeof NEWLINK==='object'&&NEWLINK&&typeof linkConsider==='function')setTimeout(()=>linkConsider(NEWLINK.url),400);await checkPrivate();await checkPersist();await checkStorageSpace(0);await ensureSkTag();if(typeof plUpdateUi==='function')plUpdateUi(true);await sealWaiting();if(typeof safeBoot==='function')await safeBoot();if(typeof driveStart==='function')driveStart();if(typeof mbStart==='function')mbStart();const w=await all();w.filter(it=>!it.carried&&!it.cap).slice(-9).forEach(it=>thumb(it,badgeFor(it)));if(typeof refTick==='function')await refTick('start');await count();flush()})();
</script></body></html>"""


_PAGE_MODULES = (page_nav, page_scan, page_gnss, page_avg, page_notices, page_shift, page_safe, page_day, page_copy,
                 page_export, page_heading, page_quality, page_access)


def js_pattern(src):
    """A capture.TEXT_PATTERNS regex as the page's JavaScript (flag u) runs it: Python's \\d and \\w mean any digit
    and any letter, digit or underscore, so they become \\p{Nd} and [\\p{L}\\p{N}_]."""
    out, i, in_class = [], 0, False
    while i < len(src):
        c = src[i]
        if c == "\\" and i + 1 < len(src):
            n = src[i + 1]
            if n == "d":
                out.append("\\p{Nd}")
            elif n == "w":
                out.append("\\p{L}\\p{N}_" if in_class else "[\\p{L}\\p{N}_]")
            else:
                out.append(c + n)
            i += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        out.append(c)
        i += 1
    return "".join(out)


def cap_patterns_json():
    """The text presets for the page, generated from capture.TEXT_PATTERNS so the phone and the PC cannot drift."""
    return json.dumps({k: js_pattern(v) for k, v in TEXT_PATTERNS.items()}, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _compose_page():
    mod_css = "".join(("\n" + m.CSS) if m.CSS else "" for m in _PAGE_MODULES)
    mod_html = "".join(("\n" + m.HTML) if m.HTML else "" for m in _PAGE_MODULES)
    return (
        _PAGE_TEMPLATE
        .replace("/*MODCSS*/", mod_css, 1)
        .replace("<!--MODHTML-->", mod_html, 1)
        .replace("/*MOD:nav*/", page_nav.JS, 1)
        .replace("/*MOD:scan*/", page_scan.JS, 1)
        .replace("/*MOD:gnss*/", page_gnss.JS, 1)
        .replace("/*MOD:avg*/", page_avg.JS, 1)
        .replace("/*MOD:notices*/", page_notices.JS, 1)
        .replace("/*MOD:shift*/", page_shift.JS, 1)
        .replace("/*MOD:safe*/", page_safe.JS, 1)
        .replace("/*MOD:day*/", page_day.JS, 1)
        .replace("/*MOD:copy*/", page_copy.JS, 1)
        .replace("/*MOD:export*/", page_export.JS, 1)
        .replace("/*MOD:heading*/", page_heading.JS, 1)
        .replace("/*MOD:quality*/", page_quality.JS, 1)
        .replace("/*MOD:access*/", page_access.JS, 1)
        .replace("__CAP_PATS__", cap_patterns_json(), 1)
    )


PAGE = _compose_page()
