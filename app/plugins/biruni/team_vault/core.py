"""The team vault: snapshots of files kept safe on the computers of the team, k of n.

A snapshot is cut into content-addressed chunks (store.py). The chunks no earlier snapshot sent out go into a PACK
with the snapshot's manifest; the pack is encrypted (AES-256-GCM, a fresh random key), the ciphertext is cut into n
shards with Reed-Solomon (rs.py: any k give it back) and the key into n Shamir shares (shamir.py: k-1 say nothing).
Shard i carries share i, so a computer holding one shard - or k-1 of them - can read nothing. With a vault password
the key also needs the password: then even k members together read nothing.

Every pack has a public header signed by the owner (ed25519, a key derived from this PC's dashboard key): who owns
it, k, n, sizes and the hash of every shard. A holder checks the signature and its shard's hash before keeping it,
a restore checks them before using a shard; nothing altered is ever used.

Shard file (*.bvs):  b"BVS1" | u32 length | JSON {"hdr", "sig", "idx", "share"} | shard bytes

A member takes no shard above 64 MiB, so a large snapshot is several packs, each with the whole manifest and each
naming the others in ``deps``: an older version restores it as it restores a snapshot that reuses older data. A pack
is reused only by a snapshot under the same password (or also without one).
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import struct
import threading
import time

from ..safe_write import SQLITE
from . import rs, shamir, store

MAGIC = b"BVS1"
KIT = "BVK1"
INFO = b"biruni team vault v1"
DEFAULT_K, DEFAULT_N = 3, 5
DROP_GRACE = 30 * 86400   # a withdrawn pack stays on the members this long before it is deleted
MEMBER_SHARD_MAX = 64 << 20   # what every member, also an older one, accepts in one shard
SHARD_MAX = 12 << 20          # the largest shard made ...
SHARD_FLOOR = 2 << 20         # ... and the smallest limit, however many members there are
HEADROOM = 256 << 10          # of a pack: what compression and the seal may add
TAG = b"biruni vault password tag"


def shard_cap(n):
    """The largest shard of an n-shard pack: n members may answer at once, and an older version holds at most 64 MiB
    of pieces that are under way."""
    return max(SHARD_FLOOR, min(SHARD_MAX, (60 << 20) // max(n, 5)))


class VaultError(Exception):
    pass


class OtherPassword(VaultError):
    """Part of the snapshot was saved under another vault password (a snapshot made before 0.6.3)."""


def _crypto():
    from ..secure import crypto

    return crypto


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def b64u(b):
    return base64.urlsafe_b64encode(bytes(b)).decode("ascii").rstrip("=")


def unb64u(t):
    return base64.urlsafe_b64decode(str(t) + "=" * (-len(str(t)) % 4))


# ---- identity -----------------------------------------------------------------------------------------------------
def derive_seed(dashboard_seed):
    """The vault's signing key, derived from the dashboard key: the recovery kit hands out only this one."""
    return _crypto().hkdf(bytes(dashboard_seed), b"biruni-team-vault", b"owner key")


def default_seed():
    """This PC's vault key: a recovery kit read on this PC wins, else derived from the dashboard key."""
    try:
        from qgis.core import QgsSettings

        from ..field_photos.tunnel import unprotect

        v = unprotect(QgsSettings().value("biruni/team_vault/kit_seed", "") or "") or ""
        if len(v) == 64:
            return bytes.fromhex(v)
    except Exception:  # noqa: BLE001 - no settings (tests) or nothing kept
        pass
    from ..dashboard import cards

    return derive_seed(cards.seed())


def kit_text(seed):
    """The recovery kit: the vault key as text (keep it on paper or a USB stick, away from this computer)."""
    pub = _crypto().public_key(seed)
    return f"{KIT}.{b64u(seed)}.{hashlib.sha256(pub).hexdigest()[:8]}"


def read_kit(text):
    try:
        tag, s, chk = str(text).strip().split(".")
        seed = unb64u(s)
        assert tag == KIT and len(seed) == 32
    except Exception:  # noqa: BLE001
        raise VaultError("this is not a vault recovery kit") from None
    if hashlib.sha256(_crypto().public_key(seed)).hexdigest()[:8] != chk:
        raise VaultError("the recovery kit has a typing mistake")
    return seed


def fingerprint(pub_hex):
    h = hashlib.sha256(bytes.fromhex(pub_hex)).hexdigest()[:16].upper()
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


# ---- shard files --------------------------------------------------------------------------------------------------
def shard_digest(share, data):
    return hashlib.sha256(bytes(share) + bytes(data)).hexdigest()


def pack_shard(hdr, sig, idx, share, data):
    meta = canonical({"hdr": hdr, "sig": sig, "idx": idx, "share": bytes(share).hex()})
    return MAGIC + struct.pack(">I", len(meta)) + meta + bytes(data)


def parse_shard(blob, owner=None):
    """bytes of a .bvs -> (hdr, idx, share, data), checked: signature, index, hash. ``owner``: only this owner."""
    blob = bytes(blob)
    if blob[:4] != MAGIC or len(blob) < 8:
        raise VaultError("not a vault shard")
    (ln,) = struct.unpack(">I", blob[4:8])
    if ln > 1 << 20:
        raise VaultError("a broken shard")
    try:
        meta = json.loads(blob[8:8 + ln].decode("utf-8"))
        hdr, sig, idx, share = meta["hdr"], meta["sig"], int(meta["idx"]), bytes.fromhex(meta["share"])
    except Exception:  # noqa: BLE001
        raise VaultError("a broken shard") from None
    data = blob[8 + ln:]
    check_header(hdr, sig, owner)
    if not 0 <= idx < int(hdr["n"]):
        raise VaultError("a shard with a wrong number")
    if len(data) != int(hdr["ss"]) or shard_digest(share, data) != hdr["h"][idx]:
        raise VaultError("a shard was altered")
    return hdr, idx, share, data


def valid_pack(value):
    import re
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{16,64}", value) is not None


def checked(value):
    if not valid_pack(value):
        raise VaultError("a broken shard header")
    return value


def check_header(hdr, sig, owner=None):
    if not isinstance(hdr, dict) or not isinstance(hdr.get("deps", []), list):
        raise VaultError("a broken shard header")
    checked(hdr.get("pack"))
    for dep in hdr.get("deps", []):
        checked(dep)
    try:
        ok = _crypto().verify(bytes.fromhex(hdr["owner"]), unb64u(sig), canonical(hdr))
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        raise VaultError("a shard whose signature does not check out")
    if owner and hdr["owner"] != owner:
        raise VaultError("a shard of another owner")
    if not (1 <= int(hdr["k"]) <= int(hdr["n"]) <= rs.MAX_N) or len(hdr["h"]) != int(hdr["n"]):
        raise VaultError("a broken shard header")
    return hdr


def sign_header(seed, hdr):
    return b64u(_crypto().sign(seed, canonical(hdr)))


def _derived(password, kdf, cache):
    key = (str(password), canonical(kdf))
    if key not in cache:
        cache[key] = _crypto().derive(password, kdf)
    return cache[key]


def passwords(password):
    """One password, several (the first is the snapshot's own) or None -> the list to try."""
    many = password if isinstance(password, (list, tuple)) else [password]
    return [p for p in many if p]


def open_pack(shards, password=None, cache=None):
    """{idx: (hdr, share, data)} of one pack (k or more) -> (hdr, manifest, payload bytes). ``password``: one, or a
    list of which any may be this pack's."""
    if not shards:
        raise VaultError("no shard")
    hdr = next(iter(shards.values()))[0]
    k, n = int(hdr["k"]), int(hdr["n"])
    same = {i: v for i, v in shards.items() if canonical(v[0]) == canonical(hdr)}
    if len(same) < k:
        raise VaultError(f"{len(same)} shards of this snapshot are at hand, {k} are needed")
    pick = sorted(same)[:k]
    secret = shamir.combine([(i + 1, same[i][1]) for i in pick])
    ct = rs.decode({i: same[i][2] for i in pick}, k, n, int(hdr["size"]))
    cache = {} if cache is None else cache
    tries = passwords(password) if hdr.get("kdf") else [None]
    if not tries:
        raise VaultError("this snapshot needs the vault password")
    for pw in tries:
        derived = _derived(pw, hdr["kdf"], cache) if pw else b""
        key = _crypto().hkdf(bytes(secret) + derived, hdr["pack"].encode("ascii"), INFO)
        try:
            plain = _crypto().unseal(key, ct, hdr["pack"].encode("ascii"), max_size=8 << 30)
            break
        except Exception:  # noqa: BLE001 - the next password
            pass
    else:
        raise VaultError("wrong vault password" if hdr.get("kdf") else "the shards do not open")
    (ml,) = struct.unpack(">I", plain[:4])
    manifest = json.loads(plain[4:4 + ml].decode("utf-8"))
    if manifest.get("pack") != hdr["pack"]:
        raise VaultError("a pack and its manifest do not match")
    return hdr, manifest, memoryview(plain)[4 + ml:]


def rebuild_shards(shards, want):
    """{idx: (hdr, share, data)} (k of them) -> {idx: shard file bytes} for the lost indices in ``want``; the very
    bytes first made (hashes in the signed header match), and the key is never put together."""
    hdr = next(iter(shards.values()))[0]
    k, n = int(hdr["k"]), int(hdr["n"])
    pick = sorted(shards)[:k]
    if len(pick) < k:
        raise VaultError(f"{len(pick)} shards at hand, {k} needed to repair")
    datas = rs.rebuild({i: shards[i][2] for i in pick}, k, n, want)
    sig = shards[pick[0]][3] if len(shards[pick[0]]) > 3 else None
    out = {}
    for i in want:
        share = shamir.extend([(j + 1, shards[j][1]) for j in pick], i + 1)
        if shard_digest(share, datas[i]) != hdr["h"][i]:
            raise VaultError("a repaired shard does not match its signed hash")
        out[i] = pack_shard(hdr, sig, i, share, datas[i])
    return out


# ---- the vault on one computer ------------------------------------------------------------------------------------
def vault_root():
    from qgis.core import QgsApplication

    return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", "team_vault")


class Vault:
    """This computer's side as an owner (own/: chunks, snapshots, packs and where their shards are) and as a holder
    (held/: other people's shards, which it cannot read)."""

    def __init__(self, root=None, seed=None):
        self.root = root or vault_root()
        self.seed = seed if seed is not None else default_seed()
        self.pub = _crypto().public_key(self.seed).hex()
        own = os.path.join(self.root, "own")
        os.makedirs(os.path.join(own, "out"), exist_ok=True)
        os.makedirs(os.path.join(self.root, "held"), exist_ok=True)
        self.chunks = store.ChunkStore(own)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(os.path.join(own, "vault.sqlite"), check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS snap(id TEXT PRIMARY KEY, label TEXT, ts REAL, pack TEXT, files TEXT,
                total INTEGER, new INTEGER, nfiles INTEGER);
            CREATE TABLE IF NOT EXISTS pack(id TEXT PRIMARY KEY, hdr TEXT, sig TEXT, k INTEGER, n INTEGER, ss INTEGER,
                deps TEXT, ts REAL);
            CREATE TABLE IF NOT EXISTS sample(pack TEXT, idx INTEGER, ranges TEXT, PRIMARY KEY(pack,idx));
            CREATE TABLE IF NOT EXISTS sent(cid TEXT PRIMARY KEY, pack TEXT, off INTEGER, len INTEGER);
            CREATE TABLE IF NOT EXISTS place(pack TEXT, idx INTEGER, member TEXT, name TEXT, ts REAL,
                PRIMARY KEY(pack, idx, member));
            CREATE TABLE IF NOT EXISTS pw(pack TEXT PRIMARY KEY, kdf TEXT, tag TEXT);
        """)
        self.db.commit()
        self.quota = 2 << 30
        self.drop_grace = DROP_GRACE

    def close(self):
        self.db.close()
        self.chunks.close()

    # ---- owner: taking a snapshot -----------------------------------------------------------------------------
    def snapshot(self, paths, label="", k=DEFAULT_K, n=DEFAULT_N, password=None, progress=None):
        """Files and folders -> a snapshot and its pack (n shard files waiting in own/out/<pack>/ until placed).
        -> {"snap", "pack", "files", "total", "new", "stored", "dedup", "shards"}"""
        if not (1 <= k <= n <= rs.MAX_N):
            raise VaultError("need 1 <= k <= n")
        files = store.walk(paths)
        if not files:
            raise VaultError("nothing to keep: no file")
        with self._lock:
            return self._snapshot(files, label, int(k), int(n), password, progress)

    def _password(self, password, cache):
        """(kdf, derived key, the packs saved under this password). The kdf of the first pack of a password is used
        again, so one derivation finds them all; without a password, the packs that have none."""
        if not password:
            rows = self.db.execute("SELECT id, hdr FROM pack").fetchall()
            return None, b"", {i for i, h in rows if not json.loads(h).get("kdf")}
        rows = self.db.execute("SELECT pw.pack, pw.kdf, pw.tag FROM pw JOIN pack ON pack.id = pw.pack "
                               "ORDER BY pack.ts DESC").fetchall()
        for text in list(dict.fromkeys(r[1] for r in rows))[:4]:
            kdf = json.loads(text)
            derived = _derived(password, kdf, cache)
            tag = hmac.new(derived, TAG, hashlib.sha256).hexdigest()
            same = {p for p, t, g in rows if t == text and g == tag}
            if same:
                return kdf, derived, same
        kdf = _crypto().new_kdf()
        return kdf, _derived(password, kdf, cache), set()

    def _tag(self, pack, hdr, derived):
        self.db.execute("INSERT OR REPLACE INTO pw VALUES(?,?,?)",
                        (pack, json.dumps(hdr["kdf"], sort_keys=True), hmac.new(derived, TAG,
                                                                                hashlib.sha256).hexdigest()))

    def _fits(self, pack):
        """A member can take the shards of this pack (an older version made packs of any size)."""
        r = self.db.execute("SELECT ss FROM pack WHERE id=?", (pack,)).fetchone()
        return bool(r) and r[0] + (64 << 10) <= MEMBER_SHARD_MAX

    def _snapshot(self, files, label, k, n, password, progress):
        kdf, derived, same = self._password(password, {})
        usable = {p for p in same if self._fits(p)}
        snap_id = secrets.token_hex(8)
        where, new, fl = {}, {}, []          # new: {chunk id: length} of what no pack to build on holds
        total = done_bytes = 0
        all_bytes = sum(os.path.getsize(f) for f, _ in files)
        for full, rel in files:
            h = hashlib.sha256()
            ids = []
            st = os.stat(full)
            for cid, data in store.chunk_file(full):
                h.update(data)
                ids.append(cid)
                total += len(data)
                self.chunks.put(cid, data)
                if cid not in where and cid not in new:
                    row = self.db.execute("SELECT pack, off, len FROM sent WHERE cid=?", (cid,)).fetchone()
                    if row and row[0] in usable:
                        where[cid] = list(row)
                    else:
                        new[cid] = len(data)
                done_bytes += len(data)
                if progress:
                    progress(done_bytes, all_bytes)
            fl.append({"p": rel, "size": st.st_size, "mtime": st.st_mtime, "sha256": h.hexdigest(), "c": ids})

        # the new chunks in packs small enough for every member: each pack carries the whole manifest
        snap = {"id": snap_id, "label": str(label)[:200], "ts": time.time(), "files": fl}
        old_deps = {v[0] for v in where.values()}
        listed = len(canonical({"snap": snap, "where": where})) + len(new) * 120
        room = k * shard_cap(n) - HEADROOM - listed
        if new and room < min(store.MAX_CHUNK, sum(new.values())):
            raise VaultError("too many files for one snapshot: keep fewer at once, or need more pieces to restore")
        groups, used = [[]], 0
        for cid, ln in new.items():
            if groups[-1] and used + ln > room:
                groups.append([])
                used = 0
            groups[-1].append(cid)
            used += ln
        packs = [secrets.token_hex(8) for _ in groups]
        for pack_id, group in zip(packs, groups):
            off = 0
            for cid in group:
                where[cid] = [pack_id, off, new[cid]]
                off += new[cid]

        made = []
        try:
            for pack_id, group in zip(packs, groups):
                deps = sorted((old_deps | set(packs)) - {pack_id})
                manifest = {"v": 1, "pack": pack_id, "snap": snap, "where": where, "deps": deps, "parts": packs}
                made.append(self._make_pack(manifest, group, k, n, kdf, derived))
            mdir = os.path.join(self.root, "own", "manifests")
            os.makedirs(mdir, exist_ok=True)
            with open(os.path.join(mdir, checked(snap_id) + ".json"), "w", encoding="utf-8") as f:
                json.dump(dict(manifest, pack=packs[0], deps=sorted((old_deps | set(packs)) - {packs[0]})), f)
            for hdr, sig in made:
                self.db.execute("INSERT INTO pack VALUES(?,?,?,?,?,?,?,?)",
                                (hdr["pack"], json.dumps(hdr), sig, k, n, hdr["ss"], json.dumps(hdr["deps"]),
                                 time.time()))
                if kdf:
                    self._tag(hdr["pack"], hdr, derived)
            for cid in new:
                self.db.execute("INSERT OR REPLACE INTO sent VALUES(?,?,?,?)", (cid, *where[cid]))
            new_bytes = sum(new.values())
            self.db.execute("INSERT INTO snap VALUES(?,?,?,?,?,?,?,?)",
                            (snap_id, snap["label"], snap["ts"], packs[0],
                             json.dumps([[x["p"], x["size"]] for x in fl]), total, new_bytes, len(fl)))
            self.db.commit()
        except BaseException:           # half a snapshot is none: no pieces of it may go to the team
            self.db.rollback()
            for pack_id in packs:
                shutil_rm(os.path.join(self.root, "own", "out", pack_id))
            raise
        st = self.chunks.stats()
        return {"snap": snap_id, "pack": packs[0], "packs": packs, "files": len(fl), "total": total,
                "new": new_bytes, "ct": sum(h["size"] for h, _s in made), "shard": max(h["ss"] for h, _s in made),
                "k": k, "n": n, "dedup": (total / new_bytes) if new_bytes else float("inf"), "stored": st["stored"],
                "store_ratio": (st["bytes"] / st["stored"]) if st["stored"] else 1.0}

    def _make_pack(self, manifest, group, k, n, kdf, derived):
        """Seal the manifest and the chunks of ``group`` and write the n shard files to own/out. -> (hdr, sig)"""
        pack_id = manifest["pack"]
        mj = canonical(manifest)
        plain = b"".join([struct.pack(">I", len(mj)), mj] + [self.chunks.get(c) for c in group])
        secret = os.urandom(32)
        hdr = {"v": 1, "pack": pack_id, "owner": self.pub, "k": k, "n": n, "ts": round(time.time(), 3),
               "deps": manifest["deps"]}
        if kdf:
            hdr["kdf"] = kdf
        key = _crypto().hkdf(secret + derived, pack_id.encode("ascii"), INFO)
        ct = _crypto().seal(key, plain, pack_id.encode("ascii"), compress=True)
        datas = rs.encode(ct, k, n)
        shares = shamir.split(secret, k, n)
        hdr["size"], hdr["ss"] = len(ct), len(datas[0])
        hdr["h"] = [shard_digest(shares[i][1], datas[i]) for i in range(n)]
        sig = sign_header(self.seed, hdr)
        folder = os.path.join(self.root, "own", "out", pack_id)
        os.makedirs(folder, exist_ok=True)
        for i in range(n):
            with open(os.path.join(folder, f"{i}.bvs"), "wb") as f:
                f.write(pack_shard(hdr, sig, i, shares[i][1], datas[i]))
        return hdr, sig

    def snapshots(self):
        rows = self.db.execute("SELECT id, label, ts, pack, total, new, nfiles FROM snap ORDER BY ts DESC").fetchall()
        return [{"id": r[0], "label": r[1], "ts": r[2], "pack": r[3], "total": r[4], "new": r[5], "files": r[6]}
                for r in rows]

    def packs_of(self, snap_id):
        """The packs a snapshot needs: its own and the ones holding chunks it shares with older snapshots."""
        row = self.db.execute("SELECT pack FROM snap WHERE id=?", (snap_id,)).fetchone()
        if not row:
            raise VaultError("no such snapshot")
        p = self.db.execute("SELECT deps FROM pack WHERE id=?", (row[0],)).fetchone()
        return [row[0]] + (json.loads(p[0]) if p else [])

    def pack_info(self, pack_id):
        r = self.db.execute("SELECT hdr, sig, k, n, ss FROM pack WHERE id=?", (pack_id,)).fetchone()
        if not r:
            return None
        return {"hdr": json.loads(r[0]), "sig": r[1], "k": r[2], "n": r[3], "ss": r[4]}

    def outbox(self):
        """{pack: {idx: path}} of shard files not placed yet."""
        out = {}
        base = os.path.join(self.root, "own", "out")
        for pack in sorted(os.listdir(base)):
            if not valid_pack(pack):
                continue
            d = os.path.join(base, pack)
            if os.path.isdir(d):
                items = {int(f[:-4]): os.path.join(d, f) for f in os.listdir(d) if f.endswith(".bvs")}
                if items:
                    out[pack] = items
        return out

    def sample_shard(self, pack, idx, blob):
        # Keep digests only. A signed header has a hash of the whole shard, not of arbitrary ranges.
        start = 8 + struct.unpack(">I", blob[4:8])[0]
        ranges = []
        for _ in range(32):
            offset = start + secrets.randbelow(max(1, len(blob) - start - 4096 + 1))
            ranges.append((offset, hashlib.sha256(blob[offset:offset+4096]).hexdigest()))
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO sample VALUES(?,?,?)", (checked(pack), idx, json.dumps(ranges)))
            self.db.commit()

    def challenge(self, pack, idx):
        row = self.db.execute("SELECT ranges FROM sample WHERE pack=? AND idx=?", (checked(pack), idx)).fetchone()
        return secrets.choice(json.loads(row[0])) if row else None

    def placed(self, pack, idx, member, name=""):
        """A holder confirmed it keeps shard idx of pack: remembered, and the waiting file goes."""
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO place VALUES(?,?,?,?,?)", (pack, int(idx), member, name, time.time()))
            self.db.commit()
            p = os.path.join(self.root, "own", "out", checked(pack), f"{int(idx)}.bvs")
            if os.path.isfile(p):
                os.remove(p)
                try:
                    os.rmdir(os.path.dirname(p))
                except OSError:
                    pass

    def placements(self, pack=None):
        q = "SELECT pack, idx, member, name, ts FROM place" + (" WHERE pack=?" if pack else "")
        return [dict(zip(("pack", "idx", "member", "name", "ts"), r)) for r in
                self.db.execute(q, (pack,) if pack else ())]

    def remove_snapshot(self, snap_id):
        """Forget a snapshot. -> the packs no other snapshot needs (to withdraw from the team); a pack whose chunks a
        later snapshot reuses stays, and its chunks are no longer offered to new snapshots once it goes."""
        with self._lock:
            row = self.db.execute("SELECT pack FROM snap WHERE id=?", (snap_id,)).fetchone()
            if not row:
                raise VaultError("no such snapshot")
            mine = set(self.packs_of(snap_id))
            self.db.execute("DELETE FROM snap WHERE id=?", (snap_id,))
            still = set()
            for (sid,) in self.db.execute("SELECT id FROM snap").fetchall():
                still.update(self.packs_of(sid))
            # the packs of one large snapshot name each other: any of them carries its manifest, so they stay together
            deps = {p: set(json.loads(d)) for p, d in self.db.execute("SELECT id, deps FROM pack")}
            for p in list(still):
                still.update(q for q in deps.get(p, ()) if p in deps.get(q, ()))
            gone = sorted(mine - still)
            for p in gone:
                for t in ("pack WHERE id=?", "sent WHERE pack=?", "place WHERE pack=?", "sample WHERE pack=?",
                          "pw WHERE pack=?"):
                    self.db.execute("DELETE FROM " + t, (p,))
                shutil_rm(os.path.join(self.root, "own", "out", checked(p)))
            self.db.commit()
            try:
                os.remove(os.path.join(self.root, "own", "manifests", checked(snap_id) + ".json"))
            except OSError:
                pass
            return gone

    def adopt_pack(self, hdr, sig):
        """A pack of this owner known only from the team (a new computer after a recovery kit): remembered."""
        if hdr.get("owner") != self.pub:
            raise VaultError("a pack of another owner")
        check_header(hdr, sig, self.pub)
        with self._lock:
            self.db.execute("INSERT OR IGNORE INTO pack VALUES(?,?,?,?,?,?,?,?)",
                            (hdr["pack"], json.dumps(hdr), sig, int(hdr["k"]), int(hdr["n"]), int(hdr["ss"]),
                             json.dumps(hdr.get("deps", [])), time.time()))
            self.db.commit()

    def adopt(self, found, password=None):
        """Remember the packs and snapshots found in gathered shards (they open with the password). -> snapshots"""
        n = 0
        cache = {}
        for pack, shards in found.items():
            e = next(iter(shards.values()))
            hdr, sig = e[0], e[3]
            if hdr.get("owner") != self.pub:
                continue
            self.adopt_pack(hdr, sig)
            if len(shards) < int(hdr["k"]):
                continue
            try:
                _h, man, _p = open_pack(shards, password, cache)
            except VaultError:
                continue
            if hdr.get("kdf"):
                for pw in passwords(password):       # which one opened it: later snapshots may build on it
                    try:
                        open_pack(shards, pw, cache)
                    except VaultError:
                        continue
                    with self._lock:
                        self._tag(pack, hdr, _derived(pw, hdr["kdf"], cache))
                    break
            s = man["snap"]
            mdir = os.path.join(self.root, "own", "manifests")
            os.makedirs(mdir, exist_ok=True)
            with open(os.path.join(mdir, checked(s["id"]) + ".json"), "w", encoding="utf-8") as f:
                json.dump(man, f)
            total = sum(f["size"] for f in s["files"])
            new = sum(v[2] for v in man["where"].values() if v[0] in set(man.get("parts") or [pack]))
            with self._lock:
                cur = self.db.execute("INSERT OR IGNORE INTO snap VALUES(?,?,?,?,?,?,?,?)",
                                      (s["id"], s.get("label", ""), s.get("ts") or 0, pack,
                                       json.dumps([[x["p"], x["size"]] for x in s["files"]]), total, new,
                                       len(s["files"])))
                for cid, (p, o, ln) in man["where"].items():
                    self.db.execute("INSERT OR IGNORE INTO sent VALUES(?,?,?,?)", (cid, p, o, ln))
                self.db.commit()
            n += cur.rowcount
        return n

    def forget(self, member, pack=None):
        with self._lock:
            if pack:
                self.db.execute("DELETE FROM place WHERE member=? AND pack=?", (member, pack))
            else:
                self.db.execute("DELETE FROM place WHERE member=?", (member,))
            self.db.commit()

    # ---- restore ----------------------------------------------------------------------------------------------
    def restore_local(self, snap_id, dest):
        """From this computer's own chunk store (the fast way, when this PC is fine)."""
        row = self.db.execute("SELECT pack FROM snap WHERE id=?", (snap_id,)).fetchone()
        if not row:
            raise VaultError("no such snapshot")
        man = self._own_manifest(snap_id)
        return write_files(man, lambda cid: self.chunks.get(cid), dest)

    def _own_manifest(self, snap_id):
        p = os.path.join(self.root, "own", "manifests", checked(snap_id) + ".json")
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    # ---- holder: other people's shards -------------------------------------------------------------------------
    def held_dir(self):
        return os.path.join(self.root, "held")

    def held(self):
        """{pack: {"owner", "idx": [..], "bytes", "ts", "k", "n"}} of the shards this computer keeps for others."""
        out = {}
        base = self.held_dir()
        for pack in os.listdir(base):
            if not valid_pack(pack):
                continue
            d = os.path.join(base, pack)
            if not os.path.isdir(d):
                continue
            hp = os.path.join(d, "hdr.json")
            try:
                with open(hp, encoding="utf-8") as f:
                    hdr = json.load(f)["hdr"]
            except (OSError, ValueError, KeyError):
                continue
            idx = sorted(int(f[:-4]) for f in os.listdir(d) if f.endswith(".bvs"))
            purge = None
            try:
                with open(os.path.join(d, "drop.json"), encoding="utf-8") as f:
                    purge = float(json.load(f)["purge"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if idx:
                out[pack] = {"owner": hdr["owner"], "idx": idx, "k": hdr["k"], "n": hdr["n"], "ts": hdr.get("ts"),
                             "bytes": sum(os.path.getsize(os.path.join(d, f"{i}.bvs")) for i in idx), "purge": purge}
        return out

    def held_bytes(self):
        return sum(v["bytes"] for v in self.held().values())

    def keep_shard(self, blob, from_self=False, owner=None, expected=None):
        """A shard someone placed here: checked, then kept. -> (pack, idx); VaultError when refused."""
        hdr, idx, _share, _data = parse_shard(blob, self.pub if from_self else owner)
        if not (owner or from_self) or (expected and expected != (hdr["pack"], idx)):
            raise VaultError("a shard of another owner")
        old = self.held().get(hdr["pack"])
        if old and old["owner"] != hdr["owner"]:
            raise VaultError("a shard of another owner")
        sig = json.loads(blob[8:8 + struct.unpack(">I", bytes(blob[4:8]))[0]].decode("utf-8"))["sig"]
        if self.held_bytes() + len(blob) > self.quota:
            raise VaultError("no room left in the space this computer gives the team")
        d = os.path.join(self.held_dir(), hdr["pack"])
        os.makedirs(d, exist_ok=True)
        _crypto().atomic_write(os.path.join(d, "hdr.json"), canonical({"hdr": hdr, "sig": sig}))
        _crypto().atomic_write(os.path.join(d, f"{idx}.bvs"), blob)
        return hdr["pack"], idx

    def held_shard(self, pack, idx):
        with open(os.path.join(self.held_dir(), checked(pack), f"{int(idx)}.bvs"), "rb") as f:
            return f.read()

    # A signed drop never deletes at once: the shards are kept DROP_GRACE more days and only then removed, so a
    # stolen or ransomed owner's key cannot wipe the team's copies in one stroke - the owner (or anyone looking at
    # Health) sees "to be deleted on …" and can cancel with a signed keep. Restoring still works meanwhile.
    def drop_held(self, owner, packs, now=None):
        now = time.time() if now is None else now
        n = 0
        for pack in packs:
            d = os.path.join(self.held_dir(), checked(pack))
            info = self.held().get(str(pack))
            if info and info["owner"] == owner:
                p = os.path.join(d, "drop.json")
                if not os.path.isfile(p):
                    with open(p, "w", encoding="utf-8") as f:
                        json.dump({"at": now, "purge": now + self.drop_grace}, f)
                n += 1
        return n

    def keep_held(self, owner, packs):
        """Cancel a pending drop (a signed keep from the owner). -> packs kept"""
        n = 0
        for pack in packs:
            info = self.held().get(str(pack))
            p = os.path.join(self.held_dir(), checked(pack), "drop.json")
            if info and info["owner"] == owner and os.path.isfile(p):
                os.remove(p)
                n += 1
        return n

    def purge_dropped(self, now=None):
        """Delete the shards whose grace has run out. -> the packs removed"""
        now = time.time() if now is None else now
        gone = []
        for pack, info in self.held().items():
            if info.get("purge") is not None and info["purge"] <= now:
                d = os.path.join(self.held_dir(), checked(pack))
                for fn in os.listdir(d):
                    os.remove(os.path.join(d, fn))
                os.rmdir(d)
                gone.append(pack)
        return gone

    # ---- signed requests --------------------------------------------------------------------------------------
    def signed(self, kind, body):
        b = dict(body, kind=kind, owner=self.pub, ts=time.time(), nonce=secrets.token_hex(8))
        return {"b": b, "sig": b64u(_crypto().sign(self.seed, canonical(b)))}

    # ---- export to folders (no room) -------------------------------------------------------------------------
    def export_folders(self, snap_id, folders, shard_files):
        """Write the shards of a snapshot's packs into n folders (USB sticks): folder j gets shard j of each pack.
        ``shard_files``: {pack: {idx: bytes}} (all n of each). -> number of files written"""
        if not folders:
            raise VaultError("no folder")
        count = 0
        for pack, by_idx in shard_files.items():
            n = len(by_idx)
            for i in range(n):
                folder = folders[i % len(folders)]
                d = os.path.join(folder, "BiruniVault", checked(pack))
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, f"{i}.bvs"), "wb") as f:
                    f.write(by_idx[i])
                count += 1
        return count


def shutil_rm(path):
    import shutil

    shutil.rmtree(path, ignore_errors=True)


# ---- restoring from shards (any computer) -------------------------------------------------------------------------
def scan_folders(folders, owner=None):
    """{pack: {idx: (hdr, share, data, sig)}} of every valid shard file under the folders (bad ones are skipped
    and counted). -> (shards, bad)"""
    found, bad = {}, 0
    for folder in folders:
        for d, _dirs, files in os.walk(folder):
            for fn in files:
                if not fn.endswith(".bvs"):
                    continue
                try:
                    with open(os.path.join(d, fn), "rb") as f:
                        blob = f.read()
                    add_shard(found, blob, owner)
                except (OSError, VaultError):
                    bad += 1
    return found, bad


def add_shard(found, blob, owner=None):
    hdr, idx, share, data = parse_shard(blob, owner)
    ln = struct.unpack(">I", bytes(blob[4:8]))[0]
    sig = json.loads(bytes(blob[8:8 + ln]).decode("utf-8"))["sig"]
    found.setdefault(hdr["pack"], {})[idx] = (hdr, share, data, sig)
    return hdr["pack"], idx


def snapshots_in(found, password=None, locked=None):
    """The snapshots that can be opened from gathered shards -> [{"id", "label", "ts", "pack", "files", "total"}]
    (packs with fewer than k shards are listed by restore_from as missing). Packs under another password are left
    out; VaultError when nothing opens at all."""
    out, why, cache = {}, None, {}
    for pack, shards in found.items():
        hdr = next(iter(shards.values()))[0]
        if len(shards) < int(hdr["k"]):
            continue
        try:
            _h, man, _payload = open_pack(shards, password, cache)
        except VaultError as e:
            why = e
            if locked is not None:
                locked.append((hdr.get("ts") or 0, e))
            continue
        s = man["snap"]
        out.setdefault(s["id"], {"id": s["id"], "label": s.get("label", ""), "ts": s.get("ts"), "pack": pack,
                                 "files": len(s["files"]), "total": sum(f["size"] for f in s["files"]),
                                 "owner": hdr["owner"]})
    if not out and why:
        raise why
    return sorted(out.values(), key=lambda x: -(x["ts"] or 0))


def restore_from(found, pack_id, dest, password=None):
    """Write a snapshot (its pack ``pack_id``) out of gathered shards into ``dest``. Every chunk is checked by its
    hash and every file by its SHA-256. -> {"files", "bytes"}"""
    if pack_id not in found:
        raise VaultError("no shard of this snapshot is at hand")
    cache = {}
    hdr, man, payload = open_pack(found[pack_id], password, cache)
    opened = {pack_id: (man, payload)}
    for dep in man.get("deps", []):
        if dep not in found:
            raise VaultError("an older snapshot this one builds on is not at hand (" + dep + ")")
        try:
            dh, dm, dp = open_pack(found[dep], password, cache)
        except VaultError as e:
            if "password" not in str(e):
                raise
            raise OtherPassword("part of this snapshot was saved under another vault password") from None
        if dh["owner"] != hdr["owner"]:
            raise VaultError("a pack of another owner")
        opened[dep] = (dm, dp)
    where = man["where"]

    def chunk(cid):
        p, off, ln = where[cid]
        data = bytes(opened[p][1][off:off + ln])
        if store.chunk_id(data) != cid:
            raise VaultError("a chunk does not match its hash")
        return data

    return write_files(man, chunk, dest)


def free_folder(man, dest):
    """``dest``, or a new folder inside it when anything the snapshot would write is there already: a restore never
    writes over files, and no leftover journal is put beside a restored database."""
    tops = {store.safe_rel(f["p"]).split(os.sep)[0] for f in man["snap"]["files"]}
    if not any(os.path.lexists(os.path.join(dest, t + e)) for t in tops for e in ("",) + SQLITE):
        return dest
    base = os.path.join(dest, time.strftime("restored %Y-%m-%d %H%M"))
    folder, i = base, 1
    while os.path.lexists(folder):
        i += 1
        folder = f"{base} ({i})"
    return folder


def write_files(man, chunk, dest):
    """-> {"files", "bytes", "folder": where they were written}"""
    dest = free_folder(man, dest)
    nfiles = nbytes = 0
    for f in man["snap"]["files"]:
        out = os.path.join(dest, store.safe_rel(f["p"]))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        h = hashlib.sha256()
        tmp = out + ".part"
        with open(tmp, "wb") as fo:
            for cid in f["c"]:
                data = chunk(cid)
                h.update(data)
                fo.write(data)
        if h.hexdigest() != f["sha256"]:
            os.remove(tmp)
            raise VaultError("a restored file does not match: " + f["p"])
        os.replace(tmp, out)
        try:
            os.utime(out, (f["mtime"], f["mtime"]))
        except OSError:
            pass
        nfiles += 1
        nbytes += f["size"]
    return {"files": nfiles, "bytes": nbytes, "folder": dest}


# ---- health -------------------------------------------------------------------------------------------------------
def survives(holders, k):
    """holders: {member: number of shards of one pack it keeps} -> how many computers may be lost (the worst ones)
    with the pack still readable; -1 when it is already short."""
    counts = sorted(holders.values(), reverse=True)
    left = sum(counts)
    if left < k:
        return -1
    lost = 0
    for c in counts:
        if left - c < k:
            break
        left -= c
        lost += 1
    return lost
