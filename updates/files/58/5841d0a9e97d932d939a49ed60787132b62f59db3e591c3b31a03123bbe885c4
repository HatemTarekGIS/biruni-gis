"""Cryptographic building blocks of locked files. Nothing here is imported at start-up: the bundled
'cryptography' library is loaded on first use.

- Keys from passwords: Argon2id (256 MiB, 4 passes, 4 lanes) with a random 16-byte salt per user;
  scrypt (N=2^17, r=8) where Argon2id is missing. The parameters are stored with each user, so they can
  be raised later without breaking older files.
- Data: AES-256-GCM, a random 96-bit nonce per message, and associated data that binds each ciphertext to
  its file family and its role (a layer's data cannot be swapped for another's).
- Signatures: Ed25519.
- Entries only the administrator may read (the activity log): X25519 + HKDF-SHA256 + AES-256-GCM to the
  administrator's box key."""
import base64
import hashlib
import json
import os
import zlib

ARGON2 = {"alg": "argon2id", "m": 262144, "t": 4, "p": 4}
SCRYPT = {"alg": "scrypt", "n": 1 << 17, "r": 8, "p": 1}


class CryptoError(Exception):
    """Decryption failed: a wrong key or password, or altered bytes."""


def _vendor():
    from ..vendor import ensure_vendor

    ensure_vendor()


def b64(data):
    return base64.b64encode(bytes(data)).decode("ascii")


def unb64(text):
    return base64.b64decode(text or "")


def canonical(obj):
    """The exact bytes that are signed: sorted keys, no spaces, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data):
    import tempfile
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def random_key():
    return os.urandom(32)


# ---- keys from passwords ------------------------------------------------------------------------------
def new_kdf():
    """Fresh key-derivation parameters (with a new salt) for one password."""
    _vendor()
    try:
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id  # noqa: F401

        params = dict(ARGON2)
    except ImportError:
        params = dict(SCRYPT)
    params["salt"] = b64(os.urandom(16))
    return params


def derive(password, params):
    """The 32-byte key of a password with the stored parameters (slow on purpose: ~0.3 s, 256 MiB)."""
    _vendor()
    pw = str(password).encode("utf-8")
    try:
        if len(params["salt"]) > 128:
            raise ValueError
        salt = unb64(params["salt"])
        p = params["p"]
        if not 8 <= len(salt) <= 64 or type(p) is not int or not 1 <= p <= 16:
            raise ValueError
        if params["alg"] == "argon2id":
            m, t = params["m"], params["t"]
            if type(m) is not int or type(t) is not int or not (8*p <= m <= 524288 and 1 <= t <= 8):
                raise ValueError
        elif params["alg"] == "scrypt":
            n, r = params["n"], params["r"]
            if (type(n) is not int or type(r) is not int or not 2 <= n <= 1 << 20 or n & (n-1)
                    or not 1 <= r <= 32 or n*r*128 > 512 << 20 or n*r*p > 1 << 23):
                raise ValueError
    except (KeyError, ValueError, TypeError) as e:
        raise CryptoError("unknown key derivation") from e
    if params.get("alg") == "argon2id":
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

        return Argon2id(salt=salt, length=32, iterations=int(params["t"]), lanes=int(params["p"]),
                        memory_cost=int(params["m"])).derive(pw)
    if params.get("alg") == "scrypt":
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

        return Scrypt(salt=salt, length=32, n=int(params["n"]), r=int(params["r"]), p=int(params["p"])).derive(pw)
    raise CryptoError("unknown key derivation")


def hkdf(secret, salt, info, length=32):
    _vendor()
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


# ---- authenticated encryption ------------------------------------------------------------------------
def seal(key, data, aad=b"", compress=False):
    """nonce + AES-256-GCM(data); compress=True deflates first (a flag byte says which)."""
    _vendor()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    body = (b"\x01" + zlib.compress(bytes(data), 1)) if compress else (b"\x00" + bytes(data))
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, body, aad)


def unseal(key, blob, aad=b"", max_size=None):
    """The data sealed by seal(). ``max_size`` caps the size once decompressed: a few compressed megabytes can
    expand to gigabytes (a "zip bomb") - a server opening messages from others must set it."""
    _vendor()
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if max_size is None:
        max_size = MAX_BLOB
    blob = bytes(blob)
    if len(blob) < 29:
        raise CryptoError("too short")
    try:
        body = AESGCM(key).decrypt(blob[:12], blob[12:], aad)
    except InvalidTag as e:
        raise CryptoError("wrong key or altered data") from e
    if body[:1] != b"\x01":
        if max_size is not None and len(body) - 1 > max_size:
            raise CryptoError("too large")
        return body[1:]
    d = zlib.decompressobj()
    out = d.decompress(body[1:], max_size + 1)
    if len(out) > max_size or d.unconsumed_tail or not d.eof:
        raise CryptoError("too large")
    return out


def seal_json(key, obj, aad=b""):
    return b64(seal(key, canonical(obj), aad, compress=True))


def unseal_json(key, text, aad=b"", max_size=None):
    return json.loads(unseal(key, unb64(text), aad, max_size=max_size).decode("utf-8"))


# Largest sizes (once decompressed) that locked files of the user's own may hold: a few compressed megabytes must not
# fill the memory of this computer (PC-F16). Messages from others have their own, smaller caps (team/wire.py).
MAX_BLOB = 2 * 1024 ** 3        # one layer's data, a project's contents
MAX_META = 64 * 1024 ** 2       # a table of records, a layer's description
MAX_SMALL = 1024 ** 2           # a key, a wrapped key


# ---- signatures -----------------------------------------------------------------------------------------
def public_key(seed):
    _vendor()
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ed25519

    return ed25519.Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(
        ser.Encoding.Raw, ser.PublicFormat.Raw)


def sign(seed, msg):
    _vendor()
    from cryptography.hazmat.primitives.asymmetric import ed25519

    return ed25519.Ed25519PrivateKey.from_private_bytes(seed).sign(msg)


def verify(pub, sig, msg):
    _vendor()
    from cryptography.hazmat.primitives.asymmetric import ed25519

    try:
        ed25519.Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
        return True
    except Exception:  # noqa: BLE001 - any failure is "not valid"
        return False


# ---- signing key files ------------------------------------------------------------------------------------------
BKS1 = "BKS1"


def protect_seed(seed, passphrase):
    """The text of a protected signing-key file (BKS1): the 32-byte seed sealed with AES-256-GCM under a key made from
    the passphrase with scrypt (N=2^17, r=8). Nothing else of the seed is in the file."""
    if len(seed) != 32:
        raise CryptoError("a signing seed has 32 bytes")
    if not passphrase:
        raise CryptoError("a passphrase is needed")
    kdf = dict(SCRYPT, salt=b64(os.urandom(16)))
    blob = seal(derive(passphrase, kdf), bytes(seed), BKS1.encode("ascii"))
    return BKS1 + "\n" + json.dumps({"kdf": kdf, "blob": b64(blob)}, sort_keys=True) + "\n"


def is_protected_seed(text):
    return str(text or "").lstrip().startswith(BKS1)


def load_signing_seed(path, passphrase=None, ask=None):
    """The 32-byte signing seed in the key file ``path``: the plain hex file the publisher has used until now (64 hex
    characters, no question asked), or a protected one (BKS1, see protect_seed) whose passphrase is ``passphrase`` or,
    when that is None, asked with ``ask`` (getpass). CryptoError for a wrong passphrase or a file that is neither."""
    with open(path, encoding="ascii", errors="replace") as f:
        text = f.read().strip()
    if is_protected_seed(text):
        body = text[len(BKS1):].strip()
        try:
            info = json.loads(body)
            kdf, blob = info["kdf"], unb64(info["blob"])
        except (ValueError, KeyError, TypeError) as e:
            raise CryptoError("not a protected signing key file") from e
        if passphrase is None:
            if ask is None:
                import getpass

                ask = getpass.getpass
            passphrase = ask("Passphrase of the signing key: ")
        seed = unseal(derive(passphrase, kdf), blob, BKS1.encode("ascii"))
    else:
        try:
            seed = bytes.fromhex(text)
        except ValueError as e:
            raise CryptoError("not a signing key file") from e
    if len(seed) != 32:
        raise CryptoError("not a signing key file")
    return seed


def fingerprint(pub):
    h = hashlib.sha256(pub).hexdigest()[:16].upper()
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


# ---- sealed boxes to the administrator ------------------------------------------------------------------
def box_keypair():
    _vendor()
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import x25519

    priv = x25519.X25519PrivateKey.generate()
    raw = priv.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())
    return raw, priv.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)


def box_seal(pub, data, aad=b""):
    """Encrypts for the holder of the X25519 key 'pub' only: (ephemeral public key, ciphertext)."""
    _vendor()
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import x25519

    eph = x25519.X25519PrivateKey.generate()
    eph_pub = eph.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    shared = eph.exchange(x25519.X25519PublicKey.from_public_bytes(pub))
    key = hkdf(shared, eph_pub + pub, b"biruni-locked-box")
    return eph_pub, seal(key, data, aad, compress=True)


def box_public(priv):
    """The X25519 public key of a private one (32 bytes each)."""
    _vendor()
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import x25519

    return x25519.X25519PrivateKey.from_private_bytes(priv).public_key().public_bytes(ser.Encoding.Raw,
                                                                                      ser.PublicFormat.Raw)


def box_open(priv, eph_pub, blob, aad=b""):
    _vendor()
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import x25519

    me = x25519.X25519PrivateKey.from_private_bytes(priv)
    pub = me.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    shared = me.exchange(x25519.X25519PublicKey.from_public_bytes(eph_pub))
    return unseal(hkdf(shared, eph_pub + pub, b"biruni-locked-box"), blob, aad, max_size=MAX_META)


# ---- the recovery key -------------------------------------------------------------------------------------
_B32 = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I, O, 0, 1: easy to copy by hand


def new_recovery_code():
    """160 random bits written as 8 groups of 4 characters, e.g. 7KQM-2XHD-…"""
    n = int.from_bytes(os.urandom(20), "big")
    chars = []
    for _ in range(32):
        n, r = divmod(n, 32)
        chars.append(_B32[r])
    s = "".join(chars)
    return "-".join(s[i:i + 4] for i in range(0, 32, 4))


def normalize_recovery_code(text):
    return "".join(ch for ch in str(text or "").upper() if ch.isascii() and ch.isalnum())


def recovery_key(code, family):
    """The 32-byte key of a recovery code. The code has 160 random bits, so a fast derivation is enough."""
    s = normalize_recovery_code(code)
    if len(s) != 32 or any(ch not in _B32 for ch in s):
        raise CryptoError("not a recovery key")
    return hkdf(s.encode("ascii"), family.encode("ascii"), b"biruni-locked-recovery")
