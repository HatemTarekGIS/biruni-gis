"""A file as the bytes of one light transfer: a small header (name, size, checksum), then the content -
deflated, or sealed with a passphrase (AES-256-GCM, the key from Argon2id/scrypt) when the user gives one.

    "BLF1" | header length (4, big-endian) | header JSON | body                        (no passphrase)
    "BLF3" | header length (4) | {"kdf"} | sealed(header length (4) | header JSON | content)

A sealed file says nothing about itself: its name, size and checksum are inside the seal. "BLF2" (0.6.5 and
before: those three in clear) is still read.
"""
import hashlib
import json
import os
import struct
import zlib

from ..secure import crypto

MAGIC = b"BLF3"
MAGIC2 = b"BLF2"       # read only
MAX_FILE = 8 << 20
AAD = b"biruni-light-file-1"


class FileError(Exception):
    """Not a file sent by light, a wrong passphrase, or damaged content."""


def pack(name, content, passphrase=None):
    content = bytes(content)
    if len(content) > MAX_FILE:
        raise FileError("format")
    head = {"name": os.path.basename(str(name)) or "file", "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest()}
    if passphrase:
        kdf = crypto.new_kdf()
        prefix = MAGIC + _block({"kdf": kdf})
        return prefix + crypto.seal(crypto.derive(passphrase, kdf), _block(head) + content, prefix, compress=True)
    z = zlib.compress(content, 6)
    head["z"] = len(z) < len(content)
    return b"BLF1" + _block(head) + (z if head["z"] else content)


def _block(head):
    h = json.dumps(head, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(h)) + h


def _head(data, at):
    """The header JSON whose length stands at ``at``. -> (dict, where the body starts)"""
    if len(data) < at + 4:
        raise FileError("format")
    n = struct.unpack(">I", data[at:at + 4])[0]
    end = at + 4 + n
    if n > 16384 or end > len(data):
        raise FileError("format")
    try:
        head = json.loads(data[at + 4:end].decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise FileError("format") from None
    if not isinstance(head, dict):
        raise FileError("format")
    return head, end


def _sized(head):
    if type(head.get("size")) is not int or not 0 <= head["size"] <= MAX_FILE:
        raise FileError("format")
    return head


def header(data):
    """The header of packed bytes (raises FileError)."""
    data = bytes(data)
    if data[:4] not in (MAGIC, MAGIC2, b"BLF1") or not 8 <= len(data) <= MAX_FILE + 65536:
        raise FileError("format")
    head, body = _head(data, 4)
    if data[:4] != MAGIC:
        _sized(head)
    elif not isinstance(head.get("kdf"), dict):
        raise FileError("format")
    head["_body"] = body
    return head


def sealed(data):
    return bool(header(data).get("kdf"))


def unpack(data, passphrase=None):
    """(file name, content). FileError("passphrase") for a sealed file without the right passphrase."""
    head = header(data)
    body = bytes(data)[head["_body"]:]
    if head.get("kdf"):
        if not passphrase:
            raise FileError("passphrase")
        try:
            aad = bytes(data[:head["_body"]]) if data[:4] in (MAGIC, MAGIC2) else AAD
            limit = MAX_FILE + 16388 if data[:4] == MAGIC else head["size"]
            content = crypto.unseal(crypto.derive(passphrase, head["kdf"]), body, aad, max_size=limit)
        except (crypto.CryptoError, ValueError, TypeError, zlib.error):
            raise FileError("passphrase") from None
        if data[:4] == MAGIC:
            sealed_head, start = _head(content, 0)
            head, content = dict(_sized(sealed_head), kdf=head["kdf"]), content[start:]
    elif head.get("z"):
        d = zlib.decompressobj()
        try:
            content = d.decompress(body, head["size"] + 1)
            if not d.eof or d.unused_data:
                raise FileError("damaged")
        except zlib.error:
            raise FileError("damaged") from None
    else:
        content = body
    if len(content) != head["size"] or hashlib.sha256(content).hexdigest() != head.get("sha256"):
        raise FileError("damaged")
    name = os.path.basename(str(head.get("name") or "file").replace("\\", "/")) or "file"
    from pathlib import PureWindowsPath
    if ((data[:4] == b"BLF1" and head.get("kdf")) or ":" in name or PureWindowsPath(name).is_reserved()
            or name in (".", "..")):
        name = "file"
    return name, content
