"""A file as the bytes of one light transfer: a small header (name, size, checksum), then the content -
deflated, or sealed with a passphrase (AES-256-GCM, the key from Argon2id/scrypt) when the user gives one.

    "BLF2" | header length (4, big-endian) | header JSON | body
"""
import hashlib
import json
import os
import struct
import zlib

from ..secure import crypto

MAGIC = b"BLF2"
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
        head["kdf"] = kdf
    else:
        z = zlib.compress(content, 6)
        head["z"] = len(z) < len(content)
        body = z if head["z"] else content
    h = json.dumps(head, sort_keys=True, separators=(",", ":")).encode("utf-8")
    prefix = (MAGIC if passphrase else b"BLF1") + struct.pack(">I", len(h)) + h
    if passphrase:
        body = crypto.seal(crypto.derive(passphrase, kdf), content, prefix, compress=True)
    return prefix + body


def header(data):
    """The header of packed bytes (raises FileError)."""
    data = bytes(data)
    if data[:4] not in (MAGIC, b"BLF1") or not 8 <= len(data) <= MAX_FILE + 65536:
        raise FileError("format")
    n = struct.unpack(">I", data[4:8])[0]
    if n > 16384 or 8+n > len(data):
        raise FileError("format")
    try:
        head = json.loads(data[8:8 + n].decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise FileError("format") from None
    if not isinstance(head, dict) or type(head.get("size")) is not int or not 0 <= head["size"] <= MAX_FILE:
        raise FileError("format")
    head["_body"] = 8 + n
    return head


def sealed(data):
    return bool(header(data).get("kdf"))


def unpack(data, passphrase=None):
    """(file name, content). FileError("passphrase") for a sealed file without the right passphrase."""
    head = header(data)
    body = bytes(data)[head["_body"]:]
    size = int(head["size"])
    if head.get("kdf"):
        if not passphrase:
            raise FileError("passphrase")
        try:
            aad = bytes(data[:head["_body"]]) if data[:4] == MAGIC else AAD
            content = crypto.unseal(crypto.derive(passphrase, head["kdf"]), body, aad, max_size=size)
        except (crypto.CryptoError, ValueError, TypeError, zlib.error):
            raise FileError("passphrase") from None
    elif head.get("z"):
        d = zlib.decompressobj()
        try:
            content = d.decompress(body, size + 1)
            if not d.eof or d.unused_data:
                raise FileError("damaged")
        except zlib.error:
            raise FileError("damaged") from None
    else:
        content = body
    if len(content) != size or hashlib.sha256(content).hexdigest() != head.get("sha256"):
        raise FileError("damaged")
    name = os.path.basename(str(head.get("name") or "file").replace("\\", "/")) or "file"
    from pathlib import PureWindowsPath
    if (data[:4] != MAGIC and head.get("kdf")) or ":" in name or PureWindowsPath(name).is_reserved() or name in (".", ".."):
        name = "file"
    return name, content
