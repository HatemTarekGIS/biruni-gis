"""Sealed export bundle (.bfx) format and PC import for the Biruni no-loss program (Phase P2).

Layout of a `.bfx` file:
  "BFX1" (4 bytes) | index length (4 bytes, big-endian uint32) | JSON index (UTF-8) | concatenated sealed blobs

Index schema:
  {"v": 1, "items": [{"id": str, "size": int, "sha": str, "st": int}, ...]}

Rules:
  - The JSON index holds ONLY `id`, `size`, `sha` (SHA-256 of the sealed blob) and `st` (phone item state).
    It must NEVER hold surveyor names, coordinates, notes, timestamps or any unencrypted metadata.
  - Each chunk created by `pack()` is at most `max_chunk_bytes` (default 200 MB).
  - `parse()` and `import_bundle()` refuse truncated files, trailing garbage, non-strict index keys,
    size mismatches, or SHA-256 mismatches atomically. Items whose sealed envelope cannot be opened
    with this office's keys are refused individually so the rest of a mixed bundle still imports.
  - Importing feeds `PhotoStore.save(..., ssha=sha)`, deduplicated by `id`, and records each imported item
    in the P1 `CopyLedger` like any received item.
  - A part may also hold one sealed set manifest (id `xm-<set>`, payload `BXM1`+JSON, export_manifest.py). It is plain
    information about the set, never saved as an item; the index still holds only id, size, sha and state for it.
"""
import hashlib
import hmac
import json
import os
import re

from . import export_manifest
from .server import BlockedDeviceError, ID_RE

MAGIC = b"BFX1"
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_CHUNK_BYTES = 200 * 1024 * 1024
MAX_ITEM_BYTES = 40 * 1024 * 1024 + 65536
ALLOWED_INDEX_KEYS = {"v", "items"}
ALLOWED_ITEM_KEYS = {"id", "size", "sha", "st"}
ALLOWED_STATES = {0, 1, 2, 3, 9}
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class BfxError(ValueError):
    """Raised when a .bfx bundle is malformed, truncated, or tampered with."""


def pack_one(items):
    """Pack a sequence of `(item_id, sealed_blob[, st])` into a single `.bfx` byte string."""
    idx_items = []
    blobs = []
    for entry in items:
        if isinstance(entry, dict):
            item_id = entry.get("id")
            blob = entry.get("blob")
            st = entry.get("st", 0)
        elif len(entry) == 2:
            item_id, blob = entry
            st = 0
        else:
            item_id, blob, st = entry[0], entry[1], entry[2]
        item_id = str(item_id or "")
        if not ID_RE.match(item_id):
            raise BfxError(f"bad item id: {item_id!r}")
        raw = bytes(blob)
        if not raw or len(raw) > MAX_ITEM_BYTES:
            raise BfxError("invalid sealed blob size")
        st = int(st) if isinstance(st, int) and not isinstance(st, bool) else 0
        if st not in ALLOWED_STATES:
            st = 0
        sha = hashlib.sha256(raw).hexdigest()
        idx_items.append({"id": item_id, "size": len(raw), "sha": sha, "st": st})
        blobs.append(raw)
    if not idx_items:
        raise BfxError("empty bundle")
    idx_doc = {"v": 1, "items": idx_items}
    idx_bytes = json.dumps(idx_doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(idx_bytes) > MAX_INDEX_BYTES:
        raise BfxError("index too large")
    return MAGIC + len(idx_bytes).to_bytes(4, "big") + idx_bytes + b"".join(blobs)


def pack(items, max_chunk_bytes=MAX_CHUNK_BYTES):
    """Pack items into one or more `.bfx` chunks, each at most `max_chunk_bytes` bytes."""
    max_b = int(max_chunk_bytes or MAX_CHUNK_BYTES)
    if max_b < 256:
        raise BfxError("max_chunk_bytes too small")
    normalized = []
    for entry in items or ():
        if isinstance(entry, dict):
            item_id, blob, st = entry.get("id"), entry.get("blob"), entry.get("st", 0)
        elif len(entry) == 2:
            item_id, blob, st = entry[0], entry[1], 0
        else:
            item_id, blob, st = entry[0], entry[1], entry[2]
        raw = bytes(blob)
        normalized.append((str(item_id or ""), raw, int(st) if isinstance(st, int) and not isinstance(st, bool) else 0))
    if not normalized:
        return []
    chunks = []
    cur = []
    cur_size = 64
    for item in normalized:
        entry_cost = len(item[1]) + 128
        if cur and cur_size + entry_cost > max_b:
            chunks.append(pack_one(cur))
            cur = []
            cur_size = 64
        cur.append(item)
        cur_size += entry_cost
    if cur:
        chunks.append(pack_one(cur))
    return chunks


def parse(data):
    """Parse and verify the outer structure and SHA-256 hashes of a `.bfx` bundle.

    Returns `(index_dict, [(entry_dict, sealed_bytes), ...])`.
    Raises `BfxError` if the magic, index, sizes, keys, or hashes are invalid or truncated.
    """
    if isinstance(data, str) and os.path.isfile(data):
        with open(data, "rb") as f:
            raw = f.read()
    else:
        raw = bytes(data)
    if len(raw) < 10 or raw[:4] != MAGIC:
        raise BfxError("not a .bfx bundle")
    idx_len = int.from_bytes(raw[4:8], "big")
    if idx_len < 2 or idx_len > MAX_INDEX_BYTES or len(raw) < 8 + idx_len:
        raise BfxError("truncated or damaged bundle header")
    try:
        idx = json.loads(raw[8:8 + idx_len].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise BfxError("damaged bundle index") from e
    if not isinstance(idx, dict) or idx.get("v") != 1:
        raise BfxError("unsupported bundle version")
    if set(idx.keys()) != ALLOWED_INDEX_KEYS:
        raise BfxError("unexpected fields in bundle index")
    items = idx.get("items")
    if not isinstance(items, list) or not items:
        raise BfxError("empty bundle index")

    pos = 8 + idx_len
    parsed = []
    for entry in items:
        if not isinstance(entry, dict) or set(entry.keys()) != ALLOWED_ITEM_KEYS:
            raise BfxError("unexpected or missing fields in bundle item entry")
        item_id = entry.get("id")
        size = entry.get("size")
        sha = entry.get("sha")
        st = entry.get("st")
        if not isinstance(item_id, str) or not ID_RE.match(item_id):
            raise BfxError("bad item id in bundle index")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or size > MAX_ITEM_BYTES:
            raise BfxError("bad item size in bundle index")
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            raise BfxError("bad item sha in bundle index")
        if not isinstance(st, int) or isinstance(st, bool) or st not in ALLOWED_STATES:
            raise BfxError("bad item state in bundle index")
        if pos + size > len(raw):
            raise BfxError("truncated bundle payload")
        blob = raw[pos:pos + size]
        pos += size
        actual_sha = hashlib.sha256(blob).hexdigest()
        if not hmac.compare_digest(actual_sha, sha):
            raise BfxError("tampered bundle payload (sha mismatch)")
        parsed.append((dict(entry), blob))

    if pos != len(raw):
        raise BfxError("trailing bytes in bundle")
    return idx, parsed


def import_bundle(source, store, handover):
    """Verify and import a `.bfx` bundle (bytes or file path) into `store` using `handover`.

    The outer bundle structure and all SHA-256 hashes are verified atomically first. Individual items
    that cannot be unsealed with this office's keys are refused while the remaining items are imported.

    Returns `{"total": int, "imported": int, "skipped": int, "unseal_failed": int, "damaged": int, "refused": [(id, reason)],
    "records": [rec]}`. `unseal_failed` counts items sealed for other computers only; `damaged` counts items that this
    office could have opened but that were changed or broken on the way (a possible tampering sign).

    A phone whose office announced xm:1 seals a set manifest (export_manifest.py) into every part of an export.
    It is not a photo: it never reaches `store.save` and is not counted in `total`; what it says comes back in
    `sets` (one entry per set seen: which parts arrived, which are missing, how many items are at the office, or
    `{"set": id, "unverified": True}` when the manifest failed its checks).
    """
    _idx, parsed = parse(source)
    opened = []
    refused = []
    manifests = []
    unseal_failed = 0
    damaged = 0
    for entry, sealed_blob in parsed:
        try:
            meta, payload = handover.open(sealed_blob)
        except ValueError as e:
            if str(e) == "sealed for another computer":
                unseal_failed += 1
            else:
                damaged += 1
            refused.append((entry["id"], str(e)))
            continue
        if not isinstance(meta, dict) or str(meta.get("id") or "") != entry["id"]:
            raise BfxError("sealed item id does not match bundle index")
        if bytes(payload[:4]) == export_manifest.MAGIC:
            manifests.append((entry, meta, bytes(payload)))
            continue
        clean_m = dict(meta)
        clean_m.pop("preview", None)
        clean_m["route"] = "bundle"   # a file somebody handed over, not a live line: the record says so
        opened.append((entry, clean_m, payload))

    imported = 0
    skipped = 0
    unverified = 0   # imported items whose sender no device signature vouches for (an older phone, a copied file)
    records = []
    state_ids = export_manifest.state_id_set(store)
    sets = []
    if manifests:
        # before any item is saved: a manifest is information about the file, and never a record of its own
        man_ids = {e["id"] for e, _m, _p in manifests}
        rows = {e["id"]: e["sha"] for e, _b in parsed if e["id"] not in man_ids}
        for n, (entry, meta, payload) in enumerate(manifests):
            if n:
                sets.append({"set": "", "unverified": True})   # one manifest to a file; a second is not believed
                continue
            got = export_manifest.take(store, meta, payload, store.folder, part_rows=rows)
            if got.get("taken"):
                sets.append({"set": got["set"], "taken": True})
            else:
                sets.append({"set": got.get("set") or "", "unverified": True, "why": got.get("why") or ""})
    for entry, meta, payload in opened:
        item_id = entry["id"]
        ssha = entry["sha"]
        existing = store.records.get(item_id)
        if export_manifest.present(store, item_id, state_ids):
            store.ledger.mark(item_id, "office", sha=existing.get("sha") if existing else "", ssha=ssha)
            skipped += 1
            continue
        try:
            rec, new = store.save(meta, payload, ssha=ssha)
        except BlockedDeviceError as b:
            refused.append((item_id, b.reason))
            continue
        except (ValueError, TypeError) as e:
            refused.append((item_id, str(e)))
            continue
        if new:
            imported += 1
            if not (isinstance(rec, dict) and rec.get("dev_ok") is True):
                unverified += 1
            if isinstance(rec, dict) and rec.get("photo"):
                records.append(rec)
        else:
            is_state = (
                "cs" in meta
                or meta.get("cn") == 1
                or (isinstance(payload, (bytes, bytearray)) and bytes(payload)[:4] in (b"BCS1", b"BCN1"))
            )
            if is_state and item_id not in state_ids:
                imported += 1
                if not (isinstance(rec, dict) and rec.get("dev_ok") is True):
                    unverified += 1
                state_ids.add(item_id)
            else:
                skipped += 1
    # what each set stands at now, after this file's items are in: the taken ones with their counts
    out_sets = [s for s in sets if s.get("unverified")]
    taken = [s["set"] for s in sets if s.get("taken")]
    if taken:
        out_sets = export_manifest.status(store, store.folder, taken) + out_sets
    return {
        "total": len(parsed) - len(manifests),
        "imported": imported,
        "skipped": skipped,
        "unseal_failed": unseal_failed,
        "damaged": damaged,
        "refused": refused,
        "records": records,
        "unverified": unverified,
        "sets": out_sets,
    }
