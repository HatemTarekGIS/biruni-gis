"""The .bmap file: one map, encrypted and signed (SPEC.md).

    "BMAP1\\n"  u32 header length  header (JSON: v, id, rev, n = nonce)  AES-256-GCM ciphertext
    plaintext:  64-byte Ed25519 signature  u32 index length  index (JSON)  the parts, one after the other

The header is all that a host can read: a random map id and the revision number. Everything before the ciphertext is
bound to it (associated data). The signature covers the header and the SHA-256 of all that follows it, so whoever has
the link can open the map but cannot make another one that passes for the publisher's.
"""
import hashlib
import json
import os
import struct

from ..secure import crypto

MAGIC = b"BMAP1\n"
SIGN_TAG = b"biruni-bmap-1\n"
MAX_FILE = 25_000_000          # the viewer refuses more (web/app.js: MAX_FILE)
MAX_HEADER = 4096
VIEWER_URL = "https://map.biruni-gis.com/"
PUB_CHARS = 32                 # of the signer's public key, in the link


class PackError(Exception):
    pass


def new_id():
    return os.urandom(16).hex()


def b64u(data):
    return crypto.b64(data).replace("+", "-").replace("/", "_").rstrip("=")


def _signed(head, body, tag=SIGN_TAG):
    return tag + head + hashlib.sha256(body).digest()


def pack(parts, info, key, seed, map_id, rev, magic=MAGIC, tag=SIGN_TAG, header=None):
    """parts: {name: bytes}; info: what the viewer shows (title, layers...). -> the bytes of the file
    magic, tag, header: another kind of file made the same way (a dashboard: dashboard/pub_pack.py); header's
    entries are readable by a host, and bound to the encryption like the rest of the head."""
    crypto._vendor()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(key) != 32:
        raise PackError("key")
    files, off = {}, 0
    for name, data in parts.items():
        files[name] = [off, len(data)]
        off += len(data)
    index = crypto.canonical(dict(info, id=map_id, rev=int(rev), pub=crypto.public_key(seed).hex(), files=files))
    body = struct.pack(">I", len(index)) + index + b"".join(parts.values())
    nonce = os.urandom(12)
    h = crypto.canonical({**(header or {}), "v": 1, "id": map_id, "rev": int(rev), "n": crypto.b64(nonce)})
    head = magic + struct.pack(">I", len(h)) + h
    plain = crypto.sign(seed, _signed(head, body, tag)) + body
    return head + AESGCM(key).encrypt(nonce, plain, head)


def read_header(blob, magic=MAGIC):
    """-> (the header, the bytes before the ciphertext)"""
    blob = bytes(blob[:len(magic) + 4 + MAX_HEADER])
    if not blob.startswith(magic) or len(blob) < len(magic) + 4:
        raise PackError("not a Biruni map")
    n = struct.unpack(">I", blob[len(magic):len(magic) + 4])[0]
    end = len(magic) + 4 + n
    if n > MAX_HEADER or end > len(blob):
        raise PackError("header")
    try:
        h = json.loads(blob[len(magic) + 4:end].decode("utf-8"))
    except ValueError as e:
        raise PackError("header") from e
    if not isinstance(h, dict) or h.get("v") != 1:
        raise PackError("version")
    return h, blob[:end]


def unpack(blob, key, pub=None, magic=MAGIC, tag=SIGN_TAG, max_file=None):
    """Open and check a file. -> (index, {name: bytes}). pub: the expected signer (hex, or its first characters)."""
    crypto._vendor()
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(blob) > (max_file or MAX_FILE):
        raise PackError("too large")
    h, head = read_header(blob, magic)
    try:
        plain = AESGCM(key).decrypt(crypto.unb64(h.get("n")), bytes(blob[len(head):]), head)
    except (InvalidTag, ValueError) as e:
        raise PackError("wrong key or altered file") from e
    sig, body = plain[:64], plain[64:]
    n = struct.unpack(">I", body[:4])[0]
    index = json.loads(body[4:4 + n].decode("utf-8"))
    signer = str(index.get("pub"))
    if not crypto.verify(bytes.fromhex(signer), sig, _signed(head, body, tag)):
        raise PackError("signature")
    if pub and not signer.startswith(pub):
        raise PackError("another signer")
    if index.get("id") != h.get("id") or index.get("rev") != h.get("rev"):
        raise PackError("header")
    data = body[4 + n:]
    return index, {k: data[o:o + ln] for k, (o, ln) in index["files"].items()}


def link(key, pub_hex, file_id="", base=VIEWER_URL):
    """The address to share. The key stays after '#': browsers never send that part to any server."""
    return f"{base}#{'f=' + file_id + '&' if file_id else ''}k={b64u(key)}&p={pub_hex[:PUB_CHARS]}"
