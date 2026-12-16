"""The .bdash file: one dashboard, sealed (encrypted and signed), made with the same envelope as a published map
(pubmap/pack.py) and opened by the same viewer code (pubmap/web/lib/bpack.mjs).

    "BDASH1\\n"  u32 header length  header (JSON: v, id, rev, n, exp?, pw?)  AES-256-GCM ciphertext
    plaintext:  64-byte Ed25519 signature  u32 index length  index (JSON)  the parts, one after the other
    parts: dash.json.gz (what the page draws)  xf.json.gz (the numbers the page filters)  thumbs.bin (photos)

The header is all that a host can read. It says only the dashboard's random id, the revision, when the file stops
opening (exp) and, with a password, the salt and the wrapped key. Everything in it is bound to the encryption.

Password (optional): the file's key is HMAC-SHA256(link key, random key); the random key is wrapped with a key made
from the password (PBKDF2-SHA256, 600,000 rounds). A leaked link alone cannot open the file, and neither can the
password and the file without the link.

Expiry: exp is in the header and in the signed index; the viewer refuses an expired file and erases its copy.
"""
import hashlib
import hmac
import os
import time
import unicodedata

from ..pubmap import pack
from ..secure import crypto

MAGIC = b"BDASH1\n"
SIGN_TAG = b"biruni-bdash-1\n"
MAX_FILE = 25_000_000                  # the viewer refuses more (web/lib/bpack.mjs)
MAX_JSON = 40_000_000                  # what any one part may unpack to
WARN_FILE = 5_000_000
ITERATIONS = 600_000
VIEWER_URL = "https://map.biruni-gis.com/d/"
PUB_CHARS = pack.PUB_CHARS
PARTS = ("dash.json.gz", "xf.json.gz", "thumbs.bin")
WRAP_AAD = b"biruni-bdash-pw"
PackError = pack.PackError

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = (-121665 * pow(121666, P - 2, P)) % P


# ---- Ed25519 points: only to refuse keys that sign for everybody (a small order key) ---------------------------
def _decode(b):
    """-> the point (x, y) or None when the 32 bytes are not a point of the curve"""
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    if y >= P:
        return None
    u, v = (y * y - 1) % P, (D * y * y + 1) % P
    x = (u * pow(v, 3, P) * pow(u * pow(v, 7, P), (P - 5) // 8, P)) % P
    if (v * x * x - u) % P:
        x = (x * pow(2, (P - 1) // 4, P)) % P
        if (v * x * x - u) % P:
            return None
    if x == 0 and sign:
        return None
    return ((P - x) % P if x & 1 != sign else x, y)


def _add(a, b):
    (x1, y1), (x2, y2) = a, b
    t = D * x1 * x2 * y1 * y2 % P
    return ((x1 * y2 + x2 * y1) * pow(1 + t, P - 2, P) % P, (y1 * y2 + x1 * x2) * pow(1 - t, P - 2, P) % P)


def small_order(pub):
    """True when the key is not a point of the curve, or has an order that divides 8: whoever holds such a key can
    sign anything. A real signer's key never is."""
    a = _decode(bytes(pub)) if len(pub) == 32 else None
    if a is None:
        return True
    for _ in range(3):
        a = _add(a, a)
    return a == (0, 1)


# ---- the file ----------------------------------------------------------------------------------------------------
def _file_key(link_key, dek):
    return hmac.new(link_key, dek, hashlib.sha256).digest()


def _kdf(password, salt, rounds):
    # NFC, as in bpack.mjs: the same letters typed on another keyboard must give the same key
    return hashlib.pbkdf2_hmac("sha256", unicodedata.normalize("NFC", password).encode("utf-8"), salt, rounds, 32)


def pack_dashboard(parts, info, key, seed, dash_id, rev, exp=None, password=""):
    """parts: {name: bytes}; info: what the viewer shows (title, by, widgets...). exp: epoch seconds, or None.
    -> the bytes of the file. key: the 32 bytes of the link."""
    crypto._vendor()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(key) != 32:
        raise PackError("key")
    bad = [n for n in parts if n not in PARTS]
    if bad:
        raise PackError("part " + bad[0])
    header, use = {}, key
    info = dict(info, **({"exp": int(exp)} if exp else {}))
    if exp:
        header["exp"] = int(exp)
    if password:
        dek, salt, nonce = os.urandom(32), os.urandom(16), os.urandom(12)
        wrapped = AESGCM(_kdf(password, salt, ITERATIONS)).encrypt(nonce, dek, WRAP_AAD)
        header["pw"] = {"s": crypto.b64(salt), "i": ITERATIONS, "n": crypto.b64(nonce), "w": crypto.b64(wrapped)}
        use = _file_key(key, dek)
    blob = pack.pack(parts, info, use, seed, dash_id, rev, MAGIC, SIGN_TAG, header)
    if len(blob) > MAX_FILE:
        raise PackError("too large")
    return blob


def read_header(blob):
    h, _head = pack.read_header(blob, MAGIC)
    return h


def needs_password(blob):
    return bool(read_header(blob).get("pw"))


def unpack_dashboard(blob, key, pub=None, password="", now=None):
    """Open and check a file. -> (index, {name: bytes}). pub: the expected signer (hex, or its first characters).
    Raises PackError: not a file of ours, expired, password, wrong password, wrong key or altered file, signature..."""
    crypto._vendor()
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(blob) > MAX_FILE:
        raise PackError("too large")
    h = read_header(blob)
    exp = h.get("exp")
    if exp is not None and (not isinstance(exp, int) or exp < (now if now is not None else time.time())):
        raise PackError("expired")
    use = key
    pw = h.get("pw")
    if pw:
        if not password:
            raise PackError("password")
        try:
            dek = AESGCM(_kdf(password, crypto.unb64(pw["s"]), int(pw["i"]))).decrypt(
                crypto.unb64(pw["n"]), crypto.unb64(pw["w"]), WRAP_AAD)
        except (InvalidTag, ValueError, KeyError, TypeError) as e:
            raise PackError("wrong password") from e
        use = _file_key(key, dek)
    index, parts = pack.unpack(blob, use, pub, MAGIC, SIGN_TAG, MAX_FILE)
    if small_order(bytes.fromhex(str(index.get("pub")))):
        raise PackError("signer")
    if index.get("exp") != exp:
        raise PackError("header")
    return index, parts


def link(key, pub_hex, file_id="", base=VIEWER_URL):
    """The address to share. The key stays after '#': browsers never send that part to any server."""
    return pack.link(key, pub_hex, file_id, base)


def new_id():
    return pack.new_id()
