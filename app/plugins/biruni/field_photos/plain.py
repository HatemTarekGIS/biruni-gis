"""A plain item: a photo that is not encrypted, but still provably from this office's QR code.

The office chooses whether phones seal their photos for its key (envelope.py) or send them as normal pictures (the
default for a new office). A plain item is the picture itself with a short tail, so any picture viewer opens it:

    DATA | META | TAG (32) | length of META (4 bytes, big-endian) | "BPL1"

  DATA   the picture (or a checklist state / consent record), untouched
  META   the same JSON a sealed item carries inside, without the field member's secret code ("sk"): the office's
         Drive folder is open to the whole team, so the code must never be readable there
  TAG    HMAC-SHA256(Kp, "BPL1|" + hex(SHA-256(DATA)) + "|" + hex(SHA-256(META)))
  Kp     HMAC-SHA256(pa, "sk|" + sk), pa = SHA-256("biruni-plain-auth-1:" + the office's bridge key)

Only a phone that scanned the office's code can make the tag, and it says which member's code it was. It proves
where an item came from; it hides nothing.

The phone page has the same code in JS (server.py PAGE, plainWrap); tests/test_plain_photos.py checks both make the
very same bytes.
"""
import hashlib
import hmac
import json
import os

MAGIC = b"BPL1"
TAG = 32
TAIL = TAG + 4 + len(MAGIC)
MAX_META = 64 * 1024
KEEP = 6                       # the office keys remembered: items made under a replaced QR code still open
FILE = "plain-auth.key"


class PlainError(ValueError):
    """Not a plain item this office accepts (the message says why, in English, for the log)."""


def auth(k):
    """pa: what a bridge key gives for checking plain items (the bridge key cannot be worked out from it)."""
    return hashlib.sha256(("biruni-plain-auth-1:" + str(k)).encode("utf-8")).digest()


def item_key(pa, sk=""):
    return hmac.new(bytes(pa), ("sk|" + (sk or "")).encode("utf-8"), hashlib.sha256).digest()


def _tag(kp, data_sha, meta_sha):
    return hmac.new(kp, ("BPL1|" + data_sha + "|" + meta_sha).encode("ascii"), hashlib.sha256).digest()


def wrap(data, meta, pa, sk=""):
    """(data, meta) as a plain item. "sk" is taken out of the meta: the tag stands for it."""
    data = bytes(data)
    if data[:1] in (b"\x01", b"\x02"):
        raise PlainError("looks like a sealed item")
    m = json.dumps({a: b for a, b in meta.items() if a != "sk"}, ensure_ascii=False,
                   separators=(",", ":")).encode("utf-8")
    if len(m) > MAX_META:
        raise PlainError("too much data")
    tag = _tag(item_key(pa, sk), hashlib.sha256(data).hexdigest(), hashlib.sha256(m).hexdigest())
    return data + m + tag + len(m).to_bytes(4, "big") + MAGIC


def is_plain(blob):
    """The shape only: nothing is trusted yet. A sealed item (first byte 1 or 2) is never taken for a plain one."""
    return len(blob) > TAIL and bytes(blob[:1]) not in (b"\x01", b"\x02") and bytes(blob[-4:]) == MAGIC


def open_item(blob, pas, sks=()):
    """A plain item -> (meta, data). pas: the office's auth keys, newest first; sks: every field member's code.
    meta["sk"] is the code that made the tag (absent for the shared QR code), never what the item says."""
    blob = bytes(blob)
    if not is_plain(blob):
        raise PlainError("not a plain photo")
    n = int.from_bytes(blob[-8:-4], "big")
    end = len(blob) - TAIL
    if not 2 <= n <= MAX_META or n >= end:
        raise PlainError("damaged")
    data, m, tag = blob[:end - n], blob[end - n:end], blob[end:end + TAG]
    d_sha, m_sha = hashlib.sha256(data).hexdigest(), hashlib.sha256(m).hexdigest()
    for pa in pas:
        for sk in [""] + [s for s in sks if s]:
            if hmac.compare_digest(_tag(item_key(pa, sk), d_sha, m_sha), tag):
                try:
                    meta = json.loads(m.decode("utf-8"))
                except (ValueError, RecursionError) as e:
                    raise PlainError("damaged") from e
                if not isinstance(meta, dict):
                    raise PlainError("damaged")
                meta.pop("sk", None)
                if sk:
                    meta["sk"] = sk
                return meta, data
    raise PlainError("not from this office's code")


def codes(surveyor_keys):
    """Every field member's secret code (revoked ones too: PhotoStore.save says why it refuses them)."""
    out = []
    for s in ((surveyor_keys or {}).get("surveyors") or {}).values():
        sec = str((s or {}).get("secret") or "")
        if sec:
            out.append(sec)
    return out


# ---- the office keys this computer has used (protected for this Windows user) ----------------------------------------
def remembered(folder):
    from .tunnel import unprotect

    try:
        with open(os.path.join(folder, FILE), encoding="ascii") as f:
            rows = json.loads(unprotect(f.read().strip()) or "[]")
        return [bytes.fromhex(r) for r in rows if isinstance(r, str) and len(r) == 64][:KEEP]
    except (OSError, ValueError, TypeError):
        return []


def remember(folder, k):
    """Put this bridge key's auth key first in the list; returns the list. Photos a phone took before the QR code was
    replaced, and that arrive later in a backup file or through another phone, still open."""
    from .tunnel import protect

    pa = auth(k)
    old = remembered(folder)
    if old[:1] == [pa]:
        return old
    rows = ([pa] + [x for x in old if x != pa])[:KEEP]
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, FILE)
        with open(path + ".tmp", "w", encoding="ascii") as f:
            f.write(protect(json.dumps([x.hex() for x in rows])))
        os.replace(path + ".tmp", path)
    except OSError:
        pass                   # this run still knows them
    return rows


# ---- do the office's keys still matter? --------------------------------------------------------------------------------
LAST_SEALED = "biruni/field-photos/last-sealed"     # when a sealed photo came in last (seconds), or sealing was turned off
QUIET_DAYS = 30


def keys_quiet(folder, setting, now):
    """Nothing depends on the office's keys: photos come as normal pictures, no sealed one came for a month, and the
    encrypted Google Drive archive (its password travels in the key backup) is not in use. setting: (name, default)."""
    from . import recipients

    if not recipients.is_plain(folder):
        return False
    try:
        if now - float(setting(LAST_SEALED, 0) or 0) < QUIET_DAYS * 86400:
            return False
    except (TypeError, ValueError):
        return False
    return str(setting("biruni/field-photos/drive-archive-format", "") or "") != "aes"
