"""The set manifest a phone seals into each part of an export file, read when the office imports the file.

A day's work can be several .bfx files (a part is 200 MB at most, 50 MB on an iPhone). Each part carries one more sealed
item, the manifest: which set it belongs to, which part it is, and every item of the whole set with its hash, so the
office can say "part 2 of 3 is missing" and "two photos could not be read on the phone" instead of staying silent.

The manifest is only ever opened by an import of a file (bundle.import_bundle); one posted over a live link meets
PhotoStore.save, which refuses it like any item that is not a photo. Everything in it comes from a phone that may be
hostile, so every field is checked here (type, length, count, finite numbers) and the state kept on disk is capped and
pruned. The device signature covers only id, time and the bytes, which is why the sender is also checked the way a job
state item's sender is, and why a part's rows must equal the index of the very file they came in.

Nothing here deletes or changes a photo: the manifest is information, kept in <photo folder>\\exports\\<device>-<set>.json.
"""
import hashlib
import json
import math
import os
import re
import threading
import time

from .server import DEV_RE, ID_RE, BlockedDeviceError, _text

MAGIC = b"BXM1"
VERSION = 1
FOLDER = "exports"
KIND = "biruni-xm"        # the first key of every state file: pruning touches only files that start with it
SET_RE = re.compile(r"^[a-z0-9]{8,16}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
WHY = ("read", "seal")    # an item the phone could not read / could not seal for this office
MAX_PAYLOAD = 1024 * 1024
MAX_STATE_BYTES = 1024 * 1024
MAX_PARTS = 64
MAX_ITEMS = 5000
MAX_LEFT = 500
MAX_SETS_PER_DEVICE = 64
MAX_FILES = 2000
MAX_QUERY = 64            # set ids status() looks at in one call
MIN_MADE = 1577836800000  # 2020-01-01: no phone made an export before that
_STATE_NAME = re.compile(r"^(?P<dev>[A-Za-z0-9_-]+)-(?P<set>[a-z0-9]{8,16})\.json$")
_LOCK = threading.Lock()


def _int(v, lo, hi):
    """An integer in [lo, hi] (a float with no fraction counts), else None; bool and non-finite never do."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float):
        if not math.isfinite(v) or v != int(v):
            return None
        v = int(v)
    return v if lo <= v <= hi else None


def clean(payload):
    """The checked manifest (a dict) from a sealed payload that starts with b"BXM1", or None when it fails any bound."""
    from .bundle import MAX_ITEM_BYTES

    if not isinstance(payload, (bytes, bytearray)) or not 4 < len(payload) <= MAX_PAYLOAD or bytes(payload[:4]) != MAGIC:
        return None
    try:
        doc = json.loads(bytes(payload[4:]).decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict) or not {"v", "set", "part", "made", "items"} <= set(doc) <= {
            "v", "set", "part", "made", "dev", "items", "left"}:
        return None
    if _int(doc["v"], VERSION, VERSION) is None:
        return None
    sid = doc["set"]
    if not isinstance(sid, str) or not SET_RE.match(sid):
        return None
    part = doc["part"]
    if not isinstance(part, list) or len(part) != 2:
        return None
    i, n = _int(part[0], 1, MAX_PARTS), _int(part[1], 1, MAX_PARTS)
    if i is None or n is None or i > n:
        return None
    made = doc["made"]
    if isinstance(made, bool) or not isinstance(made, (int, float)) or not math.isfinite(made):
        return None
    if not MIN_MADE <= made <= time.time() * 1000 + 2 * 86400000:
        return None
    dev = doc.get("dev", "")
    if not isinstance(dev, str) or len(dev) > 64 or (dev and not DEV_RE.match(dev)):
        return None
    rows = doc["items"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ITEMS:
        return None
    items, seen = [], set()
    for r in rows:
        if not isinstance(r, list) or len(r) != 4:
            return None
        rid, sha, size, rp = r
        if not isinstance(rid, str) or not ID_RE.match(rid) or rid in seen:
            return None
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            return None
        size, rp = _int(size, 1, MAX_ITEM_BYTES), _int(rp, 1, n)
        if size is None or rp is None:
            return None
        seen.add(rid)
        items.append([rid, sha, size, rp])
    rows = doc.get("left", [])
    if not isinstance(rows, list) or len(rows) > MAX_LEFT:
        return None
    left = []
    for r in rows:
        if not isinstance(r, list) or len(r) != 2:
            return None
        rid, why = r
        if not isinstance(rid, str) or not ID_RE.match(rid) or rid in seen or why not in WHY:
            return None
        seen.add(rid)
        left.append([rid, why])
    return {"v": VERSION, "set": sid, "part": [i, n], "made": int(made), "dev": dev, "items": items, "left": left}


def state_id_set(store):
    """The ids of state items (job states, consent records) the office already holds."""
    return store.jobs.state_ids() | set(getattr(store, "consents", ()))


def present(store, item_id, state_ids=None):
    """True when the item is already at the office: a full photo whose file is on disk, or a state item / consent record.
    bundle.import_bundle and status() both ask exactly this, so "already here" means one thing."""
    rec = store.records.get(item_id)
    if rec and not rec.get("preview") and rec.get("photo") and os.path.isfile(rec["photo"]):
        return True
    if state_ids is None:
        state_ids = state_id_set(store)
    return item_id in state_ids


def _dir(folder):
    return os.path.join(folder, FOLDER)


def _lsha(m):
    """One hash of everything a part's manifest says about the set (not which part it is): two parts of one set agree."""
    body = json.dumps([m["set"], m["part"][1], m["items"], m["left"]], separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def take(store, meta, payload, folder, part_rows=None):
    """Record one manifest in the store's folder. The result says what happened: {"taken": True, "set", "dev", "by", "part"}
    when it was recorded, else {"taken": False, "why": "malformed"|"unverified"|"conflict"|"space"|"io", "set": id or ""}.

    part_rows is {item id: sha} for the other items of the file the manifest came in; when given, the rows the manifest
    claims for its own part must be exactly those (a part whose list and index disagree is not trusted)."""
    m = clean(payload)
    if m is None:
        sid = str(meta.get("id") or "")[3:] if isinstance(meta, dict) else ""
        return {"taken": False, "why": "malformed", "set": sid if SET_RE.match(sid) else ""}
    sid = m["set"]
    bad = lambda why: {"taken": False, "why": why, "set": sid}   # noqa: E731
    if not isinstance(meta, dict) or meta.get("xm") != 1 or meta.get("id") != "xm-" + sid:
        return bad("unverified")
    by = _text(meta.get("surveyor") or meta.get("by"), 40)
    raw_dev = meta.get("device_id")
    dev_cand = str(raw_dev if raw_dev not in (None, "") else (m["dev"] or "")).strip()
    rec = {"id": meta["id"], "by": by, "surveyor": by, "device_id": dev_cand[:64]}
    sk = _text(meta.get("sk"), 64)
    try:
        with store.lock:
            store._check_sender(rec, sk, meta, bytes(payload))
    except BlockedDeviceError:
        return bad("unverified")
    except OSError:
        return bad("io")
    by = rec.get("by") or by      # a personal QR code binds the member's name too
    if sk:
        dev = rec["device_id"]    # bound to the office's own record of that member, as for a job state item
    else:
        dev = dev_cand
        if raw_dev not in (None, "") and m["dev"] and str(raw_dev).strip() != m["dev"]:
            return bad("unverified")
    if not isinstance(dev, str) or not DEV_RE.match(dev):
        return bad("unverified")
    if part_rows is not None:
        mine = {r[0]: r[1] for r in m["items"] if r[3] == m["part"][0]}
        if mine != dict(part_rows):
            return bad("unverified")
    if not store.has_room(2 * MAX_PAYLOAD):
        return bad("space")
    name = "%s-%s.json" % (dev, sid)
    path = os.path.join(_dir(folder), name)
    try:
        with _LOCK:
            os.makedirs(_dir(folder), exist_ok=True)
            seen = {m["part"][0]}
            first = last = int(time.time())
            if os.path.isfile(path) and os.path.getsize(path) <= MAX_STATE_BYTES + 4096:
                try:
                    with open(path, encoding="utf-8") as f:
                        old = json.load(f)
                    if (old.get("kind") == KIND and old.get("lsha") == _lsha(m) and old.get("n") == m["part"][1]
                            and isinstance(old.get("seen"), list)):
                        seen |= {p for p in (_int(x, 1, MAX_PARTS) for x in old["seen"]) if p}
                        first = _int(old.get("first"), 0, 1 << 40) or first
                    else:
                        return bad("conflict")    # another list under the same set id: the first one stays
                except (OSError, ValueError):
                    pass                          # an unreadable state file is written again
            doc = {"kind": KIND, "v": VERSION, "set": sid, "dev": dev, "by": by, "made": m["made"], "n": m["part"][1],
                   "seen": sorted(seen), "first": first, "last": last, "lsha": _lsha(m),
                   "items": [[r[0], r[3]] for r in m["items"]], "left": m["left"]}
            body = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(body) > MAX_STATE_BYTES:
                return bad("malformed")
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            _prune(folder, dev)
    except OSError:
        return bad("io")
    return {"taken": True, "set": sid, "dev": dev, "by": by, "part": m["part"]}


def _ours(path):
    """True when the file is a state file of this module (it starts with its marker), so pruning never touches others."""
    try:
        with open(path, "rb") as f:
            return f.read(len(KIND) + 12).startswith(('{"kind":"%s"' % KIND).encode("ascii"))
    except OSError:
        return False


def _prune(folder, dev):
    """At most MAX_SETS_PER_DEVICE sets for a device and MAX_FILES in all; the oldest go first."""
    d = _dir(folder)
    found = []
    for name in os.listdir(d):
        mt = _STATE_NAME.match(name)
        if not mt:
            continue
        p = os.path.join(d, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        found.append((st.st_mtime, name, mt.group("dev"), p))
    if len(found) <= MAX_FILES and sum(1 for f in found if f[2] == dev) <= MAX_SETS_PER_DEVICE:
        return
    found = [f for f in found if _ours(f[3])]    # only over the caps are files opened, and only ours are counted
    found.sort()
    drop = []
    mine = [f for f in found if f[2] == dev]
    drop += mine[:max(0, len(mine) - MAX_SETS_PER_DEVICE)]
    rest = [f for f in found if f not in drop]
    drop += rest[:max(0, len(rest) - MAX_FILES)]
    for _mt, _name, _dev, p in drop:
        if _ours(p):
            try:
                os.remove(p)
            except OSError:
                pass


def _read_state(path):
    try:
        if os.path.getsize(path) > MAX_STATE_BYTES + 4096:
            return None
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict) or doc.get("kind") != KIND or not isinstance(doc.get("items"), list):
        return None
    n = _int(doc.get("n"), 1, MAX_PARTS)
    seen = doc.get("seen")
    if n is None or not isinstance(seen, list) or not isinstance(doc.get("left"), list):
        return None
    return doc, n, sorted({p for p in (_int(x, 1, n) for x in seen) if p})


def status(store, folder, set_ids):
    """For each set id, which parts arrived, which are missing and how many items are at the office: [] for none.
    Each entry: set, dev, by, made, parts (n), seen, missing, items (in the set), here (already at the office), left."""
    out = []
    d = _dir(folder)
    if not os.path.isdir(d):
        return out
    wanted = []
    for s in list(set_ids or ())[:MAX_QUERY]:
        if isinstance(s, str) and SET_RE.match(s) and s not in wanted:
            wanted.append(s)
    if not wanted:
        return out
    names = os.listdir(d)
    sids = None
    for s in wanted:
        for name in sorted(names):
            mt = _STATE_NAME.match(name)
            if not mt or mt.group("set") != s:
                continue
            got = _read_state(os.path.join(d, name))
            if got is None:
                continue
            doc, n, seen = got
            if sids is None:
                sids = state_id_set(store)
            ids = [r[0] for r in doc["items"] if isinstance(r, list) and r and isinstance(r[0], str)][:MAX_ITEMS]
            here = sum(1 for i in ids if present(store, i, sids))
            out.append({"set": s, "dev": mt.group("dev"), "by": _text(doc.get("by"), 40), "made": doc.get("made"),
                        "parts": n, "seen": seen, "missing": [p for p in range(1, n + 1) if p not in seen],
                        "items": len(ids), "here": here, "left": len(doc["left"])})
    return out
